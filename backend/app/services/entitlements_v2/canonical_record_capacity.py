"""Monthly accepted canonical Evidence Registry record metering.

The canonical source is the durable V2 Evidence Registry. A record is billable
only when the persistence layer confirms that a new row was inserted. Attempts,
conflict replays, duplicates, receipt readbacks, and synchronization metrics are
not charged. The caller owns the registry + usage transaction.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from .resource_mappings import require_validated_resource_mapping
from .usage import commit_quota_reservation, reserve_quota

CANONICAL_RECORD_QUOTA_KEY = "quota.records.monthly"
CANONICAL_RECORD_RESOURCE_TYPE = "operation"
CANONICAL_RECORD_RESOURCE_KEY = "v2_evidence_registry.newly_inserted_canonical_record"
CANONICAL_RECORD_OPERATION_KEY = "evidence.registry.accepted_canonical_record"
CANONICAL_RECORD_RESERVATION_TTL_SECONDS = 900


def canonical_record_metering_enabled() -> bool:
    """Require Billing, Entitlements and Usage Metering to be enabled together."""
    return bool(
        getattr(settings, "TTL_BILLING_V2_ENABLED", False)
        and getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)
        and getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)
    )


def _field(record: Any, name: str) -> Any:
    if isinstance(record, Mapping):
        return record.get(name)
    return getattr(record, name, None)


def _record_identity(record: Any) -> tuple[str, str, str]:
    """Normalize the persisted identity used for one registration generation."""
    canonical_id = str(_field(record, "canonical_evidence_id") or "").strip()
    evidence_hash = str(_field(record, "evidence_hash") or "").strip().lower()
    registered_at = _field(record, "registered_at")
    if isinstance(registered_at, datetime):
        registered_value = registered_at.isoformat()
    else:
        registered_value = str(registered_at or "").strip()
    if not canonical_id or len(canonical_id) > 1024:
        raise ValueError("new canonical record requires a bounded canonical_evidence_id")
    if not evidence_hash or len(evidence_hash) > 512:
        raise ValueError("new canonical record requires a bounded evidence_hash")
    if not registered_value or len(registered_value) > 100:
        raise ValueError("new canonical record requires its durable registered_at timestamp")
    return canonical_id, evidence_hash, registered_value


def _batch_identity(*, workspace_id: int, records: Sequence[Any]) -> tuple[str, str]:
    identities = [_record_identity(record) for record in records]
    if not identities:
        raise ValueError("at least one newly inserted canonical record is required")
    if len(set(identities)) != len(identities):
        raise ValueError("new canonical record batch contains duplicate durable identities")
    payload = json.dumps(
        {
            "workspace_id": int(workspace_id),
            "records": [list(item) for item in sorted(identities)],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    # Only a digest is stored in the usage ledger; canonical IDs and content
    # hashes are not copied into operation_reference or event metadata.
    return (
        f"v2-canonical-records-v1:{digest}",
        f"v2er:{int(workspace_id)}:{digest[:40]}",
    )


def _resolve_actor_user_id(db: Session, actor_user_id: int | None) -> int | None:
    """Use the explicit verified actor or this transaction's RLS actor."""
    if actor_user_id is not None:
        parsed = int(actor_user_id)
        if parsed < 1:
            raise ValueError("actor_user_id must be positive when supplied")
        return parsed
    raw_value = db.execute(
        text("SELECT NULLIF(current_setting('ttl.user_id', true), '')")
    ).scalar_one_or_none()
    if raw_value is None:
        # Non-request UEA workers may not carry a human actor identity.
        return None
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError("verified RLS actor context is not a positive integer") from exc
    if parsed < 1:
        raise ValueError("verified RLS actor context is not a positive integer")
    return parsed


def record_new_canonical_records(
    db: Session,
    *,
    workspace_id: int,
    records: Sequence[Any],
    actor_user_id: int | None = None,
) -> dict[str, Any] | None:
    """Meter rows newly inserted by the canonical V2 Evidence Registry.

    Call only after INSERT/flush succeeds and before the persistence owner commits.
    The reservation, usage event and registry insert therefore share one
    SQLAlchemy Session and one database transaction. This function never opens,
    commits, rolls back or closes a Session.

    `records` must contain only new rows confirmed by INSERT .. RETURNING or by
    a successful flush of the conflict-prechecked compatibility path. Existing
    receipts and duplicate hashes must never be passed here.
    """
    if not canonical_record_metering_enabled():
        return None
    if isinstance(workspace_id, bool) or int(workspace_id) < 1:
        raise ValueError("workspace_id must be a positive integer")
    if not records:
        return None
    for record in records:
        source_workspace_id = _field(record, "workspace_id")
        if source_workspace_id is not None and int(source_workspace_id) != int(workspace_id):
            raise ValueError("canonical record batch contains a cross-workspace identity")

    # Require the exact, source-backed candidate mapping. The database mapping
    # is a separate owner-controlled catalogue operation and is not created here.
    require_validated_resource_mapping(
        db,
        entitlement_key=CANONICAL_RECORD_QUOTA_KEY,
        resource_type=CANONICAL_RECORD_RESOURCE_TYPE,
        resource_key=CANONICAL_RECORD_RESOURCE_KEY,
    )
    idempotency_key, operation_reference = _batch_identity(
        workspace_id=int(workspace_id), records=records
    )
    quantity = len(records)
    resolved_actor_user_id = _resolve_actor_user_id(db, actor_user_id)
    reservation = reserve_quota(
        db,
        workspace_id=int(workspace_id),
        quota_key=CANONICAL_RECORD_QUOTA_KEY,
        requested_quantity=quantity,
        idempotency_key=idempotency_key,
        operation_key=CANONICAL_RECORD_OPERATION_KEY,
        operation_reference=operation_reference,
        actor_user_id=resolved_actor_user_id,
        ttl_seconds=CANONICAL_RECORD_RESERVATION_TTL_SECONDS,
    )
    reservation_id = str(reservation.get("usage_reservation_id") or "").strip()
    if not reservation_id:
        raise RuntimeError("canonical_record_reservation_missing_id")
    committed = commit_quota_reservation(
        db,
        workspace_id=int(workspace_id),
        reservation_id=reservation_id,
        committed_quantity=quantity,
        actor_user_id=resolved_actor_user_id,
    )
    return {
        "quota_key": CANONICAL_RECORD_QUOTA_KEY,
        "quantity": quantity,
        "usage_reservation_id": reservation_id,
        "usage_event_id": committed.get("usage_event_id"),
        "idempotent_replay": bool(
            reservation.get("idempotent_replay") or committed.get("idempotent_replay")
        ),
    }


__all__ = [
    "CANONICAL_RECORD_OPERATION_KEY",
    "CANONICAL_RECORD_QUOTA_KEY",
    "CANONICAL_RECORD_RESOURCE_KEY",
    "CANONICAL_RECORD_RESOURCE_TYPE",
    "canonical_record_metering_enabled",
    "record_new_canonical_records",
]
