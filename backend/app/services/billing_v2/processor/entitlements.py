from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.billing_v2.workspace_entitlements import materialize_workspace_entitlements

from .contracts import (
    EntitlementMaterializationError,
    canonical_json_bytes,
    validate_entitlement_value,
)


_ACTIVE_WORKSPACE_MAPPINGS_SQL = text(
    """
    SELECT m.workspace_id
    FROM public.ttl_billing_account_workspaces_v2 m
    JOIN public.ttl_billing_accounts_v2 a
      ON a.billing_account_id = m.billing_account_id
     AND a.account_status = 'active'
    WHERE m.billing_account_id = CAST(:billing_account_id AS uuid)
      AND m.mapping_status = 'active'
      AND m.effective_from <= :effective_at
      AND (m.effective_until IS NULL OR m.effective_until > :effective_at)
    ORDER BY m.workspace_id
    """
)

_PLAN_ENTITLEMENTS_SQL = text(
    """
    SELECT d.entitlement_key, d.value_type, d.enforcement_class,
           d.lifecycle_status, pev.proposal_status, pev.entitlement_value,
           EXISTS (
             SELECT 1
             FROM public.ttl_entitlement_resource_mappings_v2 rm
             WHERE rm.entitlement_id = d.entitlement_id
               AND rm.mapping_status = 'validated'
           ) AS has_validated_resource_mapping
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d
      ON d.entitlement_id = pev.entitlement_id
    WHERE pev.plan_version_id = CAST(:plan_version_id AS uuid)
    ORDER BY d.entitlement_key
    """
)


_INSERT_GRANT_SQL = text(
    """
    INSERT INTO public.ttl_entitlement_grants_v2 (
      workspace_id, billing_account_id, entitlement_key, entitlement_value,
      grant_source, source_reference, grant_status,
      effective_from, effective_until, created_by
    ) VALUES (
      :workspace_id, CAST(:billing_account_id AS uuid), :entitlement_key,
      CAST(:entitlement_value AS jsonb), 'plan_subscription', :source_reference,
      :grant_status, :effective_from, :effective_until, 'billing_processor_v2'
    )
    ON CONFLICT (workspace_id, entitlement_key, grant_source, source_reference)
      WHERE grant_source = 'plan_subscription' AND source_reference IS NOT NULL
    DO UPDATE SET
      billing_account_id = EXCLUDED.billing_account_id,
      entitlement_value = EXCLUDED.entitlement_value,
      grant_status = EXCLUDED.grant_status,
      effective_from = EXCLUDED.effective_from,
      effective_until = EXCLUDED.effective_until
    """
)


_UPDATE_SUBSCRIPTION_GRANTS_SQL = text(
    """
    UPDATE public.ttl_entitlement_grants_v2
    SET grant_status = :grant_status,
        effective_until = COALESCE(:effective_until, effective_until)
    WHERE billing_account_id = CAST(:billing_account_id AS uuid)
      AND grant_source = 'plan_subscription'
      AND source_reference = :source_reference
      AND EXISTS (
        SELECT 1
        FROM public.ttl_billing_account_workspaces_v2 m
        JOIN public.ttl_billing_accounts_v2 a
          ON a.billing_account_id = m.billing_account_id
         AND a.account_status = 'active'
        WHERE m.billing_account_id = CAST(:billing_account_id AS uuid)
          AND m.workspace_id = ttl_entitlement_grants_v2.workspace_id
          AND m.mapping_status = 'active'
          AND m.effective_from <= :effective_at
          AND (m.effective_until IS NULL OR m.effective_until > :effective_at)
      )
    """
)

_REVOKE_UNMAPPED_SUBSCRIPTION_GRANTS_SQL = text(
    """
    UPDATE public.ttl_entitlement_grants_v2 g
    SET grant_status = 'revoked'
    WHERE g.billing_account_id = CAST(:billing_account_id AS uuid)
      AND g.grant_source = 'plan_subscription'
      AND NOT EXISTS (
        SELECT 1
        FROM public.ttl_billing_account_workspaces_v2 m
        JOIN public.ttl_billing_accounts_v2 a
          ON a.billing_account_id = m.billing_account_id
         AND a.account_status = 'active'
        WHERE m.billing_account_id = g.billing_account_id
          AND m.workspace_id = g.workspace_id
          AND m.mapping_status = 'active'
          AND m.effective_from <= :effective_at
          AND (m.effective_until IS NULL OR m.effective_until > :effective_at)
      )
    RETURNING g.workspace_id
    """
)

