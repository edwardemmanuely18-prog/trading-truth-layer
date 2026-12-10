from __future__ import annotations
import hashlib, json
from datetime import datetime, timezone
from typing import Any, Mapping

class ReportDistributionConflict(RuntimeError):
    """A requested distribution action conflicts with approved governance state."""
class ReportDistributionValidationError(ValueError):
    """Distribution request violates a contract or disclosure control."""

RECIPIENT_CLASS = {
    "INTERNAL_USER": "INTERNAL_REVIEWER", "MANAGEMENT_REPRESENTATIVE": "MANAGEMENT",
    "ALLOCATOR": "ALLOCATOR", "AUTHORIZED_EXTERNAL": "ALLOCATOR", "REGULATOR": "ALLOCATOR",
    "INDEPENDENT_AUDITOR": "ALLOCATOR", "PTL_PUBLICATION_AUTHORITY": "ALLOCATOR",
}
EXTERNAL_CHANNELS = {"SECURE_EXTERNAL_ADAPTER", "PTL_PUBLICATION_HANDOFF"}
ALLOWED_EVENT_TYPES = {
    "DISTRIBUTION_REQUESTED", "DISTRIBUTION_APPROVAL_RECORDED", "DISTRIBUTION_APPROVED",
    "DISTRIBUTION_REJECTED", "INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED",
    "SECURE_ADAPTER_HANDOFF_RECORDED", "PTL_HANDOFF_RECORDED", "DISTRIBUTION_REVOKED",
}

def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
def distribution_event_hash(*, distribution_id: str, sequence: int, event_type: str,
                            snapshot: Mapping[str, Any], payload: Mapping[str, Any],
                            previous_hash: str | None, actor_user_id: str,
                            actor_assignment_id: str) -> str:
    if event_type not in ALLOWED_EVENT_TYPES:
        raise ReportDistributionValidationError("Unsupported distribution event type")
    basis = {
        "distribution_id": distribution_id, "event_sequence": int(sequence),
        "event_type": event_type, "distribution_snapshot": dict(snapshot),
        "event_payload": dict(payload), "previous_event_sha256": previous_hash,
        "actor_user_id": str(actor_user_id), "actor_assignment_id": str(actor_assignment_id),
    }
    return sha256_json(basis)

def verify_event_chain(events: list[Mapping[str, Any]]) -> dict[str, Any]:
    ordered = sorted(events, key=lambda x: int(x.get("event_sequence") or 0))
    previous = None
    snapshot = None
    for expected, row in enumerate(ordered, 1):
        if int(row.get("event_sequence") or 0) != expected:
            raise ReportDistributionConflict("Distribution event sequence contains a gap or duplicate")
        current_snapshot = row.get("distribution_snapshot_json")
        if isinstance(current_snapshot, str): current_snapshot = json.loads(current_snapshot)
        payload = row.get("event_payload_json")
        if isinstance(payload, str): payload = json.loads(payload)
        if not isinstance(current_snapshot, Mapping) or not isinstance(payload, Mapping):
            raise ReportDistributionConflict("Distribution event chain contains malformed JSON data")
        if snapshot is None: snapshot = dict(current_snapshot)
        elif dict(current_snapshot) != snapshot:
            raise ReportDistributionConflict("Distribution snapshot changed inside the immutable event chain")
        stored_prev = row.get("previous_event_sha256")
        if stored_prev != previous:
            raise ReportDistributionConflict("Distribution event chain previous-hash reference failed")
        calculated = distribution_event_hash(
            distribution_id=str(row.get("distribution_id")), sequence=expected,
            event_type=str(row.get("event_type")), snapshot=current_snapshot, payload=payload,
            previous_hash=previous, actor_user_id=str(row.get("actor_user_id")),
            actor_assignment_id=str(row.get("actor_assignment_id")),
        )
        if calculated != str(row.get("event_sha256") or "").lower():
            raise ReportDistributionConflict("Distribution event hash verification failed")
        previous = calculated
    return {"integrity_verified": bool(ordered), "event_count": len(ordered),
            "latest_event_type": ordered[-1].get("event_type") if ordered else None,
            "latest_event_sha256": previous, "snapshot": snapshot}

def state_from_events(events: list[Mapping[str, Any]], grant: Mapping[str, Any] | None = None) -> str:
    if not events: return "NOT_FOUND"
    ordered = sorted(events, key=lambda x: int(x.get("event_sequence") or 0))
    last = ordered[-1]
    typ = str(last.get("event_type") or "")
    terminal_or_handoff = {"DISTRIBUTION_REJECTED", "DISTRIBUTION_REVOKED", "INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED", "SECURE_ADAPTER_HANDOFF_RECORDED", "PTL_HANDOFF_RECORDED"}
    if grant and typ not in terminal_or_handoff:
        expiry = grant.get("expires_at")
        if expiry:
            if isinstance(expiry, str): expiry = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
            if expiry.tzinfo is None: expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= datetime.now(timezone.utc): return "EXPIRED_NO_HANDOFF"
    if typ == "DISTRIBUTION_REJECTED": return "REJECTED"
    if typ == "DISTRIBUTION_REVOKED": return "REVOKED"
    if typ == "DISTRIBUTION_REQUESTED": return "PENDING_INDEPENDENT_APPROVAL"
    if typ == "DISTRIBUTION_APPROVAL_RECORDED": return "PENDING_INDEPENDENT_APPROVAL"
    if typ == "DISTRIBUTION_APPROVED": return "APPROVED_READY_FOR_CONTROLLED_HANDOFF" if grant else "APPROVAL_RECORDED_GRANT_MISSING"
    if typ == "INTERNAL_PORTAL_ACKNOWLEDGEMENT_RECORDED": return "INTERNAL_PORTAL_ACKNOWLEDGED"
    if typ == "SECURE_ADAPTER_HANDOFF_RECORDED":
        payload = last.get("event_payload_json") or {}
        if isinstance(payload, str): payload = json.loads(payload)
        return "SECURE_ADAPTER_HANDOFF_REJECTED" if payload.get("result") == "REJECTED" else "SECURE_ADAPTER_RECEIPT_REFERENCE_RECORDED_NOT_INDEPENDENTLY_VERIFIED"
    if typ == "PTL_HANDOFF_RECORDED":
        payload = last.get("event_payload_json") or {}
        if isinstance(payload, str): payload = json.loads(payload)
        return "PTL_HANDOFF_REJECTED_NOT_PUBLISHED" if payload.get("result") == "REJECTED" else "PTL_HANDOFF_RECORDED_PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"
    return "UNKNOWN"

__all__ = ["ReportDistributionConflict", "ReportDistributionValidationError", "RECIPIENT_CLASS", "EXTERNAL_CHANNELS", "canonical_json", "sha256_json", "distribution_event_hash", "verify_event_chain", "state_from_events"]
