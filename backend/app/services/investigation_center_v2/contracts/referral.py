from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Mapping
from uuid import UUID

from .identifiers import (
    CanonicalReference,
    ContractValidationError,
    validate_opaque_id,
    validate_positive_integer,
)


def json_safe(value: Any) -> Any:
    """Convert supported contract data to deterministic JSON-safe values."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ContractValidationError("Non-finite numeric values are not valid IIS contract data")
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ContractValidationError("Non-finite decimal values are not valid IIS contract data")
        return str(value)
    if isinstance(value, (datetime, date)):
        if isinstance(value, datetime) and value.tzinfo is not None:
            return value.astimezone(timezone.utc).isoformat()
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if hasattr(value, "value") and not isinstance(value, (dict, list, tuple, set)):
        return json_safe(value.value)
    if isinstance(value, Mapping):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, set):
        normalized = [json_safe(item) for item in value]
        return sorted(normalized, key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")))
    raise ContractValidationError(f"Unsupported JSON value: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(json_safe(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def payload_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def normalize_timestamp(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise ContractValidationError(f"{field_name} must be a datetime value")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ContractValidationError(f"{field_name} must include a timezone offset")
    return value.astimezone(timezone.utc)


def _normalize_string_list(value: Any, field_name: str, *, max_items: int = 100, max_length: int = 2000) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > max_items:
        raise ContractValidationError(f"{field_name} must be a list with at most {max_items} entries")
    normalized: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ContractValidationError(f"{field_name} entries must be strings")
        item = item.strip()
        if not item or len(item) > max_length:
            raise ContractValidationError(f"{field_name} entries must contain 1 to {max_length} characters")
        normalized.append(item)
    return normalized


def normalize_subject_reference(value: Any, field_name: str = "subject_reference") -> dict[str, Any]:
    """Require a neutral, stable subject identity without prescribing its domain."""
    if not isinstance(value, Mapping):
        raise ContractValidationError(f"{field_name} must be an object")
    normalized = json_safe(dict(value))
    if not isinstance(normalized, dict):
        raise ContractValidationError(f"{field_name} must be an object")
    subject_type = validate_opaque_id(normalized.get("type"), f"{field_name}.type").upper()
    subject_id = validate_opaque_id(normalized.get("id"), f"{field_name}.id")
    normalized["type"] = subject_type
    normalized["id"] = subject_id
    if len(canonical_json(normalized).encode("utf-8")) > 16_384:
        raise ContractValidationError(f"{field_name} exceeds the 16 KB contract limit")
    return normalized


def normalize_referral_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    producer_domain = validate_opaque_id(payload.get("producer_domain"), "producer_domain").upper()
    event_type = validate_opaque_id(payload.get("event_type"), "event_type").upper()
    source_event_id = payload.get("source_event_id")
    source_event_id = validate_opaque_id(source_event_id, "source_event_id") if source_event_id else None
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 12 or len(reason) > 10_000:
        raise ContractValidationError("reason must contain between 12 and 10000 characters")

    idempotency_key = validate_opaque_id(payload.get("idempotency_key"), "idempotency_key")
    if len(idempotency_key) < 8:
        raise ContractValidationError("idempotency_key must contain at least 8 characters")

    claim_id = validate_positive_integer(payload.get("claim_id"), "claim_id", optional=True)
    claim_version = validate_positive_integer(payload.get("claim_version"), "claim_version", optional=True, maximum=2_147_483_647)
    if (claim_id is None) != (claim_version is None):
        raise ContractValidationError("claim_id and claim_version must be supplied together")

    references_raw = payload.get("canonical_references") or []
    if not isinstance(references_raw, list) or len(references_raw) > 250:
        raise ContractValidationError("canonical_references must be a list with at most 250 entries")
    references = [CanonicalReference.from_mapping(item).as_dict() for item in references_raw]
    reference_keys = {
        (item["domain"], item["object_type"], item["canonical_id"], item["version"], item["snapshot_id"])
        for item in references
    }
    if len(reference_keys) != len(references):
        raise ContractValidationError("canonical_references must not contain duplicate references")

    limitations = _normalize_string_list(payload.get("limitations"), "limitations", max_items=100)
    scope = payload.get("scope") or {}
    subject_reference = payload.get("subject_reference") or {}
    producer_context = payload.get("producer_context") or {}
    if not isinstance(scope, Mapping):
        raise ContractValidationError("scope must be an object")
    subject_reference = normalize_subject_reference(subject_reference)
    if not isinstance(producer_context, Mapping):
        raise ContractValidationError("producer_context must be an object")

    snapshot_id = payload.get("composite_snapshot_id")
    snapshot_id = validate_opaque_id(snapshot_id, "composite_snapshot_id") if snapshot_id else None
    if claim_id is not None and snapshot_id is None:
        raise ContractValidationError("composite_snapshot_id is required when claim_id and claim_version are supplied")
    return {
        "producer_domain": producer_domain,
        "event_type": event_type,
        "source_event_id": source_event_id,
        "reason": reason,
        "idempotency_key": idempotency_key,
        "claim_id": claim_id,
        "claim_version": claim_version,
        "composite_snapshot_id": snapshot_id,
        "canonical_references": references,
        "limitations": limitations,
        "scope": json_safe(scope),
        "subject_reference": subject_reference,
        "source_occurred_at": normalize_timestamp(payload.get("source_occurred_at"), "source_occurred_at"),
        "source_detected_at": normalize_timestamp(payload.get("source_detected_at"), "source_detected_at"),
        "source_published_at": normalize_timestamp(payload.get("source_published_at"), "source_published_at"),
        "producer_context": json_safe(producer_context),
    }
