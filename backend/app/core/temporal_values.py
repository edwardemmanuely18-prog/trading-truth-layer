"""Strict temporal parsing, UTC storage conversion and provenance helpers.

This module owns value semantics, not PostgreSQL session state (see
``temporal_context.py``). It never assumes that a naive datetime is UTC.
Callers must provide an authoritative IANA source timezone for naive event
values, or supply an explicit UTC offset in the source value.

Legacy ``timestamp without time zone`` columns are written as UTC-naive only
at the persistence boundary. The original source representation and the
resolved instant are retained separately in row-level temporal provenance.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
import re
from typing import Any, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc
TEMPORAL_PROVENANCE_SCHEMA_VERSION = 1
TEMPORAL_PARSER_VERSION = "ttl-temporal-provenance/1.0"


class TemporalValueError(ValueError):
    """Raised when an event timestamp has no defensible temporal basis."""


@dataclass(frozen=True)
class ParsedTemporalValue:
    """A source event timestamp and its explicit canonical interpretation."""

    instant_utc: datetime
    source_value: str
    source_timezone: str | None
    source_offset_seconds: int
    precision: str
    precision_digits: int | None
    time_basis: str
    fingerprint_value: datetime

    @property
    def storage_utc_naive(self) -> datetime:
        return self.instant_utc.astimezone(UTC).replace(tzinfo=None)

    @property
    def canonical_utc(self) -> str:
        return self.instant_utc.astimezone(UTC).isoformat().replace("+00:00", "Z")

    def to_provenance(self) -> dict[str, Any]:
        return {
            "source_value": self.source_value,
            "source_timezone": self.source_timezone,
            "source_offset_seconds": int(self.source_offset_seconds),
            "precision": self.precision,
            "precision_digits": self.precision_digits,
            "time_basis": self.time_basis,
            "canonical_utc": self.canonical_utc,
            # Retained to keep the existing fingerprint algorithm stable. The
            # original representation is hashed; the database value is UTC.
            "fingerprint_value": self.fingerprint_value.isoformat(),
            "parser_version": TEMPORAL_PARSER_VERSION,
        }


DEFAULT_DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y.%m.%d %H:%M:%S.%f",
    "%Y.%m.%d %H:%M:%S",
    "%Y.%m.%d %H:%M",
    "%Y%m%d;%H%M%S",
    "%Y%m%d %H:%M:%S",
    "%Y%m%d %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
)


def _has_explicit_offset(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _precision_from_text(raw: str) -> tuple[str, int | None]:
    fraction_match = re.search(r":\d{2}\.(\d+)", raw.strip())
    if fraction_match:
        digits = len(fraction_match.group(1))
        if digits > 6:
            raise TemporalValueError(
                "Timestamp precision exceeds Python's microsecond resolution; "
                "refusing to truncate the source timestamp."
            )
        return ("millisecond" if digits <= 3 else "microsecond", digits)
    if re.search(r"\d{2}:\d{2}:\d{2}", raw):
        return "second", None
    if re.search(r"\d{2}:\d{2}", raw):
        return "minute", None
    return "unknown", None


def _parse_datetime_text(raw: str, formats: Iterable[str]) -> datetime:
    text = raw.strip()
    if not text:
        raise TemporalValueError("Timestamp value is empty.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise TemporalValueError(
            "A calendar date has no event time. Preserve date-only values as dates."
        )

    iso_text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        return datetime.fromisoformat(iso_text)
    except ValueError:
        pass

    candidates: list[datetime] = []
    for fmt in formats:
        try:
            candidate = datetime.strptime(text, fmt)
            if candidate not in candidates:
                candidates.append(candidate)
        except ValueError:
            continue
    if not candidates:
        raise TemporalValueError(
            f"Unsupported timestamp format: {text!r}. Use ISO-8601 with an "
            "explicit UTC offset, or provide a valid source timezone."
        )
    if len(candidates) > 1 and len(set(candidates)) > 1:
        raise TemporalValueError(
            f"Ambiguous date format: {text!r}. Use an unambiguous ISO-8601 value."
        )
    return candidates[0]


def _localize_wall_time(value: datetime, source_timezone: str) -> tuple[datetime, int]:
    try:
        zone = ZoneInfo(source_timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise TemporalValueError(f"Unknown IANA source timezone {source_timezone!r}.") from exc

    if value.tzinfo is not None:
        raise TemporalValueError("Internal error: expected a naive source wall time.")

    candidate0 = value.replace(tzinfo=zone, fold=0)
    candidate1 = value.replace(tzinfo=zone, fold=1)
    back0 = candidate0.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
    back1 = candidate1.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
    valid0 = back0 == value
    valid1 = back1 == value

    if not valid0 and not valid1:
        raise TemporalValueError(
            f"Local timestamp {value.isoformat()} does not exist in {source_timezone} "
            "because of a daylight-saving transition."
        )
    if valid0 and valid1 and candidate0.utcoffset() != candidate1.utcoffset():
        raise TemporalValueError(
            f"Local timestamp {value.isoformat()} is ambiguous in {source_timezone}. "
            "Supply an explicit UTC offset."
        )

    localized = candidate0 if valid0 else candidate1
    offset = localized.utcoffset()
    if offset is None:
        raise TemporalValueError("Source timezone did not produce a UTC offset.")
    return localized, int(offset.total_seconds())


def parse_temporal_value(
    value: Any,
    *,
    source_timezone: str | None = None,
    formats: Iterable[str] = DEFAULT_DATETIME_FORMATS,
    field_name: str = "event timestamp",
) -> ParsedTemporalValue:
    """Parse one event instant without inventing a timezone.

    Explicit-offset values are authoritative. Naive values require an IANA
    ``source_timezone``. DST gaps/folds are rejected unless the source gives
    an explicit offset. Date-only values are not interpreted as instants.
    """
    if value is None:
        raise TemporalValueError(f"{field_name} is required.")
    source_timezone = str(source_timezone).strip() if source_timezone is not None else None
    source_timezone = source_timezone or None
    if isinstance(value, date) and not isinstance(value, datetime):
        raise TemporalValueError(f"{field_name} is a calendar date, not an instant.")

    if isinstance(value, datetime):
        parsed = value
        raw = value.isoformat()
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        raise TemporalValueError(
            f"Numeric {field_name} requires an explicit epoch unit; use "
            "parse_epoch_timestamp(..., epoch_unit='seconds'|'milliseconds')."
        )
    else:
        raw = str(value)
        parsed = _parse_datetime_text(raw, formats)

    precision, precision_digits = _precision_from_text(raw)

    if _has_explicit_offset(parsed):
        # An explicit offset is authoritative. A form-level source_timezone is
        # only a fallback for naive wall times and must not invalidate an
        # otherwise complete ISO-8601 instant. Do not record the fallback zone
        # as source provenance for an explicit-offset value.
        offset = parsed.utcoffset()
        if offset is None:
            raise TemporalValueError(f"{field_name} has no usable UTC offset.")
        instant = parsed.astimezone(UTC)
        fingerprint_value = parsed
        basis = "EXPLICIT_OFFSET"
        resolved_timezone = None
        offset_seconds = int(offset.total_seconds())
    else:
        if not source_timezone:
            raise TemporalValueError(
                f"{field_name} {raw!r} has no UTC offset or declared source timezone. "
                "Provide source_timezone (IANA name) or use ISO-8601 with an explicit offset."
            )
        localized, offset_seconds = _localize_wall_time(parsed, source_timezone)
        instant = localized.astimezone(UTC)
        # Keep the old wall-clock representation for duplicate/locked-claim
        # fingerprint parity while storing the canonical UTC instant.
        fingerprint_value = parsed
        basis = "SOURCE_TIMEZONE"
        resolved_timezone = source_timezone

    return ParsedTemporalValue(
        instant_utc=instant,
        source_value=raw,
        source_timezone=resolved_timezone,
        source_offset_seconds=offset_seconds,
        precision=precision,
        precision_digits=precision_digits,
        time_basis=basis,
        fingerprint_value=fingerprint_value,
    )


def parse_epoch_timestamp(
    value: Any,
    *,
    epoch_unit: str,
    source_system: str,
    field_name: str = "event timestamp",
) -> ParsedTemporalValue:
    """Parse a Unix epoch with a declared unit; Unix epoch time is UTC."""
    unit = str(epoch_unit or "").strip().lower()
    if unit not in {"seconds", "milliseconds"}:
        raise TemporalValueError("epoch_unit must be explicitly 'seconds' or 'milliseconds'.")
    if value is None or isinstance(value, bool):
        raise TemporalValueError(f"{field_name} is not a valid numeric epoch.")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise TemporalValueError(f"{field_name} is not a valid numeric epoch.") from exc
    if not number.is_finite():
        raise TemporalValueError(f"{field_name} is not a finite numeric epoch.")

    # Work in integer microseconds to avoid float precision loss for modern
    # millisecond epochs. The source unit remains explicit and is recorded.
    normalized_number = number.normalize()
    fractional_digits = max(0, -normalized_number.as_tuple().exponent)
    precision_digits = fractional_digits + (3 if unit == "milliseconds" else 0)
    if precision_digits > 6:
        raise TemporalValueError(
            f"{field_name} precision exceeds Python's microsecond resolution; "
            "refusing to truncate the source epoch."
        )
    seconds_decimal = number / Decimal(1000) if unit == "milliseconds" else number
    total_microseconds = int(
        (seconds_decimal * Decimal(1_000_000)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
    )
    whole_seconds, microseconds = divmod(total_microseconds, 1_000_000)
    try:
        instant = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(
            seconds=whole_seconds, microseconds=microseconds
        )
    except (OverflowError, ValueError) as exc:
        raise TemporalValueError(f"{field_name} is outside the supported epoch range.") from exc

    if unit == "milliseconds":
        precision = "millisecond" if precision_digits <= 3 else "microsecond"
    elif precision_digits == 0:
        precision = "second"
    elif precision_digits <= 3:
        precision = "millisecond"
    else:
        precision = "microsecond"
    return ParsedTemporalValue(
        instant_utc=instant,
        source_value=str(value),
        source_timezone="UTC",
        source_offset_seconds=0,
        precision=precision,
        precision_digits=precision_digits or None,
        time_basis="UNIX_EPOCH_UTC",
        fingerprint_value=instant,
    )


def utc_naive_for_legacy_column(value: datetime) -> datetime:
    """Convert a known instant into UTC-naive for a legacy SQL timestamp column."""
    if not _has_explicit_offset(value):
        raise TemporalValueError(
            "Refusing to persist a naive datetime as UTC without an explicit temporal basis."
        )
    return value.astimezone(UTC).replace(tzinfo=None)


def utc_now_naive() -> datetime:
    """Current instant as UTC-naive for known legacy timestamp columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def parse_fingerprint_value(value: Any) -> datetime | None:
    """Restore the exact original datetime representation used by legacy hashes."""
    if value in (None, ""):
        return None
    text = str(value)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise TemporalValueError("Stored temporal fingerprint representation is invalid.") from exc


