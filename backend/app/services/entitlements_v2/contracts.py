from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping


class EntitlementError(RuntimeError):
    """Base error for fail-closed entitlement and usage decisions."""

    code = "entitlement_error"
    http_status = 503

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.code)
        self.message = message or self.code


class EntitlementNotGranted(EntitlementError):
    code = "entitlement_not_granted"
    http_status = 403


class EntitlementIntegrityError(EntitlementError):
    code = "entitlement_snapshot_integrity_failed"
    http_status = 503


class EntitlementConflict(EntitlementError):
    code = "entitlement_conflict"
    http_status = 409


class QuotaExceeded(EntitlementError):
    code = "quota_exceeded"
    http_status = 429


class QuotaAdapterUnavailable(EntitlementError):
    code = "quota_usage_adapter_unavailable"
    http_status = 503


class UsageReservationError(EntitlementError):
    code = "usage_reservation_error"
    http_status = 409


@dataclass(frozen=True, slots=True)
class EntitlementDecision:
    workspace_id: int
    entitlement_key: str
    entitlement_type: str
    value_type: str
    value: Any
    allowed: bool
    source_reference: str | None
    grant_source: str
    billing_account_id: str | None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class QuotaProjection:
    workspace_id: int
    quota_key: str
    unit_label: str
    window_type: str
    window_start: datetime
    window_end: datetime
    limit: Decimal
    used: Decimal
    reserved: Decimal
    remaining: Decimal
    over_limit: Decimal


def canonical_json_bytes(value: Mapping[str, Any]) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_json(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def as_decimal(value: Any, *, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise EntitlementIntegrityError(f"invalid_{field}")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise EntitlementIntegrityError(f"invalid_{field}") from exc
    if not parsed.is_finite() or parsed < 0:
        raise EntitlementIntegrityError(f"invalid_{field}")
    return parsed


def validate_typed_value(value: Any, value_type: str) -> bool:
    kind = str(value_type or "").strip().lower()
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    if kind == "numeric":
        try:
            return as_decimal(value, field="numeric_entitlement").is_finite()
        except EntitlementIntegrityError:
            return False
    if kind == "text":
        return isinstance(value, str)
    if kind == "json":
        return isinstance(value, (dict, list, str, int, float, bool)) or value is None
    return False


def normalize_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    return normalize_utc(value).isoformat().replace("+00:00", "Z")
