from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .contracts import EntitlementConflict, EntitlementIntegrityError, canonical_json_bytes, validate_typed_value
from .usage import _annual_subscription_month_window


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_FAR_FUTURE = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)

_EXPIRE_RESERVATIONS_SQL = text(
    """
    WITH due AS (
      SELECT r.usage_reservation_id
      FROM public.ttl_usage_reservations_v2 r
      WHERE r.reservation_status = 'reserved'
        AND r.expires_at <= now()
        -- A provider call with an unknown outcome is held for human
        -- reconciliation. Its reservation must not be expired/released by
        -- the generic timeout worker while the external side effect is
        -- uncertain.
        AND NOT EXISTS (
          SELECT 1
          FROM public.ttl_external_dispatch_attempts_v2 a
          WHERE a.workspace_id = r.workspace_id
            AND a.usage_reservation_id = r.usage_reservation_id
            AND a.attempt_status = 'unknown_after_send'
            AND a.metering_status = 'reconciliation_hold'
        )
      ORDER BY r.expires_at, r.usage_reservation_id
      FOR UPDATE OF r SKIP LOCKED
      LIMIT :limit
    )
    UPDATE public.ttl_usage_reservations_v2 r
    SET reservation_status = 'expired',
        finalized_at = now()
    FROM due
    WHERE r.usage_reservation_id = due.usage_reservation_id
    RETURNING r.usage_reservation_id
    """
)

_CURRENT_MONTHLY_WINDOWS_SQL = text(
    """
    SELECT g.workspace_id, g.entitlement_key AS quota_key,
           s.billing_account_id::text AS billing_account_id,
           s.current_period_start AS subscription_period_start,
           s.current_period_end AS subscription_period_end,
           pr.billing_interval AS billing_interval
    FROM public.ttl_entitlement_grants_v2 g
    JOIN public.ttl_entitlement_definitions_v2 d
      ON d.entitlement_key = g.entitlement_key
     AND d.entitlement_type = 'quota'
     AND d.lifecycle_status = 'active'
     AND d.quota_window = 'billing_period'
    JOIN public.ttl_subscriptions_v2 s
      ON s.paddle_subscription_id = g.source_reference
     AND s.billing_account_id = g.billing_account_id
     AND s.subscription_status IN ('active','trialing')
    LEFT JOIN public.ttl_price_versions_v2 pr
      ON pr.price_version_id = s.price_version_id
    JOIN public.ttl_billing_account_workspaces_v2 m
      ON m.billing_account_id = g.billing_account_id
     AND m.workspace_id = g.workspace_id
     AND m.mapping_status = 'active'
     AND m.effective_from <= :effective_at
     AND (m.effective_until IS NULL OR m.effective_until > :effective_at)
    JOIN public.ttl_billing_accounts_v2 a
      ON a.billing_account_id = g.billing_account_id
     AND a.account_status = 'active'
    LEFT JOIN public.ttl_usage_aggregates_v2 ag
      ON ag.workspace_id = g.workspace_id
     AND ag.quota_key = g.entitlement_key
    WHERE g.grant_status = 'active'
      AND g.effective_from <= :effective_at
      AND (g.effective_until IS NULL OR g.effective_until > :effective_at)
      AND s.current_period_start IS NOT NULL
      AND s.current_period_end IS NOT NULL
      AND s.current_period_start <= :effective_at
      AND s.current_period_end > :effective_at
    GROUP BY g.workspace_id, g.entitlement_key, s.billing_account_id,
             s.current_period_start, s.current_period_end, pr.billing_interval
    -- Once a quota's current aggregate is refreshed, its latest calculation
    -- timestamp moves forward and other stale/missing quota windows are selected
    -- first on the next poll. This prevents the first LIMIT-sized key range from
    -- monopolizing continuous maintenance.
    ORDER BY MAX(ag.calculated_at) ASC NULLS FIRST,
             g.workspace_id, g.entitlement_key, s.billing_account_id
    LIMIT :limit
    """
)