def build_trade_temporal_provenance(
    *,
    source_system: str,
    opened_at: ParsedTemporalValue,
    closed_at: ParsedTemporalValue | None = None,
    ingested_at: datetime | None = None,
) -> dict[str, Any]:
    ingestion_time = ingested_at or datetime.now(UTC)
    if not _has_explicit_offset(ingestion_time):
        raise TemporalValueError("ingested_at must be timezone-aware.")
    return {
        "schema_version": TEMPORAL_PROVENANCE_SCHEMA_VERSION,
        "parser_version": TEMPORAL_PARSER_VERSION,
        "source_system": str(source_system or "UNKNOWN").strip().upper() or "UNKNOWN",
        "events": {
            "opened_at": opened_at.to_provenance(),
            "closed_at": closed_at.to_provenance() if closed_at is not None else None,
        },
        "ingested_at_utc": ingestion_time.astimezone(UTC).isoformat().replace("+00:00", "Z"),
    }


def serialize_temporal_event(provenance: dict[str, Any] | None, event_name: str) -> dict[str, Any]:
    """Build an API-safe temporal block without inventing legacy source time."""
    events = provenance.get("events") if isinstance(provenance, dict) else None
    event = events.get(event_name) if isinstance(events, dict) else None
    if not isinstance(event, dict):
        return {
            "status": "LEGACY_UNVERIFIED",
            "canonical_utc": None,
            "source_value": None,
            "source_timezone": None,
            "source_offset_seconds": None,
            "precision": None,
            "time_basis": "NOT_ESTABLISHED",
        }
    return {
        "status": "CAPTURED",
        "canonical_utc": event.get("canonical_utc"),
        "source_value": event.get("source_value"),
        "source_timezone": event.get("source_timezone"),
        "source_offset_seconds": event.get("source_offset_seconds"),
        "precision": event.get("precision"),
        "precision_digits": event.get("precision_digits"),
        "time_basis": event.get("time_basis"),
    }


def restore_trade_temporal_provenance(
    provenance: Any,
) -> tuple[ParsedTemporalValue | None, ParsedTemporalValue | None]:
    """Restore parsed event values from a persisted/preview provenance object."""
    if not isinstance(provenance, dict):
        return None, None
    events = provenance.get("events")
    if not isinstance(events, dict):
        return None, None

    def restore(name: str) -> ParsedTemporalValue | None:
        item = events.get(name)
        if not isinstance(item, dict) or not item.get("canonical_utc"):
            return None
        canonical = parse_temporal_value(item["canonical_utc"])
        fingerprint = parse_fingerprint_value(item.get("fingerprint_value")) or canonical.instant_utc
        return ParsedTemporalValue(
            instant_utc=canonical.instant_utc,
            source_value=str(item.get("source_value") or item["canonical_utc"]),
            source_timezone=item.get("source_timezone"),
            source_offset_seconds=int(item.get("source_offset_seconds") or 0),
            precision=str(item.get("precision") or "unknown"),
            precision_digits=item.get("precision_digits"),
            time_basis=str(item.get("time_basis") or "EXPLICIT_OFFSET"),
            fingerprint_value=fingerprint,
        )

    return restore("opened_at"), restore("closed_at")
