from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.dashboard_v2.diagnostics import timed_stage

from .contracts import (
    EntitlementConflict,
    EntitlementDecision,
    EntitlementIntegrityError,
    EntitlementNotGranted,
    sha256_json,
    validate_typed_value,
)


_LATEST_SNAPSHOT_SQL = text(
    """
    SELECT snapshot_revision, snapshot_value, snapshot_sha256, created_at
    FROM public.ttl_entitlement_snapshots_v2
    WHERE workspace_id = :workspace_id
    ORDER BY snapshot_revision DESC
    LIMIT 1
    """
)

_EFFECTIVE_GRANTS_SQL = text(
    """
    SELECT
      g.entitlement_grant_id::text AS entitlement_grant_id,
      g.entitlement_key,
      g.entitlement_value,
      g.grant_source,
      g.source_reference,
      g.billing_account_id::text AS billing_account_id,
      g.effective_from,
      g.effective_until,
      d.entitlement_type,
      d.value_type,
      d.unit_label,
      d.enforcement_class,
      d.lifecycle_status,
      d.quota_window,
      EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_resource_mappings_v2 rm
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


def _verify_latest_snapshot(db: Session, workspace_id: int) -> dict[str, Any] | None:
    row = db.execute(_LATEST_SNAPSHOT_SQL, {"workspace_id": workspace_id}).mappings().first()
    if not row:
        return None
    value = row["snapshot_value"]
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise EntitlementIntegrityError("snapshot_json_invalid") from exc
    if not isinstance(value, dict):
        raise EntitlementIntegrityError("snapshot_not_object")
    if int(value.get("workspace_id", -1)) != int(workspace_id):
        raise EntitlementIntegrityError("snapshot_workspace_mismatch")
    calculated = sha256_json(value)
    stored = str(row["snapshot_sha256"] or "").strip()
    if calculated != stored:
        raise EntitlementIntegrityError("snapshot_sha256_mismatch")
    return {
        "revision": int(row["snapshot_revision"]),
        "sha256": stored,
        "created_at": row["created_at"],
        "schema_version": value.get("schema_version"),
        "blocked_entitlement_keys": value.get("blocked_entitlement_keys", []),
        "blocked_entitlement_reasons": value.get("blocked_entitlement_reasons", {}),
    }


def _load_effective_grant_rows(
    db: Session,
    workspace_id: int,
    effective_at: datetime,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    rows = db.execute(
        _EFFECTIVE_GRANTS_SQL,
        {"workspace_id": int(workspace_id), "effective_at": effective_at},
    ).mappings().all()
    effective: dict[str, dict[str, Any]] = {}
    blocked: dict[str, str] = {}
    seen_keys: set[str] = set()
    for row in rows:
        key = str(row["entitlement_key"])
        # More than one time-effective grant is ambiguous even when one row
        # would otherwise be blocked by a missing resource mapping or type.
        if key in seen_keys:
            raise EntitlementConflict(f"multiple_effective_grants_for_entitlement:{key}")
        seen_keys.add(key)
        if row["lifecycle_status"] != "active":
            blocked[key] = "definition_not_active"
            continue
        if (
            row["enforcement_class"] in {"page_access", "operation", "quota"}
            and not bool(row["has_validated_resource_mapping"])
        ):
            blocked[key] = "resource_mapping_unvalidated"
            continue
        if not validate_typed_value(row["entitlement_value"], str(row["value_type"])):
            blocked[key] = "value_type_mismatch"
            continue
        effective[key] = {
            "value": row["entitlement_value"],
            "entitlement_type": str(row["entitlement_type"]),
            "value_type": str(row["value_type"]),
            "unit_label": row["unit_label"],
            "enforcement_class": str(row["enforcement_class"]),
            "quota_window": row["quota_window"],
            "grant_source": str(row["grant_source"]),
            "source_reference": row["source_reference"],
            "billing_account_id": row["billing_account_id"],
            "effective_from": row["effective_from"],
            "effective_until": row["effective_until"],
            "grant_id": row["entitlement_grant_id"],
        }
    return effective, blocked


def get_effective_entitlement_projection(
    db: Session,
    *,
    workspace_id: int,
    effective_at: datetime | None = None,
) -> dict[str, Any]:
    """Resolve currently effective grants and verify the persisted snapshot.

    The persisted snapshot is an integrity-checked audit/projection artifact.
    Access decisions are re-resolved from time-effective grants so a future
    start or expired end boundary takes effect even when no webhook arrives at
    that exact instant. RLS remains the tenant isolation boundary.
    """
    # Request-scoped reuse is deliberately opt-in and is enabled only by the
    # read-only Dashboard Overview route. The first entitlement evaluation fixes
    # one instant for the entire request, so grants that start/expire during a
    # long projection cannot produce internally contradictory access decisions.
    request_cache = None
    cache_key = None
    request_effective_at = effective_at
    session_info = getattr(db, "info", None)
    if isinstance(session_info, dict) and session_info.get(
        "ttl_dashboard_overview_entitlement_cache_enabled"
    ) is True:
        request_effective_at = request_effective_at or session_info.setdefault(
            "ttl_dashboard_overview_entitlement_effective_at",
            datetime.now(timezone.utc),
        )
        if request_effective_at.tzinfo is None:
            raise ValueError("effective_at must be timezone-aware")
        cache_key = (
            int(workspace_id),
            request_effective_at.astimezone(timezone.utc),
        )
        request_cache = session_info.setdefault(
            "ttl_dashboard_overview_entitlement_projection_cache",
            {},
        )
        if cache_key in request_cache:
            with timed_stage("entitlement.request_projection_cache_hit"):
                return request_cache[cache_key]

    now = request_effective_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("effective_at must be timezone-aware")
    with timed_stage("entitlement.snapshot_integrity_check"):
        snapshot = _verify_latest_snapshot(db, workspace_id)
    with timed_stage("entitlement.time_effective_grant_resolution"):
        effective, blocked = _load_effective_grant_rows(db, workspace_id, now)
    if snapshot:
        # Keep historical processor blocked reasons visible, but live grant
        # resolution above is authoritative for current access.
        for key, reason in (snapshot.get("blocked_entitlement_reasons") or {}).items():
            normalized_key = str(key)
            if normalized_key not in effective:
                blocked.setdefault(normalized_key, str(reason))
    projection = {
        "workspace_id": int(workspace_id),
        "effective_at": now.astimezone(timezone.utc),
        "snapshot": snapshot,
        "snapshot_available": snapshot is not None,
        "snapshot_verified": snapshot is not None,
        "entitlements": effective,
        "blocked_entitlements": dict(sorted(blocked.items())),
        "projection_source": "time_effective_grants_with_verified_snapshot",
        "calculation_version": "ttl-entitlements-v2.2",
    }
    if request_cache is not None and cache_key is not None:
        request_cache[cache_key] = projection
    return projection


def evaluate_feature_entitlement(
    db: Session,
    *,
    workspace_id: int,
    entitlement_key: str,
    effective_at: datetime | None = None,
) -> EntitlementDecision:
    projection = get_effective_entitlement_projection(
        db, workspace_id=workspace_id, effective_at=effective_at
    )
    row = projection["entitlements"].get(entitlement_key)
    if row is None:
        reason = projection["blocked_entitlements"].get(entitlement_key, "no_effective_grant")
        raise EntitlementNotGranted(f"{reason}:{entitlement_key}")
    if row["entitlement_type"] != "feature" or row["value_type"] != "boolean":
        raise EntitlementIntegrityError(f"feature_entitlement_type_mismatch:{entitlement_key}")
    value = row["value"]
    allowed = value is True
    return EntitlementDecision(
        workspace_id=int(workspace_id),
        entitlement_key=entitlement_key,
        entitlement_type=row["entitlement_type"],
        value_type=row["value_type"],
        value=value,
        allowed=allowed,
        source_reference=row["source_reference"],
        grant_source=row["grant_source"],
        billing_account_id=row["billing_account_id"],
        reason=None if allowed else "feature_not_in_plan",
    )


def get_entitlement_value(
    db: Session,
    *,
    workspace_id: int,
    entitlement_key: str,
    expected_type: str | None = None,
) -> dict[str, Any]:
    projection = get_effective_entitlement_projection(db, workspace_id=workspace_id)
    row = projection["entitlements"].get(entitlement_key)
    if row is None:
        reason = projection["blocked_entitlements"].get(entitlement_key, "no_effective_grant")
        raise EntitlementNotGranted(f"{reason}:{entitlement_key}")
    if expected_type and row["entitlement_type"] != expected_type:
        raise EntitlementIntegrityError(f"entitlement_type_mismatch:{entitlement_key}")
    return row
