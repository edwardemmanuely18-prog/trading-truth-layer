from __future__ import annotations

"""Temporal interpretation for heterogeneous TPS evidence.

This module is deliberately read-only. It interprets already-eligible canonical
TPS context objects; it does not query Registry/IEC, approve source mappings,
change eligibility, or mutate evidence.
"""

from collections import defaultdict
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import math
import re
from statistics import mean, stdev
from typing import Any, Mapping, Sequence

TEMPORAL_INTERPRETATION_VERSION = "TPS-TEMPORAL-1.0"

# Exact canonical series semantics. Institution-native names never appear in
# this registry; server-approved mappings resolve them to these meanings.
RAW_SERIES_SEMANTICS: dict[str, str] = {
    "ACCOUNT_EQUITY_SERIES": "EQUITY",
    "PORTFOLIO_EQUITY_SERIES": "EQUITY",
    "EQUITY_SERIES": "EQUITY",
    "EQUITY_TIME_SERIES": "EQUITY",
    "EQUITY_OBSERVATION": "EQUITY",
    "ACCOUNT_EQUITY_OBSERVATION": "EQUITY",
    "PORTFOLIO_EQUITY_OBSERVATION": "EQUITY",
    "NAV_SERIES": "EQUITY",
    "NAV_TIME_SERIES": "EQUITY",
    "NAV_OBSERVATION": "EQUITY",
    "NET_ASSET_VALUE_SERIES": "EQUITY",
    "NET_ASSET_VALUE_OBSERVATION": "EQUITY",
    "ACCOUNT_RETURN_SERIES": "RETURN",
    "PORTFOLIO_RETURN_SERIES": "RETURN",
    "PERIOD_RETURN_SERIES": "RETURN",
    "DAILY_RETURN_SERIES": "RETURN",
    "RETURN_SERIES": "RETURN",
    "RETURN_TIME_SERIES": "RETURN",
    "RETURN_OBSERVATION": "RETURN",
    "PERIOD_RETURN_OBSERVATION": "RETURN",
    "DAILY_RETURN_OBSERVATION": "RETURN",
    "MONTHLY_RETURN_OBSERVATION": "RETURN",
    "MARKET_PRICE_SERIES": "PRICE",
    "INSTRUMENT_PRICE_SERIES": "PRICE",
    "PRICE_SERIES": "PRICE",
    "PRICE_TIME_SERIES": "PRICE",
    "PRICE_OBSERVATION": "PRICE",
    "MARKET_PRICE_OBSERVATION": "PRICE",
    "INSTRUMENT_PRICE_OBSERVATION": "PRICE",
    "POSITION_EXPOSURE_SERIES": "EXPOSURE",
    "PORTFOLIO_EXPOSURE_SERIES": "EXPOSURE",
    "EXPOSURE_SERIES": "EXPOSURE",
    "EXPOSURE_TIME_SERIES": "EXPOSURE",
    "EXPOSURE_OBSERVATION": "EXPOSURE",
    "PORTFOLIO_EXPOSURE_OBSERVATION": "EXPOSURE",
    "POSITION_EXPOSURE_OBSERVATION": "EXPOSURE",
}

# Canonical metric keys are governed by SourceNativeMappingCatalog. These are
# canonical identifiers, not institution-specific aliases.
SOURCE_METRIC_SERIES_SEMANTICS: dict[str, str] = {
    "account_equity": "EQUITY",
    "portfolio_equity": "EQUITY",
    "nav": "EQUITY",
    "portfolio_nav": "EQUITY",
    "net_asset_value": "EQUITY",
    "account_return": "RETURN",
    "portfolio_return": "RETURN",
    "period_return": "RETURN",
    "periodic_return": "RETURN",
    "daily_return": "RETURN",
    "monthly_return": "RETURN",
    "net_return": "RETURN",
    "market_price": "PRICE",
    "instrument_price": "PRICE",
    "reference_price": "PRICE",
    "portfolio_exposure": "EXPOSURE",
    "gross_exposure": "EXPOSURE",
    "net_exposure": "EXPOSURE",
}

_COLLECTIONS: tuple[tuple[str, str], ...] = (
    ("trades", "EVENT"),
    ("orders", "EVENT"),
    ("executions", "EVENT"),
    ("deals", "EVENT"),
    ("positions", "OBSERVATION"),
    ("deposits", "EVENT"),
    ("withdrawals", "EVENT"),
    ("activities", "EVENT"),
    ("history", "EVENT"),
    ("dividend_income", "EVENT"),
    ("fee_commissions", "EVENT"),
    ("adjustments", "EVENT"),
    ("accounts", "OBSERVATION"),
    ("instruments", "REFERENCE"),
    ("gateway", "OBSERVATION"),
    ("sessions", "EVENT"),
    ("authentications", "EVENT"),
    ("endpoints", "OBSERVATION"),
    ("connections", "EVENT"),
    ("equities", "OBSERVATION"),
    ("balances", "OBSERVATION"),
    ("margins", "OBSERVATION"),
    ("buying_power", "OBSERVATION"),
    ("cash_balances", "OBSERVATION"),
    ("cash_transfers", "EVENT"),
    ("funding_events", "EVENT"),
    ("settlement_instructions", "EVENT"),
    ("settlement_confirmations", "EVENT"),
    ("custody_holdings", "OBSERVATION"),
    ("corporate_actions", "EVENT"),
    ("bank_statements", "PERIOD_REPORT"),
    ("letters_of_credit", "PERIOD_REPORT"),
    ("bank_guarantees", "PERIOD_REPORT"),
    ("collateral", "OBSERVATION"),
    ("payments", "EVENT"),
    ("symbols", "REFERENCE"),
    ("prices", "OBSERVATION"),
    ("quotes", "OBSERVATION"),
    ("market_data", "OBSERVATION"),
    ("time_series_observations", "SERIES_POINT"),
    ("source_metrics", "SOURCE_METRIC"),
    ("institutional_source_records", "NATIVE_RECORD"),
    ("unmapped_source_evidence", "UNMAPPED_RECORD"),
)