_GAUGE_WINDOWS_SQL = text(
    """
    SELECT g.workspace_id, g.entitlement_key AS quota_key
    FROM public.ttl_entitlement_grants_v2 g
    JOIN public.ttl_entitlement_definitions_v2 d
      ON d.entitlement_key = g.entitlement_key
     AND d.entitlement_type = 'quota'
     AND d.lifecycle_status = 'active'
     AND d.quota_window = 'gauge'
    LEFT JOIN public.ttl_usage_aggregates_v2 ag
      ON ag.workspace_id = g.workspace_id
     AND ag.quota_key = g.entitlement_key
     AND ag.window_start = timestamptz '1970-01-01 00:00:00+00'
    WHERE g.grant_status = 'active'
      AND g.effective_from <= now()
      AND (g.effective_until IS NULL OR g.effective_until > now())
      AND (
        g.billing_account_id IS NULL
        OR EXISTS (
          SELECT 1
          FROM public.ttl_billing_account_workspaces_v2 m
          JOIN public.ttl_billing_accounts_v2 a
            ON a.billing_account_id = m.billing_account_id
           AND a.account_status = 'active'
          WHERE m.billing_account_id = g.billing_account_id
            AND m.workspace_id = g.workspace_id
            AND m.mapping_status = 'active'
            AND m.effective_from <= now()
            AND (m.effective_until IS NULL OR m.effective_until > now())
        )
      )
    GROUP BY g.workspace_id, g.entitlement_key
    ORDER BY MIN(ag.calculated_at) NULLS FIRST, g.workspace_id, g.entitlement_key
    LIMIT :limit
    """
)

_UPSERT_AGGREGATE_SQL = text(
    """
    INSERT INTO public.ttl_usage_aggregates_v2 (
      workspace_id, quota_key, window_start, window_end,
      consumed_quantity, source_event_count, calculated_at, calculation_version
    )
    SELECT :workspace_id, :quota_key, :window_start, :window_end,
           COALESCE(SUM(
             CASE WHEN event_metadata->>'direction' = 'release' THEN -quantity ELSE quantity END
           ), 0)::numeric,
           count(*)::bigint, now(), 'ttl-usage-aggregate-v2.2'
    FROM public.ttl_usage_events_v2
    WHERE workspace_id = :workspace_id
      AND quota_key = :quota_key
      AND occurred_at >= :window_start
      AND occurred_at < :window_end
      AND (
        CAST(:billing_account_id AS uuid) IS NULL
        OR billing_account_id = CAST(:billing_account_id AS uuid)
      )
    ON CONFLICT (workspace_id, quota_key, window_start)
    DO UPDATE SET
      window_end = EXCLUDED.window_end,
      consumed_quantity = EXCLUDED.consumed_quantity,
      source_event_count = EXCLUDED.source_event_count,
      calculated_at = EXCLUDED.calculated_at,
      calculation_version = EXCLUDED.calculation_version
    """
)

_SNAPSHOT_CANDIDATES_SQL = text(
    """
    SELECT candidate.workspace_id
    FROM (
      SELECT g.workspace_id
      FROM public.ttl_entitlement_grants_v2 g
      UNION
      SELECT s.workspace_id
      FROM public.ttl_entitlement_snapshots_v2 s
    ) candidate
    WHERE (:after_workspace_id IS NULL OR candidate.workspace_id > :after_workspace_id)
    ORDER BY candidate.workspace_id
    LIMIT :limit
    """
)

