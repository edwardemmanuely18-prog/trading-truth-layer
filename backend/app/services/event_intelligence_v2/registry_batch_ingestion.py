"""Canonical Event Intelligence projection for newly registered UEA batches."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.services.event_intelligence_v2.service import create_event_with_observation


_SOURCE_OWNER_DOMAIN = "UNIVERSAL_EVIDENCE_ADAPTER"
_SOURCE_OBJECT_TYPE = "REGISTRY_BATCH"


def project_registry_batch_registered_event(
    db: Session,
    *,
    workspace_id: int,
    synchronization_id: str,
    inserted_evidence_count: int,
    received_evidence_count: int,
    duplicate_evidence_count: int = 0,
    failed_evidence_count: int = 0,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    """Write one canonical TI event for one successfully committed UEA batch.

    This function is deliberately called once by the batch persistence boundary,
    not from the per-evidence loop. The event and its observation use the same
    SQLAlchemy Session/transaction as the newly inserted Evidence Registry rows.
    """
    normalized_workspace_id = int(workspace_id)
    normalized_sync_id = str(synchronization_id or "").strip()
    inserted_count = int(inserted_evidence_count)
    received_count = int(received_evidence_count)
    duplicate_count = int(duplicate_evidence_count)
    failed_count = int(failed_evidence_count)

    if normalized_workspace_id <= 0 or not normalized_sync_id:
        raise ValueError("registry batch event requires a workspace and synchronization ID")
    if inserted_count <= 0:
        raise ValueError("registry batch event requires newly inserted evidence")
    if min(received_count, duplicate_count, failed_count) < 0:
        raise ValueError("registry batch event counts cannot be negative")
    if failed_count:
        raise ValueError("registry batch event cannot represent a failed batch")

    scope = context_values(db)
    if (
        scope.get("workspace_id") != str(normalized_workspace_id)
        or not scope.get("user_id")
        or scope.get("api_client_id")
    ):
        raise RuntimeError("UEA_REGISTRY_BATCH_EVENT_VERIFIED_WORKSPACE_USER_SCOPE_REQUIRED")

    occurred = occurred_at or datetime.now(timezone.utc)
    if not isinstance(occurred, datetime) or occurred.tzinfo is None or occurred.utcoffset() is None:
        raise ValueError("occurred_at must be timezone-aware")
    occurred = occurred.astimezone(timezone.utc)
    observed_at = datetime.now(timezone.utc)

    source_canonical_id = f"uea-registry-batch:{normalized_workspace_id}:{normalized_sync_id}"
    source_event_id = f"registry-batch-registered:{normalized_sync_id}"
    idempotency_key = f"uea-registry-batch-v1:{normalized_workspace_id}:{normalized_sync_id}"

    description = (
        "The Universal Evidence Adapter committed one new Evidence Registry batch: "
        f"{inserted_count} newly registered canonical evidence records; "
        f"{received_count} input records received; "
        f"{duplicate_count} duplicates identified; "
        "zero failed records. This is one batch-level lifecycle event, not "
        "one event per evidence, trade, deal, or account."
    )

    payload = {
        "event_type": "EVIDENCE_REGISTRY_BATCH_REGISTERED",
        "title": "Evidence Registry batch registered",
        "description": description,
        "occurrence_status": "OBSERVED",
        "identity_state": "RESOLVED",
        "source_owner_domain": _SOURCE_OWNER_DOMAIN,
        "source_object_type": _SOURCE_OBJECT_TYPE,
        "source_canonical_id": source_canonical_id,
        "source_event_id": source_event_id,
        "source_snapshot_id": normalized_sync_id,
        "time_precision": "INSTANT",
        "occurred_at": occurred,
        "source_timezone": "UTC",
        "epistemic_status": "OBSERVED_IN_SOURCE",
        "observation_time_precision": "INSTANT",
        "source_event_time": occurred,
        "source_observed_at": observed_at,
        "acquired_at": observed_at,
        "ingested_at": observed_at,
        "limitations": [
            "This event records batch-level registry ingestion only.",
            "It does not independently establish source authenticity, identity resolution, or completeness beyond the committed registry count.",
        ],
    }
    return create_event_with_observation(
        db,
        workspace_id=normalized_workspace_id,
        payload=payload,
        idempotency_key=idempotency_key,
    )


__all__ = ["project_registry_batch_registered_event"]