_EVENT_TIME_FIELDS = (
    "event_time", "event_timestamp", "trade_time", "execution_time",
    "executed_at", "deal_time", "closed_at", "close_time", "exit_time",
    "opened_at", "open_time", "entry_time", "submitted_at", "placed_at",
    "filled_at", "cancelled_at", "rejected_at",
)
_OBSERVATION_TIME_FIELDS = (
    "observation_time", "observed_at", "snapshot_time", "as_of",
    "valuation_time", "measurement_time", "price_timestamp", "price_time",
    "source_native_observed_at", "effective_at", "timestamp", "time",
)
_PERIOD_START_FIELDS = (
    "period_start", "measurement_period_start", "source_metric_period_start",
    "source_native_period_start", "effective_from", "period_start_at",
)
_PERIOD_END_FIELDS = (
    "period_end", "measurement_period_end", "source_metric_period_end",
    "source_native_period_end", "effective_to", "period_end_at",
)
_REPORTED_AT_FIELDS = (
    "source_metric_reported_at", "reported_at", "source_reported_at",
    "published_at", "computed_at", "generated_at",
)
_REGISTERED_AT_FIELDS = ("registered_at", "registry_registered_at")
_SEQUENCE_FIELDS = (
    "observation_sequence", "sequence_number", "event_sequence", "sequence", "ordinal",
)
_FREQUENCY_FIELDS = (
    "source_metric_granularity", "granularity", "observation_frequency",
    "sampling_frequency", "frequency", "interval", "timeframe",
)
_SERIES_ID_FIELDS = (
    "canonical_series_id", "time_series_id", "series_id", "portfolio_id",
    "account_id", "broker_account_id", "fund_id", "strategy_id",
)
_VALUE_FIELDS = (
    "observation_value", "series_value", "measurement_value", "observed_value",
    "source_metric_value", "metric_value", "value", "amount", "equity",
    "account_equity", "portfolio_equity", "nav", "portfolio_nav",
    "return_value", "period_return", "return", "price", "market_price",
    "exposure", "notional_value",
)