_SNAPSHOT_ROWS_SQL = text(
    """
    SELECT g.entitlement_key, g.entitlement_value, g.grant_source,
           g.source_reference, g.billing_account_id::text AS billing_account_id,
           g.effective_from, g.effective_until,
           d.entitlement_type, d.value_type, d.enforcement_class,
           d.lifecycle_status,
           EXISTS (
             SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
             WHERE rm.entitlement_id = d.entitlement_id
               AND rm.mapping_status = 'validated'
           ) AS has_validated_resource_mapping
    FROM public.ttl_entitlement_grants_v2 g
    JOIN public.ttl_entitlement_definitions_v2 d
      ON d.entitlement_key = g.entitlement_key
    WHERE g.workspace_id = :workspace_id
      AND g.grant_status = 'active'
      AND g.effective_from <= :effective_at
      AND (g.effective_until IS NULL OR g.effective_until > :effective_at)
      AND (
        g.billing_account_id IS NULL
        OR EXISTS (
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
      )
    ORDER BY g.entitlement_key, g.created_at, g.entitlement_grant_id
    """
)

_ACTIVE_SUBSCRIPTION_CONTEXT_SQL = text(
    """
    SELECT DISTINCT s.subscription_id::text AS subscription_id,
           s.plan_version_id::text AS plan_version_id
    FROM public.ttl_entitlement_grants_v2 g
    JOIN public.ttl_subscriptions_v2 s
      ON s.paddle_subscription_id = g.source_reference
     AND s.billing_account_id = g.billing_account_id
    WHERE g.workspace_id = :workspace_id
      AND g.grant_source = 'plan_subscription'
      AND g.grant_status = 'active'
      AND g.effective_from <= :effective_at
      AND (g.effective_until IS NULL OR g.effective_until > :effective_at)
      AND s.subscription_status IN ('active','trialing')
      AND EXISTS (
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
    ORDER BY s.subscription_id
    """
)

_LATEST_SNAPSHOT_STATE_SQL = text(
    """
    SELECT snapshot_revision, snapshot_value, snapshot_sha256
    FROM public.ttl_entitlement_snapshots_v2
    WHERE workspace_id = :workspace_id
    ORDER BY snapshot_revision DESC
    LIMIT 1
    """
)

_NEXT_SNAPSHOT_REVISION_SQL = text(
    """
    SELECT COALESCE(MAX(snapshot_revision), 0) + 1
    FROM public.ttl_entitlement_snapshots_v2
    WHERE workspace_id = :workspace_id
    """
)

_INSERT_SNAPSHOT_SQL = text(
    """
    INSERT INTO public.ttl_entitlement_snapshots_v2 (
      workspace_id, snapshot_revision, plan_version_id, subscription_id,
      effective_at, snapshot_value, snapshot_sha256, calculation_version
    ) VALUES (
      :workspace_id, :snapshot_revision, CAST(:plan_version_id AS uuid),
      CAST(:subscription_id AS uuid), :effective_at, CAST(:snapshot_value AS jsonb),
      :snapshot_sha256, 'ttl-entitlements-v2.2'
    )
    RETURNING entitlement_snapshot_id::text AS entitlement_snapshot_id,
              snapshot_revision, snapshot_sha256
    """
)