_PREVIOUS_GRANT_WORKSPACES_SQL = text(
    """
    SELECT DISTINCT workspace_id
    FROM public.ttl_entitlement_grants_v2
    WHERE billing_account_id = CAST(:billing_account_id AS uuid)
      AND grant_source = 'plan_subscription'
    ORDER BY workspace_id
    """
)


_SNAPSHOT_ENTITLEMENTS_SQL = text(
    """
    SELECT entitlement_key, entitlement_value, grant_source, source_reference,
           effective_from, effective_until
    FROM public.ttl_entitlement_grants_v2
    WHERE workspace_id = :workspace_id
      AND grant_status = 'active'
      AND effective_from <= :effective_at
      AND (effective_until IS NULL OR effective_until > :effective_at)
    ORDER BY entitlement_key, grant_source, source_reference
    """
)


def materialize_subscription_entitlements(
    db: Session,
    *,
    billing_account_id: str,
    plan_version_id: str,
    paddle_subscription_id: str,
    subscription_id: str,
    subscription_status: str,
    effective_from: datetime,
    effective_until: datetime | None,
    effective_at: datetime,
    grace_period_ends_at: datetime | None = None,
) -> list[int]:
    """Materialize approved and implemented subscription values to mapped workspaces.

    Draft/unapproved catalogue values and reserved definitions never become
    grants. Definitions requiring an operational resource map are also blocked
    until at least one such map is validated. Batch 2.2's evaluator applies the
    same fail-closed mapping rule at consumption time.
    """
    status = str(subscription_status or "unknown").lower()
    workspace_rows = db.execute(
        _ACTIVE_WORKSPACE_MAPPINGS_SQL,
        {"billing_account_id": billing_account_id, "effective_at": effective_at},
    ).mappings().all()
    active_workspace_ids = [int(row["workspace_id"]) for row in workspace_rows]
    previous_workspace_ids = [
        int(row[0]) for row in db.execute(
            _PREVIOUS_GRANT_WORKSPACES_SQL,
            {"billing_account_id": billing_account_id},
        ).all()
    ]
    affected_workspace_ids = sorted(set(active_workspace_ids) | set(previous_workspace_ids))
    # A deleted/ended tenant mapping must never leave an old grant or current
    # snapshot readable as effective access in the unmapped workspace.
    db.execute(
        _REVOKE_UNMAPPED_SUBSCRIPTION_GRANTS_SQL,
        {
            "billing_account_id": billing_account_id,
            "effective_at": effective_at,
        },
    )

    # Reconcile each active workspace against its current persisted subscription
    # before any lifecycle branch writes an entitlement snapshot. The database
    # function validates the dedicated worker login and owns all grant writes.
    if bool(getattr(settings, "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED", False)):
        for workspace_id in active_workspace_ids:
            materialize_workspace_entitlements(
                db,
                workspace_id=workspace_id,
                actor_user_id=None,
            )

    # Preserve the existing paid entitlement set during the configured
    # payment-recovery window. This does not mint a fresh grant: it only keeps
    # this subscription's existing grants active until the persisted deadline.
    in_payment_grace = (
        status == "past_due"
        and grace_period_ends_at is not None
        and grace_period_ends_at > effective_at
    )
    if in_payment_grace:
        db.execute(
            _UPDATE_SUBSCRIPTION_GRANTS_SQL,
            {
                "billing_account_id": billing_account_id,
                "source_reference": paddle_subscription_id,
                "grant_status": "active",
                "effective_until": grace_period_ends_at,
                "effective_at": effective_at,
            },
        )
        for workspace_id in affected_workspace_ids:
            _write_snapshot(
                db,
                workspace_id=workspace_id,
                plan_version_id=plan_version_id,
                subscription_id=subscription_id,
                effective_at=effective_at,
                blocked_keys=[],
            )
        return affected_workspace_ids

    if status not in {"active", "trialing"} or (
        effective_until is not None and effective_until <= effective_from
    ):
        if status in {"paused", "past_due", "unknown"}:
            grant_status = "suspended"
        elif status in {"canceled", "expired"} or (
            effective_until is not None and effective_until <= effective_from
        ):
            grant_status = "expired"
        else:
            grant_status = "suspended"
        db.execute(
            _UPDATE_SUBSCRIPTION_GRANTS_SQL,
            {
                "billing_account_id": billing_account_id,
                "source_reference": paddle_subscription_id,
                "grant_status": grant_status,
                "effective_until": effective_until,
                "effective_at": effective_at,
            },
        )
        for workspace_id in affected_workspace_ids:
            _write_snapshot(
                db,
                workspace_id=workspace_id,
                plan_version_id=plan_version_id,
                subscription_id=subscription_id,
                effective_at=effective_at,
                blocked_keys=[],
            )
        return affected_workspace_ids

    entitlement_rows = db.execute(
        _PLAN_ENTITLEMENTS_SQL,
        {"plan_version_id": plan_version_id},
    ).mappings().all()
    eligible_rows = []
    blocked_keys: list[str] = []
    blocked_reasons: dict[str, str] = {}
    for row in entitlement_rows:
        key = str(row["entitlement_key"])
        # Proposed values and non-active/reserved definitions never become grants.
        if row["proposal_status"] != "approved":
            blocked_keys.append(key)
            blocked_reasons[key] = "value_not_approved"
            continue
        if row["lifecycle_status"] != "active":
            blocked_keys.append(key)
            blocked_reasons[key] = "definition_not_active"
            continue
        # Operations, page access and quotas require a validated mapping to a
        # concrete TTL resource; unmapped commercial terms remain blocked.
        if row["enforcement_class"] in {"page_access", "operation", "quota"} and not row[
            "has_validated_resource_mapping"
        ]:
            blocked_keys.append(key)
            blocked_reasons[key] = "resource_mapping_unvalidated"
            continue
        if not validate_entitlement_value(row["entitlement_value"], row["value_type"]):
            blocked_keys.append(key)
            blocked_reasons[key] = "value_type_mismatch"
            continue
        eligible_rows.append(row)

    # Revoke stale keys from an earlier materialization of this subscription
    # when a value is no longer approved, implemented, or resource-mapped.
    db.execute(
        text(
            """
            UPDATE public.ttl_entitlement_grants_v2 g
            SET grant_status = 'revoked'
            WHERE g.billing_account_id = CAST(:billing_account_id AS uuid)
              AND g.grant_source = 'plan_subscription'
              AND g.source_reference = :source_reference
              AND NOT EXISTS (
                SELECT 1
                FROM public.ttl_plan_entitlement_values_v2 pev
                JOIN public.ttl_entitlement_definitions_v2 d
                  ON d.entitlement_id = pev.entitlement_id
                WHERE pev.plan_version_id = CAST(:plan_version_id AS uuid)
                  AND pev.entitlement_id = d.entitlement_id
                  AND d.entitlement_key = g.entitlement_key
                  AND pev.proposal_status = 'approved'
                  AND d.lifecycle_status = 'active'
                  AND (
                    d.enforcement_class NOT IN ('page_access','operation','quota')
                    OR EXISTS (
                      SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
                      WHERE rm.entitlement_id = d.entitlement_id
                        AND rm.mapping_status = 'validated'
                    )
                  )
              )
            """
        ),
        {
            "billing_account_id": billing_account_id,
            "source_reference": paddle_subscription_id,
            "plan_version_id": plan_version_id,
        },
    )

    db.execute(
        text(
            """
            UPDATE public.ttl_entitlement_grants_v2
            SET grant_status = 'revoked'
            WHERE billing_account_id = CAST(:billing_account_id AS uuid)
              AND grant_source = 'plan_subscription'
              AND source_reference = :source_reference
              AND entitlement_key IN (
                SELECT jsonb_array_elements_text(CAST(:blocked_keys AS jsonb))
              )
            """
        ),
        {
            "billing_account_id": billing_account_id,
            "source_reference": paddle_subscription_id,
            "blocked_keys": json.dumps(sorted(set(blocked_keys))),
        },
    )

    for row in eligible_rows:
        encoded = json.dumps(
            row["entitlement_value"],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        for workspace_id in active_workspace_ids:
            db.execute(
                _INSERT_GRANT_SQL,
                {
                    "workspace_id": workspace_id,
                    "billing_account_id": billing_account_id,
                    "entitlement_key": row["entitlement_key"],
                    "entitlement_value": encoded,
                    "source_reference": paddle_subscription_id,
                    "grant_status": "active",
                    "effective_from": effective_from,
                    "effective_until": effective_until,
                },
            )

    for workspace_id in affected_workspace_ids:
        _write_snapshot(
            db,
            workspace_id=workspace_id,
            plan_version_id=plan_version_id,
            subscription_id=subscription_id,
            effective_at=effective_at,
            blocked_keys=blocked_keys if workspace_id in active_workspace_ids else [],
            blocked_reasons=blocked_reasons if workspace_id in active_workspace_ids else {},
        )
    if blocked_keys:
        db.execute(
            text(
                """
                INSERT INTO public.ttl_billing_audit_events_v2 (
                  billing_account_id, workspace_id, actor_user_id,
                  event_key, event_source, event_details, occurred_at
                ) VALUES (
                  CAST(:billing_account_id AS uuid), NULL, NULL,
                  'billing_entitlements_blocked', 'system',
                  CAST(:details AS jsonb), :occurred_at
                )
                """
            ),
            {
                "billing_account_id": billing_account_id,
                "details": json.dumps({
                    "subscription_id": paddle_subscription_id,
                    "plan_version_id": plan_version_id,
                    "blocked_entitlements": blocked_reasons,
                }, sort_keys=True, separators=(",", ":")),
                "occurred_at": effective_at,
            },
        )
    return affected_workspace_ids


def _write_snapshot(
    db: Session,
    *,
    workspace_id: int,
    plan_version_id: str,
    subscription_id: str,
    effective_at: datetime,
    blocked_keys: list[str],
    blocked_reasons: dict[str, str] | None = None,
) -> None:
    # One revision stream per workspace; this xact lock also serializes
    # different subscription events updating the same workspace concurrently.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"ttl-entitlement-snapshot:{workspace_id}"},
    )
    rows = db.execute(
        _SNAPSHOT_ENTITLEMENTS_SQL,
        {"workspace_id": workspace_id, "effective_at": effective_at},
    ).mappings().all()
    values: dict[str, Any] = {}
    provenance: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row["entitlement_key"])
        if key in values:
            raise EntitlementMaterializationError(f"multiple_active_grants_for_entitlement:{key}")
        values[key] = row["entitlement_value"]
        provenance[key] = {
            "grant_source": row["grant_source"],
            "source_reference": row["source_reference"],
            "effective_from": _iso(row["effective_from"]),
            "effective_until": _iso(row["effective_until"]),
        }
    snapshot = {
        "schema_version": "ttl-entitlements-v2.1",
        "workspace_id": workspace_id,
        "plan_version_id": str(plan_version_id),
        "subscription_id": str(subscription_id),
        "effective_at": _iso(effective_at),
        "entitlements": values,
        "provenance": provenance,
        "blocked_entitlement_keys": sorted(set(blocked_keys)),
        "blocked_entitlement_reasons": dict(sorted((blocked_reasons or {}).items())),
    }
    digest = hashlib.sha256(canonical_json_bytes(snapshot)).hexdigest()
    revision = db.execute(
        text(
            "SELECT COALESCE(MAX(snapshot_revision), 0) + 1 "
            "FROM public.ttl_entitlement_snapshots_v2 WHERE workspace_id = :workspace_id"
        ),
        {"workspace_id": workspace_id},
    ).scalar_one()
    db.execute(
        text(
            """
            INSERT INTO public.ttl_entitlement_snapshots_v2 (
              workspace_id, snapshot_revision, plan_version_id,
              subscription_id, effective_at, snapshot_value,
              snapshot_sha256, calculation_version
            ) VALUES (
              :workspace_id, :snapshot_revision, CAST(:plan_version_id AS uuid),
              CAST(:subscription_id AS uuid), :effective_at, CAST(:snapshot_value AS jsonb),
              :snapshot_sha256, 'ttl-entitlements-v2.1'
            )
            """
        ),
        {
            "workspace_id": workspace_id,
            "snapshot_revision": int(revision),
            "plan_version_id": plan_version_id,
            "subscription_id": subscription_id,
            "effective_at": effective_at,
            "snapshot_value": json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            "snapshot_sha256": digest,
        },
    )


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
