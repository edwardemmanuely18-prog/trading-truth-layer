from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
import re


class ProcessorError(RuntimeError):
    """Base class for safe, bounded processor failures."""

    code = "billing_processor_error"
    retryable = False
    review_required = False

    def __init__(self, code: str | None = None) -> None:
        # Preserve stable internal error tokens supplied by processor call sites.
        # Bound and sanitize values before they reach logs or ledger columns.
        raw_code = str(code if code is not None else type(self).code).strip().lower()
        safe_code = re.sub(r"[^a-z0-9_.:-]+", "_", raw_code)[:80].strip("_")
        self.code = safe_code or str(type(self).code)
        super().__init__(self.code)


class RetryableProcessorError(ProcessorError):
    code = "processor_retryable_error"
    retryable = True


class PermanentProcessorError(ProcessorError):
    code = "processor_permanent_error"


class ManualReviewRequired(ProcessorError):
    code = "processor_manual_review_required"
    review_required = True


class ProviderOrderingConflict(ManualReviewRequired):
    code = "provider_event_order_conflict"


class EntitlementMaterializationError(ManualReviewRequired):
    code = "entitlement_materialization_conflict"


def parse_minor_units(value: Any, *, field: str) -> int:
    """Convert Paddle's minor-unit integer/string to a nonnegative int.

    Floats, booleans, fractional values, empty strings and negative values are
    deliberately rejected; no binary-float rounding is permitted in a ledger.
    """
    if isinstance(value, bool) or value is None:
        raise PermanentProcessorError(f"missing_or_invalid_{field}")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
    else:
        raise PermanentProcessorError(f"invalid_{field}")
    if parsed < 0:
        raise PermanentProcessorError(f"negative_{field}")
    return parsed


def parse_provider_datetime(value: Any, *, field: str) -> datetime | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or len(value) > 64:
        raise PermanentProcessorError(f"invalid_{field}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PermanentProcessorError(f"invalid_{field}") from exc
    if parsed.tzinfo is None:
        raise PermanentProcessorError(f"timezone_missing_{field}")
    return parsed.astimezone(timezone.utc)


def validate_entitlement_value(value: Any, value_type: str) -> bool:
    """Check a JSON entitlement value against the typed catalogue declaration."""
    kind = str(value_type or "").lower()
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "numeric":
        if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
            return False
        try:
            parsed = Decimal(str(value))
            return parsed.is_finite()
        except (InvalidOperation, ValueError):
            return False
    if kind == "text":
        return isinstance(value, str)
    if kind == "json":
        return True
    return False


def canonical_json_bytes(value: dict[str, Any]) -> bytes:
    import json

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
