"""Source-native Event Intelligence and Temporal Trust ingestion adapters."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.services.event_intelligence_v2.service import create_event_with_observation
from app.services.temporal_trust_v2.service import TemporalTrustService

_SOURCE_DOMAIN = "PROVIDER_SOURCE_CONTEXT"
_SOURCE_OBJECT_TYPE = "LIFECYCLE_EVENT"
_SOURCE_HASH_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_MATERIAL_PROVIDER_STATES = {"DEGRADED", "SUSPENDED", "REVOKED", "ARCHIVED"}
_SAFE_METADATA_KEYS = {
    "operation", "engine", "transport_type", "provider_connection_id",
    "health_check_http_status", "psc_history_retained", "binding_id", "binding_role",
}


def _aware_utc(value: datetime, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _safe_source_metadata(value: Mapping[str, Any] | None) -> dict[str, Any]:
    source = value if isinstance(value, Mapping) else {}
    result: dict[str, Any] = {}
    for key in sorted(_SAFE_METADATA_KEYS):
        item = source.get(key)
        if item is None or isinstance(item, (dict, list, tuple, set)):
            continue
        rendered = str(item).strip()
        if rendered:
            result[key] = rendered[:256]
    return result


def _temporal_materiality(event_type: str, new_state: str | None) -> str:
    normalized_type = str(event_type or "").strip().upper()
    normalized_state = str(new_state or "").strip().upper()
    if normalized_type == "PSC_CREATED":
        return "NON_MATERIAL"
    if normalized_type == "PROVIDER_CONNECTION_BINDING_DEACTIVATED":
        return "MATERIAL"
    if normalized_type == "PSC_STATE_CHANGED" and normalized_state in _MATERIAL_PROVIDER_STATES:
        return "MATERIAL"
    return "UNKNOWN"


def project_provider_source_context_event(
    db: Session, *, workspace_id: int, psc_id: str, event_id: str,
    event_type: str, old_state: str | None, new_state: str | None,
    before_hash: str | None, after_hash: str | None, actor_type: str,
    actor_id: str | None, reason: str | None, metadata: Mapping[str, Any] | None,
    occurred_at: datetime,
) -> dict[str, Any]:
    """Project one immutable PSC lifecycle event into both canonical ledgers."""
    normalized_workspace_id = int(workspace_id)
    normalized_psc_id = str(psc_id or "").strip()
    normalized_event_id = str(event_id or "").strip()
    normalized_event_type = str(event_type or "").strip().upper()
    if normalized_workspace_id <= 0 or not normalized_psc_id or not normalized_event_id:
        raise ValueError("provider source event requires a workspace, PSC ID and source event ID")
    if not normalized_event_type:
        raise ValueError("provider source event type is required")

    scope = context_values(db)
    if (
        scope.get("workspace_id") != str(normalized_workspace_id)
        or not (scope.get("user_id") or scope.get("api_client_id"))
    ):
        raise RuntimeError("PROVIDER_SOURCE_EVENT_PROJECTION_VERIFIED_WORKSPACE_SCOPE_REQUIRED")

    occurred = _aware_utc(occurred_at, "occurred_at")
    ingested_at = datetime.now(timezone.utc)
    safe_metadata = _safe_source_metadata(metadata)
    old_value = str(old_state or "").strip().upper() or None
    new_value = str(new_state or "").strip().upper() or None
    before_value = str(before_hash or "").strip() or None
    after_value = str(after_hash or "").strip() or None

    canonical_event_type = f"PROVIDER_SOURCE_CONTEXT_{normalized_event_type}"
    transition = f"{old_value or 'NOT_ESTABLISHED'} -> {new_value or 'NOT_ESTABLISHED'}"
    description = (
        f"Provider Source Context {normalized_psc_id} recorded {normalized_event_type}; "
        f"state transition: {transition}."
    )
    if reason and str(reason).strip():
        description += " A source reason was recorded; consult the governed source record."

    idempotency_key = f"provider-source-context-v1:{normalized_workspace_id}:{normalized_event_id}"
    event_payload = {
        "event_type": canonical_event_type,
        "title": f"Provider source lifecycle: {normalized_event_type}",
        "description": description[:4000],
        "occurrence_status": "OBSERVED",
        "identity_state": "RESOLVED",
        "source_owner_domain": _SOURCE_DOMAIN,
        "source_object_type": _SOURCE_OBJECT_TYPE,
        "source_canonical_id": normalized_psc_id,
        "source_event_id": normalized_event_id,
        "source_snapshot_id": after_value,
        "time_precision": "INSTANT",
        "occurred_at": occurred,
        "source_timezone": "UTC",
        "epistemic_status": "OBSERVED_IN_SOURCE",
        "observation_time_precision": "INSTANT",
        "source_event_time": occurred,
        "source_observed_at": occurred,
        "acquired_at": ingested_at,
        "ingested_at": ingested_at,
        "source_hash": after_value if after_value and _SOURCE_HASH_RE.fullmatch(after_value) else None,
        "limitations": [
            "Provider Source Context lifecycle state is operational context; it does not independently establish evidence authenticity."
        ],
    }
    event_result = create_event_with_observation(
        db, workspace_id=normalized_workspace_id, payload=event_payload,
        idempotency_key=idempotency_key,
    )
    temporal_result = TemporalTrustService(db).record_event(
        workspace_id=normalized_workspace_id,
        event_type=canonical_event_type,
        source_type=_SOURCE_DOMAIN,
        dependency_key=f"psc:{normalized_psc_id}",
        materiality=_temporal_materiality(normalized_event_type, new_value),
        effective_at=occurred,
        source_reference=normalized_event_id,
        actor_id=str(actor_id) if actor_id is not None else None,
        before_state={"state": old_value, "snapshot_hash": before_value},
        after_state={"state": new_value, "snapshot_hash": after_value},
        metadata={
            "source_owner_domain": _SOURCE_DOMAIN,
            "source_object_type": _SOURCE_OBJECT_TYPE,
            "source_canonical_id": normalized_psc_id,
            "source_event_id": normalized_event_id,
            "source_event_idempotency_key": idempotency_key,
            "actor_type": str(actor_type or "").strip().upper() or "UNKNOWN",
            "source_metadata": safe_metadata,
            "historical_source_record_preserved": True,
        },
        idempotency_key=idempotency_key,
        idempotency_event_prefix="tevt:src:",
    )
    return {
        "workspace_id": normalized_workspace_id, "psc_id": normalized_psc_id,
        "source_event_id": normalized_event_id, "event_intelligence": event_result,
        "temporal_trust": temporal_result,
    }


def retry_provider_source_context_event_projection(
    db: Session, *, workspace_id: int, psc_id: str, source_event_id: str,
) -> dict[str, Any]:
    """Replay one exact source row after a failed projection; never scans history."""
    normalized_workspace_id = int(workspace_id)
    normalized_psc_id = str(psc_id or "").strip()
    normalized_event_id = str(source_event_id or "").strip()
    if normalized_workspace_id <= 0 or not normalized_psc_id or not normalized_event_id:
        raise ValueError("workspace_id, psc_id and source_event_id are required")
    scope = context_values(db)
    if (
        scope.get("workspace_id") != str(normalized_workspace_id)
        or not (scope.get("user_id") or scope.get("api_client_id"))
    ):
        raise RuntimeError("PROVIDER_SOURCE_EVENT_RETRY_VERIFIED_WORKSPACE_SCOPE_REQUIRED")

    row = db.execute(
        text("""
            SELECT event_id, event_type, old_state, new_state, before_hash, after_hash,
                   actor_type, actor_id, reason, metadata_json, occurred_at
              FROM public.provider_source_context_events
             WHERE workspace_id = :workspace_id
               AND psc_id = :psc_id
               AND event_id = :source_event_id
             LIMIT 1
        """),
        {
            "workspace_id": normalized_workspace_id,
            "psc_id": normalized_psc_id,
            "source_event_id": normalized_event_id,
        },
    ).mappings().first()
    if row is None:
        raise LookupError("provider source event was not found in this workspace and PSC")
    return project_provider_source_context_event(
        db,
        workspace_id=normalized_workspace_id,
        psc_id=normalized_psc_id,
        event_id=str(row["event_id"]),
        event_type=str(row["event_type"]),
        old_state=row["old_state"],
        new_state=row["new_state"],
        before_hash=row["before_hash"],
        after_hash=row["after_hash"],
        actor_type=str(row["actor_type"]),
        actor_id=row["actor_id"],
        reason=row["reason"],
        metadata=row["metadata_json"] or {},
        occurred_at=row["occurred_at"],
    )


__all__ = [
    "project_provider_source_context_event",
    "retry_provider_source_context_event_projection",
]