def _direct(obj: Any, name: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def read_temporal_field(obj: Any, names: Sequence[str]) -> Any:
    """Read bounded canonical envelopes only; never recursively inspect payloads."""
    if obj is None:
        return None
    containers = (
        "timing", "temporal", "observation", "source_metric",
        "metadata", "source_native_projection", "canonical_payload",
        "custom_fields", "source_record",
    )
    for name in names:
        value = _direct(obj, name)
        if value is not None:
            return value
    for container_name in containers:
        container = _direct(obj, container_name)
        for name in names:
            value = _direct(container, name)
            if value is not None:
                return value
        # Source-native projection metadata is a trusted server-generated
        # descriptor nested within metadata. Read only that bounded descriptor;
        # do not recursively search arbitrary institution payloads.
        if container_name == "metadata":
            projection = _direct(container, "source_native_projection")
            for name in names:
                value = _direct(projection, name)
                if value is not None:
                    return value
    return None


def normalize_temporal_value(value: Any, *, timestamp_unit: str | None = None) -> tuple[datetime | None, str]:
    """Normalize a timestamp to UTC and retain how timezone was established.

    Numeric values are accepted only when a unit is explicitly declared. This
    avoids treating IDs or counters as Unix timestamps.
    """
    if value is None or value == "":
        return None, "MISSING"
    quality = "EXPLICIT_TIMEZONE"
    parsed: datetime | None = None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime(value.year, value.month, value.day)
        quality = "DATE_ONLY_ASSUMED_UTC"
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        unit = str(timestamp_unit or "").strip().upper()
        try:
            numeric = float(value)
            if not math.isfinite(numeric):
                return None, "INVALID"
            if unit in {"UNIX_SECONDS", "EPOCH_SECONDS", "SECONDS"}:
                parsed = datetime.fromtimestamp(numeric, tz=timezone.utc)
            elif unit in {"UNIX_MILLISECONDS", "EPOCH_MILLISECONDS", "MILLISECONDS"}:
                parsed = datetime.fromtimestamp(numeric / 1000.0, tz=timezone.utc)
            else:
                return None, "NUMERIC_TIMESTAMP_UNIT_UNDECLARED"
        except (OverflowError, OSError, ValueError):
            return None, "INVALID"
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None, "MISSING"
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                day = date.fromisoformat(raw)
                parsed = datetime(day.year, day.month, day.day)
                quality = "DATE_ONLY_ASSUMED_UTC"
            except ValueError:
                return None, "INVALID"
    else:
        return None, "INVALID_TYPE"

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
        if quality == "EXPLICIT_TIMEZONE":
            quality = "NAIVE_ASSUMED_UTC"
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed, quality


def _timestamp_unit(obj: Any) -> str | None:
    value = read_temporal_field(obj, ("timestamp_unit", "time_unit", "epoch_unit"))
    return str(value) if value is not None else None


def _first_temporal(obj: Any, names: Sequence[str]) -> tuple[datetime | None, str]:
    raw = read_temporal_field(obj, names)
    return normalize_temporal_value(raw, timestamp_unit=_timestamp_unit(obj))


def _sequence_number(obj: Any) -> int | None:
    raw = read_temporal_field(obj, _SEQUENCE_FIELDS)
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    return value


def _token(value: Any) -> str:
    raw = getattr(value, "value", value)
    return re.sub(r"[^A-Z0-9]+", "_", str(raw or "").strip().upper()).strip("_")


def _numeric(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _mapping_descriptor(obj: Any) -> Mapping[str, Any]:
    metadata = _direct(obj, "metadata")
    descriptor = _direct(metadata, "source_native_projection")
    return descriptor if isinstance(descriptor, Mapping) else {}


def _record_id(obj: Any) -> str | None:
    value = (
        _direct(obj, "canonical_evidence_id")
        or _direct(obj, "source_evidence_id")
        or _direct(obj, "evidence_id")
        or _direct(obj, "id")
    )
    return str(value) if value is not None else None


def _scope_signature(obj: Any, extra_scope: Any = None) -> str:
    """Stable scope grouping without native field names or source-system labels."""
    scope = read_temporal_field(obj, ("institutional_source_scope", "source_native_scope", "source_scope", "scope"))
    if not isinstance(scope, Mapping) and isinstance(extra_scope, Mapping):
        scope = extra_scope
    if isinstance(scope, Mapping):
        stable = {
            str(key): scope[key]
            for key in sorted(scope)
            if str(key).lower() in {
                "account_id", "portfolio_id", "fund_id", "entity_id",
                "strategy_id", "symbol", "instrument_id", "mandate_id",
                "canonical_series_id", "time_series_id", "series_id",
            }
            and scope[key] is not None
        }
    else:
        stable = {}
    for key in (
        "account_id", "portfolio_id", "fund_id", "entity_id", "strategy_id",
        "symbol", "instrument_id", "mandate_id", "canonical_series_id",
        "time_series_id", "series_id",
    ):
        value = _direct(obj, key)
        if value is not None and key not in stable:
            stable[key] = value
    payload = json.dumps(stable, sort_keys=True, default=str, separators=(",", ":"))
    return sha256(payload.encode("utf-8")).hexdigest()[:16] if stable else "SCOPE_NOT_IDENTIFIED"


def extract_temporal_descriptor(obj: Any, *, fallback_kind: str = "OBSERVATION") -> dict[str, Any]:
    """Return normalized temporal coordinates for one canonical TPS record."""
    event_time, event_quality = _first_temporal(obj, _EVENT_TIME_FIELDS)
    observation_time, observation_quality = _first_temporal(obj, _OBSERVATION_TIME_FIELDS)
    period_start, start_quality = _first_temporal(obj, _PERIOD_START_FIELDS)
    period_end, end_quality = _first_temporal(obj, _PERIOD_END_FIELDS)
    reported_at, reported_quality = _first_temporal(obj, _REPORTED_AT_FIELDS)
    registered_at, registered_quality = _first_temporal(obj, _REGISTERED_AT_FIELDS)
    sequence = _sequence_number(obj)
    frequency = read_temporal_field(obj, _FREQUENCY_FIELDS)
    series_id = read_temporal_field(obj, _SERIES_ID_FIELDS)

    if period_start is not None or period_end is not None:
        temporal_kind = "PERIOD_OBSERVATION"
        coordinate = period_end or observation_time or event_time
        coordinate_quality = end_quality if period_end is not None else (
            observation_quality if observation_time is not None else event_quality
        )
    elif event_time is not None:
        temporal_kind = "EVENT"
        coordinate = event_time
        coordinate_quality = event_quality
    elif observation_time is not None:
        temporal_kind = "POINT_OBSERVATION"
        coordinate = observation_time
        coordinate_quality = observation_quality
    else:
        temporal_kind = "UNTIMED"
        coordinate = None
        coordinate_quality = "MISSING"

    return {
        "evidence_id": _record_id(obj),
        "temporal_kind": temporal_kind,
        "event_time": event_time.isoformat() if event_time else None,
        "observation_time": observation_time.isoformat() if observation_time else None,
        "period_start": period_start.isoformat() if period_start else None,
        "period_end": period_end.isoformat() if period_end else None,
        "reported_at": reported_at.isoformat() if reported_at else None,
        "registered_at": registered_at.isoformat() if registered_at else None,
        "coordinate": coordinate.isoformat() if coordinate else None,
        "coordinate_quality": coordinate_quality,
        "timestamp_quality": tuple(
            quality for quality in (
                event_quality if event_time else None,
                observation_quality if observation_time else None,
                start_quality if period_start else None,
                end_quality if period_end else None,
                reported_quality if reported_at else None,
                registered_quality if registered_at else None,
            ) if quality
        ),
        "sequence_number": sequence,
        "frequency": str(frequency).strip() if frequency is not None else None,
        "series_id_fingerprint": (
            sha256(str(series_id).encode("utf-8")).hexdigest()[:16]
            if series_id is not None else None
        ),
    }


def _canonical_series_semantic(obj: Any) -> str | None:
    descriptor = _mapping_descriptor(obj)
    if descriptor:
        # Institutional source projections must carry a complete server-owned
        # approval descriptor. A target label alone is not an approval.
        if (
            descriptor.get("mapping_status") != "APPROVED"
            or not descriptor.get("mapping_fingerprint")
            or not descriptor.get("mapping_version")
        ):
            return None
        candidate = descriptor.get("target_semantic_type")
    else:
        # Direct canonical Registry evidence is already typed at the upstream
        # canonical boundary; no institution-native mapping is inferred here.
        candidate = (
            _direct(obj, "evidence_type")
            or _direct(obj, "series_semantic_type")
            or _direct(obj, "canonical_series_type")
        )
    return RAW_SERIES_SEMANTICS.get(_token(candidate))


def _raw_series_value(obj: Any) -> float | None:
    return _numeric(read_temporal_field(obj, _VALUE_FIELDS))


def _scope_bounds(context: Any) -> tuple[datetime | None, datetime | None]:
    scope = getattr(context, "scope", None)
    start, _ = normalize_temporal_value(_direct(scope, "period_start"))
    end, _ = normalize_temporal_value(_direct(scope, "period_end"))
    return start, end


def _in_scope(
    start: datetime | None,
    end: datetime | None,
    point: datetime | None,
    scope_start: datetime | None,
    scope_end: datetime | None,
) -> tuple[bool, str | None]:
    if scope_start is None and scope_end is None:
        return True, None
    if start is not None and end is not None:
        if scope_start is not None and start < scope_start:
            return False, "PERIOD_START_BEFORE_CLAIM_SCOPE"
        if scope_end is not None and end > scope_end:
            return False, "PERIOD_END_AFTER_CLAIM_SCOPE"
        return True, None
    if point is None:
        return False, "TEMPORAL_COORDINATE_MISSING_FOR_CLAIM_SCOPE"
    if scope_start is not None and point < scope_start:
        return False, "OBSERVATION_BEFORE_CLAIM_SCOPE"
    if scope_end is not None and point > scope_end:
        return False, "OBSERVATION_AFTER_CLAIM_SCOPE"
    return True, None


def _frequency_token(value: Any) -> str | None:
    if value is None:
        return None
    token = _token(value)
    aliases = {
        "D": "DAILY", "1D": "DAILY", "DAY": "DAILY", "DAYS": "DAILY",
        "W": "WEEKLY", "1W": "WEEKLY", "WEEK": "WEEKLY", "WEEKS": "WEEKLY",
        # "M"/"1M" are ambiguous in financial feeds (month versus minute).
        # Preserve ambiguity instead of silently choosing a calendar frequency.
        "M": "AMBIGUOUS_M", "1M": "AMBIGUOUS_1M",
        "MONTH": "MONTHLY", "MONTHS": "MONTHLY", "MONTHLY": "MONTHLY", "1MO": "MONTHLY",
        "MIN": "MINUTE", "1MIN": "MINUTE", "MINUTE": "MINUTE", "MINUTES": "MINUTE",
        "Q": "QUARTERLY", "1Q": "QUARTERLY", "QUARTER": "QUARTERLY",
        "Y": "ANNUAL", "1Y": "ANNUAL", "YEAR": "ANNUAL", "YEARLY": "ANNUAL",
        "BUSINESS_DAILY": "BUSINESS_DAILY", "INTRADAY": "INTRADAY",
    }
    return aliases.get(token, token)


def _source_metric_inventory(context: Any) -> list[Mapping[str, Any]]:
    metadata = getattr(context, "metadata", {})
    if not isinstance(metadata, Mapping):
        return []
    native_inventory = metadata.get("source_native_inventory")
    if not isinstance(native_inventory, Mapping):
        return []
    metric_inventory = native_inventory.get("source_metrics")
    if not isinstance(metric_inventory, Mapping):
        return []
    descriptors = metric_inventory.get("source_metrics")
    return [item for item in descriptors if isinstance(item, Mapping)] if isinstance(descriptors, (list, tuple)) else []


def _metric_series_points(context: Any) -> list[dict[str, Any]]:
    records = tuple(getattr(context, "source_metrics", ()) or ())
    descriptors = _source_metric_inventory(context)
    if not records or not descriptors:
        return []
    descriptors_by_id = {
        str(item.get("evidence_id")): item
        for item in descriptors
        if item.get("evidence_id") is not None
    }
    claim_type = ""
    scope = getattr(context, "scope", None)
    scope_metadata = getattr(scope, "metadata", {})
    if isinstance(scope_metadata, Mapping):
        claim_type = _token(scope_metadata.get("claim_type"))

    result: list[dict[str, Any]] = []
    for index, record in enumerate(records):
        evidence_id = _record_id(record)
        descriptor = descriptors_by_id.get(str(evidence_id)) if evidence_id is not None else None
        # Evidence-ID association is mandatory. Positional fallback is unsafe:
        # inventory ordering is not a durable lineage contract.
        if not isinstance(descriptor, Mapping):
            continue
        if descriptor.get("mapping_status") != "APPROVED":
            continue
        if not descriptor.get("mapping_fingerprint") or not descriptor.get("mapping_version"):
            continue
        canonical_key = str(descriptor.get("canonical_metric_key") or "").strip().lower()
        semantic = SOURCE_METRIC_SERIES_SEMANTICS.get(canonical_key)
        if not semantic:
            continue
        domain_views = {_token(value) for value in descriptor.get("domain_views", ())}
        if not domain_views.intersection({"TPS", "TRADING"}):
            continue
        claim_types = {_token(value) for value in descriptor.get("claim_types", ())}
        if not claim_type or claim_type not in claim_types:
            continue
        value = _numeric(descriptor.get("source_reported_value"))
        if value is None:
            continue
        period_start, _ = normalize_temporal_value(descriptor.get("period_start"))
        period_end, _ = normalize_temporal_value(descriptor.get("period_end"))
        # An aggregate reported at a date is not automatically a time series.
        # The measurement period, not reported_at or registered_at, defines it.
        if period_start is None or period_end is None or period_end < period_start:
            continue
        frequency = _frequency_token(descriptor.get("granularity"))
        sequence_number = _sequence_number(record)
        if sequence_number is None:
            sequence_number = _sequence_number(descriptor)
        dimension = _token(descriptor.get("quantity_dimension"))
        unit = str(descriptor.get("source_reported_unit") or "").strip().upper() or None
        currency = str(descriptor.get("source_reported_currency") or "").strip().upper() or None
        scope_start, scope_end = _scope_bounds(context)
        in_scope, exclusion = _in_scope(period_start, period_end, period_end, scope_start, scope_end)
        result.append({
            "origin": "SOURCE_REPORTED_METRIC_SERIES",
            "semantic": semantic,
            "canonical_metric_key": canonical_key,
            "value": value,
            "unit": unit,
            "currency": currency,
            "quantity_dimension": dimension,
            "frequency": frequency,
            "sequence_number": sequence_number,
            "series_id_fingerprint": (
                sha256(str(
                    read_temporal_field(record, _SERIES_ID_FIELDS)
                    or descriptor.get("series_id")
                    or descriptor.get("canonical_series_id")
                ).encode("utf-8")).hexdigest()[:16]
                if (
                    read_temporal_field(record, _SERIES_ID_FIELDS)
                    or descriptor.get("series_id")
                    or descriptor.get("canonical_series_id")
                ) is not None else None
            ),
            "period_start": period_start,
            "period_end": period_end,
            "point_time": period_end,
            "reported_at": descriptor.get("reported_at"),
            "scope_fingerprint": _scope_signature(record, descriptor.get("scope")),
            "evidence_id": evidence_id,
            "mapping_fingerprint": descriptor.get("mapping_fingerprint"),
            "mapping_version": descriptor.get("mapping_version"),
            "in_scope": in_scope,
            "scope_exclusion_reason": exclusion,
        })
    return result


def _raw_series_points(context: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    scope_start, scope_end = _scope_bounds(context)
    for record in tuple(getattr(context, "time_series_observations", ()) or ()):
        semantic = _canonical_series_semantic(record)
        if not semantic:
            continue
        temporal = extract_temporal_descriptor(record, fallback_kind="SERIES_POINT")
        observation_time, _ = _first_temporal(record, _OBSERVATION_TIME_FIELDS)
        period_start, _ = _first_temporal(record, _PERIOD_START_FIELDS)
        period_end, _ = _first_temporal(record, _PERIOD_END_FIELDS)
        event_time, _ = _first_temporal(record, _EVENT_TIME_FIELDS)
        point_time = period_end or observation_time or event_time
        in_scope, exclusion = _in_scope(period_start, period_end, point_time, scope_start, scope_end)
        result.append({
            "origin": "APPROVED_MAPPED_RAW_SERIES",
            "semantic": semantic,
            "canonical_metric_key": None,
            "value": _raw_series_value(record),
            "unit": str(read_temporal_field(record, ("observation_unit", "unit", "measurement_unit", "value_unit")) or "").strip().upper() or None,
            "currency": str(read_temporal_field(record, ("currency", "reporting_currency", "source_native_currency")) or "").strip().upper() or None,
            "quantity_dimension": _token(read_temporal_field(record, ("quantity_dimension", "dimension"))),
            "frequency": _frequency_token(temporal.get("frequency")),
            "period_start": period_start,
            "period_end": period_end,
            "point_time": point_time,
            "sequence_number": temporal.get("sequence_number"),
            "scope_fingerprint": _scope_signature(record),
            "series_id_fingerprint": temporal.get("series_id_fingerprint"),
            "evidence_id": _record_id(record),
            "mapping_fingerprint": _mapping_descriptor(record).get("mapping_fingerprint"),
            "in_scope": in_scope,
            "scope_exclusion_reason": exclusion,
            "temporal_quality": temporal.get("coordinate_quality"),
        })
    return result


def _series_group_key(point: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        point.get("origin"),
        point.get("semantic"),
        point.get("canonical_metric_key"),
        point.get("scope_fingerprint"),
        point.get("unit"),
        point.get("currency"),
        point.get("frequency"),
        point.get("quantity_dimension"),
        point.get("series_id_fingerprint"),
    )


def _sample_std(values: Sequence[float]) -> float | None:
    return stdev(values) if len(values) >= 2 else None


def _equity_series_analytics(values: Sequence[float]) -> dict[str, Any]:
    returns: list[float] = []
    invalid_return_intervals = 0
    for previous, current in zip(values, values[1:]):
        # A percentage return is not well-defined from a zero or negative
        # prior equity base. Preserve the observations and drawdown amount, but
        # do not silently omit that interval from a cumulative return.
        if previous <= 0:
            invalid_return_intervals += 1
            continue
        returns.append((current - previous) / previous)
    peak: float | None = None
    max_drawdown_amount = 0.0
    max_drawdown_ratio: float | None = None
    for value in values:
        peak = value if peak is None else max(peak, value)
        drawdown = peak - value
        max_drawdown_amount = max(max_drawdown_amount, drawdown)
        if peak not in (None, 0):
            ratio = drawdown / abs(peak)
            max_drawdown_ratio = ratio if max_drawdown_ratio is None else max(max_drawdown_ratio, ratio)
    cumulative_return = None
    if len(returns) >= 1 and invalid_return_intervals == 0:
        cumulative = 1.0
        for item in returns:
            cumulative *= 1.0 + item
        cumulative_return = cumulative - 1.0
    return {
        "periodic_returns": returns if invalid_return_intervals == 0 else None,
        "invalid_return_interval_count": invalid_return_intervals,
        "observed_equity_values": list(values),
        "cumulative_return": cumulative_return,
        "max_drawdown_amount": max_drawdown_amount,
        "max_drawdown_ratio": max_drawdown_ratio,
        "non_annualized_return_volatility": _sample_std(returns),
    }


def _return_series_analytics(values: Sequence[float]) -> dict[str, Any]:
    if any(value <= -1.0 for value in values):
        return {"calculation_state": "INVALID_RETURN_BELOW_NEGATIVE_100_PERCENT"}
    cumulative = 1.0
    wealth = 1.0
    peak = 1.0
    max_drawdown = 0.0
    for value in values:
        cumulative *= 1.0 + value
        wealth *= 1.0 + value
        peak = max(peak, wealth)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - wealth) / peak)
    return {
        "cumulative_return": cumulative - 1.0,
        "observed_returns": list(values),
        "mean_period_return": mean(values) if values else None,
        "non_annualized_return_volatility": _sample_std(values),
        "max_drawdown_ratio": max_drawdown,
    }


def _price_series_analytics(values: Sequence[float]) -> dict[str, Any]:
    returns: list[float] = []
    invalid_return_intervals = 0
    for previous, current in zip(values, values[1:]):
        if previous <= 0:
            invalid_return_intervals += 1
            continue
        returns.append((current - previous) / previous)
    return {
        "cumulative_price_change": (values[-1] / values[0] - 1.0) if len(values) >= 2 and values[0] > 0 else None,
        "non_annualized_price_return_volatility": _sample_std(returns) if invalid_return_intervals == 0 else None,
        "invalid_return_interval_count": invalid_return_intervals,
    }


def _exposure_series_analytics(values: Sequence[float]) -> dict[str, Any]:
    return {
        "latest_exposure": values[-1] if values else None,
        "minimum_exposure": min(values) if values else None,
        "maximum_exposure": max(values) if values else None,
        "mean_exposure": mean(values) if values else None,
        "peak_to_trough_range": (max(values) - min(values)) if values else None,
        "non_annualized_exposure_volatility": _sample_std(values),
    }


def _analyze_series_group(points: Sequence[Mapping[str, Any]], *, scope_start: datetime | None, scope_end: datetime | None) -> dict[str, Any]:
    ordered = sorted(points, key=lambda item: item.get("point_time") or datetime.min.replace(tzinfo=timezone.utc))
    in_scope = []
    exclusions: dict[str, int] = defaultdict(int)
    for point in ordered:
        start = point.get("period_start")
        end = point.get("period_end")
        when = point.get("point_time")
        if point.get("in_scope") is False:
            exclusions[str(point.get("scope_exclusion_reason") or "OUTSIDE_SCOPE")] += 1
            continue
        if scope_start is not None or scope_end is not None:
            allowed, reason = _in_scope(start, end, when, scope_start, scope_end)
            if not allowed:
                exclusions[str(reason or "OUTSIDE_SCOPE")] += 1
                continue
        in_scope.append(point)

    missing_time = sum(1 for point in in_scope if point.get("point_time") is None)
    if missing_time:
        state = "TEMPORAL_COORDINATE_INCOMPLETE"
    elif len(in_scope) >= 2 and points and points[0].get("scope_fingerprint") == "SCOPE_NOT_IDENTIFIED":
        state = "SERIES_SCOPE_NOT_ESTABLISHED"
    else:
        state = "READY_FOR_SERIES_ANALYSIS" if len(in_scope) >= 2 else "SINGLE_OBSERVATION"

    # Detect duplicate timestamps before calculating. A unique explicit
    # sequence may disambiguate multiple observations at the same timestamp.
    # Without that sequence, identical duplicates are collapsed; conflicting
    # values fail closed rather than inheriting Registry arrival order.
    deduplicated: list[Mapping[str, Any]] = []
    by_time: dict[datetime, list[Mapping[str, Any]]] = defaultdict(list)
    identical_duplicates = 0
    conflicting_duplicates = 0
    sequence_resolved_duplicate_timestamps = 0
    for point in in_scope:
        point_time = point.get("point_time")
        if point_time is None:
            continue
        by_time[point_time].append(point)

    for point_time in sorted(by_time):
        bucket = by_time[point_time]
        if len(bucket) == 1:
            deduplicated.extend(bucket)
            continue
        sequences = [point.get("sequence_number") for point in bucket]
        has_unique_sequences = (
            all(value is not None for value in sequences)
            and len({int(value) for value in sequences}) == len(bucket)
        )
        if has_unique_sequences:
            deduplicated.extend(sorted(bucket, key=lambda item: int(item["sequence_number"])))
            sequence_resolved_duplicate_timestamps += 1
            continue
        first_value = bucket[0].get("value")
        if all(point.get("value") == first_value for point in bucket[1:]):
            deduplicated.append(bucket[0])
            identical_duplicates += len(bucket) - 1
        else:
            conflicting_duplicates += 1
            # Keep no arbitrary representative for a conflicting timestamp.
    if conflicting_duplicates:
        state = "CONFLICTING_DUPLICATE_TIMESTAMP"
    elif state == "READY_FOR_SERIES_ANALYSIS" and len(deduplicated) >= 2 and not missing_time:
        # Duplicate collapse may restore a valid series only when the original
        # scope and temporal prerequisites were already satisfied. It must not
        # override SERIES_SCOPE_NOT_ESTABLISHED or another fail-closed state.
        state = "READY_FOR_SERIES_ANALYSIS"

    # Period observations must not overlap. Overlap is not resolved by sorting
    # or silently choosing a preferred source record.
    period_points = [point for point in deduplicated if point.get("period_start") is not None and point.get("period_end") is not None]
    period_overlap_count = 0
    period_gap_count = 0
    previous_end = None
    for point in sorted(period_points, key=lambda item: item["period_start"]):
        if previous_end is not None and point["period_start"] < previous_end:
            period_overlap_count += 1
        elif previous_end is not None and point["period_start"] > previous_end:
            # A gap is reported as a temporal discontinuity. We do not infer
            # the expected number of missing observations from a frequency
            # label because calendars, trading sessions and period conventions
            # differ across institutions.
            period_gap_count += 1
        previous_end = max(previous_end, point["period_end"]) if previous_end is not None else point["period_end"]
    if period_overlap_count:
        state = "OVERLAPPING_MEASUREMENT_PERIODS"

    values = [point.get("value") for point in deduplicated]
    if any(value is None for value in values):
        state = "NON_NUMERIC_OR_MISSING_VALUE"
    numeric_values = [float(value) for value in values if value is not None]
    semantic = points[0].get("semantic") if points else None
    dimension = points[0].get("quantity_dimension") if points else None
    calculation: dict[str, Any] | None = None

    if state == "READY_FOR_SERIES_ANALYSIS" and len(numeric_values) >= 2:
        if semantic == "EQUITY":
            unit_token = _token(points[0].get("unit")) if points else ""
            currency_token = _token(points[0].get("currency")) if points else ""
            explicit_currency = bool(currency_token) or bool(re.fullmatch(r"[A-Z]{3}", unit_token))
            dimension_is_monetary = dimension in {"MONETARY", "CURRENCY_AMOUNT", "AMOUNT"}
            if not dimension_is_monetary or not explicit_currency:
                state = "EQUITY_CURRENCY_OR_DIMENSION_NOT_ESTABLISHED"
            else:
                calculation = _equity_series_analytics(numeric_values)
        elif semantic == "RETURN":
            unit = _token(points[0].get("unit")) if points else ""
            if dimension not in {"RATIO", "PERCENT"} and unit not in {"RATIO", "PERCENT", "PCT", "DECIMAL_RETURN"}:
                state = "RETURN_QUANTITY_DIMENSION_NOT_ESTABLISHED"
            else:
                percent_basis = dimension == "PERCENT" or unit in {"PERCENT", "PCT"}
                normalized = [value / 100.0 for value in numeric_values] if percent_basis else numeric_values
                calculation = _return_series_analytics(normalized)
        elif semantic == "PRICE":
            unit = _token(points[0].get("unit")) if points else ""
            if dimension not in {"PRICE"} and "PRICE" not in unit and "_PER_" not in unit:
                state = "PRICE_QUANTITY_DIMENSION_NOT_ESTABLISHED"
            else:
                calculation = _price_series_analytics(numeric_values)
        elif semantic == "EXPOSURE":
            unit_token = _token(points[0].get("unit")) if points else ""
            currency_token = _token(points[0].get("currency")) if points else ""
            if dimension in {"MONETARY", "CURRENCY_AMOUNT", "AMOUNT"}:
                if not currency_token and not re.fullmatch(r"[A-Z]{3}", unit_token):
                    state = "EXPOSURE_CURRENCY_NOT_ESTABLISHED"
                else:
                    calculation = _exposure_series_analytics(numeric_values)
            elif dimension in {"RATIO", "PERCENT", "RATE"} or unit_token in {"RATIO", "PERCENT", "PCT", "DECIMAL"}:
                calculation = _exposure_series_analytics(numeric_values)
            else:
                state = "EXPOSURE_QUANTITY_DIMENSION_NOT_ESTABLISHED"

    if exclusions and state == "READY_FOR_SERIES_ANALYSIS":
        state = "PARTIAL_SCOPE_COVERAGE"

    coordinates = [point.get("point_time") for point in deduplicated if point.get("point_time") is not None]
    interval_seconds = [
        (right - left).total_seconds()
        for left, right in zip(coordinates, coordinates[1:])
        if right > left
    ]
    explicit_sequences = sorted(
        int(point["sequence_number"])
        for point in deduplicated
        if point.get("sequence_number") is not None
    )
    sequence_gap_count = sum(
        max(0, right - left - 1)
        for left, right in zip(explicit_sequences, explicit_sequences[1:])
    )
    return {
        "canonical_semantic": semantic,
        "origin": points[0].get("origin") if points else None,
        "canonical_metric_key": points[0].get("canonical_metric_key") if points else None,
        "series_scope_fingerprint": points[0].get("scope_fingerprint") if points else None,
        "unit": points[0].get("unit") if points else None,
        "currency": points[0].get("currency") if points else None,
        "quantity_dimension": dimension,
        "frequency": points[0].get("frequency") if points else None,
        "input_observation_count": len(points),
        "in_scope_observation_count": len(in_scope),
        "unique_observation_count": len(deduplicated),
        "timestamped_observation_count": len(coordinates),
        "missing_timestamp_count": missing_time,
        "identical_duplicate_count": identical_duplicates,
        "conflicting_duplicate_count": conflicting_duplicates,
        "sequence_resolved_duplicate_timestamp_count": sequence_resolved_duplicate_timestamps,
        "overlapping_period_count": period_overlap_count,
        "period_discontinuity_count": period_gap_count,
        "sequence_gap_count": sequence_gap_count,
        "observation_interval_seconds": {
            "minimum": min(interval_seconds) if interval_seconds else None,
            "median": sorted(interval_seconds)[len(interval_seconds) // 2] if interval_seconds else None,
            "maximum": max(interval_seconds) if interval_seconds else None,
        },
        "scope_exclusions": dict(sorted(exclusions.items())),
        "period_start": min((point["period_start"] for point in deduplicated if point.get("period_start") is not None), default=None).isoformat() if any(point.get("period_start") is not None for point in deduplicated) else None,
        "period_end": max((point["period_end"] for point in deduplicated if point.get("period_end") is not None), default=None).isoformat() if any(point.get("period_end") is not None for point in deduplicated) else None,
        "observation_start": min(coordinates).isoformat() if coordinates else None,
        "observation_end": max(coordinates).isoformat() if coordinates else None,
        "state": state,
        "calculation_method": "NON_ANNUALIZED_CANONICAL_SERIES_DERIVATION" if calculation is not None else None,
        "result_ownership": (
            "TPS_CALCULATED_FROM_SOURCE_REPORTED_SERIES"
            if calculation is not None and points and points[0].get("origin") == "SOURCE_REPORTED_METRIC_SERIES"
            else "TPS_CALCULATED_FROM_APPROVED_RAW_SERIES"
            if calculation is not None
            else None
        ),
        "calculated_outputs": calculation,
        "latest_observation_value": deduplicated[-1].get("value") if deduplicated else None,
        "latest_observation_time": coordinates[-1].isoformat() if coordinates else None,
        "first_observation_value": deduplicated[0].get("value") if deduplicated else None,
        "first_observation_time": coordinates[0].isoformat() if coordinates else None,
        "source_evidence_ids": sorted({str(point.get("evidence_id")) for point in points if point.get("evidence_id") is not None}),
        "policy": "CANONICAL_SEMANTIC_ONLY; NO_NATIVE_NAME_INFERENCE; NO_INTERPOLATION; NO_CONFLICT_AUTO_RESOLUTION",
    }


def analyze_temporal_evidence(context: Any) -> dict[str, Any]:
    """Summarize temporal evidence and compute only explicitly supported series.

    Series analytics are separate from the headline trade-performance metrics.
    Source-reported series retain their origin and mapping lineage; they are not
    relabelled as raw evidence or as independently verified facts.
    """
    object_counts: dict[str, int] = {}
    temporal_counts: dict[str, int] = defaultdict(int)
    timestamp_quality_counts: dict[str, int] = defaultdict(int)
    temporal_bounds: list[datetime] = []
    total_collection_views = 0
    unique_evidence_ids: set[str] = set()
    anonymous_evidence_objects = 0

    for collection_name, _fallback_kind in _COLLECTIONS:
        records = tuple(getattr(context, collection_name, ()) or ())
        object_counts[collection_name] = len(records)
        total_collection_views += len(records)
        for record in records:
            evidence_id = _record_id(record)
            if evidence_id is None:
                anonymous_evidence_objects += 1
            else:
                unique_evidence_ids.add(evidence_id)
            descriptor = extract_temporal_descriptor(record, fallback_kind=_fallback_kind)
            temporal_counts[descriptor["temporal_kind"]] += 1
            for quality in descriptor["timestamp_quality"]:
                timestamp_quality_counts[quality] += 1
            coordinate = descriptor.get("coordinate")
            if coordinate:
                parsed, _ = normalize_temporal_value(coordinate)
                if parsed is not None:
                    temporal_bounds.append(parsed)

    scope_start, scope_end = _scope_bounds(context)
    raw_points = _raw_series_points(context)
    source_metric_points = _metric_series_points(context)
    grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for point in (*raw_points, *source_metric_points):
        grouped[_series_group_key(point)].append(point)

    series = [
        _analyze_series_group(points, scope_start=scope_start, scope_end=scope_end)
        for _key, points in sorted(grouped.items(), key=lambda item: tuple(str(value) for value in item[0]))
    ]

    supported_series_count = sum(1 for item in series if item.get("calculated_outputs") is not None)
    return {
        "version": TEMPORAL_INTERPRETATION_VERSION,
        "scope": {
            "period_start": scope_start.isoformat() if scope_start else None,
            "period_end": scope_end.isoformat() if scope_end else None,
            "claim_type": _token(getattr(context.scope, "metadata", {}).get("claim_type")) if isinstance(getattr(context.scope, "metadata", {}), Mapping) else None,
        },
        "summary": {
            # One persisted source object may appear in both its original IEC
            # collection and a projected TPS semantic collection. Count it once
            # as an evidence object while exposing collection views separately.
            "evidence_object_count": len(unique_evidence_ids) + anonymous_evidence_objects,
            "unique_evidence_id_count": len(unique_evidence_ids),
            "anonymous_evidence_object_count": anonymous_evidence_objects,
            "projected_collection_view_count": total_collection_views,
            "collection_counts": dict(sorted(object_counts.items())),
            "temporal_kind_counts": dict(sorted(temporal_counts.items())),
            "timestamp_quality_counts": dict(sorted(timestamp_quality_counts.items())),
            "temporal_coverage_start": min(temporal_bounds).isoformat() if temporal_bounds else None,
            "temporal_coverage_end": max(temporal_bounds).isoformat() if temporal_bounds else None,
            "mapped_raw_series_point_count": len(raw_points),
            "approved_source_metric_series_point_count": len(source_metric_points),
            "interpreted_series_count": len(series),
            "series_with_calculated_outputs": supported_series_count,
        },
        "series": series,
        "limitations": [
            "Source-reported aggregate metrics are not converted into raw trades or executions.",
            "A source-reported metric enters a series only when its server-approved mapping supplies a canonical_metric_key recognized by TPS, a mapping version and fingerprint, explicit TPS/TRADING applicability, an evidence-ID match and explicit measurement periods.",
            "Ambiguous frequency tokens (for example M/1M) are retained as ambiguous rather than guessed to mean month or minute.",
            "Series-derived results calculated from source-reported observations remain explicitly source-derived and are not evidence of independent reconstruction from raw transactions.",
            "Temporal discontinuities are reported; expected sampling intervals are not invented from a frequency label.",
            "Multiple observations are not pooled into one series unless a stable account, portfolio, fund, entity, instrument, strategy, mandate or series identifier establishes common scope.",
            "All series calculations are non-annualized. Frequency is retained for interpretation; annualization and risk-free-rate adjustments are not inferred.",
            "Missing timestamps, conflicting duplicate timestamps, overlapping periods, incompatible dimensions or out-of-scope periods prevent series calculation.",
            "No interpolation, synthetic observations, or provider-native-name inference is performed.",
        ],
    }