def rebuild_workspace_effective_snapshot(
    db: Session,
    *,
    workspace_id: int,
    effective_at: datetime | None = None,
) -> dict[str, Any]:
    """Rebuild one immutable, processor-owned snapshot from effective grants.

    The processor role owns snapshot writes. Runtime access decisions still
    resolve grants live and verify the latest snapshot hash; the snapshot is
    not used as a substitute for time-effective grant checks.
    """
    now = effective_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("effective_at must be timezone-aware")
    now = now.astimezone(timezone.utc)
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"ttl-entitlement-snapshot:{int(workspace_id)}"},
    )
    rows = db.execute(
        _SNAPSHOT_ROWS_SQL,
        {"workspace_id": int(workspace_id), "effective_at": now},
    ).mappings().all()
    entitlements: dict[str, Any] = {}
    provenance: dict[str, dict[str, Any]] = {}
    blocked_reasons: dict[str, str] = {}
    seen_keys: set[str] = set()
    for row in rows:
        key = str(row["entitlement_key"])
        # A duplicate active grant is ambiguous regardless of whether one row
        # would otherwise be blocked; never snapshot an arbitrary winner.
        if key in seen_keys:
            raise EntitlementConflict(f"multiple_effective_grants_for_entitlement:{key}")
        seen_keys.add(key)
        if row["lifecycle_status"] != "active":
            blocked_reasons[key] = "definition_not_active"
            continue
        if (
            row["enforcement_class"] in {"page_access", "operation", "quota"}
            and not bool(row["has_validated_resource_mapping"])
        ):
            blocked_reasons[key] = "resource_mapping_unvalidated"
            continue
        if not validate_typed_value(row["entitlement_value"], str(row["value_type"])):
            blocked_reasons[key] = "value_type_mismatch"
            continue
        entitlements[key] = row["entitlement_value"]
        provenance[key] = {
            "grant_source": str(row["grant_source"]),
            "source_reference": row["source_reference"],
            "billing_account_id": row["billing_account_id"],
            "effective_from": row["effective_from"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "effective_until": (
                row["effective_until"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                if row["effective_until"] else None
            ),
        }
    contexts = db.execute(
        _ACTIVE_SUBSCRIPTION_CONTEXT_SQL,
        {"workspace_id": int(workspace_id), "effective_at": now},
    ).mappings().all()
    plan_version_id = subscription_id = None
    if len(contexts) == 1:
        plan_version_id = contexts[0]["plan_version_id"]
        subscription_id = contexts[0]["subscription_id"]
    elif len(contexts) > 1:
        # Entitlement keys are still resolved individually, but a single
        # subscription FK would be misleading when multiple plans are active.
        plan_version_id = subscription_id = None

    snapshot = {
        "schema_version": "ttl-entitlements-v2.2",
        "workspace_id": int(workspace_id),
        "plan_version_id": plan_version_id,
        "subscription_id": subscription_id,
        "effective_at": now.isoformat().replace("+00:00", "Z"),
        "entitlements": entitlements,
        "provenance": provenance,
        "blocked_entitlement_keys": sorted(blocked_reasons),
        "blocked_entitlement_reasons": dict(sorted(blocked_reasons.items())),
    }
    digest = hashlib.sha256(canonical_json_bytes(snapshot)).hexdigest()
    latest = db.execute(
        _LATEST_SNAPSHOT_STATE_SQL,
        {"workspace_id": int(workspace_id)},
    ).mappings().first()
    if latest:
        previous = latest["snapshot_value"]
        if isinstance(previous, str):
            try:
                previous = json.loads(previous)
            except (TypeError, ValueError) as exc:
                raise EntitlementIntegrityError("snapshot_json_invalid") from exc
        if not isinstance(previous, dict):
            raise EntitlementIntegrityError("snapshot_not_object")
        previous_digest = hashlib.sha256(canonical_json_bytes(previous)).hexdigest()
        if previous_digest != str(latest["snapshot_sha256"] or "").strip():
            raise EntitlementIntegrityError("snapshot_sha256_mismatch")
        # effective_at is the observation timestamp, not a semantic grant
        # change. Keep the existing immutable revision when the entitlement
        # content/provenance and blocked reasons are otherwise identical.
        previous_semantic = dict(previous)
        current_semantic = dict(snapshot)
        previous_semantic.pop("effective_at", None)
        current_semantic.pop("effective_at", None)
        if canonical_json_bytes(previous_semantic) == canonical_json_bytes(current_semantic):
            return {
                "workspace_id": int(workspace_id),
                "snapshot_revision": int(latest["snapshot_revision"]),
                "snapshot_sha256": str(latest["snapshot_sha256"]),
                "entitlement_count": len(entitlements),
                "blocked_entitlement_count": len(blocked_reasons),
                "snapshot_created": False,
                "unchanged": True,
            }
    revision = int(db.execute(
        _NEXT_SNAPSHOT_REVISION_SQL, {"workspace_id": int(workspace_id)}
    ).scalar_one())
    saved = db.execute(
        _INSERT_SNAPSHOT_SQL,
        {
            "workspace_id": int(workspace_id),
            "snapshot_revision": revision,
            "plan_version_id": plan_version_id,
            "subscription_id": subscription_id,
            "effective_at": now,
            "snapshot_value": json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            "snapshot_sha256": digest,
        },
    ).mappings().one()
    return {
        "workspace_id": int(workspace_id),
        "snapshot_revision": int(saved["snapshot_revision"]),
        "snapshot_sha256": str(saved["snapshot_sha256"]),
        "entitlement_count": len(entitlements),
        "blocked_entitlement_count": len(blocked_reasons),
        "snapshot_created": True,
        "unchanged": False,
    }


def rebuild_effective_snapshots(
    db: Session,
    *,
    limit: int = 100,
    effective_at: datetime | None = None,
    after_workspace_id: int | None = None,
) -> dict[str, Any]:
    if not 1 <= int(limit) <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    now = effective_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("effective_at must be timezone-aware")
    candidates = db.execute(
        _SNAPSHOT_CANDIDATES_SQL,
        {"effective_at": now, "limit": int(limit), "after_workspace_id": after_workspace_id},
    ).scalars().all()
    rebuilt = 0
    unchanged = 0
    for workspace_id in candidates:
        result = rebuild_workspace_effective_snapshot(
            db, workspace_id=int(workspace_id), effective_at=now
        )
        if result["snapshot_created"]:
            rebuilt += 1
        else:
            unchanged += 1
    return {
        "snapshot_workspaces_seen": len(candidates),
        "snapshots_rebuilt": rebuilt,
        "snapshots_unchanged": unchanged,
        "next_after_workspace_id": int(candidates[-1]) if len(candidates) == int(limit) else None,
    }


def run_usage_maintenance(db: Session, *, batch_size: int = 250) -> dict[str, int]:
    """Expire stale holds and refresh metering read-models in bounded batches.

    Least-recently-calculated windows are selected first to avoid starvation
    when active quota cardinality exceeds a worker batch.
    """
    if not 1 <= int(batch_size) <= 2000:
        raise ValueError("batch_size must be between 1 and 2000")
    effective_at = datetime.now(timezone.utc)
    expired = db.execute(_EXPIRE_RESERVATIONS_SQL, {"limit": int(batch_size)}).all()
    monthly = db.execute(
        _CURRENT_MONTHLY_WINDOWS_SQL,
        {"limit": int(batch_size), "effective_at": effective_at},
    ).mappings().all()
    gauges = db.execute(_GAUGE_WINDOWS_SQL, {"limit": int(batch_size)}).mappings().all()
    refreshed = 0
    for row in monthly:
        period_start = row["subscription_period_start"]
        period_end = row["subscription_period_end"]
        billing_interval = str(row.get("billing_interval") or "").strip().lower()
        if billing_interval == "month":
            window_start, window_end = period_start, period_end
        elif billing_interval == "year":
            window_start, window_end = _annual_subscription_month_window(
                period_start=period_start,
                period_end=period_end,
                now=effective_at,
            )
        else:
            # Never rebuild a monthly allowance against an annual, quarter,
            # or unknown provider interval. The runtime meter fails closed
            # under the same contract.
            raise EntitlementIntegrityError("subscription_billing_interval_unavailable")
        db.execute(
            _UPSERT_AGGREGATE_SQL,
            {
                "workspace_id": row["workspace_id"],
                "quota_key": row["quota_key"],
                "billing_account_id": row["billing_account_id"],
                "window_start": window_start,
                "window_end": window_end,
            },
        )
        refreshed += 1
    for row in gauges:
        db.execute(
            _UPSERT_AGGREGATE_SQL,
            {
                "workspace_id": row["workspace_id"],
                "quota_key": row["quota_key"],
                "window_start": _EPOCH,
                "window_end": _FAR_FUTURE,
                "billing_account_id": None,
            },
        )
        refreshed += 1
    db.commit()
    return {
        "expired_reservations": len(expired),
        "aggregates_refreshed": refreshed,
        "monthly_windows_seen": len(monthly),
        "gauge_windows_seen": len(gauges),
    }
