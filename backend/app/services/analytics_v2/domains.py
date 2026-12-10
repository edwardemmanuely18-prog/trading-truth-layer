from __future__ import annotations

from collections import defaultdict
import math
from dataclasses import replace
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from .analytics_context import AnalyticsContext
from .models import AnalyticsOutput, AnalyticsOutputState


def _read(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, Mapping):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _number(obj: Any, *names: str) -> float | None:
    """
    Resolve an explicitly supplied numeric semantic field.

    Registry records may expose a value:
      * at the record root;
      * in a canonical typed section;
      * in metadata/custom fields;
      * in a nested canonical payload;
      * or through an explicitly named camelCase/terminal alias.

    Only the requested semantic field names are considered. No value is
    derived from balance, equity, free margin, or another unrelated metric.
    """
    aliases: list[str] = list(names)

    alias_map = {
        "buying_power": (
            "buyingPower",
            "availableBuyingPower",
        ),
        "available_buying_power": (
            "availableBuyingPower",
        ),
        "used_margin": (
            "marginUsed",
            "usedMargin",
        ),
        "margin_used": (
            "marginUsed",
            "usedMargin",
        ),
        "free_margin": (
            "freeMargin",
        ),
        "margin_level": (
            "marginLevel",
        ),
    }

    for name in names:
        aliases.extend(
            alias_map.get(name, ())
        )

    def scalar(value: Any) -> float | None:
        if value is None:
            return None

        if isinstance(value, Mapping):
            for wrapper in (
                "value",
                "amount",
                "numeric_value",
                "number",
            ):
                if wrapper in value:
                    resolved = scalar(value[wrapper])
                    if resolved is not None:
                        return resolved
            return None

        if isinstance(value, (list, tuple, set)):
            # A collection is not itself a scalar metric. Individual records
            # are traversed by the caller; do not silently sum/average here.
            return None

        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    direct = _read(
        obj,
        *aliases,
    )
    resolved = scalar(direct)
    if resolved is not None:
        return resolved

    containers = (
        "financial",
        "position",
        "instrument",
        "execution",
        "timing",
        "provider",
        "identity",
        "account",
        "risk",
        "metadata",
        "custom_fields",
        "canonical_payload",
        "provenance_payload",
    )

    seen: set[int] = set()
    stack: list[tuple[Any, int]] = []

    for container_name in containers:
        container = _read(
            obj,
            container_name,
            default=None,
        )
        if container is not None:
            stack.append((container, 0))

    while stack:
        current, depth = stack.pop()
        if id(current) in seen or depth > 5:
            continue
        seen.add(id(current))

        if isinstance(current, Mapping):
            for name in aliases:
                if name not in current:
                    continue
                resolved = scalar(current.get(name))
                if resolved is not None:
                    return resolved

            for child in current.values():
                if isinstance(child, Mapping):
                    stack.append((child, depth + 1))
                elif isinstance(child, (list, tuple, set)):
                    for item in child:
                        if isinstance(item, Mapping):
                            stack.append((item, depth + 1))

        elif isinstance(current, (list, tuple, set)):
            for child in current:
                if isinstance(child, Mapping):
                    stack.append((child, depth + 1))

    return None


def _text(obj: Any, *names: str) -> str | None:
    value = _read(obj, *names)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _values(objects: Iterable[Any], *names: str) -> list[float]:
    return [
        value
        for obj in objects
        if (value := _number(obj, *names)) is not None
    ]


def _computed(
    key: str,
    value: Any,
    *,
    domain: str,
    methodology: str,
    required_inputs: tuple[str, ...],
    source_evidence: tuple[str, ...],
    limitations: tuple[str, ...] = (),
    metadata: Mapping[str, Any] | None = None,
) -> AnalyticsOutput:
    return AnalyticsOutput(
        key=key,
        value=value,
        state=AnalyticsOutputState.COMPUTED,
        domain=domain,
        methodology=methodology,
        required_inputs=required_inputs,
        source_evidence=source_evidence,
        limitations=limitations,
        metadata=dict(metadata or {}),
    )


def _unavailable(
    key: str,
    *,
    domain: str,
    reason: str,
    required_inputs: tuple[str, ...],
) -> AnalyticsOutput:
    return AnalyticsOutput(
        key=key,
        value=None,
        state=AnalyticsOutputState.UNAVAILABLE,
        domain=domain,
        methodology="UNAVAILABLE",
        required_inputs=required_inputs,
        limitations=(reason,),
    )


def _insufficient(
    key: str,
    *,
    domain: str,
    reason: str,
    required_inputs: tuple[str, ...],
    source_evidence: tuple[str, ...] = (),
) -> AnalyticsOutput:
    return AnalyticsOutput(
        key=key,
        value=None,
        state=AnalyticsOutputState.INSUFFICIENT,
        domain=domain,
        methodology="INSUFFICIENT",
        required_inputs=required_inputs,
        source_evidence=source_evidence,
        limitations=(reason,),
    )


def _position_contract_size(
    position: Any,
    symbols: Iterable[Any],
) -> float | None:
    explicit = _number(
        position,
        "contract_size",
        "contract_multiplier",
    )
    if explicit is not None and explicit > 0:
        return explicit

    position_symbol = _text(
        position,
        "symbol",
        "instrument_symbol",
        "ticker",
    )
    if not position_symbol:
        return None

    for symbol in symbols:
        symbol_name = _text(
            symbol,
            "symbol",
            "instrument_symbol",
            "ticker",
        )
        if (
            symbol_name
            and symbol_name.upper() == position_symbol.upper()
        ):
            contract_size = _number(
                symbol,
                "contract_size",
                "contract_multiplier",
            )
            if contract_size is not None and contract_size > 0:
                return contract_size

    return None


def _position_exposure_values(
    positions: Iterable[Any],
    symbols: Iterable[Any],
) -> list[float]:
    """Resolve explicit position exposure values without inventing contract size."""
    values: list[float] = []
    for position in positions:
        value = _position_exposure_value(position, symbols)
        if value is not None:
            values.append(value)
    return values


def _buying_power_values(
    context: AnalyticsContext,
) -> tuple[list[float], tuple[str, ...]]:
    """
    Resolve explicit buying-power observations from the synchronized
    claim-scoped evidence universe.

    Preferred source is the canonical BUYING_POWER evidence class. Some
    canonical financial records (notably BalanceEvidence) also carry an
    explicit buying_power field. That field is the same semantic fact and may
    therefore be consumed by DAS when the dedicated BUYING_POWER projection
    does not expose a numeric value.

    This function never derives buying power from balance, equity, margin, or
    another quantity.
    """
    values = _values(
        context.get("buying_power"),
        "buying_power",
        "available_buying_power",
    )
    if values:
        return values, ("buying_power",)

    balance_values = _values(
        context.get("balances"),
        "buying_power",
        "available_buying_power",
    )
    if balance_values:
        return balance_values, ("balances.buying_power",)

    return [], ()

def _reporting_currency(context: AnalyticsContext) -> str | None:
    candidates = (
        context.metadata.get("reporting_currency"),
        (context.metadata.get("currency_normalization") or {}).get("reporting_currency")
        if isinstance(context.metadata.get("currency_normalization"), Mapping)
        else None,
    )
    for candidate in candidates:
        if candidate:
            return str(candidate).strip().upper()
    return None


def _measurement(
    context: AnalyticsContext,
    unit: str,
    display_unit: str,
    *,
    currency: bool = False,
    evidence_basis: tuple[str, ...] = (),
) -> Mapping[str, Any]:
    result: dict[str, Any] = {
        "unit": unit,
        "display_unit": display_unit,
        "evidence_basis": list(evidence_basis),
    }
    if currency:
        reporting_currency = _reporting_currency(context)
        result["currency"] = reporting_currency
        result["currency_source"] = "reporting_currency" if reporting_currency else None
    return result


def _explicit_sum(objects: Iterable[Any], *names: str) -> float | None:
    values = _values(objects, *names)
    return sum(values) if values else None


def _coerce_datetime(value: Any) -> datetime | None:
    """Normalize canonical scope/observation timestamps to datetime."""
    if value is None:
        return None

    if isinstance(value, datetime):
        return value

    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None

        try:
            return datetime.fromisoformat(
                text.replace("Z", "+00:00")
            )
        except ValueError:
            return None

    return None


def _average_position_duration(
    positions: Iterable[Any],
    *,
    end: Any,
) -> float | None:
    durations: list[float] = []

    end_cmp = _coerce_datetime(end)
    if end_cmp is None:
        return None

    for position in positions:
        opened = _read(
            position,
            "open_time",
            "opened_at",
            "position_open_time",
            "timestamp_open",
        )

        opened_cmp = _coerce_datetime(opened)
        if opened_cmp is None:
            continue

        comparison_end = end_cmp

        # Normalize naive/aware timestamps before subtraction.
        if (
            opened_cmp.tzinfo is None
            and comparison_end.tzinfo is not None
        ):
            opened_cmp = opened_cmp.replace(
                tzinfo=comparison_end.tzinfo
            )
        elif (
            opened_cmp.tzinfo is not None
            and comparison_end.tzinfo is None
        ):
            comparison_end = comparison_end.replace(
                tzinfo=opened_cmp.tzinfo
            )

        delta = (
            comparison_end - opened_cmp
        ).total_seconds()

        if delta >= 0:
            durations.append(delta)

    return (
        sum(durations) / len(durations)
        if durations
        else None
    )


def _fraction_valid_price_records(prices: Iterable[Any]) -> float | None:
    records = list(prices)
    if not records:
        return None
    valid = 0
    for record in records:
        value = _number(record, "price", "close", "last_price", "market_price", "mid")
        if value is not None and value > 0:
            valid += 1
    return valid / len(records)


def _average_spread(quotes: Iterable[Any]) -> tuple[float | None, float | None]:
    spreads: list[float] = []
    valid = 0
    total = 0
    for quote in quotes:
        total += 1
        bid = _number(quote, "bid", "bid_price")
        ask = _number(quote, "ask", "ask_price")
        if bid is None or ask is None or ask < bid:
            continue
        valid += 1
        spreads.append(ask - bid)
    return (sum(spreads) / len(spreads) if spreads else None, valid / total if total else None)



def _observation_timestamp(obj: Any) -> datetime | None:
    """Resolve an explicit observation timestamp without using event/open times."""
    return _coerce_datetime(
        _read(
            obj,
            "timestamp",
            "position_timestamp",
            "observation_timestamp",
            "observed_at",
            "as_of",
            "as_of_datetime",
            "captured_at",
            "effective_at",
            "updated_at",
            "recorded_at",
            "date",
            "time",
        )
    )


def _datetime_order_key(value: datetime) -> float:
    """Create a comparable ordering key for naive and timezone-aware datetimes."""
    if value.tzinfo is None:
        # Naive timestamps are retained as supplied; UTC is used only as a
        # deterministic ordering convention when records mix aware/naive values.
        return value.replace(tzinfo=timezone.utc).timestamp()
    return value.timestamp()


def _timestamped_values(
    objects: Iterable[Any],
    *field_names: str,
) -> list[tuple[datetime, float]]:
    rows: list[tuple[datetime, float]] = []
    for obj in objects:
        timestamp = _observation_timestamp(obj)
        value = _number(obj, *field_names)
        if timestamp is not None and value is not None:
            rows.append((timestamp, value))
    rows.sort(key=lambda item: _datetime_order_key(item[0]))
    return rows


def _latest_value_with_timestamp(
    objects: Iterable[Any],
    *field_names: str,
) -> tuple[float | None, datetime | None, str]:
    """Return the latest explicit value, preferring record timestamps.

    When no timestamp exists on the numeric observations, collection order is
    retained as a compatibility fallback and the method string exposes that
    limitation rather than pretending chronological ordering was established.
    """
    timestamped = _timestamped_values(objects, *field_names)
    if timestamped:
        timestamp, value = timestamped[-1]
        return value, timestamp, "latest timestamped observation"

    fallback: float | None = None
    for obj in objects:
        value = _number(obj, *field_names)
        if value is not None:
            fallback = value
    if fallback is not None:
        return fallback, None, "latest collection-order observation; source timestamps absent"
    return None, None, "no numeric observation"


def _latest_capital_observation(
    equities: Iterable[Any],
    balances: Iterable[Any],
) -> tuple[float | None, datetime | None, str, str]:
    """Select the latest explicit equity/balance capital observation.

    Equity has priority only when equity and balance observations share the same
    timestamp. No interpolation or synthetic capital reconstruction occurs.
    """
    candidates: list[tuple[datetime | None, float, str, int]] = []

    for obj in equities:
        value = _number(obj, "equity", "equity_value", "account_equity", "value", "market_value")
        if value is None:
            continue
        candidates.append((_observation_timestamp(obj), value, "equity", 2))

    for obj in balances:
        value = _number(obj, "balance", "ledger_balance", "available_balance")
        if value is None:
            continue
        candidates.append((_observation_timestamp(obj), value, "balance", 1))

    if not candidates:
        return None, None, "", "no capital observation"

    timestamped = [item for item in candidates if item[0] is not None]
    if timestamped:
        timestamped.sort(key=lambda item: (_datetime_order_key(item[0]), item[3]))
        timestamp, value, source, _ = timestamped[-1]
        return value, timestamp, source, "latest timestamped capital observation"

    # Compatibility fallback when no source timestamps exist anywhere.
    equity_candidates = [item for item in candidates if item[2] == "equity"]
    if equity_candidates:
        return equity_candidates[-1][1], None, "equity", "latest collection-order equity observation; source timestamps absent"
    return candidates[-1][1], None, candidates[-1][2], "latest collection-order capital observation; source timestamps absent"


def _series_objects(
    rows: Iterable[tuple[datetime, float]],
    *,
    value_key: str = "value",
) -> tuple[Mapping[str, Any], ...]:
    ordered = sorted(rows, key=lambda item: _datetime_order_key(item[0]))
    return tuple(
        {
            "timestamp": timestamp.isoformat(),
            value_key: value,
            "value": value,
        }
        for timestamp, value in ordered
    )


def _merge_timestamped_series(
    equities: Iterable[Any],
    balances: Iterable[Any],
) -> list[tuple[datetime, float, str]]:
    """Merge explicit equity/balance observations; equity wins on equal timestamps."""
    rows: list[tuple[datetime, float, str, int]] = []
    for obj in equities:
        timestamp = _observation_timestamp(obj)
        value = _number(obj, "equity", "equity_value", "account_equity", "value", "market_value")
        if timestamp is not None and value is not None:
            rows.append((timestamp, value, "equity", 2))
    for obj in balances:
        timestamp = _observation_timestamp(obj)
        value = _number(obj, "balance", "ledger_balance", "available_balance")
        if timestamp is not None and value is not None:
            rows.append((timestamp, value, "balance", 1))

    grouped: dict[datetime, tuple[float, str, int]] = {}
    for timestamp, value, source, priority in rows:
        existing = grouped.get(timestamp)
        if existing is None or priority >= existing[2]:
            grouped[timestamp] = (value, source, priority)

    return sorted(
        ((timestamp, value, source) for timestamp, (value, source, _) in grouped.items()),
        key=lambda item: _datetime_order_key(item[0]),
    )


def _asof_value(rows: list[tuple[datetime, float]], at: datetime) -> float | None:
    """Return the last-known-at-or-before value; never interpolate."""
    if not rows:
        return None
    candidate: float | None = None
    for timestamp, value in rows:
        if _datetime_order_key(timestamp) <= _datetime_order_key(at):
            candidate = value
        else:
            break
    return candidate


def _ratio_series(
    numerator_rows: list[tuple[datetime, float]],
    denominator_rows: list[tuple[datetime, float]],
) -> list[tuple[datetime, float]]:
    result: list[tuple[datetime, float]] = []
    for timestamp, numerator in numerator_rows:
        denominator = _asof_value(denominator_rows, timestamp)
        if denominator is None or denominator == 0:
            continue
        result.append((timestamp, numerator / abs(denominator)))
    return result


def _difference_series(
    left_rows: list[tuple[datetime, float]],
    right_rows: list[tuple[datetime, float]],
) -> list[tuple[datetime, float]]:
    result: list[tuple[datetime, float]] = []
    for timestamp, left in left_rows:
        right = _asof_value(right_rows, timestamp)
        if right is None:
            continue
        result.append((timestamp, left - right))
    return result


def _position_observation_rows(
    positions: Iterable[Any],
    symbols: Iterable[Any],
) -> list[tuple[datetime, str | None, float]]:
    rows: list[tuple[datetime, str | None, float]] = []
    for position in positions:
        timestamp = _observation_timestamp(position)
        exposure = _position_exposure_value(position, symbols)
        if timestamp is None or exposure is None:
            continue
        symbol = _text(position, "symbol", "instrument_symbol", "ticker", "instrument")
        rows.append((timestamp, symbol, exposure))
    rows.sort(key=lambda item: _datetime_order_key(item[0]))
    return rows


def _aggregate_position_time_series(
    rows: Iterable[tuple[datetime, str | None, float]],
) -> list[tuple[datetime, float, float, dict[str, float]]]:
    snapshots: dict[datetime, list[tuple[str | None, float]]] = defaultdict(list)
    for timestamp, symbol, exposure in rows:
        snapshots[timestamp].append((symbol, exposure))

    result: list[tuple[datetime, float, float, dict[str, float]]] = []
    for timestamp in sorted(snapshots, key=_datetime_order_key):
        entries = snapshots[timestamp]
        gross = sum(abs(value) for _, value in entries)
        net = sum(value for _, value in entries)
        by_symbol: dict[str, float] = defaultdict(float)
        for symbol, value in entries:
            if symbol:
                by_symbol[symbol] += value
        result.append((timestamp, gross, net, dict(by_symbol)))
    return result


def _position_latest_snapshot(
    rows: Iterable[tuple[datetime, str | None, float]],
) -> tuple[datetime | None, list[tuple[str | None, float]]]:
    rows = list(rows)
    if not rows:
        return None, []
    latest = max((row[0] for row in rows), key=_datetime_order_key)
    return latest, [(symbol, exposure) for timestamp, symbol, exposure in rows if timestamp == latest]


def _drawdown_series(
    equity_rows: list[tuple[datetime, float]],
) -> tuple[list[tuple[datetime, float]], float | None, float | None, float | None, float | None]:
    if not equity_rows:
        return [], None, None, None, None

    ordered = sorted(equity_rows, key=lambda item: _datetime_order_key(item[0]))
    running_peak: float | None = None
    running_peak_time: datetime | None = None
    trough_drawdown: float | None = None
    drawdown_points: list[tuple[datetime, float]] = []
    drawdown_durations: list[float] = []
    recovery_durations: list[float] = []
    trough_time: datetime | None = None
    drawdown_started = False
    previous_drawdown: float | None = None
    velocities: list[float] = []

    for timestamp, equity in ordered:
        if running_peak is None or equity > running_peak:
            if drawdown_started and trough_time is not None:
                recovery_durations.append(
                    max(0.0, _datetime_order_key(timestamp) - _datetime_order_key(trough_time))
                )
            running_peak = equity
            running_peak_time = timestamp
            trough_time = None
            drawdown_started = False

        if running_peak is None or running_peak == 0:
            drawdown = 0.0
        else:
            drawdown = (equity - running_peak) / abs(running_peak)

        drawdown_points.append((timestamp, drawdown))

        if drawdown < 0:
            if not drawdown_started:
                drawdown_started = True
            trough_time = timestamp
            if running_peak_time is not None:
                drawdown_durations.append(
                    max(0.0, _datetime_order_key(timestamp) - _datetime_order_key(running_peak_time))
                )
        else:
            if drawdown_started and trough_time is not None:
                recovery_durations.append(
                    max(0.0, _datetime_order_key(timestamp) - _datetime_order_key(trough_time))
                )
            drawdown_started = False
            trough_time = None

        if trough_drawdown is None or drawdown < trough_drawdown:
            trough_drawdown = drawdown

        if previous_drawdown is not None:
            elapsed = _datetime_order_key(timestamp) - _datetime_order_key(ordered[max(0, len(drawdown_points) - 2)][0])
            if elapsed > 0:
                velocities.append((drawdown - previous_drawdown) / elapsed)
        previous_drawdown = drawdown

    max_duration = max(drawdown_durations) if drawdown_durations else None
    max_recovery = max(recovery_durations) if recovery_durations else None
    velocity = min(velocities) if velocities else None
    return drawdown_points, trough_drawdown, max_duration, velocity, max_recovery


def _mean_position_exposure_dispersion(values: list[float]) -> float | None:
    if len(values) < 2:
        return 0.0 if values else None
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    return math.sqrt(variance)



_ACCOUNT_ENVIRONMENT_ALIASES = {
    "LIVE": "LIVE",
    "LIVE_TRADING": "LIVE",
    "REAL": "LIVE",
    "REAL_ACCOUNT": "LIVE",
    "DEMO": "DEMO",
    "DEMO_ACCOUNT": "DEMO",
    "PAPER": "PAPER",
    "PAPER_TRADING": "PAPER",
    "SIM": "SIMULATION",
    "SIMULATION": "SIMULATION",
    "SIMULATED": "SIMULATION",
}


def _canonical_account_environment(value: Any) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper().replace("-", "_").replace(" ", "_")
    if not token:
        return None
    return _ACCOUNT_ENVIRONMENT_ALIASES.get(token, token)


def _canonical_evidence_type(value: Any) -> str | None:
    if value is None:
        return None
    token = str(value).strip().upper().replace(" ", "_")
    if not token:
        return None
    aliases = {
        "POSITIONS": "POSITION",
        "MARGINS": "MARGIN",
        "BALANCES": "BALANCE",
        "EQUITIES": "EQUITY",
        "BUYING_POWERS": "BUYING_POWER",
        "TRADES": "TRADE",
        "ORDERS": "ORDER",
        "EXECUTIONS": "EXECUTION",
        "DEALS": "DEAL",
        "QUOTES": "QUOTE",
        "PRICES": "PRICE",
        "SYMBOLS": "SYMBOL",
        "ACCOUNTS": "ACCOUNT",
        "BROKERS": "BROKER",
    }
    return aliases.get(token, token)


def _iterable_objects(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, Mapping):
        # A single evidence object is itself a mapping; do not iterate its keys.
        return (value,)
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(value)
    return (value,)


def _risk_context_evidence(
    context: AnalyticsContext,
    fallback_collections: tuple[tuple[str, Iterable[Any]], ...],
) -> tuple[tuple[str, Any], ...]:
    """
    Resolve the claim-scoped Registry evidence universe without flattening or
    inventing evidence. The canonical AnalyticsContext exposes all_objects();
    when that surface is unavailable, the Risk collections already required by
    DAS remain the bounded fallback.
    """
    all_objects_method = getattr(context, "all_objects", None)
    raw = None
    if callable(all_objects_method):
        try:
            raw = all_objects_method()
        except Exception:
            raw = None

    pairs: list[tuple[str, Any]] = []
    if isinstance(raw, Mapping):
        for raw_type, values in raw.items():
            evidence_type = _canonical_evidence_type(raw_type)
            for obj in _iterable_objects(values):
                resolved_type = evidence_type or _canonical_evidence_type(
                    _read_semantic(obj, "evidence_type", "record_type", "kind", "type")
                )
                if resolved_type:
                    pairs.append((resolved_type, obj))
    elif isinstance(raw, (list, tuple, set, frozenset)):
        for obj in raw:
            evidence_type = _canonical_evidence_type(
                _read_semantic(obj, "evidence_type", "record_type", "kind", "type")
            )
            if evidence_type:
                pairs.append((evidence_type, obj))

    if not pairs:
        for raw_type, values in fallback_collections:
            evidence_type = _canonical_evidence_type(raw_type)
            for obj in values:
                pairs.append((evidence_type or raw_type, obj))

    unique: list[tuple[str, Any]] = []
    seen_ids: set[int] = set()
    for evidence_type, obj in pairs:
        object_id = id(obj)
        if object_id in seen_ids:
            continue
        seen_ids.add(object_id)
        unique.append((evidence_type, obj))
    return tuple(unique)


def _risk_provider_evidence_inventory(
    evidence_pairs: Iterable[tuple[str, Any]],
) -> Mapping[str, Any]:
    """
    Build a claim-scoped provider/evidence inventory from explicit provider
    fields on Registry objects. Provider attribution is never inferred from a
    missing field, account ID shape, broker platform, or network identity.
    """
    evidence_type_counts: dict[str, int] = defaultdict(int)
    provider_rows: dict[str, dict[str, Any]] = {}
    unattributed = 0
    total = 0

    provider_names = (
        "provider_name",
        "provider",
        "broker",
        "broker_name",
        "source_provider",
        "sourceProvider",
        "providerName",
        "broker_provider",
        "brokerProvider",
        "source_system",
        "sourceSystem",
        "adapter_provider",
        "adapterProvider",
    )

    for evidence_type, obj in evidence_pairs:
        total += 1
        canonical_type = _canonical_evidence_type(evidence_type) or "UNKNOWN"
        evidence_type_counts[canonical_type] += 1
        provider = _read_semantic(obj, *provider_names)
        if provider is None:
            unattributed += 1
            continue
        provider_text = str(provider).strip()
        if not provider_text:
            unattributed += 1
            continue
        key = provider_text.casefold()
        row = provider_rows.setdefault(
            key,
            {
                "provider": provider_text,
                "evidence_count": 0,
                "evidence_types": {},
            },
        )
        row["evidence_count"] += 1
        type_counts = row["evidence_types"]
        type_counts[canonical_type] = int(type_counts.get(canonical_type, 0)) + 1

    provider_summary = []
    for row in provider_rows.values():
        type_counts = row["evidence_types"]
        provider_summary.append(
            {
                "provider": row["provider"],
                "evidence_count": int(row["evidence_count"]),
                "evidence_types": [
                    {"evidence_type": evidence_type, "count": int(count)}
                    for evidence_type, count in sorted(type_counts.items())
                ],
            }
        )
    provider_summary.sort(key=lambda row: str(row["provider"]).casefold())

    claim_types = [
        {"evidence_type": evidence_type, "count": int(count)}
        for evidence_type, count in sorted(evidence_type_counts.items())
    ]

    return {
        "total_registered_evidence": total,
        "unattributed_provider_evidence_count": unattributed,
        "provider_count": len(provider_summary),
        "providers": provider_summary,
        "evidence_types": claim_types,
    }


def _risk_account_context_output(
    *,
    accounts: Iterable[Mapping[str, Any]],
    inventory: Mapping[str, Any],
    account_evidence_count: int,
    source_evidence: tuple[str, ...],
) -> AnalyticsOutput:
    account_rows = [dict(account) for account in accounts]
    payload = {
        "accounts": account_rows,
        "environments": sorted(
            {
                environment
                for account in account_rows
                for environment in (
                    account.get("environment"),
                    *(account.get("environment_values") or ()),
                )
                if environment
            },
            key=lambda value: str(value).casefold(),
        ),
        "providers": list(inventory.get("providers") or []),
        "evidence_types": list(inventory.get("evidence_types") or []),
        "total_registered_evidence": int(inventory.get("total_registered_evidence", 0) or 0),
        "account_evidence_count": int(account_evidence_count),
        "unattributed_provider_evidence_count": int(
            inventory.get("unattributed_provider_evidence_count", 0) or 0
        ),
    }

    has_account_context = bool(account_rows)
    has_provider_inventory = bool(payload["providers"])
    has_evidence_inventory = bool(payload["evidence_types"])
    if not (has_account_context or has_provider_inventory or has_evidence_inventory):
        return _unavailable(
            "account_context",
            domain="ACCOUNT_CONTEXT",
            reason="No claim-scoped account identity, provider evidence, or evidence-type inventory was supplied.",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        )

    return _computed(
        "account_context",
        payload,
        domain="ACCOUNT_CONTEXT",
        methodology=(
            "claim-scoped registry account identity/environment and explicit provider/evidence inventory; "
            "provider totals count only evidence records carrying an explicit provider field"
        ),
        required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        source_evidence=source_evidence,
        limitations=(
            "Provider counts exclude evidence records without an explicit provider attribution. "
            "Account environment and operating state are surfaced only when explicitly supplied; "
            "they are not inferred from provider or platform identity."
        ),
    )


def _risk_account_projection(
    *,
    direct_accounts: Iterable[Any],
    evidence_collections: tuple[tuple[str, Iterable[Any]], ...],
) -> tuple[list[Mapping[str, Any]], tuple[str, ...]]:
    """
    Project explicit account context from the claim-scoped Risk evidence universe.

    ACCOUNT is a valid direct evidence class, but Risk does not require a
    dedicated ACCOUNT object when explicit account identity/context fields are
    already carried by another Risk evidence object. No operating environment
    or account state is inferred from provider/platform identity.
    """
    rows: dict[str, dict[str, Any]] = {}
    source_classes: set[str] = set()

    def read_account_field(obj: Any, nested: Any, *names: str) -> Any:
        value = _read(obj, *names)
        if value is not None:
            return value
        if nested is not None:
            return _read(nested, *names)
        return None

    def ingest(obj: Any, evidence_type: str) -> None:
        nested = _read(
            obj,
            "account",
            "account_context",
            "account_info",
            "account_details",
        )
        account_id_names = (
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "accountId",
            "brokerAccountId",
        )
        account_name_names = (
            "account_name",
            "broker_account_name",
            "accountName",
        )
        if evidence_type == "ACCOUNT":
            account_id_names = account_id_names + ("id", "number", "login")
            account_name_names = account_name_names + ("name", "display_name", "label")

        account_id = read_account_field(obj, nested, *account_id_names)
        if account_id is None:
            root_account = _read(obj, "account")
            if root_account is not None and not isinstance(root_account, (Mapping, list, tuple, set, frozenset)):
                account_id = root_account
        account_name = read_account_field(obj, nested, *account_name_names)
        if account_id is None and account_name is None:
            return

        identifier = (
            str(account_id).strip()
            if account_id is not None and str(account_id).strip()
            else str(account_name).strip()
        )
        if not identifier:
            return

        key = identifier.casefold()
        row = rows.setdefault(
            key,
            {
                "account_id": str(account_id) if account_id is not None else None,
                "account_name": str(account_name) if account_name is not None else None,
                "source_evidence": [],
            },
        )

        environment_names = (
            "account_environment", "account_type", "account_scope", "environment",
            "environmentType", "accountEnvironment", "accountType",
        )
        operating_state_names = (
            "operating_state", "account_state", "account_operating_state",
            "operatingState", "accountState",
        )
        currency_names = ("account_currency", "accountCurrency")
        if evidence_type == "ACCOUNT":
            environment_names = environment_names + ("environment",)
            operating_state_names = operating_state_names + ("state", "status")
            currency_names = currency_names + ("currency",)

        fields = {
            "environment": read_account_field(obj, nested, *environment_names),
            "operating_state": read_account_field(obj, nested, *operating_state_names),
            "provider": read_account_field(
                obj, nested,
                "provider_name", "provider", "broker", "providerName",
                "source_system", "sourceSystem", "adapter_provider", "adapterProvider",
            ),
            "platform": read_account_field(
                obj, nested,
                "provider_platform", "platform", "providerPlatform",
            ),
            "broker_server": read_account_field(
                obj, nested,
                "broker_server", "server", "brokerServer",
            ),
            "currency": read_account_field(obj, nested, *currency_names),
        }

        if fields.get("environment") is not None:
            normalized_environment = _canonical_account_environment(fields["environment"])
            if normalized_environment is not None:
                if row.get("environment") is None:
                    row["environment"] = normalized_environment
                values = row.setdefault("environment_values", [])
                if normalized_environment not in values:
                    values.append(normalized_environment)

        if fields.get("operating_state") is not None:
            normalized_state = str(fields["operating_state"]).strip()
            if normalized_state:
                if row.get("operating_state") is None:
                    row["operating_state"] = normalized_state
                values = row.setdefault("operating_state_values", [])
                if normalized_state not in values:
                    values.append(normalized_state)

        for field in ("provider", "platform", "broker_server", "currency"):
            value = fields.get(field)
            if value is not None and row.get(field) is None:
                row[field] = value

        if evidence_type not in row["source_evidence"]:
            row["source_evidence"].append(evidence_type)
        source_classes.add(evidence_type)

        timestamp = _observation_timestamp(obj)
        if timestamp is not None and row.get("observed_at") is None:
            row["observed_at"] = timestamp.isoformat()

    for account in direct_accounts:
        ingest(account, "ACCOUNT")

    for evidence_type, objects in evidence_collections:
        for obj in objects:
            ingest(obj, evidence_type)

    projected = list(rows.values())
    projected.sort(
        key=lambda row: str(row.get("account_id") or row.get("account_name") or "").casefold()
    )
    return projected, tuple(sorted(source_classes))


def _risk_account_outputs(
    accounts: Iterable[Any],
    *,
    evidence_basis: tuple[str, ...] = (),
) -> dict[str, AnalyticsOutput]:
    account_list = list(accounts)
    outputs: dict[str, AnalyticsOutput] = {}
    source_basis = evidence_basis or ("ACCOUNT",)

    identifiers: list[str] = []
    scopes: list[str] = []
    state_rows: list[Mapping[str, Any]] = []

    for account in account_list:
        account_id = _read(
            account,
            "account_id", "broker_account_id", "gateway_account_id",
            "provider_account_id", "id", "number", "login",
        )
        account_name = _read(
            account,
            "account_name", "broker_account_name", "name",
            "display_name", "label",
        )
        environment = _read(
            account,
            "environment", "account_environment", "account_type", "account_scope",
        )
        operating_state = _read(
            account,
            "account_state", "operating_state", "account_operating_state", "state", "status",
        )
        provider = _read(account, "provider_name", "provider", "broker")
        platform = _read(account, "provider_platform", "platform")
        currency = _read(account, "account_currency", "currency")

        identifier = account_id if account_id is not None else account_name
        if identifier is not None:
            identifiers.append(str(identifier))

        if environment is not None:
            scopes.append(str(environment))

        if identifier is not None and (operating_state is not None or environment is not None):
            observation: dict[str, Any] = {
                "account": str(identifier),
            }
            if account_name is not None:
                observation["account_name"] = str(account_name)
            if account_id is not None:
                observation["account_id"] = str(account_id)
            if operating_state is not None:
                observation["state"] = operating_state
            if environment is not None:
                observation["environment"] = environment
            if provider is not None:
                observation["provider"] = provider
            if platform is not None:
                observation["platform"] = platform
            if currency is not None:
                observation["currency"] = currency
            state_rows.append(observation)

    identifiers = list(dict.fromkeys(identifiers))
    scopes = list(dict.fromkeys(scopes))

    outputs["accounts"] = (
        _computed(
            "accounts",
            tuple(identifiers),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers/names from claim-scoped account evidence",
            required_inputs=source_basis,
            source_evidence=source_basis,
            limitations=(
                "Account context is limited to explicitly supplied account identity attributes; provider names do not establish account environment or operating state."
            ),
        )
        if identifiers
        else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identity evidence supplied in the claim-scoped risk evidence.",
            required_inputs=source_basis,
        )
    )

    outputs["account_scope"] = (
        _computed(
            "account_scope",
            tuple(scopes),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account environment/scope/type attributes only",
            required_inputs=source_basis,
            source_evidence=source_basis,
            limitations=(
                "LIVE/DEMO/PAPER/FUNDED or similar environment labels are surfaced only when explicitly present in account evidence."
            ),
        )
        if scopes
        else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account environment, scope, or account-type attribute supplied.",
            required_inputs=source_basis,
        )
    )

    outputs["account_operating_state"] = (
        _computed(
            "account_operating_state",
            tuple(state_rows),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account operating-state observations paired with account identity",
            required_inputs=source_basis,
            source_evidence=source_basis,
            limitations=(
                "Operating state is not inferred from broker/provider identity, connectivity, or account type."
            ),
        )
        if state_rows
        else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account operating state paired with an identifiable account was supplied.",
            required_inputs=source_basis,
        )
    )

    return outputs


def _position_exposure_value(
    position: Any,
    symbols: Iterable[Any],
) -> float | None:
    explicit = _number(
        position,
        "notional_value",
        "market_value",
        "exposure",
        "position_exposure",
        "position_value",
        "market_value_usd",
    )
    if explicit is not None:
        return explicit

    quantity = _number(
        position,
        "quantity",
        "qty",
        "volume",
        "position_quantity",
        "position_volume",
    )
    current_price = _number(
        position,
        "current_price",
        "market_price",
        "mark_price",
        "price",
    )
    if quantity is None or current_price is None:
        return None

    contract_size = _position_contract_size(position, symbols)
    if contract_size is None:
        return None
    return quantity * current_price * contract_size


def risk_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    positions = tuple(context.get("positions"))
    margins = tuple(context.get("margins"))
    balances = tuple(context.get("balances"))
    equities = tuple(context.get("equities"))
    buying_power = tuple(context.get("buying_power"))
    direct_account_source = context.get("account")
    if not direct_account_source:
        direct_account_source = context.get("accounts")
    direct_accounts = tuple(direct_account_source or ())

    fallback_evidence_collections = (
        ("POSITION", tuple(context.get("positions"))),
        ("MARGIN", tuple(context.get("margins"))),
        ("BALANCE", tuple(context.get("balances"))),
        ("EQUITY", tuple(context.get("equities"))),
        ("BUYING_POWER", tuple(context.get("buying_power"))),
        ("ORDER", tuple(context.get("orders"))),
        ("EXECUTION", tuple(context.get("executions"))),
        ("TRADE", tuple(context.get("trades"))),
        ("DEAL", tuple(context.get("deals"))),
        ("QUOTE", tuple(context.get("quotes"))),
        ("PRICE", tuple(context.get("prices"))),
        ("SYMBOL", tuple(context.get("symbols"))),
        ("ACCOUNT", tuple(direct_accounts)),
    )
    context_evidence_pairs = _risk_context_evidence(
        context,
        fallback_evidence_collections,
    )

    grouped_evidence: dict[str, list[Any]] = defaultdict(list)
    for evidence_type, obj in context_evidence_pairs:
        grouped_evidence[evidence_type].append(obj)
    evidence_collections = tuple(
        (evidence_type, tuple(objects))
        for evidence_type, objects in sorted(grouped_evidence.items())
    )

    projected_accounts, account_evidence_basis = _risk_account_projection(
        direct_accounts=direct_accounts,
        evidence_collections=evidence_collections,
    )
    accounts = tuple(projected_accounts)

    provider_inventory = _risk_provider_evidence_inventory(context_evidence_pairs)
    account_evidence_count = next(
        (int(row.get("count", 0)) for row in provider_inventory.get("evidence_types", [])
         if row.get("evidence_type") == "ACCOUNT"),
        0,
    )
    symbols = tuple(context.get("symbols"))
    prices = tuple(context.get("prices"))
    quotes = tuple(context.get("quotes"))

    outputs: dict[str, AnalyticsOutput] = {}

    # ------------------------------------------------------------------
    # Account context — explicit only. ACCOUNT is optional for Risk; account
    # context may also be projected from explicit account fields embedded in
    # claim-scoped Risk evidence such as POSITION/BALANCE/MARGIN records.
    # ------------------------------------------------------------------
    outputs.update(_risk_account_outputs(accounts, evidence_basis=account_evidence_basis))
    outputs["account_context"] = _risk_account_context_output(
        accounts=accounts,
        inventory=provider_inventory,
        account_evidence_count=account_evidence_count,
        source_evidence=tuple(sorted(grouped_evidence.keys())),
    )

    # ------------------------------------------------------------------
    # Timestamp-aware capital / margin / buying-power state.
    # ------------------------------------------------------------------
    capital_base, capital_timestamp, capital_source, capital_method = _latest_capital_observation(
        equities,
        balances,
    )
    margin_used, margin_timestamp, margin_method = _latest_value_with_timestamp(
        margins,
        "margin_used",
        "used_margin",
        "posted_margin",
        "required_margin",
        "used_margin_amount",
    )
    buying_power_value, buying_power_timestamp, buying_power_method = _latest_value_with_timestamp(
        buying_power,
        "buying_power",
        "available_buying_power",
    )
    if buying_power_value is None:
        buying_power_value, buying_power_timestamp, buying_power_method = _latest_value_with_timestamp(
            balances,
            "buying_power",
            "available_buying_power",
        )
        buying_power_source = "balances.buying_power" if buying_power_value is not None else ()
    else:
        buying_power_source = ("buying_power",)

    bp = buying_power_value

    position_values = _position_exposure_values(positions, symbols)
    gross_exposure = sum(abs(value) for value in position_values) if position_values else None
    net_exposure = sum(position_values) if position_values else None

    leverage = (
        gross_exposure / abs(capital_base)
        if gross_exposure is not None and capital_base not in (None, 0)
        else None
    )

    outputs["leverage"] = (
        _computed(
            "leverage",
            leverage,
            domain="RISK_ANALYTICS",
            methodology=(
                f"gross_exposure / latest capital base; {capital_method}"
            ),
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
            source_evidence=("positions", capital_source or "equities_or_balances"),
            limitations=(
                "No leverage limit is applied here; this is an observed exposure-to-capital ratio, not a limit-breach assessment."
            ),
        )
        if leverage is not None
        else _unavailable(
            "leverage",
            domain="RISK_ANALYTICS",
            reason="Requires position exposure and a non-zero timestamp-aware capital base.",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
        )
    )

    if margin_used is not None and capital_base not in (None, 0):
        utilization = margin_used / abs(capital_base)
        outputs["margin_utilization"] = _computed(
            "margin_utilization",
            utilization,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="latest timestamp-aware used_margin / latest timestamp-aware capital_base",
            required_inputs=("MARGIN", "EQUITY_OR_BALANCE"),
            source_evidence=("margins", capital_source or "equities_or_balances"),
        )
    else:
        outputs["margin_utilization"] = _unavailable(
            "margin_utilization",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires margin and a non-zero timestamp-aware capital base.",
            required_inputs=("MARGIN", "EQUITY_OR_BALANCE"),
        )

    if margin_used is not None and bp is not None:
        outputs["margin_headroom"] = _computed(
            "margin_headroom",
            bp - margin_used,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="latest buying_power - latest used_margin",
            required_inputs=("MARGIN", "BUYING_POWER"),
            source_evidence=("margins",) + tuple(buying_power_source or ()),
            limitations=(
                "This headroom expression is valid only when the supplied buying_power field represents available capacity before subtraction of the supplied used_margin; source-field semantics must establish that relationship."
            ),
        )
    else:
        outputs["margin_headroom"] = _unavailable(
            "margin_headroom",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires numeric margin and buying-power evidence.",
            required_inputs=("MARGIN", "BUYING_POWER"),
        )

    outputs["leverage_utilization"] = (
        _computed(
            "leverage_utilization",
            leverage,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="compatibility alias for observed gross_exposure / capital_base; no explicit leverage ceiling was applied",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
            source_evidence=("positions", capital_source or "equities_or_balances"),
            limitations=(
                "This field is retained for compatibility but is numerically identical to observed leverage unless explicit leverage-limit evidence exists."
            ),
        )
        if leverage is not None
        else _unavailable(
            "leverage_utilization",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires position exposure and a non-zero capital base.",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
        )
    )

    margin_stress = margin_used / bp if margin_used is not None and bp is not None and bp > 0 else None
    outputs["margin_stress"] = (
        _computed(
            "margin_stress",
            margin_stress,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="latest used_margin / latest buying_power",
            required_inputs=("MARGIN", "BUYING_POWER"),
            source_evidence=("margins",) + tuple(buying_power_source or ()),
        )
        if margin_stress is not None
        else _unavailable(
            "margin_stress",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires positive buying power and numeric margin evidence.",
            required_inputs=("MARGIN", "BUYING_POWER"),
        )
    )

    capital_efficiency = (
        abs(capital_base) / gross_exposure
        if capital_base not in (None, 0) and gross_exposure not in (None, 0)
        else None
    )
    outputs["capital_efficiency"] = (
        _computed(
            "capital_efficiency",
            capital_efficiency,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="capital_base / gross_exposure; inverse of observed leverage",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
            source_evidence=("positions", capital_source or "equities_or_balances"),
            limitations=("The name is retained for compatibility; the quantity is inverse leverage, not an efficiency score."),
        )
        if capital_efficiency is not None
        else _unavailable(
            "capital_efficiency",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires non-zero capital base and non-zero gross exposure.",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
        )
    )

    # ------------------------------------------------------------------
    # Current-snapshot exposure and symbol concentration.
    # ------------------------------------------------------------------
    position_rows = _position_observation_rows(positions, symbols)
    aggregated_snapshots = _aggregate_position_time_series(position_rows)

    if position_values and gross_exposure and gross_exposure > 0:
        position_concentration = max(abs(value) for value in position_values) / gross_exposure
    else:
        position_concentration = None

    _, latest_position_snapshot = _position_latest_snapshot(position_rows)
    latest_identified_by_symbol: dict[str, float] = defaultdict(float)
    for symbol, exposure in latest_position_snapshot:
        if symbol:
            latest_identified_by_symbol[symbol] += exposure

    symbol_abs = sorted(
        ((symbol, abs(exposure)) for symbol, exposure in latest_identified_by_symbol.items()),
        key=lambda item: item[1],
        reverse=True,
    )
    latest_symbol_gross = sum(value for _, value in symbol_abs)
    concentration = symbol_abs[0][1] / latest_symbol_gross if symbol_abs and latest_symbol_gross > 0 else None
    top_n_concentration = (
        sum(value for _, value in symbol_abs[:3]) / latest_symbol_gross
        if symbol_abs and latest_symbol_gross > 0
        else None
    )
    long_exposure = sum(max(exposure, 0.0) for _, exposure in latest_position_snapshot)
    short_exposure = sum(abs(min(exposure, 0.0)) for _, exposure in latest_position_snapshot)
    latest_gross_from_positions = long_exposure + short_exposure

    outputs["concentration"] = (
        _computed(
            "concentration",
            concentration,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="largest identified-symbol absolute exposure / identified-symbol gross exposure in the latest timestamped position snapshot",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
            limitations=(
                "Only positions with explicit symbol/instrument identity enter symbol aggregation. Unidentified exposure is excluded from the symbol denominator."
            ),
        )
        if concentration is not None
        else _unavailable(
            "concentration",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires timestamped position observations with explicit symbol identity and positive identified gross exposure.",
            required_inputs=("POSITION",),
        )
    )
    outputs["position_concentration"] = (
        _computed(
            "position_concentration",
            position_concentration,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="largest individual absolute position exposure / gross position exposure",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if position_concentration is not None
        else _unavailable(
            "position_concentration",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires position exposure observations with positive gross exposure.",
            required_inputs=("POSITION",),
        )
    )

    for key, value, methodology in (
        ("exposure", gross_exposure, "sum(abs(position exposure))"),
        ("gross_exposure", gross_exposure, "sum(abs(position exposure))"),
        ("net_exposure", net_exposure, "sum(signed position exposure)"),
    ):
        outputs[key] = (
            _computed(
                key,
                value,
                domain="RISK_EXPOSURE_ANALYTICS",
                methodology=methodology,
                required_inputs=("POSITION",),
                source_evidence=("positions",),
            )
            if value is not None
            else _unavailable(
                key,
                domain="RISK_EXPOSURE_ANALYTICS",
                reason="Requires position exposure records.",
                required_inputs=("POSITION",),
            )
        )

    outputs["open_position_count"] = (
        _computed(
            "open_position_count",
            len(positions),
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="count of claim-scoped position observations",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if positions
        else _unavailable(
            "open_position_count",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="No position evidence supplied.",
            required_inputs=("POSITION",),
        )
    )

    unrealized_pnl = _explicit_sum(
        positions,
        "unrealized_pnl",
        "unrealizedPnL",
        "floating_pnl",
        "floating_profit",
    )
    outputs["unrealized_pnl"] = (
        _computed(
            "unrealized_pnl",
            unrealized_pnl,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="sum of explicitly observed position unrealized P&L",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
            limitations=(
                "This sum is valid only when claim-scoped position P&L is already normalized to the same reporting currency/context."
            ),
        )
        if unrealized_pnl is not None
        else _unavailable(
            "unrealized_pnl",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Position evidence does not expose an explicit unrealized P&L field.",
            required_inputs=("POSITION",),
        )
    )

    exposure_utilization = gross_exposure / abs(bp) if gross_exposure is not None and bp not in (None, 0) else None
    outputs["exposure_utilization"] = (
        _computed(
            "exposure_utilization",
            exposure_utilization,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="gross_exposure / abs(buying_power)",
            required_inputs=("POSITION", "BUYING_POWER"),
            source_evidence=("positions",) + tuple(buying_power_source or ()),
        )
        if exposure_utilization is not None
        else _unavailable(
            "exposure_utilization",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires position exposure and non-zero buying power.",
            required_inputs=("POSITION", "BUYING_POWER"),
        )
    )

    outputs["long_exposure_ratio"] = (
        _computed(
            "long_exposure_ratio",
            long_exposure / latest_gross_from_positions,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="sum of positive signed position exposure / latest-snapshot gross exposure",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if latest_gross_from_positions > 0
        else _unavailable(
            "long_exposure_ratio",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires positive gross exposure in a timestamped position snapshot.",
            required_inputs=("POSITION",),
        )
    )
    outputs["short_exposure_ratio"] = (
        _computed(
            "short_exposure_ratio",
            short_exposure / latest_gross_from_positions,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="sum of absolute negative signed position exposure / latest-snapshot gross exposure",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if latest_gross_from_positions > 0
        else _unavailable(
            "short_exposure_ratio",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires positive gross exposure in a timestamped position snapshot.",
            required_inputs=("POSITION",),
        )
    )

    outputs["symbol_concentration"] = (
        _computed(
            "symbol_concentration",
            tuple({"symbol": symbol, "value": value / latest_symbol_gross} for symbol, value in symbol_abs),
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="absolute symbol exposure / latest identified-symbol gross exposure",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if symbol_abs and latest_symbol_gross > 0
        else _unavailable(
            "symbol_concentration",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires timestamped, symbol-identified position observations.",
            required_inputs=("POSITION",),
        )
    )
    outputs["top_n_exposure_concentration"] = (
        _computed(
            "top_n_exposure_concentration",
            top_n_concentration,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="top 3 identified-symbol absolute exposure / identified-symbol gross exposure",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if top_n_concentration is not None
        else _unavailable(
            "top_n_exposure_concentration",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires symbol-identified position observations and positive identified gross exposure.",
            required_inputs=("POSITION",),
        )
    )
    outputs["symbol_exposure_composition"] = (
        _computed(
            "symbol_exposure_composition",
            tuple({"symbol": symbol, "value": value} for symbol, value in symbol_abs),
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="latest timestamped symbol absolute-exposure composition",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if symbol_abs
        else _unavailable(
            "symbol_exposure_composition",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires timestamped position observations with explicit symbol identity.",
            required_inputs=("POSITION",),
        )
    )

    latest_position_exposures = [abs(exposure) for _, exposure in latest_position_snapshot]
    position_size_dispersion = _mean_position_exposure_dispersion(latest_position_exposures)
    median_position_exposure = (
        sorted(latest_position_exposures)[len(latest_position_exposures) // 2]
        if latest_position_exposures and len(latest_position_exposures) % 2 == 1
        else (
            (sorted(latest_position_exposures)[len(latest_position_exposures) // 2 - 1] + sorted(latest_position_exposures)[len(latest_position_exposures) // 2]) / 2
            if latest_position_exposures
            else None
        )
    )
    max_position_exposure = max(latest_position_exposures) if latest_position_exposures else None

    outputs["position_size_distribution"] = (
        _computed(
            "position_size_distribution",
            tuple(
                {"label": f"position_{index + 1}", "value": value}
                for index, value in enumerate(sorted(latest_position_exposures, reverse=True))
            ),
            domain="RISK_POSITION_SIZING",
            methodology="latest timestamped position absolute exposures, one observation per position record",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
            limitations=("This is an observed position-size population, not a modeled distribution fitted to an assumed statistical family."),
        )
        if latest_position_exposures
        else _unavailable(
            "position_size_distribution",
            domain="RISK_POSITION_SIZING",
            reason="Requires timestamped position observations.",
            required_inputs=("POSITION",),
        )
    )
    outputs["max_position_exposure"] = (
        _computed(
            "max_position_exposure",
            max_position_exposure,
            domain="RISK_POSITION_SIZING",
            methodology="maximum absolute position exposure in the latest timestamped snapshot",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if max_position_exposure is not None
        else _unavailable(
            "max_position_exposure",
            domain="RISK_POSITION_SIZING",
            reason="Requires position observations.",
            required_inputs=("POSITION",),
        )
    )
    outputs["median_position_exposure"] = (
        _computed(
            "median_position_exposure",
            median_position_exposure,
            domain="RISK_POSITION_SIZING",
            methodology="median absolute position exposure in the latest timestamped snapshot",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if median_position_exposure is not None
        else _unavailable(
            "median_position_exposure",
            domain="RISK_POSITION_SIZING",
            reason="Requires position observations.",
            required_inputs=("POSITION",),
        )
    )
    outputs["position_size_dispersion"] = (
        _computed(
            "position_size_dispersion",
            position_size_dispersion,
            domain="RISK_POSITION_SIZING",
            methodology="population standard deviation of latest absolute position exposures",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if position_size_dispersion is not None
        else _unavailable(
            "position_size_dispersion",
            domain="RISK_POSITION_SIZING",
            reason="Requires position observations.",
            required_inputs=("POSITION",),
        )
    )

    avg_holding = _average_position_duration(positions, end=context.scope.period_end)
    outputs["holding_duration"] = (
        _computed(
            "holding_duration",
            avg_holding,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="mean current holding duration from explicit position open timestamps to claim period end",
            required_inputs=("POSITION", "PERIOD_END"),
            source_evidence=("positions",),
            limitations=("Claim period end is used only when an explicit position-open timestamp exists; this does not prove the last market observation occurred at period end."),
        )
        if avg_holding is not None
        else _unavailable(
            "holding_duration",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires explicit position open timestamps and a bounded claim period end.",
            required_inputs=("POSITION", "PERIOD_END"),
        )
    )

    explicit_turnover_values = [
        value
        for position in positions
        if (value := _number(position, "position_turnover", "turnover")) is not None
    ]
    position_turnover_value = None
    position_turnover_method = None
    if explicit_turnover_values:
        position_turnover_value = sum(explicit_turnover_values) / len(explicit_turnover_values)
        position_turnover_method = "mean of explicitly observed position turnover values"
    else:
        turnover_changes = 0.0
        turnover_denominators: list[float] = []
        grouped: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
        for timestamp, symbol, exposure in position_rows:
            if symbol:
                grouped[symbol].append((timestamp, exposure))
        for series in grouped.values():
            if len(series) < 2:
                continue
            series.sort(key=lambda item: _datetime_order_key(item[0]))
            average_exposure = sum(abs(item[1]) for item in series) / len(series)
            if average_exposure <= 0:
                continue
            turnover_changes += sum(abs(series[index][1] - series[index - 1][1]) for index in range(1, len(series)))
            turnover_denominators.append(average_exposure)
        if turnover_denominators:
            denominator = sum(turnover_denominators) / len(turnover_denominators)
            if denominator > 0:
                position_turnover_value = turnover_changes / denominator
                position_turnover_method = "sum of absolute symbol-level position-notional changes across timestamped snapshots / mean absolute exposure"

    outputs["position_turnover"] = (
        _computed(
            "position_turnover",
            position_turnover_value,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology=position_turnover_method or "position turnover derivation",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
            limitations=("This is a cumulative dimensionless snapshot-change measure; it is not annualized turnover."),
        )
        if position_turnover_value is not None
        else _unavailable(
            "position_turnover",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Position evidence contains neither an explicit turnover measure nor enough timestamped symbol-level snapshots to derive turnover.",
            required_inputs=("POSITION",),
        )
    )

    outputs["mark_to_market"] = (
        _computed(
            "mark_to_market",
            net_exposure,
            domain="MARKET_VALUATION",
            methodology="sum of signed position market values/exposures",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        if net_exposure is not None
        else _unavailable(
            "mark_to_market",
            domain="MARKET_VALUATION",
            reason="Requires position market-value or exposure observations.",
            required_inputs=("POSITION",),
        )
    )

    price_validation = _fraction_valid_price_records(prices)
    outputs["price_validation"] = (
        _computed(
            "price_validation",
            price_validation,
            domain="MARKET_VALUATION",
            methodology="valid positive price observations / total price observations",
            required_inputs=("PRICE",),
            source_evidence=("prices",),
        )
        if price_validation is not None
        else _unavailable(
            "price_validation",
            domain="MARKET_VALUATION",
            reason="No price observations supplied.",
            required_inputs=("PRICE",),
        )
    )

    spreads: list[float] = []
    relative_spreads: list[float] = []
    spread_bps_values: list[float] = []
    valid_quotes = 0
    total_quotes = 0
    for quote in quotes:
        total_quotes += 1
        bid = _number(quote, "bid", "bid_price")
        ask = _number(quote, "ask", "ask_price")
        if bid is None or ask is None or ask < bid:
            continue
        valid_quotes += 1
        spread = ask - bid
        mid = (ask + bid) / 2
        spreads.append(spread)
        if mid > 0:
            relative = spread / mid
            relative_spreads.append(relative)
            spread_bps_values.append(relative * 10_000.0)

    spread_value = sum(spreads) / len(spreads) if spreads else None
    relative_spread_value = sum(relative_spreads) / len(relative_spreads) if relative_spreads else None
    spread_bps_value = sum(spread_bps_values) / len(spread_bps_values) if spread_bps_values else None
    bid_ask_quality = valid_quotes / total_quotes if total_quotes else None

    outputs["spread"] = (
        _computed(
            "spread",
            spread_value,
            domain="MARKET_MICROSTRUCTURE",
            methodology="mean absolute ask - bid across valid quote observations",
            required_inputs=("QUOTE",),
            source_evidence=("quotes",),
            limitations=("Absolute spread is not directly comparable across instruments with different price scales; use relative_spread or spread_bps for cross-instrument comparison."),
        )
        if spread_value is not None
        else _unavailable(
            "spread",
            domain="MARKET_MICROSTRUCTURE",
            reason="No valid bid/ask quote observations supplied.",
            required_inputs=("QUOTE",),
        )
    )
    outputs["relative_spread"] = (
        _computed(
            "relative_spread",
            relative_spread_value,
            domain="MARKET_MICROSTRUCTURE",
            methodology="mean((ask - bid) / mid) across valid quotes with positive mid",
            required_inputs=("QUOTE",),
            source_evidence=("quotes",),
        )
        if relative_spread_value is not None
        else _unavailable(
            "relative_spread",
            domain="MARKET_MICROSTRUCTURE",
            reason="No valid quote observations with positive midpoint supplied.",
            required_inputs=("QUOTE",),
        )
    )
    outputs["spread_bps"] = (
        _computed(
            "spread_bps",
            spread_bps_value,
            domain="MARKET_MICROSTRUCTURE",
            methodology="mean(relative spread) * 10,000 basis points",
            required_inputs=("QUOTE",),
            source_evidence=("quotes",),
        )
        if spread_bps_value is not None
        else _unavailable(
            "spread_bps",
            domain="MARKET_MICROSTRUCTURE",
            reason="No valid quote observations with positive midpoint supplied.",
            required_inputs=("QUOTE",),
        )
    )
    outputs["bid_ask_quality"] = (
        _computed(
            "bid_ask_quality",
            bid_ask_quality,
            domain="MARKET_MICROSTRUCTURE",
            methodology="valid bid/ask observations / total quote observations",
            required_inputs=("QUOTE",),
            source_evidence=("quotes",),
        )
        if bid_ask_quality is not None
        else _unavailable(
            "bid_ask_quality",
            domain="MARKET_MICROSTRUCTURE",
            reason="No quote observations supplied.",
            required_inputs=("QUOTE",),
        )
    )

    outputs["margin"] = (
        _computed(
            "margin",
            margin_used,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology=f"{margin_method}",
            required_inputs=("MARGIN",),
            source_evidence=("margins",),
        )
        if margin_used is not None
        else _unavailable(
            "margin",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="No numeric margin observation supplied.",
            required_inputs=("MARGIN",),
        )
    )
    outputs["buying_power"] = (
        _computed(
            "buying_power",
            bp,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology=f"{buying_power_method}",
            required_inputs=("BUYING_POWER",),
            source_evidence=tuple(buying_power_source or ("buying_power",)),
        )
        if bp is not None
        else _unavailable(
            "buying_power",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="No explicit numeric buying-power value was resolved from claim-scoped BUYING_POWER or balances.buying_power evidence.",
            required_inputs=("BUYING_POWER",),
        )
    )

    # ------------------------------------------------------------------
    # Canonical Risk temporal series. All temporal outputs require explicit
    # observation timestamps; no interpolation is performed.
    # ------------------------------------------------------------------
    exposure_series_rows: list[tuple[datetime, float]] = []
    gross_series_rows: list[tuple[datetime, float]] = []
    net_series_rows: list[tuple[datetime, float]] = []
    concentration_series_rows: list[tuple[datetime, float]] = []
    long_ratio_rows: list[tuple[datetime, float]] = []
    short_ratio_rows: list[tuple[datetime, float]] = []

    for timestamp, gross, net, by_symbol in aggregated_snapshots:
        exposure_series_rows.append((timestamp, gross))
        gross_series_rows.append((timestamp, gross))
        net_series_rows.append((timestamp, net))
        if gross > 0:
            symbol_values = sorted((abs(value) for value in by_symbol.values()), reverse=True)
            identified_gross = sum(symbol_values)
            if identified_gross > 0:
                concentration_series_rows.append((timestamp, symbol_values[0] / identified_gross))
            positives = sum(max(value, 0.0) for value in by_symbol.values())
            negatives = sum(abs(min(value, 0.0)) for value in by_symbol.values())
            symbol_gross = positives + negatives
            if symbol_gross > 0:
                long_ratio_rows.append((timestamp, positives / symbol_gross))
                short_ratio_rows.append((timestamp, negatives / symbol_gross))

    capital_series_merged = _merge_timestamped_series(equities, balances)
    capital_series_rows = [(timestamp, value) for timestamp, value, _ in capital_series_merged]
    margin_series_rows = _timestamped_values(
        margins,
        "margin_used",
        "used_margin",
        "posted_margin",
        "required_margin",
        "used_margin_amount",
    )
    buying_power_series_rows = _timestamped_values(
        buying_power,
        "buying_power",
        "available_buying_power",
    )
    if not buying_power_series_rows:
        buying_power_series_rows = _timestamped_values(
            balances,
            "buying_power",
            "available_buying_power",
        )

    leverage_series_rows = _ratio_series(gross_series_rows, capital_series_rows)
    capital_to_exposure_rows = _ratio_series(capital_series_rows, gross_series_rows)
    margin_utilization_rows = _ratio_series(margin_series_rows, capital_series_rows)
    margin_stress_rows = _ratio_series(margin_series_rows, buying_power_series_rows)
    margin_headroom_rows: list[tuple[datetime, float]] = []
    for timestamp, margin_value in margin_series_rows:
        bp_at_timestamp = _asof_value(buying_power_series_rows, timestamp)
        if bp_at_timestamp is not None:
            margin_headroom_rows.append((timestamp, bp_at_timestamp - margin_value))
    exposure_utilization_rows = _ratio_series(gross_series_rows, buying_power_series_rows)
    net_to_gross_rows: list[tuple[datetime, float]] = []
    for timestamp, net in net_series_rows:
        gross = _asof_value(gross_series_rows, timestamp)
        if gross is not None and gross != 0:
            net_to_gross_rows.append((timestamp, net / abs(gross)))

    equity_series_rows = _timestamped_values(
        equities,
        "equity",
        "equity_value",
        "account_equity",
        "value",
        "market_value",
    )
    drawdown_rows, max_dd, drawdown_duration, drawdown_velocity, recovery_duration = _drawdown_series(equity_series_rows)

    series_specs: tuple[tuple[str, list[tuple[datetime, float]], str, str, tuple[str, ...], tuple[str, ...], tuple[str, ...]], ...] = (
        ("exposure_series", exposure_series_rows, "RISK_EXPOSURE_ANALYTICS", "sum(abs(position exposure)) aggregated by explicit position timestamp", ("POSITION",), ("positions",), ()),
        ("gross_exposure_series", gross_series_rows, "RISK_EXPOSURE_ANALYTICS", "gross position exposure aggregated by explicit timestamp", ("POSITION",), ("positions",), ()),
        ("net_exposure_series", net_series_rows, "RISK_EXPOSURE_ANALYTICS", "signed position exposure aggregated by explicit timestamp", ("POSITION",), ("positions",), ()),
        ("capital_base_series", capital_series_rows, "RISK_CAPITAL_ANALYTICS", "timestamped equity observations with timestamp-matched balance fallback; equity wins when timestamps coincide", ("EQUITY_OR_BALANCE",), ("equities", "balances"), ()),
        ("leverage_series", leverage_series_rows, "RISK_CAPITAL_ANALYTICS", "gross exposure / last-known-at-or-before capital base; no interpolation", ("POSITION", "EQUITY_OR_BALANCE"), ("positions", "equities", "balances"), ()),
        ("capital_to_exposure_series", capital_to_exposure_rows, "RISK_CAPITAL_ANALYTICS", "last-known-at-or-before capital base / gross exposure; inverse leverage", ("POSITION", "EQUITY_OR_BALANCE"), ("positions", "equities", "balances"), ()),
        ("margin_series", margin_series_rows, "RISK_CAPITAL_ANALYTICS", "explicit timestamped margin observations", ("MARGIN",), ("margins",), ()),
        ("margin_utilization_series", margin_utilization_rows, "RISK_CAPITAL_ANALYTICS", "timestamped margin / last-known-at-or-before capital base", ("MARGIN", "EQUITY_OR_BALANCE"), ("margins", "equities", "balances"), ()),
        ("margin_headroom_series", margin_headroom_rows, "RISK_CAPITAL_ANALYTICS", "last-known-at-or-before buying power minus timestamped margin", ("MARGIN", "BUYING_POWER"), ("margins", "buying_power", "balances"), ()),
        ("margin_stress_series", margin_stress_rows, "RISK_CAPITAL_ANALYTICS", "timestamped margin / last-known-at-or-before buying power", ("MARGIN", "BUYING_POWER"), ("margins", "buying_power", "balances"), ()),
        ("exposure_utilization_series", exposure_utilization_rows, "RISK_EXPOSURE_ANALYTICS", "gross exposure / last-known-at-or-before buying power", ("POSITION", "BUYING_POWER"), ("positions", "buying_power", "balances"), ()),
        ("net_to_gross_exposure_ratio", net_to_gross_rows, "RISK_EXPOSURE_ANALYTICS", "signed net exposure / gross exposure at explicit position timestamps", ("POSITION",), ("positions",), ()),
        ("concentration_series", concentration_series_rows, "RISK_EXPOSURE_ANALYTICS", "largest identified-symbol absolute exposure / identified-symbol gross exposure at each explicit position timestamp", ("POSITION",), ("positions",), ("Unidentified positions are excluded from symbol concentration denominators.")),
        ("long_exposure_ratio", long_ratio_rows, "RISK_EXPOSURE_ANALYTICS", "positive symbol exposure / identified-symbol gross exposure by explicit timestamp", ("POSITION",), ("positions",), ()),
        ("short_exposure_ratio", short_ratio_rows, "RISK_EXPOSURE_ANALYTICS", "absolute negative symbol exposure / identified-symbol gross exposure by explicit timestamp", ("POSITION",), ("positions",), ()),
        ("drawdown_series", drawdown_rows, "RISK_DRAWDOWN_ANALYTICS", "equity-to-running-peak drawdown over explicit equity timestamps", ("EQUITY",), ("equities",), ()),
        ("rolling_drawdown", drawdown_rows, "RISK_DRAWDOWN_ANALYTICS", "expanding running-peak drawdown series retained under the rolling_drawdown compatibility name", ("EQUITY",), ("equities",), ("No fixed rolling window is inferred because no observation-window parameter is supplied.")),
    )

    for key, rows, domain, methodology, required_inputs, source_evidence, limitations in series_specs:
        value = _series_objects(rows)
        outputs[key] = (
            _computed(
                key,
                value,
                domain=domain,
                methodology=methodology,
                required_inputs=required_inputs,
                source_evidence=source_evidence,
                limitations=limitations,
            )
            if len(value) >= 2
            else _unavailable(
                key,
                domain=domain,
                reason=(
                    "Requires at least two explicit timestamped observations for this temporal series."
                ),
                required_inputs=required_inputs,
            )
        )

    outputs["drawdown_duration"] = (
        _computed(
            "drawdown_duration",
            drawdown_duration,
            domain="RISK_DRAWDOWN_ANALYTICS",
            methodology="maximum elapsed time from a running equity peak to the end of the corresponding observed drawdown episode",
            required_inputs=("EQUITY",),
            source_evidence=("equities",),
        )
        if drawdown_duration is not None
        else _unavailable(
            "drawdown_duration",
            domain="RISK_DRAWDOWN_ANALYTICS",
            reason="Requires at least two explicit timestamped equity observations with an observed drawdown episode.",
            required_inputs=("EQUITY",),
        )
    )
    outputs["drawdown_velocity"] = (
        _computed(
            "drawdown_velocity",
            drawdown_velocity,
            domain="RISK_DRAWDOWN_ANALYTICS",
            methodology="most negative point-to-point drawdown change per elapsed second across explicit equity observations",
            required_inputs=("EQUITY",),
            source_evidence=("equities",),
        )
        if drawdown_velocity is not None
        else _unavailable(
            "drawdown_velocity",
            domain="RISK_DRAWDOWN_ANALYTICS",
            reason="Requires at least two explicit timestamped equity observations.",
            required_inputs=("EQUITY",),
        )
    )
    outputs["recovery_duration"] = (
        _computed(
            "recovery_duration",
            recovery_duration,
            domain="RISK_DRAWDOWN_ANALYTICS",
            methodology="maximum elapsed time from a running equity peak to the first later observation at or above that peak after a drawdown episode",
            required_inputs=("EQUITY",),
            source_evidence=("equities",),
        )
        if recovery_duration is not None
        else _unavailable(
            "recovery_duration",
            domain="RISK_DRAWDOWN_ANALYTICS",
            reason="No completed timestamped equity drawdown/recovery episode was established.",
            required_inputs=("EQUITY",),
        )
    )


    # ------------------------------------------------------------------
    # Timestamp-aware scalar compatibility outputs.
    # ------------------------------------------------------------------
    outputs["max_position_exposure"] = outputs["max_position_exposure"]

    # Attach measurement metadata in one pass while keeping scalar/series
    # semantics explicit for downstream rendering and CIL.
    currency_outputs = {
        "exposure", "gross_exposure", "net_exposure", "margin", "margin_headroom",
        "buying_power", "capital_efficiency", "unrealized_pnl", "mark_to_market",
        "max_position_exposure", "median_position_exposure", "position_size_dispersion",
    }
    ratio_outputs = {
        "leverage", "margin_utilization", "leverage_utilization", "margin_stress",
        "concentration", "position_concentration", "exposure_utilization",
        "long_exposure_ratio", "short_exposure_ratio", "top_n_exposure_concentration",
        "relative_spread", "bid_ask_quality", "position_turnover",
        "capital_return_basis", "drawdown_velocity",
    }
    count_outputs = {"open_position_count"}
    rate_outputs = {"price_validation"}
    price_outputs = {"spread", "spread_bps"}
    duration_outputs = {"holding_duration", "drawdown_duration", "recovery_duration"}
    series_currency_outputs = {
        "exposure_series", "gross_exposure_series", "net_exposure_series", "capital_base_series",
        "margin_series", "margin_headroom_series", "symbol_exposure_composition", "position_size_distribution",
    }

    for key, output in tuple(outputs.items()):
        unit = None
        display_unit = None
        currency = False
        if key in currency_outputs or key in series_currency_outputs:
            unit, display_unit, currency = "CURRENCY", "currency", True
        elif key in ratio_outputs:
            unit, display_unit = "RATIO", "ratio"
        elif key in count_outputs:
            unit, display_unit = "COUNT", "count"
        elif key in rate_outputs:
            unit, display_unit = "RATE", "%"
        elif key in price_outputs:
            unit, display_unit = "PRICE_DELTA", "price delta"
        elif key in duration_outputs:
            unit, display_unit = "SECONDS", "seconds"
        if unit:
            existing_basis = tuple(output.source_evidence or ())
            metadata = _measurement(
                context,
                unit,
                display_unit,
                currency=currency,
                evidence_basis=existing_basis,
            )
            outputs[key] = replace(
                output,
                metadata=metadata,
            )

    return outputs


def capital_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    balances = _values(
        context.get("balances"),
        "balance",
        "ledger_balance",
        "available_balance",
    )
    equities = _values(
        context.get("equities"),
        "equity",
        "value",
        "market_value",
    )
    cash = _values(
        context.get("cash_balances"),
        "available_balance",
        "ledger_balance",
        "booked_balance",
    )

    outputs: dict[str, AnalyticsOutput] = {}

    starting = balances[0] if balances else equities[0] if equities else None
    latest_balance = balances[-1] if balances else None
    latest_equity = equities[-1] if equities else None
    latest_cash = cash[-1] if cash else None

    if balances:
        outputs["starting_capital_anchor"] = _computed(
            "starting_capital_anchor",
            starting,
            domain="CAPITAL_ANALYTICS",
            methodology="earliest valid balance evidence",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
        outputs["capital_trajectory"] = _computed(
            "capital_trajectory",
            tuple(balances),
            domain="CAPITAL_ANALYTICS",
            methodology="ordered balance observations",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
    else:
        outputs["starting_capital_anchor"] = _unavailable(
            "starting_capital_anchor",
            domain="CAPITAL_ANALYTICS",
            reason="No balance or equity capital anchor supplied.",
            required_inputs=("BALANCE_OR_EQUITY",),
        )
        outputs["capital_trajectory"] = _unavailable(
            "capital_trajectory",
            domain="CAPITAL_ANALYTICS",
            reason="No ordered capital series supplied.",
            required_inputs=("BALANCE",),
        )

    if latest_balance is not None and latest_equity is not None and latest_balance != 0:
        return_basis = (latest_equity - latest_balance) / abs(latest_balance)
    else:
        return_basis = None

    outputs["capital_return_basis"] = (
        _computed(
            "capital_return_basis",
            return_basis,
            domain="CAPITAL_ANALYTICS",
            methodology="(latest_equity - latest_balance) / abs(latest_balance)",
            required_inputs=("BALANCE", "EQUITY"),
            source_evidence=("balances", "equities"),
        )
        if return_basis is not None
        else _unavailable(
            "capital_return_basis",
            domain="CAPITAL_ANALYTICS",
            reason="Requires latest balance and equity observations with non-zero balance.",
            required_inputs=("BALANCE", "EQUITY"),
        )
    )

    if latest_cash is not None:
        outputs["cash_balance"] = _computed(
            "cash_balance",
            latest_cash,
            domain="CAPITAL_ANALYTICS",
            methodology="latest observed cash balance",
            required_inputs=("CASH_BALANCE",),
            source_evidence=("cash_balances",),
        )
    else:
        outputs["cash_balance"] = _unavailable(
            "cash_balance",
            domain="CAPITAL_ANALYTICS",
            reason="No cash balance evidence supplied.",
            required_inputs=("CASH_BALANCE",),
        )

    return outputs


def financial_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """Compute bounded Financial DAS outputs from explicit claim-scoped evidence.

    Financial DAS intentionally separates:
      * account/operating context;
      * balance/cash observations;
      * directional funding activity; and
      * formal financial-statement outputs.

    No accounting statement is reconstructed from trading or balance records,
    and no operating state is inferred from provider/platform identity alone.
    """
    outputs: dict[str, AnalyticsOutput] = {}

    # ------------------------------------------------------------------
    # Account & operating environment
    # ------------------------------------------------------------------
    account_rows_by_key: dict[str, dict[str, Any]] = {}
    safe_generic_currency_types = {
        "ACCOUNT",
        "BALANCE",
        "CASH_BALANCE",
        "DEPOSIT",
        "WITHDRAWAL",
        "CASH_TRANSFER",
        "FUNDING_EVENT",
    }

    def _append_unique(row: dict[str, Any], field: str, values: Iterable[Any]) -> None:
        target = row.setdefault(field, [])
        for value in values:
            text = str(value).strip()
            if text and text not in target:
                target.append(text)

    for evidence_type, collection in context.evidence.items():
        canonical_type = str(getattr(evidence_type, "value", evidence_type)).upper()
        for obj in collection:
            account_ids = _identity_account_semantic_values(
                obj,
                "account_id",
                "broker_account_id",
                "gateway_account_id",
                "provider_account_id",
                "accountId",
                "brokerAccountId",
                "id" if canonical_type == "ACCOUNT" else "__never__",
                "number" if canonical_type == "ACCOUNT" else "__never__",
                "login" if canonical_type == "ACCOUNT" else "__never__",
            )
            account_names = _identity_account_semantic_values(
                obj,
                "account_name",
                "broker_account_name",
                "accountName",
                "account_label",
                "display_name" if canonical_type == "ACCOUNT" else "__never__",
                "label" if canonical_type == "ACCOUNT" else "__never__",
            )
            if not account_ids and not account_names:
                continue

            environments = _identity_account_semantic_values(
                obj,
                "environment",
                "account_environment",
                "accountEnvironment",
                "account_type",
                "accountType",
            )
            scopes = _identity_account_semantic_values(
                obj,
                "account_scope",
                "scope",
            )
            operating_states = _identity_account_semantic_values(
                obj,
                "operating_state",
                "account_operating_state",
                "operatingState",
                "account_state",
                "accountState",
            )
            providers = _identity_account_semantic_values(
                obj,
                "provider_name",
                "provider",
                "broker",
                "providerName",
                "brokerProvider",
            )
            platforms = _identity_account_semantic_values(
                obj,
                "provider_platform",
                "platform",
                "providerPlatform",
            )
            servers = _identity_account_semantic_values(
                obj,
                "broker_server",
                "brokerServer",
                "account_server",
                "accountServer",
            )
            currencies = list(
                _identity_account_semantic_values(
                    obj,
                    "account_currency",
                    "accountCurrency",
                    "account_currency_code",
                    "accountCurrencyCode",
                )
            )
            if canonical_type in safe_generic_currency_types:
                currencies.extend(_identity_account_semantic_values(obj, "currency"))

            identifiers = account_ids or account_names
            for identifier in identifiers:
                key = str(identifier).strip().casefold()
                if not key:
                    continue
                row = account_rows_by_key.setdefault(
                    key,
                    {
                        "account_id_values": [],
                        "account_name_values": [],
                        "environment_values": [],
                        "account_scope_values": [],
                        "operating_state_values": [],
                        "provider_values": [],
                        "platform_values": [],
                        "broker_server_values": [],
                        "currency_values": [],
                        "source_evidence": [],
                    },
                )
                _append_unique(row, "account_id_values", account_ids)
                _append_unique(row, "account_name_values", account_names)
                _append_unique(row, "environment_values", environments)
                _append_unique(row, "account_scope_values", scopes)
                _append_unique(row, "operating_state_values", operating_states)
                _append_unique(row, "provider_values", providers)
                _append_unique(row, "platform_values", platforms)
                _append_unique(row, "broker_server_values", servers)
                _append_unique(row, "currency_values", (str(v).upper() for v in currencies))
                _append_unique(row, "source_evidence", (canonical_type,))

    account_rows: list[Mapping[str, Any]] = []
    for row in account_rows_by_key.values():
        account_id_values = list(dict.fromkeys(row["account_id_values"]))
        account_name_values = list(dict.fromkeys(row["account_name_values"]))
        environment_values = list(dict.fromkeys(row["environment_values"]))
        account_scope_values = list(dict.fromkeys(row["account_scope_values"]))
        operating_state_values = list(dict.fromkeys(row["operating_state_values"]))
        provider_values = list(dict.fromkeys(row["provider_values"]))
        platform_values = list(dict.fromkeys(row["platform_values"]))
        broker_server_values = list(dict.fromkeys(row["broker_server_values"]))
        currency_values = list(dict.fromkeys(row["currency_values"]))
        account_rows.append(
            {
                "account_id": account_id_values[0] if len(account_id_values) == 1 else None,
                "account_name": account_name_values[0] if len(account_name_values) == 1 else None,
                "account_id_values": account_id_values,
                "account_name_values": account_name_values,
                "environment": environment_values[0] if len(environment_values) == 1 else None,
                "environment_values": environment_values,
                "account_scope": account_scope_values[0] if len(account_scope_values) == 1 else None,
                "account_scope_values": account_scope_values,
                "operating_state": operating_state_values[0] if len(operating_state_values) == 1 else None,
                "operating_state_values": operating_state_values,
                "provider": provider_values[0] if len(provider_values) == 1 else None,
                "provider_values": provider_values,
                "platform": platform_values[0] if len(platform_values) == 1 else None,
                "platform_values": platform_values,
                "broker_server": broker_server_values[0] if len(broker_server_values) == 1 else None,
                "broker_server_values": broker_server_values,
                "currency": currency_values[0] if len(currency_values) == 1 else None,
                "currency_values": currency_values,
                "source_evidence": list(dict.fromkeys(row["source_evidence"])),
            }
        )

    account_rows.sort(
        key=lambda row: str(
            row.get("account_id")
            or row.get("account_name")
            or (row.get("account_id_values") or [""])[0]
            or (row.get("account_name_values") or [""])[0]
        ).casefold()
    )

    account_identifiers = list(
        dict.fromkeys(
            str(value)
            for row in account_rows
            for value in (
                row.get("account_id_values") or row.get("account_name_values") or ()
            )
            if str(value).strip()
        )
    )
    environments = list(
        dict.fromkeys(
            str(value)
            for row in account_rows
            for value in (row.get("environment_values") or ())
            if str(value).strip()
        )
    )
    scopes = list(
        dict.fromkeys(
            str(value)
            for row in account_rows
            for value in ((row.get("account_scope_values") or ()) or (row.get("environment_values") or ()))
            if str(value).strip()
        )
    )
    state_rows = [
        {
            "account": row.get("account_id") or row.get("account_name"),
            "account_id": row.get("account_id"),
            "account_name": row.get("account_name"),
            "environment": row.get("environment"),
            "operating_state": row.get("operating_state"),
            "provider": row.get("provider"),
            "platform": row.get("platform"),
            "currency": row.get("currency"),
            "source_evidence": row.get("source_evidence") or ("ACCOUNT",),
        }
        for row in account_rows
        if row.get("account_id") is not None
        or row.get("account_name") is not None
    ]

    outputs["accounts"] = (
        _computed(
            "accounts",
            tuple(account_identifiers),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers/names consolidated from account-linked Financial evidence",
            required_inputs=("ACCOUNT_CONTEXT",),
            source_evidence=tuple(
                sorted({source for row in account_rows for source in row.get("source_evidence", ())})
            ) or ("ACCOUNT_CONTEXT",),
            limitations=(
                "Only account identifiers explicitly represented on claim-scoped evidence are surfaced."
            ),
        )
        if account_identifiers
        else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identifier or account name was supplied by claim-scoped Financial evidence.",
            required_inputs=("ACCOUNT_CONTEXT",),
        )
    )

    outputs["account_scope"] = (
        _computed(
            "account_scope",
            tuple(scopes),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account environment, scope or account-type attributes only",
            required_inputs=("ACCOUNT_CONTEXT",),
            source_evidence=tuple(
                sorted({source for row in account_rows for source in row.get("source_evidence", ())})
            ) or ("ACCOUNT_CONTEXT",),
            limitations=(
                "Environment is surfaced only when explicitly represented; it is not inferred from provider or platform identity."
            ),
        )
        if scopes
        else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account scope, environment, or account type was supplied.",
            required_inputs=("ACCOUNT_CONTEXT",),
        )
    )

    outputs["account_operating_state"] = (
        _computed(
            "account_operating_state",
            tuple(state_rows),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account-linked operating state/environment observations",
            required_inputs=("ACCOUNT_CONTEXT",),
            source_evidence=tuple(
                sorted({source for row in account_rows for source in row.get("source_evidence", ())})
            ) or ("ACCOUNT_CONTEXT",),
            limitations=(
                "Operating state is not inferred from provider identity, connectivity, or account type."
            ),
        )
        if state_rows
        else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason="No identifiable account was paired with an explicit operating state or environment.",
            required_inputs=("ACCOUNT_CONTEXT",),
        )
    )

    outputs["account_context"] = (
        _computed(
            "account_context",
            _identity_context_inventory(
                context,
                context.get("account"),
                account_rows,
            ),
            domain="ACCOUNT_CONTEXT",
            methodology="claim-scoped Financial account context inventory built only from explicit account-linked evidence",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=tuple(
                sorted({source for row in account_rows for source in row.get("source_evidence", ())})
            ) or ("CLAIM_SCOPED_EVIDENCE",),
            limitations=(
                "Account identity, environment, provider, platform, operating state and currency are exposed only when explicitly represented."
            ),
        )
        if account_rows or context.all_objects()
        else _unavailable(
            "account_context",
            domain="ACCOUNT_CONTEXT",
            reason="No claim-scoped Financial evidence was supplied for account context materialization.",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        )
    )

    # ------------------------------------------------------------------
    # Generic explicitly observed financial statement fields
    # ------------------------------------------------------------------
    def latest_numeric(
        key: str,
        *evidence_keys: str,
        field_names: tuple[str, ...],
    ) -> AnalyticsOutput:
        values: list[float] = []
        sources: list[str] = []
        for evidence_key in evidence_keys:
            collection = context.get(evidence_key)
            field_values = _values(collection, *field_names)
            if field_values:
                values.extend(field_values)
                sources.append(evidence_key)
        if values:
            latest_keys = {
                "cash_balance",
                "assets",
                "liabilities",
                "net_income",
            }
            return _computed(
                key,
                values[-1] if key in latest_keys else sum(values),
                domain="FINANCIAL_ANALYTICS",
                methodology="explicitly observed financial values; no synthetic accounting reconstruction",
                required_inputs=tuple(evidence_keys),
                source_evidence=tuple(sources),
            )
        return _unavailable(
            key,
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit supporting financial field was supplied.",
            required_inputs=tuple(evidence_keys),
        )

    outputs["revenue"] = latest_numeric(
        "revenue",
        "financial",
        "financial_statements",
        "revenues",
        field_names=("revenue", "gross_revenue", "total_revenue", "reported_revenue"),
    )
    outputs["gross_profit"] = latest_numeric(
        "gross_profit",
        "financial",
        "financial_statements",
        "revenues",
        field_names=("gross_profit", "reported_gross_profit"),
    )
    outputs["net_income"] = latest_numeric(
        "net_income",
        "financial",
        "financial_statements",
        field_names=("net_income", "net_profit", "reported_net_income"),
    )
    outputs["assets"] = latest_numeric(
        "assets",
        "financial",
        "financial_statements",
        "assets",
        field_names=("assets", "total_assets", "reported_assets"),
    )
    outputs["liabilities"] = latest_numeric(
        "liabilities",
        "financial",
        "financial_statements",
        "liabilities",
        field_names=("liabilities", "total_liabilities", "reported_liabilities"),
    )

    cash_flow_values = _values(
        context.get("cash_flows"),
        "cash_flow",
        "net_cash_flow",
        "amount",
    )
    outputs["cash_flow"] = (
        _computed(
            "cash_flow",
            sum(cash_flow_values),
            domain="FINANCIAL_ANALYTICS",
            methodology="sum of explicitly observed cash-flow amounts",
            required_inputs=("CASH_FLOW",),
            source_evidence=("cash_flows",),
        )
        if cash_flow_values
        else _unavailable(
            "cash_flow",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit cash-flow evidence supplied.",
            required_inputs=("CASH_FLOW",),
        )
    )

    # ------------------------------------------------------------------
    # Balance / cash observations
    # ------------------------------------------------------------------
    balance_objects = context.get("balances")
    cash_balance_objects = context.get("cash_balances")

    balance_points = _timestamped_values(
        balance_objects,
        "balance",
        "account_balance",
        "available_balance",
        "ledger_balance",
        "booked_balance",
    )
    if not balance_points and balance_objects:
        ordered_values = _values(
            balance_objects,
            "balance",
            "account_balance",
            "available_balance",
            "ledger_balance",
            "booked_balance",
        )
        balance_series = tuple(
            {"label": f"Observation {index + 1}", "value": value}
            for index, value in enumerate(ordered_values)
        )
    else:
        balance_series = tuple(
            {"timestamp": timestamp.isoformat(), "value": value}
            for timestamp, value in balance_points
        )

    latest_balance = balance_points[-1][1] if balance_points else (
        _values(balance_objects, "balance", "account_balance", "available_balance", "ledger_balance", "booked_balance")[-1]
        if _values(balance_objects, "balance", "account_balance", "available_balance", "ledger_balance", "booked_balance")
        else None
    )
    outputs["balance_observation_count"] = _computed(
        "balance_observation_count",
        len(balance_objects),
        domain="FINANCIAL_ANALYTICS",
        methodology="count of explicitly observed BALANCE evidence objects",
        required_inputs=("BALANCE",),
        source_evidence=("balances",),
    ) if balance_objects else _unavailable(
        "balance_observation_count",
        domain="FINANCIAL_ANALYTICS",
        reason="No explicit BALANCE evidence supplied.",
        required_inputs=("BALANCE",),
    )
    outputs["latest_balance"] = (
        _computed(
            "latest_balance",
            latest_balance,
            domain="FINANCIAL_ANALYTICS",
            methodology="latest explicit balance observation; timestamp ordering when supplied",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
        if latest_balance is not None
        else _unavailable(
            "latest_balance",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit balance value supplied.",
            required_inputs=("BALANCE",),
        )
    )
    outputs["balance_change"] = (
        _computed(
            "balance_change",
            balance_points[-1][1] - balance_points[0][1],
            domain="FINANCIAL_ANALYTICS",
            methodology="latest minus earliest explicitly observed balance within the claim scope",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
        if len(balance_points) >= 2
        else _unavailable(
            "balance_change",
            domain="FINANCIAL_ANALYTICS",
            reason="Requires at least two timestamped balance observations.",
            required_inputs=("BALANCE",),
        )
    )
    outputs["balance_series"] = (
        _computed(
            "balance_series",
            balance_series,
            domain="FINANCIAL_ANALYTICS",
            methodology="explicit balance observations ordered by source timestamp where available",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
        if balance_series
        else _unavailable(
            "balance_series",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit balance observations supplied.",
            required_inputs=("BALANCE",),
        )
    )

    cash_points = _timestamped_values(
        cash_balance_objects,
        "cash_balance",
        "available_cash",
        "cash",
        "available_balance",
        "balance",
    )
    cash_source = "cash_balances"
    if not cash_points:
        cash_points = _timestamped_values(
            balance_objects,
            "cash_balance",
            "available_cash",
            "cash",
        )
        cash_source = "balances"

    if cash_points:
        cash_series = tuple(
            {"timestamp": timestamp.isoformat(), "value": value}
            for timestamp, value in cash_points
        )
        latest_cash = cash_points[-1][1]
    else:
        fallback_cash_values = _values(
            cash_balance_objects,
            "cash_balance",
            "available_cash",
            "cash",
            "available_balance",
            "balance",
        )
        if not fallback_cash_values:
            fallback_cash_values = _values(
                balance_objects,
                "cash_balance",
                "available_cash",
                "cash",
            )
            cash_source = "balances"
        latest_cash = fallback_cash_values[-1] if fallback_cash_values else None
        cash_series = tuple(
            {"label": f"Observation {index + 1}", "value": value}
            for index, value in enumerate(fallback_cash_values)
        )

    outputs["cash_balance"] = (
        _computed(
            "cash_balance",
            latest_cash,
            domain="FINANCIAL_ANALYTICS",
            methodology="latest explicit cash balance observation",
            required_inputs=("CASH_BALANCE", "BALANCE"),
            source_evidence=(cash_source,),
        )
        if latest_cash is not None
        else _unavailable(
            "cash_balance",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit cash balance evidence supplied.",
            required_inputs=("CASH_BALANCE", "BALANCE"),
        )
    )
    cash_observation_count = len(cash_points)
    cash_observation_source = (
        "cash_balances" if cash_balance_objects and _timestamped_values(
            cash_balance_objects,
            "cash_balance",
            "available_cash",
            "cash",
            "available_balance",
            "balance",
        ) else cash_source
    )
    outputs["cash_balance_observation_count"] = (
        _computed(
            "cash_balance_observation_count",
            cash_observation_count,
            domain="FINANCIAL_ANALYTICS",
            methodology="count of explicit cash balance observations from the canonical source used for cash-balance analytics",
            required_inputs=("CASH_BALANCE", "BALANCE"),
            source_evidence=(cash_observation_source,),
        )
        if cash_observation_count
        else _unavailable(
            "cash_balance_observation_count",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit cash balance observations supplied.",
            required_inputs=("CASH_BALANCE", "BALANCE"),
        )
    )
    outputs["cash_balance_series"] = (
        _computed(
            "cash_balance_series",
            cash_series,
            domain="FINANCIAL_ANALYTICS",
            methodology="explicit cash balance observations ordered by source timestamp where available",
            required_inputs=("CASH_BALANCE", "BALANCE"),
            source_evidence=(cash_source,),
        )
        if cash_series
        else _unavailable(
            "cash_balance_series",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit cash balance observations supplied.",
            required_inputs=("CASH_BALANCE", "BALANCE"),
        )
    )

    # ------------------------------------------------------------------
    # Deposit / withdrawal funding analytics
    # ------------------------------------------------------------------
    deposits = context.get("deposits")
    withdrawals = context.get("withdrawals")

    # Raw directional collections take precedence. If they are unavailable,
    # consume one semantic transfer collection exactly once to avoid double
    # counting objects that are normalized into both cash_transfer and funding_event.
    funding_rows: list[tuple[datetime | None, float, str, Any]] = []
    funding_source_names: list[str] = []

    def _add_funding(collection: Iterable[Any], direction: str, source_name: str) -> None:
        if not collection:
            return
        funding_source_names.append(source_name)
        for obj in collection:
            amount = _number(
                obj,
                "amount",
                "transfer_amount",
                "funding_amount",
                "value",
            )
            if amount is None:
                continue
            amount = abs(amount)
            timestamp = _observation_timestamp(obj)
            signed = amount if direction == "deposit" else -amount
            funding_rows.append((timestamp, signed, direction, obj))

    if deposits or withdrawals:
        _add_funding(deposits, "deposit", "deposits")
        _add_funding(withdrawals, "withdrawal", "withdrawals")
    else:
        transfer_objects = context.get("cash_transfers")
        if not transfer_objects:
            transfer_objects = context.get("funding_events")
        if transfer_objects:
            funding_source_names.append("cash_transfers_or_funding_events")
            for obj in transfer_objects:
                amount = _number(obj, "amount", "transfer_amount", "funding_amount", "value")
                if amount is None:
                    continue
                activity = (_text(obj, "activity_kind", "direction", "transaction_type", "type", "kind") or "").strip().lower().replace("-", "_").replace(" ", "_")
                if "withdraw" in activity or activity in {"out", "outbound", "debit"}:
                    direction = "withdrawal"
                    signed = -abs(amount)
                elif "deposit" in activity or "fund" in activity or activity in {"in", "inbound", "credit"}:
                    direction = "deposit"
                    signed = abs(amount)
                else:
                    continue
                funding_rows.append((_observation_timestamp(obj), signed, direction, obj))

    deposit_source_population = len(deposits)
    withdrawal_source_population = len(withdrawals)

    deposit_values = [abs(value) for _, value, direction, _ in funding_rows if direction == "deposit"]
    withdrawal_values = [abs(value) for _, value, direction, _ in funding_rows if direction == "withdrawal"]
    numeric_deposit_count = len(deposit_values)
    numeric_withdrawal_count = len(withdrawal_values)
    gross_deposits = sum(deposit_values)
    gross_withdrawals = sum(withdrawal_values)
    net_funding_flow = gross_deposits - gross_withdrawals

    direct_deposit_sources = ("deposits",) if deposit_source_population else tuple(
        dict.fromkeys(name for name in funding_source_names if name != "withdrawals")
    )
    direct_withdrawal_sources = ("withdrawals",) if withdrawal_source_population else tuple(
        dict.fromkeys(name for name in funding_source_names if name != "deposits")
    )

    outputs["deposit_count"] = (
        _computed(
            "deposit_count",
            deposit_source_population,
            domain="FINANCIAL_ANALYTICS",
            methodology="count of explicitly observed direct DEPOSIT records; numeric amount availability is tracked separately for amount-dependent analytics",
            required_inputs=("DEPOSIT",),
            source_evidence=direct_deposit_sources or ("DEPOSIT",),
            metadata={
                "source_population_count": deposit_source_population,
                "numeric_amount_population_count": numeric_deposit_count,
                "amount_complete": numeric_deposit_count == deposit_source_population if deposit_source_population else False,
            },
        )
        if deposit_source_population
        else _unavailable(
            "deposit_count",
            domain="FINANCIAL_ANALYTICS",
            reason="No direct DEPOSIT records were supplied in the claim-scoped Financial source population.",
            required_inputs=("DEPOSIT",),
        )
    )
    outputs["withdrawal_count"] = (
        _computed(
            "withdrawal_count",
            withdrawal_source_population,
            domain="FINANCIAL_ANALYTICS",
            methodology="count of explicitly observed direct WITHDRAWAL records; numeric amount availability is tracked separately for amount-dependent analytics",
            required_inputs=("WITHDRAWAL",),
            source_evidence=direct_withdrawal_sources or ("WITHDRAWAL",),
            metadata={
                "source_population_count": withdrawal_source_population,
                "numeric_amount_population_count": numeric_withdrawal_count,
                "amount_complete": numeric_withdrawal_count == withdrawal_source_population if withdrawal_source_population else False,
            },
        )
        if withdrawal_source_population
        else _unavailable(
            "withdrawal_count",
            domain="FINANCIAL_ANALYTICS",
            reason="No direct WITHDRAWAL records were supplied in the claim-scoped Financial source population.",
            required_inputs=("WITHDRAWAL",),
        )
    )
    outputs["gross_deposits"] = (
        _computed("gross_deposits", gross_deposits, domain="FINANCIAL_ANALYTICS", methodology="sum of explicit numeric deposit amounts", required_inputs=("DEPOSIT",), source_evidence=direct_deposit_sources or tuple(dict.fromkeys(funding_source_names)), metadata={"source_population_count": deposit_source_population, "numeric_amount_population_count": numeric_deposit_count})
        if numeric_deposit_count
        else _unavailable("gross_deposits", domain="FINANCIAL_ANALYTICS", reason="Direct DEPOSIT records exist but no usable numeric deposit amounts were supplied.", required_inputs=("DEPOSIT",))
    )
    outputs["gross_withdrawals"] = (
        _computed("gross_withdrawals", gross_withdrawals, domain="FINANCIAL_ANALYTICS", methodology="sum of explicit numeric withdrawal amounts", required_inputs=("WITHDRAWAL",), source_evidence=direct_withdrawal_sources or tuple(dict.fromkeys(funding_source_names)), metadata={"source_population_count": withdrawal_source_population, "numeric_amount_population_count": numeric_withdrawal_count})
        if numeric_withdrawal_count
        else _unavailable("gross_withdrawals", domain="FINANCIAL_ANALYTICS", reason="Direct WITHDRAWAL records exist but no usable numeric withdrawal amounts were supplied.", required_inputs=("WITHDRAWAL",))
    )
    outputs["net_funding_flow"] = (
        _computed("net_funding_flow", net_funding_flow, domain="FINANCIAL_ANALYTICS", methodology="gross deposits minus gross withdrawals from explicit numeric directional funding records", required_inputs=("DEPOSIT", "WITHDRAWAL"), source_evidence=tuple(dict.fromkeys(funding_source_names)))
        if numeric_deposit_count or numeric_withdrawal_count
        else _unavailable("net_funding_flow", domain="FINANCIAL_ANALYTICS", reason="Direct funding records may exist, but no usable numeric directional funding amounts were supplied.", required_inputs=("DEPOSIT", "WITHDRAWAL"))
    )
    outputs["funding_activity_count"] = (
        _computed("funding_activity_count", deposit_source_population + withdrawal_source_population, domain="FINANCIAL_ANALYTICS", methodology="count of explicit direct directional funding observations", required_inputs=("DEPOSIT", "WITHDRAWAL"), source_evidence=tuple(dict.fromkeys(name for name in ("deposits" if deposit_source_population else None, "withdrawals" if withdrawal_source_population else None, *funding_source_names) if name)), metadata={"deposit_source_population_count": deposit_source_population, "withdrawal_source_population_count": withdrawal_source_population})
        if deposit_source_population or withdrawal_source_population
        else _unavailable("funding_activity_count", domain="FINANCIAL_ANALYTICS", reason="No explicit direct directional funding observations were supplied.", required_inputs=("DEPOSIT", "WITHDRAWAL"))
    )

    funding_rows.sort(key=lambda item: _datetime_order_key(item[0]) if item[0] is not None else float("inf"))
    funding_series = tuple(
        (
            {"timestamp": timestamp.isoformat(), "value": signed, "direction": direction}
            if timestamp is not None
            else {"label": f"Observation {index + 1}", "value": signed, "direction": direction}
        )
        for index, (timestamp, signed, direction, _) in enumerate(funding_rows)
    )
    outputs["funding_flow_series"] = (
        _computed(
            "funding_flow_series",
            funding_series,
            domain="FINANCIAL_ANALYTICS",
            methodology="explicit deposit and withdrawal observations plotted as signed funding flow",
            required_inputs=("DEPOSIT", "WITHDRAWAL"),
            source_evidence=tuple(dict.fromkeys(funding_source_names)),
            limitations=(
                "Untimed funding records remain count/sum inputs but are labeled as observation-order points rather than assigned synthetic timestamps."
            ),
        )
        if funding_series
        else _unavailable(
            "funding_flow_series",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit deposit/withdrawal funding observations were supplied.",
            required_inputs=("DEPOSIT", "WITHDRAWAL"),
        )
    )

    # ------------------------------------------------------------------
    # Evidence coverage diagnostics
    # ------------------------------------------------------------------
    financial_evidence_keys = (
        "cash_balances",
        "balances",
        "settlement_confirmations",
        "custody_holdings",
        "deposits",
        "withdrawals",
        "cash_transfers",
        "funding_events",
        "margins",
        "buying_power",
        "corporate_actions",
        "adjustments",
        "payments",
        "dividend_income",
        "fee_commissions",
        "financial_statements",
    )
    observed_financial_keys = tuple(
        key for key in financial_evidence_keys if context.get(key)
    )
    financial_coverage = (
        len(observed_financial_keys) / len(financial_evidence_keys)
        if financial_evidence_keys
        else None
    )
    outputs["financial_evidence_coverage"] = _computed(
        "financial_evidence_coverage",
        financial_coverage,
        domain="FINANCIAL_ANALYTICS",
        methodology="observed financial evidence families divided by the bounded Financial DAS evidence-family inventory",
        required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        source_evidence=tuple(observed_financial_keys),
        limitations=(
            "This is an evidence-family observation ratio, not a sufficiency or verification score."
        ),
    )

    funding_keys = ("deposits", "withdrawals", "cash_transfers", "funding_events")
    observed_funding_keys = tuple(key for key in funding_keys if context.get(key))
    funding_coverage = len(observed_funding_keys) / len(funding_keys)
    outputs["funding_evidence_coverage"] = _computed(
        "funding_evidence_coverage",
        funding_coverage,
        domain="FINANCIAL_ANALYTICS",
        methodology="observed directional funding evidence families divided by the bounded funding evidence inventory",
        required_inputs=("DEPOSIT", "WITHDRAWAL"),
        source_evidence=observed_funding_keys,
        limitations=(
            "The ratio describes observed funding evidence families and does not assert reconciliation or completeness."
        ),
    )

    return outputs


def _as_sequence(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, tuple):
        return value
    if isinstance(value, list):
        return tuple(value)
    if isinstance(value, Mapping):
        return (value,)
    try:
        return tuple(value)
    except TypeError:
        return (value,)


def _explicit_symbol_from_object(obj: Any) -> tuple[str, ...]:
    """Return only explicitly supplied symbol identifiers from one record."""
    values: list[str] = []

    direct = _read(obj, "symbol", "symbols")
    if isinstance(direct, (list, tuple, set)):
        values.extend(
            str(item).strip()
            for item in direct
            if str(item).strip()
        )
    elif direct is not None and str(direct).strip():
        values.append(str(direct).strip())

    for container_name in ("instrument", "trade", "trading"):
        container = _read(obj, container_name)
        if not isinstance(container, Mapping):
            continue
        value = container.get("symbol")
        if isinstance(value, (list, tuple, set)):
            values.extend(
                str(item).strip()
                for item in value
                if str(item).strip()
            )
        elif value is not None and str(value).strip():
            values.append(str(value).strip())

    return tuple(dict.fromkeys(values))


def _explicit_trading_symbols(
    *,
    symbols: tuple[Any, ...],
    orders: tuple[Any, ...],
    executions: tuple[Any, ...],
    positions: tuple[Any, ...],
    trades: tuple[Any, ...],
) -> tuple[str, ...]:
    """Collect distinct explicit symbol identifiers from claim-scoped inputs."""
    values: list[str] = []

    # A separately materialized SYMBOL collection remains valid input.
    for item in symbols:
        values.extend(_explicit_symbol_from_object(item))

    # Activity records may also contain explicit instrument symbols. These are
    # counted as observed identifiers only; they do not become SYMBOL evidence.
    for collection in (orders, executions, positions, trades):
        for item in collection:
            values.extend(_explicit_symbol_from_object(item))

    return tuple(dict.fromkeys(values))


def _trading_order_to_trade_conversion(
    *,
    orders: tuple[Any, ...],
    trades: tuple[Any, ...],
) -> AnalyticsOutput:
    """
    Compute order-to-trade conversion from explicit order linkage only.

    A trade is matched to an order only when both sides expose an explicit
    canonical order identifier. Count ratios between independent populations
    are not used because one order may legitimately generate multiple fills/trades.
    """
    required_inputs = ("ORDER", "TRADE")
    if not orders or not trades:
        return _unavailable(
            "order_to_trade_conversion",
            domain="TRADING_ANALYTICS",
            reason="Requires both ORDER and TRADE evidence.",
            required_inputs=required_inputs,
        )

    order_ids = {
        order_id
        for order in orders
        if (
            order_id := _text(
                order,
                "order_id",
                "orderId",
                "id",
            )
        )
    }
    trade_order_ids = {
        order_id
        for trade in trades
        if (
            order_id := _text(
                trade,
                "order_id",
                "orderId",
                "parent_order_id",
                "order",
            )
        )
    }

    if not order_ids or not trade_order_ids:
        return _unavailable(
            "order_to_trade_conversion",
            domain="TRADING_ANALYTICS",
            reason=(
                "Explicit order identifiers are required on both ORDER and "
                "TRADE evidence to calculate this linkage ratio."
            ),
            required_inputs=required_inputs,
        )

    matched_orders = len(order_ids & trade_order_ids)
    denominator = len(order_ids)
    return _computed(
        "order_to_trade_conversion",
        matched_orders / denominator,
        domain="TRADING_ANALYTICS",
        methodology=(
            "distinct claim-scoped orders with at least one explicitly linked "
            "trade divided by distinct claim-scoped orders with identifiers"
        ),
        required_inputs=required_inputs,
        source_evidence=("orders", "trades"),
    )


def trading_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """
    Structural analytics for Trading claims.

    TPS remains the owner of trading-performance statistics. DAS derives only
    structural measures directly supported by the Trading evidence contract.
    """
    orders = _as_sequence(context.get("orders"))
    executions = _as_sequence(context.get("executions"))
    positions = _as_sequence(context.get("positions"))
    symbols = _as_sequence(context.get("symbols"))
    trades = _as_sequence(context.get("trades"))
    observed_symbols = _explicit_trading_symbols(
        symbols=symbols,
        orders=orders,
        executions=executions,
        positions=positions,
        trades=trades,
    )

    outputs: dict[str, AnalyticsOutput] = {
        "order_count": (
            _computed(
                "order_count",
                len(orders),
                domain="TRADING_ANALYTICS",
                methodology="count of claim-scoped order observations",
                required_inputs=("ORDER",),
                source_evidence=("orders",),
            )
            if orders
            else _unavailable(
                "order_count",
                domain="TRADING_ANALYTICS",
                reason="No claim-scoped ORDER evidence is available.",
                required_inputs=("ORDER",),
            )
        ),
        "execution_count": (
            _computed(
                "execution_count",
                len(executions),
                domain="TRADING_ANALYTICS",
                methodology="count of claim-scoped execution observations",
                required_inputs=("EXECUTION",),
                source_evidence=("executions",),
            )
            if executions
            else _unavailable(
                "execution_count",
                domain="TRADING_ANALYTICS",
                reason="No claim-scoped EXECUTION evidence is available.",
                required_inputs=("EXECUTION",),
            )
        ),
        "position_count": (
            _computed(
                "position_count",
                len(positions),
                domain="TRADING_ANALYTICS",
                methodology="count of claim-scoped position observations",
                required_inputs=("POSITION",),
                source_evidence=("positions",),
            )
            if positions
            else _unavailable(
                "position_count",
                domain="TRADING_ANALYTICS",
                reason="No claim-scoped POSITION evidence is available.",
                required_inputs=("POSITION",),
            )
        ),
        "symbol_count": (
            _computed(
                "symbol_count",
                len(observed_symbols),
                domain="TRADING_ANALYTICS",
                methodology=(
                    "count of distinct symbol identifiers explicitly observed "
                    "in claim-scoped trading evidence"
                ),
                required_inputs=("ORDER", "EXECUTION", "POSITION", "TRADE"),
                source_evidence=(
                    "symbols",
                    "orders",
                    "executions",
                    "positions",
                    "trades",
                ),
            )
            if observed_symbols
            else _unavailable(
                "symbol_count",
                domain="TRADING_ANALYTICS",
                reason=(
                    "No explicit symbol identifier is available in the "
                    "claim-scoped trading evidence."
                ),
                required_inputs=("ORDER", "EXECUTION", "POSITION", "TRADE"),
            )
        ),
        "order_to_trade_conversion": _trading_order_to_trade_conversion(
            orders=orders,
            trades=trades,
        ),
    }
    return outputs


def due_diligence_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """
    Cross-pillar institutional due-diligence analytics.

    The DD domain consumes explicit canonical lower-pillar analytics, Registry
    evidence-record projections, TVS verification-result projections, and
    explicit Audit & Integrity records, and TVS verification-result projections.
    It does not recalculate Identity, Financial, Trading, or Governance analytics
    and does not produce a competing trust score.
    """
    metadata = dict(context.metadata or {})
    claim_inputs = metadata.get("claim_inputs")
    claim_inputs_seq = _as_sequence(claim_inputs)

    # Due Diligence also surfaces the same explicit account/environment context
    # available to operational claims. This is contextual evidence projection,
    # not a new verification or identity decision.
    accounts = tuple(context.get("account"))
    account_rows = _identity_account_context_projection(accounts, context)
    account_rows = _identity_enrich_account_rows_from_claim_evidence(
        context,
        account_rows,
    )

    required_pillars = ("IDENTITY", "FINANCIAL", "TRADING", "RISK")
    supporting_pillars = ("GOVERNANCE",)
    all_pillars = required_pillars + supporting_pillars

    present_pillars = {
        str(_read(item, "claim_type", "type", default="")).strip().upper()
        for item in claim_inputs_seq
        if _read(item, "claim_type", "type", default=None) is not None
    }

    claim_count = len(claim_inputs_seq)
    evidence_records = _as_sequence(
        context.get("evidence_record")
        or context.get("evidence_records")
        or metadata.get("evidence_records")
    )

    verification_results = _as_sequence(
        context.get("verification_result")
        or context.get("verification_results")
        or metadata.get("verification_results")
    )
    verification_enumerated = bool(metadata.get("verification_results_enumerated"))

    pillar_analytics = metadata.get("cross_pillar_analytics")
    if not isinstance(pillar_analytics, Mapping):
        pillar_analytics = {}

    def _pillar_snapshot(name: str) -> Mapping[str, Any]:
        value = pillar_analytics.get(name)
        return value if isinstance(value, Mapping) else {}

    def _analytics_coverage(name: str) -> float | None:
        snap = _pillar_snapshot(name)
        explicit = snap.get("analytical_coverage_ratio")
        try:
            if explicit is not None:
                value = float(explicit)
                if 0.0 <= value <= 1.0:
                    return value
        except (TypeError, ValueError):
            pass

        states = snap.get("domain_output_states")
        if not isinstance(states, Mapping) or not states:
            return None
        values = [str(v or "").upper() for v in states.values()]
        computed = sum(v == "COMPUTED" for v in values)
        return computed / len(values)

    pillar_coverages = {name: _analytics_coverage(name) for name in all_pillars}
    available_pillar_coverages = [v for v in pillar_coverages.values() if v is not None]

    verified_required_count = sum(
        1
        for result in verification_results
        if str(_read(result, "claim_type", "type", default="")).upper()
        in required_pillars
    )
    present_required_count = sum(
        1 for pillar in required_pillars if pillar in present_pillars
    )

    audit_events = _as_sequence(
        context.get("audit_events") or metadata.get("audit_events")
    )

    def _governance_output_value(key: str) -> tuple[Any, str | None]:
        snap = _pillar_snapshot("GOVERNANCE")
        outputs = snap.get("domain_outputs")
        states = snap.get("domain_output_states")
        if not isinstance(outputs, Mapping):
            outputs = {}
        if not isinstance(states, Mapping):
            states = {}
        state = str(states.get(key, "")).upper() if states.get(key) is not None else None
        return outputs.get(key), state

    def _count_gap_states() -> int | None:
        if not pillar_analytics:
            return None
        gap_count = 0
        observed_any = False
        for snapshot in pillar_analytics.values():
            if not isinstance(snapshot, Mapping):
                continue
            states = snapshot.get("domain_output_states")
            if not isinstance(states, Mapping):
                continue
            observed_any = True
            gap_count += sum(
                str(state or "").upper() in {"UNAVAILABLE", "INSUFFICIENT", "UNKNOWN"}
                for state in states.values()
            )
        return gap_count if observed_any else None

    def _computed_ratio(
        key: str,
        value: float,
        *,
        methodology: str,
        required_inputs: tuple[str, ...],
        source_evidence: tuple[str, ...],
        limitations: tuple[str, ...] = (),
        metadata: Mapping[str, Any] | None = None,
    ) -> AnalyticsOutput:
        return _computed(
            key,
            max(0.0, min(1.0, value)),
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology=methodology,
            required_inputs=required_inputs,
            source_evidence=source_evidence,
            limitations=limitations,
            metadata=metadata,
        )

    outputs: dict[str, AnalyticsOutput] = {
        "claim_count": _computed(
            "claim_count",
            claim_count,
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="explicit lower-pillar claim input count",
            required_inputs=("CLAIM",),
            source_evidence=("claim_inputs",),
        ),
        "evidence_record_count": _computed(
            "evidence_record_count",
            len(evidence_records),
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="count of explicitly materialized claim-scoped Evidence Registry records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
        ) if metadata.get("evidence_records_enumerated", False) else _unavailable(
            "evidence_record_count",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit claim-scoped Evidence Registry record enumeration was supplied.",
            required_inputs=("EVIDENCE_RECORD",),
        ),
        "verification_result_count": _computed(
            "verification_result_count",
            len(verification_results),
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="count of explicitly materialized TVS verification results for dependent claim versions",
            required_inputs=("VERIFICATION_RESULT",),
            source_evidence=("verification_results",),
        ) if verification_enumerated else _unavailable(
            "verification_result_count",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="The dependent claim versions were not explicitly enumerated for TVS verification results.",
            required_inputs=("VERIFICATION_RESULT",),
        ),
        "audit_coverage": _computed(
            "audit_coverage",
            min(1.0, len(audit_events) / claim_count) if claim_count else 0.0,
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="claim-scoped audit-event count divided by explicit dependent claim input count",
            required_inputs=("CLAIM", "AUDIT_EVENT"),
            source_evidence=("claim_inputs", "audit_events"),
        ) if claim_count > 0 and bool(metadata.get("audit_events_enumerated")) else _unavailable(
            "audit_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="Audit events were not explicitly enumerated for the claim-scoped Due Diligence snapshot.",
            required_inputs=("CLAIM", "AUDIT_EVENT"),
        ),
    }

    # Account & Operating Environment (explicit contextual evidence)
    # --------------------------------------------------------------
    account_identifiers: list[str] = []
    for row in account_rows:
        identifiers = tuple(row.get("account_id_values") or ()) or tuple(
            row.get("account_name_values") or ()
        )
        if identifiers:
            account_identifiers.append(str(identifiers[0]))
    account_identifiers = list(dict.fromkeys(account_identifiers))

    outputs["accounts"] = (
        _computed(
            "accounts",
            tuple(account_identifiers),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers/names consolidated from claim-scoped ACCOUNT evidence",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        )
        if account_identifiers
        else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identity evidence supplied.",
            required_inputs=("ACCOUNT",),
        )
    )

    explicit_scope_values: list[str] = []
    for row in account_rows:
        for value in tuple(row.get("account_scope_values") or ()) + tuple(
            row.get("environment_values") or ()
        ):
            if value and str(value) not in explicit_scope_values:
                explicit_scope_values.append(str(value))

    outputs["account_scope"] = (
        _computed(
            "account_scope",
            tuple(explicit_scope_values),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account scope/type/environment attributes only",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        )
        if explicit_scope_values
        else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account scope, account type, environment, or account_environment attribute supplied.",
            required_inputs=("ACCOUNT",),
        )
    )

    account_state_observations = _account_state_observations(account_rows)
    outputs["account_operating_state"] = (
        _computed(
            "account_operating_state",
            account_state_observations,
            domain="ACCOUNT_CONTEXT",
            methodology="account-scoped operating state from explicit account identity plus explicit operating-state or environment attributes",
            required_inputs=("ACCOUNT",),
            source_evidence=tuple(
                sorted({
                    source
                    for row in account_state_observations
                    for source in (row.get("source_evidence") or ("account",))
                })
            ) or ("account",),
        )
        if account_state_observations
        else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identity/name paired with an explicit operating state or environment was supplied.",
            required_inputs=("ACCOUNT",),
        )
    )

    context_inventory = _identity_context_inventory(
        context,
        accounts,
        account_rows,
    )
    outputs["account_context"] = (
        _computed(
            "account_context",
            context_inventory,
            domain="ACCOUNT_CONTEXT",
            methodology="claim-scoped Due Diligence account context inventory built from explicit ACCOUNT fields and explicit provider attribution on canonical evidence",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("account", "claim_scoped_evidence"),
            limitations=(
                "Account identity, environment, provider, platform, operating state and currency are surfaced only when explicitly represented. No ownership, provider relationship, account relationship, authentication relationship, or currency value is inferred.",
            ),
        )
        if account_rows or context.all_objects()
        else _unavailable(
            "account_context",
            domain="ACCOUNT_CONTEXT",
            reason="No claim-scoped evidence was supplied for the Due Diligence account context inventory.",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        )
    )

    context_dimensions = (
        "environment_values",
        "operating_state_values",
        "provider_values",
        "platform_values",
        "broker_server_values",
        "currency_values",
    )
    if account_rows:
        explicit_dimensions = sum(
            1
            for row in account_rows
            for field in context_dimensions
            if row.get(field)
        )
        denominator = len(account_rows) * len(context_dimensions)
        account_context_completeness = explicit_dimensions / denominator if denominator else 0.0
        outputs["account_context_completeness"] = _computed(
            "account_context_completeness",
            account_context_completeness,
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account context dimensions represented per account row; dimensions are environment, operating state, provider, platform, broker server and currency",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
            limitations=(
                "Observability/completeness of explicit account context only; not a governance or verification score.",
            ),
            metadata={"label": "Account Context Completeness", "unit": "RATE", "display_unit": "%"},
        )
    else:
        outputs["account_context_completeness"] = _unavailable(
            "account_context_completeness",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account context rows were supplied.",
            required_inputs=("ACCOUNT",),
        )

    outputs["required_pillar_coverage"] = _computed(
        "required_pillar_coverage",
        len([p for p in required_pillars if p in present_pillars]) / len(required_pillars),
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="observed required lower-pillar claim inputs divided by the four required cross-pillar dependencies",
        required_inputs=("IDENTITY_CLAIM", "FINANCIAL_CLAIM", "TRADING_CLAIM", "RISK_CLAIM"),
        source_evidence=("claim_inputs",),
    )
    outputs["supporting_pillar_coverage"] = _computed(
        "supporting_pillar_coverage",
        len([p for p in supporting_pillars if p in present_pillars]) / len(supporting_pillars),
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="observed supporting lower-pillar claim inputs divided by the supporting dependency set",
        required_inputs=("GOVERNANCE_CLAIM",),
        source_evidence=("claim_inputs",),
    )
    outputs["cross_pillar_coverage"] = _computed(
        "cross_pillar_coverage",
        len([p for p in all_pillars if p in present_pillars]) / len(all_pillars),
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="observed lower-pillar claim inputs divided by the complete Due Diligence dependency set",
        required_inputs=("CROSS_PILLAR_CLAIMS",),
        source_evidence=("claim_inputs",),
    )

    pillar_keys = {
        "identity_analytics_coverage": "IDENTITY",
        "financial_analytics_coverage": "FINANCIAL",
        "trading_analytics_coverage": "TRADING",
        "risk_analytics_coverage": "RISK",
        "governance_analytics_coverage": "GOVERNANCE",
    }
    for output_key, pillar in pillar_keys.items():
        value = pillar_coverages.get(pillar)
        outputs[output_key] = (
            _computed_ratio(
                output_key,
                value,
                methodology=f"explicit COMPUTED output states from the materialized {pillar} DAS claim snapshot",
                required_inputs=(f"{pillar}_ANALYTICS",),
                source_evidence=("cross_pillar_analytics",),
            )
            if value is not None
            else _unavailable(
                output_key,
                domain="DUE_DILIGENCE_ANALYTICS",
                reason=f"No explicit {pillar} claim-scoped DAS analytics snapshot is available.",
                required_inputs=(f"{pillar}_ANALYTICS",),
            )
        )

    outputs["analytical_coverage"] = (
        _computed_ratio(
            "analytical_coverage",
            sum(available_pillar_coverages) / len(available_pillar_coverages),
            methodology="mean analytical coverage across dependent lower-pillar DAS snapshots that are explicitly materialized",
            required_inputs=("LOWER_PILLAR_ANALYTICS",),
            source_evidence=("cross_pillar_analytics",),
        )
        if available_pillar_coverages
        else _unavailable(
            "analytical_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No dependent lower-pillar DAS analytics snapshots are available.",
            required_inputs=("LOWER_PILLAR_ANALYTICS",),
        )
    )

    outputs["verification_coverage"] = (
        _computed_ratio(
            "verification_coverage",
            verified_required_count / present_required_count,
            methodology="explicit TVS verification results divided by observed required lower-pillar claim versions",
            required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
            source_evidence=("verification_results", "claim_inputs"),
        )
        if verification_enumerated and present_required_count > 0
        else _unavailable(
            "verification_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="Explicit TVS result enumeration for the observed required lower-pillar claim versions is unavailable.",
            required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
        )
    )

    outputs["evidence_coverage"] = (
        _computed_ratio(
            "evidence_coverage",
            min(1.0, len(evidence_records) / max(1, claim_count)),
            methodology="explicit claim-scoped Registry evidence-record count relative to dependent claim input count",
            required_inputs=("EVIDENCE_RECORD", "CLAIM"),
            source_evidence=("evidence_record", "claim_inputs"),
        )
        if metadata.get("evidence_records_enumerated", False) and claim_count > 0
        else _unavailable(
            "evidence_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit claim-scoped Evidence Registry record enumeration is available.",
            required_inputs=("EVIDENCE_RECORD", "CLAIM"),
        )
    )

    # --------------------------------------------------------------
    # Verification quality / breadth
    # --------------------------------------------------------------
    required_verification_results = [
        result
        for result in verification_results
        if str(_read(result, "claim_type", "type", default="")).strip().upper()
        in required_pillars
    ]

    explicit_bands = [
        str(_read(result, "verification_band", default="")).strip().upper()
        for result in required_verification_results
        if str(_read(result, "verification_band", default="")).strip()
    ]
    verification_states = [
        str(_read(result, "verification_state", "state", default="")).strip().upper()
        for result in required_verification_results
        if str(_read(result, "verification_state", "state", default="")).strip()
    ]

    # Preserve the exact explicit TVS labels rather than collapsing them into a
    # synthetic quality score. A band is preferred; otherwise the explicitly
    # supplied verification state is used as the displayed category.
    tvs_label_counts: dict[str, int] = {}
    for result in required_verification_results:
        band = str(_read(result, "verification_band", default="")).strip().upper()
        state = str(_read(result, "verification_state", "state", default="")).strip().upper()
        label = band or state
        if label:
            tvs_label_counts[label] = tvs_label_counts.get(label, 0) + 1

    tvs_quality_text = (
        " · ".join(
            f"{count} {label}"
            for label, count in sorted(
                tvs_label_counts.items(),
                key=lambda item: item[0],
            )
        )
        if tvs_label_counts
        else ""
    )

    lowest_band_order = {
        "BLOCKED": 0,
        "INCONCLUSIVE": 1,
        "INSUFFICIENT": 2,
        "LIMITED": 3,
        "DEVELOPING": 4,
        "CONDITIONAL": 5,
        "PARTIAL": 6,
        "STANDARD": 7,
        "STRONG": 8,
        "SUPPORTED": 9,
        "VERIFIED": 10,
    }
    lowest_tvs_band = (
        min(explicit_bands, key=lambda value: lowest_band_order.get(value, 99))
        if explicit_bands
        else None
    )

    # Canonical TVS states considered critical for DD interpretation.
    # Do not infer severity from numeric scores or from unrelated metrics.
    critical_states = frozenset({
        "BLOCKED",
        "INCONCLUSIVE",
        "CONTEXT_INCOMPLETE",
        "INSUFFICIENT",
    })

    critical_verification_exception_count = sum(
        1
        for result in required_verification_results
        if (
            str(_read(result, "verification_state", "state", default="")).strip().upper()
            in critical_states
            or str(_read(result, "verification_band", default="")).strip().upper()
            in critical_states
        )
    )

    snapshot_materialized_count = int(
        metadata.get("cross_pillar_snapshot_materialized_count", 0) or 0
    )
    dependency_materialization_coverage = (
        snapshot_materialized_count / claim_count
        if claim_count > 0
        else None
    )

    # Integrity is based only on explicit fingerprints/provenance on the
    # claim-scoped Registry records. Audit coverage remains separately
    # claim-scoped; the combined metric is intentionally the conservative
    # minimum rather than an invented average.
    integrity_marked_count = 0
    for record in evidence_records:
        nested = _read(record, "registry_record", default=None)
        explicit_hash = (
            _read(record, "evidence_hash", "payload_hash", "hash", default=None)
            or _read(nested, "evidence_hash", "payload_hash", "hash", default=None)
        )
        provenance = (
            _read(record, "provenance_payload", "provenance", default=None)
            or _read(nested, "provenance_payload", "provenance", default=None)
        )
        if explicit_hash or (isinstance(provenance, Mapping) and provenance):
            integrity_marked_count += 1

    evidence_integrity_coverage = (
        integrity_marked_count / len(evidence_records)
        if evidence_records
        else None
    )
    audit_event_coverage = (
        min(1.0, len(audit_events) / claim_count)
        if claim_count > 0 and bool(metadata.get("audit_events_enumerated"))
        else None
    )
    audit_integrity_coverage = (
        min(audit_event_coverage, evidence_integrity_coverage)
        if audit_event_coverage is not None and evidence_integrity_coverage is not None
        else None
    )

    outputs["dependency_materialization_coverage"] = (
        _computed_ratio(
            "dependency_materialization_coverage",
            dependency_materialization_coverage,
            methodology="materialized dependent lower-pillar snapshots divided by observed DD dependency claims",
            required_inputs=("CROSS_PILLAR_SNAPSHOTS",),
            source_evidence=("cross_pillar_projection",),
        )
        if dependency_materialization_coverage is not None
        else _unavailable(
            "dependency_materialization_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="Dependent lower-pillar materialization count was not explicitly supplied.",
            required_inputs=("CROSS_PILLAR_SNAPSHOTS",),
        )
    )

    outputs["verified_required_pillar_count"] = _computed(
        "verified_required_pillar_count",
        verified_required_count,
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="count of required lower-pillar claim versions with an explicit TVS verification result",
        required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
        source_evidence=("verification_results", "claim_inputs"),
    )

    outputs["tvs_verification_breadth"] = (
        _computed_ratio(
            "tvs_verification_breadth",
            verified_required_count / present_required_count,
            methodology="explicit TVS verification results divided by observed required lower-pillar claim versions",
            required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
            source_evidence=("verification_results", "claim_inputs"),
        )
        if verification_enumerated and present_required_count > 0
        else _unavailable(
            "tvs_verification_breadth",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="Explicit TVS result enumeration is unavailable.",
            required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
        )
    )

    outputs["tvs_verification_quality"] = (
        _computed(
            "tvs_verification_quality",
            tvs_quality_text,
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="distribution of explicit TVS verification bands/states across required lower-pillar claim versions; no averaging of TVS scores",
            required_inputs=("VERIFICATION_RESULT",),
            source_evidence=("verification_results",),
        )
        if required_verification_results and (explicit_bands or verification_states)
        else _unavailable(
            "tvs_verification_quality",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit TVS verification band/state data was supplied.",
            required_inputs=("VERIFICATION_RESULT",),
        )
    )

    outputs["lowest_tvs_verification_band"] = (
        _computed(
            "lowest_tvs_verification_band",
            lowest_tvs_band,
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="lowest explicit TVS verification band using the canonical severity ordering",
            required_inputs=("VERIFICATION_RESULT",),
            source_evidence=("verification_results",),
        )
        if lowest_tvs_band is not None
        else _unavailable(
            "lowest_tvs_verification_band",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit TVS verification band was supplied.",
            required_inputs=("VERIFICATION_RESULT",),
        )
    )

    outputs["critical_verification_exception_count"] = _computed(
        "critical_verification_exception_count",
        critical_verification_exception_count,
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="count of required-pillar TVS results explicitly marked blocked, inconclusive, context-incomplete, or insufficient",
        required_inputs=("VERIFICATION_RESULT",),
        source_evidence=("verification_results",),
    )

    outputs["evidence_integrity_coverage"] = (
        _computed_ratio(
            "evidence_integrity_coverage",
            evidence_integrity_coverage,
            methodology="claim-scoped evidence records carrying an explicit evidence fingerprint or provenance payload divided by claim-scoped evidence records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
        )
        if evidence_integrity_coverage is not None
        else _unavailable(
            "evidence_integrity_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No claim-scoped evidence records are available for integrity coverage.",
            required_inputs=("EVIDENCE_RECORD",),
        )
    )

    outputs["audit_integrity_coverage"] = (
        _computed_ratio(
            "audit_integrity_coverage",
            audit_integrity_coverage,
            methodology="conservative minimum of claim-scoped audit-event coverage and explicit evidence-integrity coverage; no composite score is inferred",
            required_inputs=("AUDIT_EVENTS", "EVIDENCE_RECORD"),
            source_evidence=("audit_events", "evidence_record"),
        )
        if audit_integrity_coverage is not None
        else _unavailable(
            "audit_integrity_coverage",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="Both claim-scoped audit-event coverage and evidence-integrity coverage must be explicitly enumerable.",
            required_inputs=("AUDIT_EVENTS", "EVIDENCE_RECORD"),
        )
    )

    outputs["primary_dd_risk_driver"] = (
        _computed(
            "primary_dd_risk_driver",
            next(
                (
                    f"{pillar} PILLAR COVERAGE"
                    for pillar in required_pillars
                    if pillar not in present_pillars
                ),
                None,
            )
            or next(
                (
                    f"{pillar} ANALYTICS UNAVAILABLE"
                    for pillar, value in pillar_coverages.items()
                    if value is None
                ),
                None,
            )
            or next(
                (
                    f"{pillar} ANALYTICS"
                    for pillar, value in sorted(
                        (
                            (pillar, value)
                            for pillar, value in pillar_coverages.items()
                            if value is not None
                        ),
                        key=lambda item: item[1],
                    )
                    if value < 1.0
                ),
                None,
            )
            or ("TVS VERIFICATION EXCEPTIONS" if critical_verification_exception_count > 0 else None)
            or ("MATERIAL ANALYTICAL GAPS" if (_count_gap_states() or 0) > 0 else None)
            or ("AUDIT & INTEGRITY COVERAGE" if audit_integrity_coverage is not None and audit_integrity_coverage < 1.0 else "NONE IDENTIFIED"),
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="deterministic identification of the first explicit unresolved DD dependency condition by institutional priority",
            required_inputs=("CROSS_PILLAR_CLAIMS", "LOWER_PILLAR_ANALYTICS", "VERIFICATION_RESULT", "EVIDENCE_RECORD"),
            source_evidence=("claim_inputs", "cross_pillar_analytics", "verification_results", "evidence_record"),
        )
        if claim_count > 0
        else _unavailable(
            "primary_dd_risk_driver",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit DD dependency claims are available.",
            required_inputs=("CROSS_PILLAR_CLAIMS",),
        )
    )

    gap_count = _count_gap_states()
    outputs["material_gap_count"] = (
        _computed(
            "material_gap_count",
            gap_count,
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="count of explicit UNAVAILABLE/INSUFFICIENT/UNKNOWN states across materialized dependent pillar DAS outputs",
            required_inputs=("LOWER_PILLAR_ANALYTICS_STATES",),
            source_evidence=("cross_pillar_analytics",),
        )
        if gap_count is not None
        else _unavailable(
            "material_gap_count",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No dependent pillar analytics state set was supplied.",
            required_inputs=("LOWER_PILLAR_ANALYTICS_STATES",),
        )
    )

    outputs["verification_gap_count"] = (
        _computed(
            "verification_gap_count",
            max(present_required_count - verified_required_count, 0),
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="observed required lower-pillar claim versions without an explicitly enumerated TVS verification result",
            required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
            source_evidence=("verification_results", "claim_inputs"),
        )
        if verification_enumerated and present_required_count > 0
        else _unavailable(
            "verification_gap_count",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="The required dependent claim versions were not explicitly enumerated for TVS results.",
            required_inputs=("VERIFICATION_RESULT", "REQUIRED_CLAIMS"),
        )
    )

    # Higher-order Due Diligence analytics
    # --------------------------------------------------------------
    # These metrics synthesize explicit dependency state; they never recalculate
    # lower-pillar analytics or create a competing trust score.

    lifecycle_rank = {"DRAFT": 0, "VERIFIED": 1, "PUBLISHED": 2, "LOCKED": 3}
    dependency_claim_rows = [
        item for item in claim_inputs_seq
        if str(_read(item, "claim_type", "type", default="")).strip().upper() in all_pillars
    ]
    established_dependency_count = sum(
        lifecycle_rank.get(
            str(_read(item, "claim_status", "lifecycle", "state", default="")).strip().upper(),
            -1,
        ) >= lifecycle_rank["VERIFIED"]
        for item in dependency_claim_rows
    )
    outputs["dependency_lifecycle_coverage"] = _computed(
        "dependency_lifecycle_coverage",
        established_dependency_count / len(all_pillars),
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="all explicit lower-pillar dependencies at VERIFIED/PUBLISHED/LOCKED lifecycle state divided by the five-pillar Due Diligence dependency set",
        required_inputs=("REQUIRED_CLAIM_LIFECYCLE",),
        source_evidence=("claim_inputs",),
        limitations=("Lifecycle maturity is reported descriptively and does not itself establish verification validity.",),
        metadata={"label": "Dependency Lifecycle Coverage", "unit": "RATE", "display_unit": "%"},
    )

    dd_period_start = _coerce_datetime(context.scope.period_start)
    dd_period_end = _coerce_datetime(context.scope.period_end)
    aligned_dependency_count = 0
    if dd_period_start is not None and dd_period_end is not None:
        for item in dependency_claim_rows:
            scope_value = _read(item, "scope", default=None)
            if not isinstance(scope_value, Mapping):
                continue
            dep_start = _coerce_datetime(scope_value.get("period_start"))
            dep_end = _coerce_datetime(scope_value.get("period_end"))
            if dep_start is None or dep_end is None:
                continue
            if dep_start.date() == dd_period_start.date() and dep_end.date() == dd_period_end.date():
                aligned_dependency_count += 1
    outputs["dependency_scope_alignment"] = (
        _computed_ratio(
            "dependency_scope_alignment",
            aligned_dependency_count / len(all_pillars),
            methodology="all explicit lower-pillar claim coverage periods aligned to the Due Diligence coverage period",
            required_inputs=("REQUIRED_CLAIM_SCOPES",),
            source_evidence=("claim_inputs",),
            limitations=("Alignment is measured only where explicit period boundaries are present; missing boundaries are not inferred.",),
        )
        if dd_period_start is not None and dd_period_end is not None
        else _unavailable(
            "dependency_scope_alignment",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="The Due Diligence claim scope does not expose an explicit period boundary for alignment testing.",
            required_inputs=("REQUIRED_CLAIM_SCOPES",),
        )
    )

    analytics_versions = [
        str(_pillar_snapshot(pillar).get("analytics_version") or "").strip()
        for pillar in all_pillars
        if str(_pillar_snapshot(pillar).get("analytics_version") or "").strip()
    ]
    version_counts: dict[str, int] = {}
    for version in analytics_versions:
        version_counts[version] = version_counts.get(version, 0) + 1
    if analytics_versions:
        modal_version_count = max(version_counts.values())
        outputs["dependency_analytics_version_alignment"] = _computed_ratio(
            "dependency_analytics_version_alignment",
            modal_version_count / len(all_pillars),
            methodology="all explicit lower-pillar analytics snapshots sharing the modal explicit analytics version divided by the five-pillar Due Diligence dependency set",
            required_inputs=("REQUIRED_PILLAR_ANALYTICS_VERSIONS",),
            source_evidence=("cross_pillar_analytics",),
            limitations=("Version alignment is descriptive and does not imply that differing explicit versions are invalid.",),
            metadata={"label": "Dependency Analytics Version Alignment", "unit": "RATE", "display_unit": "%"},
        )
    else:
        outputs["dependency_analytics_version_alignment"] = _unavailable(
            "dependency_analytics_version_alignment",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit lower-pillar analytics versions were supplied.",
            required_inputs=("REQUIRED_PILLAR_ANALYTICS_VERSIONS",),
        )

    evidence_records_enumerated = bool(metadata.get("evidence_records_enumerated"))
    if evidence_records_enumerated and evidence_records:
        source_attributed = 0
        hash_marked = 0
        provenance_marked = 0
        source_ids: set[str] = set()
        evidence_type_counts: dict[str, int] = {}
        for record in evidence_records:
            nested = _read(record, "registry_record", default=None)
            provider = _read(record, "provider", default=None)
            source_engine = _read(record, "source_engine", "source_system", "engine", "source", default=None)
            provider_id = _read(provider, "provider_id", "provider_name", "broker_account_id", default=None)
            source_id = _read(record, "provider_id", "source_id", "source_engine", "source_system", default=None)
            if source_engine or provider_id:
                source_attributed += 1
            for candidate in (source_engine, provider_id, source_id):
                if candidate is not None and str(candidate).strip():
                    source_ids.add(str(candidate).strip())
            explicit_hash = (
                _read(record, "evidence_hash", "payload_hash", "hash", default=None)
                or _read(nested, "evidence_hash", "payload_hash", "hash", default=None)
            )
            provenance = (
                _read(record, "provenance_payload", "provenance", default=None)
                or _read(nested, "provenance_payload", "provenance", default=None)
            )
            if explicit_hash:
                hash_marked += 1
            if provenance:
                provenance_marked += 1
            evidence_type = str(_read(record, "evidence_type", "type", default="UNKNOWN")).strip().upper() or "UNKNOWN"
            evidence_type_counts[evidence_type] = evidence_type_counts.get(evidence_type, 0) + 1

        total_evidence = len(evidence_records)
        outputs["evidence_source_attribution_coverage"] = _computed_ratio(
            "evidence_source_attribution_coverage",
            source_attributed / total_evidence,
            methodology="claim-scoped evidence records carrying explicit source-engine/provider attribution divided by enumerated evidence records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"label": "Evidence Source Attribution Coverage", "unit": "RATE", "display_unit": "%"},
        )
        outputs["evidence_hash_coverage"] = _computed_ratio(
            "evidence_hash_coverage",
            hash_marked / total_evidence,
            methodology="claim-scoped evidence records carrying an explicit evidence fingerprint divided by enumerated evidence records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"label": "Evidence Hash Coverage", "unit": "RATE", "display_unit": "%"},
        )
        outputs["evidence_provenance_coverage"] = _computed_ratio(
            "evidence_provenance_coverage",
            provenance_marked / total_evidence,
            methodology="claim-scoped evidence records carrying an explicit provenance payload divided by enumerated evidence records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"label": "Evidence Provenance Coverage", "unit": "RATE", "display_unit": "%"},
        )
        outputs["evidence_source_diversity_count"] = _computed(
            "evidence_source_diversity_count",
            len(source_ids),
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="count of distinct explicit evidence source/provider identifiers represented in the claim-scoped evidence registry projection",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"label": "Evidence Source Diversity", "unit": "COUNT", "display_unit": "sources"},
        )

        composition_rows = [
            {"label": label.replace("_", " ").title(), "value": count, "evidence_type": label}
            for label, count in sorted(evidence_type_counts.items(), key=lambda item: (-item[1], item[0]))
        ][:16]
        outputs["evidence_composition_profile"] = _computed(
            "evidence_composition_profile",
            {"observations": composition_rows, "observation_count": len(composition_rows)},
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="enumerated claim-scoped evidence objects grouped by canonical evidence type",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            limitations=("Composition describes observed evidence population; it does not imply sufficiency or quality.",),
            metadata={
                "label": "Due Diligence Evidence Composition",
                "unit": "COUNT",
                "display_unit": "count",
                "visualization": {
                    "kind": "CATEGORY_VALUE",
                    "x_field": "label",
                    "y_field": "value",
                    "label_field": "label",
                    "value_field": "value",
                    "unit": "COUNT",
                    "display_unit": "count",
                    "source_system": "DAS",
                },
            },
        )
    else:
        for key, label in ((
            ("evidence_source_attribution_coverage", "Evidence Source Attribution Coverage"),
            ("evidence_hash_coverage", "Evidence Hash Coverage"),
            ("evidence_provenance_coverage", "Evidence Provenance Coverage"),
            ("evidence_source_diversity_count", "Evidence Source Diversity"),
            ("evidence_composition_profile", "Due Diligence Evidence Composition"),
        )):
            outputs[key] = _unavailable(
                key,
                domain="DUE_DILIGENCE_ANALYTICS",
                reason="Claim-scoped Evidence Registry records were not explicitly enumerated.",
                required_inputs=("EVIDENCE_RECORD",),
            )

    coverage_rows = [
        {
            "label": pillar.title(),
            "value": value,
            "pillar": pillar,
        }
        for pillar, value in pillar_coverages.items()
        if value is not None
    ]
    outputs["pillar_coverage_profile"] = (
        _computed(
            "pillar_coverage_profile",
            {"observations": coverage_rows, "observation_count": len(coverage_rows)},
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="explicit DAS analytical coverage ratio observed for each Due Diligence dependency pillar",
            required_inputs=("LOWER_PILLAR_ANALYTICS",),
            source_evidence=("cross_pillar_analytics",),
            metadata={
                "label": "Due Diligence Pillar Coverage Profile",
                "unit": "RATE",
                "display_unit": "%",
                "visualization": {
                    "kind": "CATEGORY_VALUE",
                    "x_field": "label",
                    "y_field": "value",
                    "label_field": "label",
                    "value_field": "value",
                    "unit": "RATE",
                    "display_unit": "%",
                    "source_system": "DAS",
                },
            },
        )
        if coverage_rows
        else _unavailable(
            "pillar_coverage_profile",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No dependent lower-pillar analytical coverage snapshots are available.",
            required_inputs=("LOWER_PILLAR_ANALYTICS",),
        )
    )

    verification_profile_rows = [
        {"label": label.replace("_", " ").title(), "value": count, "verification_band": label}
        for label, count in sorted(tvs_label_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    outputs["verification_band_profile"] = (
        _computed(
            "verification_band_profile",
            {"observations": verification_profile_rows, "observation_count": len(verification_profile_rows)},
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="explicit TVS verification band/state distribution across required lower-pillar claim versions",
            required_inputs=("VERIFICATION_RESULT",),
            source_evidence=("verification_results",),
            metadata={
                "label": "TVS Verification Band Profile",
                "unit": "COUNT",
                "display_unit": "results",
                "visualization": {
                    "kind": "CATEGORY_VALUE",
                    "x_field": "label",
                    "y_field": "value",
                    "label_field": "label",
                    "value_field": "value",
                    "unit": "COUNT",
                    "display_unit": "results",
                    "source_system": "TVS",
                },
            },
        )
        if verification_profile_rows
        else _unavailable(
            "verification_band_profile",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit TVS verification band/state distribution was supplied.",
            required_inputs=("VERIFICATION_RESULT",),
        )
    )

    # Structural dependency graph: only explicit cross-pillar claim references
    # are drawn; there are no inferred relationships.
    dependency_nodes = [{
        "id": f"due-diligence:{context.claim_id or 'current'}",
        "type": "DUE_DILIGENCE",
        "label": "Due Diligence",
        "details": {"claim_id": context.claim_id},
    }]
    dependency_edges: list[Mapping[str, Any]] = []
    for item in claim_inputs_seq:
        pillar = str(_read(item, "claim_type", "type", default="")).strip().upper()
        if pillar not in all_pillars:
            continue
        source_id = str(
            _read(item, "canonical_evidence_id", "evidence_id", default=None)
            or f"claim:{pillar.lower()}:{_read(item, 'source_claim_id', 'claim_id', default=pillar.lower())}:{_read(item, 'version_number', default=1)}"
        )
        label = str(_read(item, "claim_name", "name", default=f"{pillar.title()} Claim"))
        dependency_nodes.append({
            "id": source_id,
            "type": pillar,
            "label": label,
            "details": {
                "version": _read(item, "version_number", default=None),
                "lifecycle": _read(item, "claim_status", "lifecycle", "state", default=None),
                "analytics_materialized": _read(item, "analytics_materialized", default=None),
                "verification_materialized": _read(item, "verification_materialized", default=None),
            },
        })
        dependency_edges.append({
            "id": f"edge:{source_id}:due-diligence",
            "source": source_id,
            "target": f"due-diligence:{context.claim_id or 'current'}",
            "source_label": label,
            "target_label": "Due Diligence",
            "relationship": "REQUIRED DEPENDENCY" if pillar in required_pillars else "SUPPORTING DEPENDENCY",
            "label": "Required" if pillar in required_pillars else "Supporting",
            "explicit": True,
            "evidence_type": f"{pillar}_CLAIM",
        })
    outputs["due_diligence_dependency_graph"] = (
        _computed(
            "due_diligence_dependency_graph",
            {
                "nodes": dependency_nodes,
                "edges": dependency_edges,
                "node_count": len(dependency_nodes),
                "edge_count": len(dependency_edges),
            },
            domain="DUE_DILIGENCE_ANALYTICS",
            methodology="explicit cross-pillar dependency graph built from canonical lower-pillar claim projections",
            required_inputs=("CROSS_PILLAR_CLAIMS",),
            source_evidence=("claim_inputs",),
            limitations=("Graph expresses explicit claim dependencies only; no relationship is inferred from shared evidence.",),
            metadata={
                "label": "Due Diligence Dependency Graph",
                "visualization": {
                    "kind": "RELATIONSHIP_GRAPH",
                    "source_system": "UCS",
                },
            },
        )
        if dependency_edges
        else _unavailable(
            "due_diligence_dependency_graph",
            domain="DUE_DILIGENCE_ANALYTICS",
            reason="No explicit lower-pillar claim dependencies were materialized.",
            required_inputs=("CROSS_PILLAR_CLAIMS",),
        )
    )

    required_cov = len([p for p in required_pillars if p in present_pillars]) / len(required_pillars)
    if required_cov < 1.0:
        diligence_state = "INCOMPLETE_REQUIRED_PILLARS"
    elif not evidence_records and metadata.get("evidence_records_enumerated", False):
        diligence_state = "EVIDENCE_INCOMPLETE"
    elif not verification_enumerated:
        diligence_state = "VERIFICATION_NOT_ENUMERATED"
    elif verified_required_count < present_required_count:
        diligence_state = "VERIFICATION_INCOMPLETE"
    elif critical_verification_exception_count > 0:
        diligence_state = "VERIFICATION_EXCEPTIONS_PRESENT"
    elif any(v is None for v in pillar_coverages.values()):
        diligence_state = "PARTIAL_ANALYTICAL_COVERAGE"
    elif available_pillar_coverages and min(available_pillar_coverages) < 1.0:
        diligence_state = "PARTIAL_ANALYTICAL_COVERAGE"
    elif audit_integrity_coverage is not None and audit_integrity_coverage < 1.0:
        diligence_state = "PARTIAL_AUDIT_INTEGRITY_COVERAGE"
    else:
        diligence_state = "COMPLETE_FOR_OBSERVED_INPUTS"

    outputs["diligence_completeness_state"] = _computed(
        "diligence_completeness_state",
        diligence_state,
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="deterministic completeness state derived from explicit cross-pillar coverage, evidence-record enumeration, TVS result enumeration, and lower-pillar analytical states",
        required_inputs=("CROSS_PILLAR_CLAIMS", "EVIDENCE_RECORD", "VERIFICATION_RESULT", "LOWER_PILLAR_ANALYTICS"),
        source_evidence=("claim_inputs", "evidence_record", "verification_results", "cross_pillar_analytics"),
        limitations=(
            "Descriptive diligence completeness only; this output is not a TVS verification verdict or trust score.",
        ),
    )

    # --------------------------------------------------------------
    # Institutional interpretation / verdict
    # --------------------------------------------------------------
    # This is a deterministic diligence conclusion, not a trust score. It is
    # based only on explicit coverage, verification, evidence, analytics, and
    # reconciliation states already materialized for this DD claim.
    blocking_conditions: list[str] = []

    if required_cov < 1.0:
        blocking_conditions.append("REQUIRED_PILLAR_COVERAGE_INCOMPLETE")
    if not metadata.get("evidence_records_enumerated", False):
        blocking_conditions.append("EVIDENCE_ENUMERATION_UNAVAILABLE")
    elif not evidence_records:
        blocking_conditions.append("EVIDENCE_RECORDS_ABSENT")
    if not verification_enumerated:
        blocking_conditions.append("VERIFICATION_ENUMERATION_UNAVAILABLE")
    elif verified_required_count < present_required_count:
        blocking_conditions.append("REQUIRED_PILLAR_VERIFICATION_INCOMPLETE")

    # A missing dependent analytics snapshot is stronger than a partially
    # populated one: it means the dependency's analytical state cannot yet be
    # assessed at all.
    if any(pillar_coverages.get(pillar) is None for pillar in all_pillars):
        blocking_conditions.append("DEPENDENT_ANALYTICS_STATE_UNAVAILABLE")
    if any(
        value is not None and value < 1.0
        for value in pillar_coverages.values()
    ):
        blocking_conditions.append("ANALYTICAL_COVERAGE_INCOMPLETE")
    if gap_count is not None and gap_count > 0:
        blocking_conditions.append("MATERIAL_ANALYTICAL_GAPS_PRESENT")
    if critical_verification_exception_count > 0:
        blocking_conditions.append("CRITICAL_TVS_VERIFICATION_EXCEPTIONS")
    if audit_integrity_coverage is not None and audit_integrity_coverage < 1.0:
        blocking_conditions.append("AUDIT_INTEGRITY_COVERAGE_INCOMPLETE")

    if required_cov < 1.0 or (verification_enumerated and verified_required_count < present_required_count):
        institutional_verdict = "NOT_READY"
    elif not metadata.get("evidence_records_enumerated", False) or not evidence_records:
        institutional_verdict = "NOT_READY"
    elif any(pillar_coverages.get(pillar) is None for pillar in all_pillars):
        institutional_verdict = "CONDITIONALLY_SUPPORTED"
    elif any(value is not None and value < 1.0 for value in pillar_coverages.values()):
        institutional_verdict = "CONDITIONALLY_SUPPORTED"
    elif blocking_conditions:
        institutional_verdict = "CONDITIONALLY_SUPPORTED"
    else:
        institutional_verdict = "SUPPORTED"

    interpretation_text = {
        "NOT_READY": (
            "The Due Diligence set is not ready for institutional reliance because one or more required coverage, evidence, or verification conditions remain unmet."
        ),
        "CONDITIONALLY_SUPPORTED": (
            "The Due Diligence set is supported by the observed evidence and verification universe but remains conditional because material analytical or verification conditions remain unresolved."
        ),
        "SUPPORTED": (
            "The observed Due Diligence set is supported across required pillars, evidence, verification, and analytical coverage."
        ),
    }[institutional_verdict]

    outputs["institutional_diligence_verdict"] = _computed(
        "institutional_diligence_verdict",
        institutional_verdict,
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="deterministic institutional interpretation of explicit DD coverage, evidence, verification, analytical, governance, and reconciliation states; no weighted trust score is used",
        required_inputs=(
            "CROSS_PILLAR_CLAIMS",
            "EVIDENCE_RECORD",
            "VERIFICATION_RESULT",
            "LOWER_PILLAR_ANALYTICS",
        ),
        source_evidence=(
            "claim_inputs",
            "evidence_record",
            "verification_results",
            "cross_pillar_analytics",
        ),
        limitations=(
            "This is a diligence interpretation, not a TVS verification verdict, investment recommendation, or trust score.",
        ),
    )

    outputs["institutional_diligence_interpretation"] = _computed(
        "institutional_diligence_interpretation",
        interpretation_text,
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="deterministic interpretation of the canonical institutional diligence verdict",
        required_inputs=("INSTITUTIONAL_DILIGENCE_VERDICT",),
        source_evidence=("diligence_completeness_state", "institutional_diligence_verdict"),
    )

    outputs["verdict_blocking_conditions"] = _computed(
        "verdict_blocking_conditions",
        tuple(blocking_conditions),
        domain="DUE_DILIGENCE_ANALYTICS",
        methodology="explicit blocking conditions derived from unresolved DD state requirements",
        required_inputs=("INSTITUTIONAL_DILIGENCE_VERDICT",),
        source_evidence=("cross_pillar_analytics", "evidence_record", "verification_results"),
    )

    # Canonical measurement metadata for every numeric DD metric.  The value
    # semantics remain unchanged: coverage ratios are stored as 0..1 and counts
    # as integers.  The measurement descriptor is attached at the DAS data layer
    # so all consumers (UCS API, exports, and the web UI) can render the same unit.
    measurement_map: dict[str, dict[str, Any]] = {
        "claim_count": {"unit": "COUNT", "display_unit": "count"},
        "evidence_record_count": {"unit": "COUNT", "display_unit": "count"},
        "verification_result_count": {"unit": "COUNT", "display_unit": "count"},
        "audit_coverage": {"unit": "RATE", "display_unit": "%"},
        "required_pillar_coverage": {"unit": "RATE", "display_unit": "%"},
        "supporting_pillar_coverage": {"unit": "RATE", "display_unit": "%"},
        "cross_pillar_coverage": {"unit": "RATE", "display_unit": "%"},
        "identity_analytics_coverage": {"unit": "RATE", "display_unit": "%"},
        "financial_analytics_coverage": {"unit": "RATE", "display_unit": "%"},
        "trading_analytics_coverage": {"unit": "RATE", "display_unit": "%"},
        "risk_analytics_coverage": {"unit": "RATE", "display_unit": "%"},
        "governance_analytics_coverage": {"unit": "RATE", "display_unit": "%"},
        "analytical_coverage": {"unit": "RATE", "display_unit": "%"},
        "verification_coverage": {"unit": "RATE", "display_unit": "%"},
        "evidence_coverage": {"unit": "RATE", "display_unit": "%"},
        "material_gap_count": {"unit": "COUNT", "display_unit": "count"},
        "verification_gap_count": {"unit": "COUNT", "display_unit": "count"},
        "diligence_completeness_state": {"unit": "STATUS", "display_unit": "status"},
        "dependency_materialization_coverage": {"unit": "RATE", "display_unit": "%"},
        "verified_required_pillar_count": {"unit": "COUNT", "display_unit": "count"},
        "tvs_verification_breadth": {"unit": "RATE", "display_unit": "%"},
        "tvs_verification_quality": {"unit": "STATUS", "display_unit": "status"},
        "lowest_tvs_verification_band": {"unit": "STATUS", "display_unit": "status"},
        "critical_verification_exception_count": {"unit": "COUNT", "display_unit": "count"},
        "evidence_integrity_coverage": {"unit": "RATE", "display_unit": "%"},
        "audit_integrity_coverage": {"unit": "RATE", "display_unit": "%"},
        "primary_dd_risk_driver": {"unit": "STATUS", "display_unit": "driver"},
        "institutional_diligence_verdict": {"unit": "STATUS", "display_unit": "status"},
        "institutional_diligence_interpretation": {"unit": "TEXT", "display_unit": "interpretation"},
        "verdict_blocking_conditions": {"unit": "STATUS_SET", "display_unit": "conditions"},
        "account_context_completeness": {"unit": "RATE", "display_unit": "%"},
        "dependency_lifecycle_coverage": {"unit": "RATE", "display_unit": "%"},
        "dependency_scope_alignment": {"unit": "RATE", "display_unit": "%"},
        "dependency_analytics_version_alignment": {"unit": "RATE", "display_unit": "%"},
        "evidence_source_attribution_coverage": {"unit": "RATE", "display_unit": "%"},
        "evidence_hash_coverage": {"unit": "RATE", "display_unit": "%"},
        "evidence_provenance_coverage": {"unit": "RATE", "display_unit": "%"},
        "evidence_source_diversity_count": {"unit": "COUNT", "display_unit": "sources"},
        "pillar_coverage_profile": {"unit": "RATE", "display_unit": "%"},
        "verification_band_profile": {"unit": "COUNT", "display_unit": "results"},
        "evidence_composition_profile": {"unit": "COUNT", "display_unit": "count"},
        "due_diligence_dependency_graph": {"unit": "GRAPH", "display_unit": "relationships"},
    }
    measured_outputs: dict[str, AnalyticsOutput] = {}
    for key, output in outputs.items():
        measurement = measurement_map.get(key)
        if measurement is None:
            measured_outputs[key] = output
            continue
        existing_metadata = dict(output.metadata or {})
        existing_metadata["unit"] = measurement["unit"]
        existing_metadata["display_unit"] = measurement["display_unit"]
        existing_metadata.setdefault("evidence_basis", list(output.source_evidence or ()))
        measured_outputs[key] = replace(output, metadata=existing_metadata)

    outputs = measured_outputs

    return outputs


def _account_state_observations(accounts: Iterable[Any]) -> tuple[Mapping[str, Any], ...]:
    """Return explicit account-scoped operating-state observations.

    Accepts either canonical ACCOUNT records or the already-consolidated
    Identity account rows. For consolidated rows, all explicitly represented
    states are preserved rather than arbitrarily collapsed.
    """
    observations: list[Mapping[str, Any]] = []

    for obj in accounts:
        account_name_values = tuple(obj.get("account_name_values") or ()) if isinstance(obj, Mapping) else ()
        account_id_values = tuple(obj.get("account_id_values") or ()) if isinstance(obj, Mapping) else ()
        operating_state_values = tuple(obj.get("operating_state_values") or ()) if isinstance(obj, Mapping) else ()
        environment_values = tuple(obj.get("environment_values") or ()) if isinstance(obj, Mapping) else ()

        account_name = (
            account_name_values[0]
            if account_name_values
            else _read_semantic(obj, "account_name", "broker_account_name", "name", "display_name", "label")
        )
        account_id = (
            account_id_values[0]
            if account_id_values
            else _read_semantic(obj, "account_id", "broker_account_id", "gateway_account_id", "provider_account_id", "id", "number", "login")
        )
        state_values = operating_state_values or _identity_enrichment_values(
            obj,
            "account_state",
            "accountState",
            "account_status",
            "accountStatus",
            "operating_state",
            "operatingState",
            "account_operating_state",
            "accountOperatingState",
            "operating_status",
            "operatingStatus",
            "trading_status",
            "tradingStatus",
            "state_name",
            "stateName",
            "status_name",
            "statusName",
            "state",
            "status",
        )
        environment_values = environment_values or _identity_enrichment_values(
            obj,
            "environment",
            "account_environment",
            "account_type",
            "account_scope",
        )

        if not state_values and not environment_values:
            continue
        if account_name is None and account_id is None:
            continue

        observation: dict[str, Any] = {
            "account_name": account_name,
            "account_id": account_id,
            "state": state_values[0] if len(state_values) == 1 else None,
            "operating_state_values": list(state_values),
            "environment": environment_values[0] if len(environment_values) == 1 else None,
            "environment_values": list(environment_values),
        }
        if isinstance(obj, Mapping):
            for field in ("provider", "provider_values", "platform", "platform_values", "broker_server", "broker_server_values", "currency", "currency_values"):
                if field in obj:
                    observation[field] = obj[field]
            if obj.get("source_evidence"):
                observation["source_evidence"] = list(obj.get("source_evidence") or ())

        observations.append(observation)

    return tuple(observations)


def _account_authority_observations(
    accounts: Iterable[Any],
    authentication: Iterable[Any],
) -> tuple[Mapping[str, Any], ...]:
    """Return explicit account-scoped authority/permission observations.

    Authority is materialized only from explicit authority, role, permission, or
    account-permission attributes present on canonical account/authentication
    evidence. The account identity is retained with the observation whenever it
    is explicitly available. No authority is inferred from provider, account
    state, read-only flags, or mere connectivity.
    """
    observations: list[Mapping[str, Any]] = []

    for source_name, objects in (
        ("account", accounts),
        ("authentication", authentication),
    ):
        for obj in objects:
            account_name = _read_semantic(
                obj,
                "account_name",
                "broker_account_name",
                "name",
                "display_name",
                "label",
            )
            account_id = _read_semantic(
                obj,
                "account_id",
                "broker_account_id",
                "login",
                "number",
                "id",
            )
            authority = _read_semantic(
                obj,
                "authority",
                "role",
                "permissions",
                "account_permissions",
            )
            if authority is None:
                continue

            observation: dict[str, Any] = {
                "authority": authority,
                "source": source_name,
            }
            if account_name is not None:
                observation["account_name"] = account_name
            if account_id is not None:
                observation["account_id"] = account_id

            # Never emit an authority observation that cannot be associated with
            # an explicit account/identity context.
            if account_name is None and account_id is None:
                continue

            observations.append(observation)

    # Deduplicate identical explicit observations while preserving order. This
    # avoids repeated canonical projections producing repeated UI rows without
    # changing the observed semantics.
    unique: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for observation in observations:
        fingerprint = repr(
            (
                observation.get("source"),
                observation.get("account_name"),
                observation.get("account_id"),
                observation.get("authority"),
            )
        )
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        unique.append(observation)

    return tuple(unique)


def _identity_scalar_values(value: Any) -> tuple[str, ...]:
    """Normalize explicit scalar/list identity attributes without deriving values."""
    if value is None:
        return ()
    if isinstance(value, Mapping):
        wrapped = _read(
            value,
            "value",
            "id",
            "name",
            "code",
            "symbol",
            "state",
            "status",
        )
        if wrapped is not None and wrapped is not value:
            return _identity_scalar_values(wrapped)
        return ()
    if isinstance(value, (list, tuple, set, frozenset)):
        values: list[str] = []
        for item in value:
            values.extend(_identity_scalar_values(item))
        return tuple(values)
    text = str(value).strip()
    return (text,) if text else ()


def _identity_explicit_values(
    obj: Any,
    *names: str,
) -> tuple[str, ...]:
    values: list[str] = []
    for name in names:
        raw = _read(obj, name)
        for value in _identity_scalar_values(raw):
            if value not in values:
                values.append(value)
    return tuple(values)


def _identity_account_semantic_values(
    obj: Any,
    *names: str,
) -> tuple[str, ...]:
    """Read explicit account semantics from bounded account-owned containers.

    Registry ACCOUNT records preserve provider-native account facts inside the
    canonical payload.  The Evidence Explorer demonstrates that account identity,
    environment/state and financial configuration can be stored in separate typed
    sections.  Identity DAS must therefore traverse those *known account-owned*
    sections, but must not recursively inspect arbitrary orders, executions,
    instruments, or positions for generic fields such as ``state`` or ``currency``.
    """
    values: list[str] = list(_identity_explicit_values(obj, *names))

    account_container_names = (
        "account",
        "account_context",
        "account_details",
        "account_info",
        "trading_account",
        "broker_account",
        "authenticated_account_context",
        "identity",
        "provider",
        "environment",
        "environment_state",
        "financial",
        "financial_configuration",
    )

    # Search the explicit top-level/account-owned sections first.
    for container_name in account_container_names:
        nested = _read(obj, container_name)
        if nested is None:
            continue
        for value in _identity_explicit_values(nested, *names):
            if value not in values:
                values.append(value)

    # Canonical Registry envelopes are preserved under these explicit payload
    # containers.  Only known account-owned sections are traversed recursively;
    # unrelated evidence subtrees are intentionally excluded.
    for envelope_name in (
        "canonical_payload",
        "provenance_payload",
        "metadata",
        "provenance",
    ):
        envelope = _read(obj, envelope_name)
        if not isinstance(envelope, Mapping):
            continue

        # Provider connectors can persist account-level facts directly on the
        # Registry envelope metadata rather than inside a nested ``account`` /
        # ``provider`` section.  This is a documented shape in the canonical
        # evidence payload (for example ``metadata.account_state`` and
        # ``metadata.account_currency``).  Read only account-specific aliases
        # here.  Generic ``state``/``status``/``currency`` are deliberately
        # excluded because they may describe a trade, order, instrument or
        # execution rather than the account.
        safe_envelope_names = {
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "authenticated_account_id",
            "accountId",
            "brokerAccountId",
            "providerAccountId",
            "account_number",
            "accountNumber",
            "login",
            "provider_reference",
            "providerReference",
            "provider_account_key",
            "providerAccountKey",
            "native_identifier",
            "nativeIdentifier",
            "account_name",
            "broker_account_name",
            "accountName",
            "account_label",
            "accountLabel",
            "account_environment",
            "accountEnvironment",
            "account_type",
            "accountType",
            "account_scope",
            "accountScope",
            "account_state",
            "accountState",
            "account_operating_state",
            "accountOperatingState",
            "operating_state",
            "operatingState",
            "account_status",
            "accountStatus",
            "operating_status",
            "operatingStatus",
            "trading_status",
            "tradingStatus",
            "account_currency",
            "accountCurrency",
            "account_currency_code",
            "accountCurrencyCode",
            "currency_code",
            "currencyCode",
            "base_currency",
            "baseCurrency",
            "deposit_currency",
            "depositCurrency",
            "provider_name",
            "providerName",
            "provider_platform",
            "providerPlatform",
            "broker_server",
            "brokerServer",
            "account_server",
            "accountServer",
        }
        for name in names:
            if name not in safe_envelope_names:
                continue
            raw = envelope.get(name)
            for value in _identity_scalar_values(raw):
                if value not in values:
                    values.append(value)

        for container_name in account_container_names:
            nested = envelope.get(container_name)
            if nested is None:
                continue
            for value in _identity_explicit_values(nested, *names):
                if value not in values:
                    values.append(value)

    return tuple(values)


def _identity_nested_account_values(
    obj: Any,
    *names: str,
) -> tuple[str, ...]:
    """Backward-compatible alias for the bounded account semantic reader."""
    return _identity_account_semantic_values(obj, *names)


def _identity_account_observation(obj: Any) -> Mapping[str, Any] | None:
    """Read only explicit account identity/context fields from one ACCOUNT record."""
    account_ids = _identity_nested_account_values(
        obj,
        "account_id",
        "broker_account_id",
        "gateway_account_id",
        "provider_account_id",
        "accountId",
        "brokerAccountId",
        "id",
        "number",
        "login",
    )
    account_names = _identity_nested_account_values(
        obj,
        "account_name",
        "broker_account_name",
        "accountName",
        "name",
        "display_name",
        "label",
    )

    if not account_ids and not account_names:
        return None

    environments = _identity_nested_account_values(
        obj,
        "environment",
        "account_environment",
        "accountEnvironment",
        "account_type",
        "accountType",
    )
    account_scopes = _identity_nested_account_values(
        obj,
        "account_scope",
        "scope",
    )
    operating_states = _identity_nested_account_values(
        obj,
        "operating_state",
        "operatingState",
        "account_operating_state",
        "accountOperatingState",
        "account_state",
        "accountState",
        "account_status",
        "accountStatus",
        "operating_status",
        "operatingStatus",
        "trading_status",
        "tradingStatus",
        "state",
        "status",
        "state_name",
        "stateName",
        "status_name",
        "statusName",
    )
    providers = _identity_nested_account_values(
        obj,
        "provider_name",
        "provider",
        "broker",
        "providerName",
        "brokerProvider",
    )
    platforms = _identity_nested_account_values(
        obj,
        "provider_platform",
        "platform",
        "providerPlatform",
    )
    servers = _identity_nested_account_values(
        obj,
        "broker_server",
        "server",
        "brokerServer",
    )
    currencies = _identity_nested_account_values(
        obj,
        "account_currency",
        "accountCurrency",
        "account_currency_code",
        "accountCurrencyCode",
        "currency_code",
        "currencyCode",
        "base_currency",
        "baseCurrency",
        "deposit_currency",
        "depositCurrency",
        "currency",
    )

    normalized_environments = tuple(
        normalized
        for value in environments
        if (normalized := _canonical_account_environment(value)) is not None
    )

    return {
        "account_id_values": account_ids,
        "account_name_values": account_names,
        "environment_values": tuple(dict.fromkeys(normalized_environments)),
        "account_scope_values": account_scopes,
        "operating_state_values": operating_states,
        "provider_values": providers,
        "platform_values": platforms,
        "broker_server_values": servers,
        "currency_values": tuple(dict.fromkeys(value.upper() for value in currencies)),
        "source_evidence": ("ACCOUNT",),
    }


def _identity_account_context_projection(
    accounts: Iterable[Any],
    context: AnalyticsContext,
) -> tuple[Mapping[str, Any], ...]:
    """Consolidate explicit ACCOUNT context without creating relationships."""
    rows: dict[str, dict[str, Any]] = {}

    for obj in accounts:
        observation = _identity_account_observation(obj)
        if observation is None:
            continue

        account_id_values = tuple(observation["account_id_values"])
        account_name_values = tuple(observation["account_name_values"])
        identifier = account_id_values[0] if account_id_values else account_name_values[0]
        key = f"id:{identifier.casefold()}" if account_id_values else f"name:{identifier.casefold()}"

        row = rows.setdefault(
            key,
            {
                "account_id_values": [],
                "account_name_values": [],
                "environment_values": [],
                "account_scope_values": [],
                "operating_state_values": [],
                "provider_values": [],
                "platform_values": [],
                "broker_server_values": [],
                "currency_values": [],
                "source_evidence": [],
            },
        )
        for field in (
            "account_id_values",
            "account_name_values",
            "environment_values",
            "account_scope_values",
            "operating_state_values",
            "provider_values",
            "platform_values",
            "broker_server_values",
            "currency_values",
        ):
            target = row[field]
            for value in observation[field]:
                if value not in target:
                    target.append(value)
        for value in observation["source_evidence"]:
            if value not in row["source_evidence"]:
                row["source_evidence"].append(value)

    # Build an explicit evidence inventory. The provider counts are sourced
    # from explicit provider fields on claim-scoped evidence; they do not imply
    # that every record belongs to a single provider/account relationship.
    evidence_pairs: list[tuple[str, Any]] = []
    evidence_type_counts: dict[str, int] = {}
    for evidence_type, collection in context.evidence.items():
        canonical_type = _canonical_evidence_type(evidence_type) or str(evidence_type).upper()
        evidence_type_counts[canonical_type] = evidence_type_counts.get(canonical_type, 0) + len(collection)
        evidence_pairs.extend((canonical_type, obj) for obj in collection)

    provider_inventory = _risk_provider_evidence_inventory(evidence_pairs)
    provider_names = tuple(
        str(row.get("provider")).strip()
        for row in provider_inventory.get("providers", ())
        if str(row.get("provider") or "").strip()
    )
    all_environment_values = sorted(
        {
            value
            for row in rows.values()
            for value in row["environment_values"]
        },
        key=str.casefold,
    )

    projected: list[Mapping[str, Any]] = []
    for row in rows.values():
        account_id_values = tuple(row["account_id_values"])
        account_name_values = tuple(row["account_name_values"])
        environment_values = tuple(row["environment_values"])
        scope_values = tuple(row["account_scope_values"])
        operating_state_values = tuple(row["operating_state_values"])
        provider_values = tuple(row["provider_values"])
        platform_values = tuple(row["platform_values"])
        server_values = tuple(row["broker_server_values"])
        currency_values = tuple(row["currency_values"])

        # Single-valued convenience fields are exposed only when exactly one
        # explicit value exists. Multiple explicit currencies are preserved in
        # currency_values and are never arbitrarily collapsed.
        projected.append(
            {
                "account_id": account_id_values[0] if len(account_id_values) == 1 else None,
                "account_name": account_name_values[0] if len(account_name_values) == 1 else None,
                "account_id_values": list(account_id_values),
                "account_name_values": list(account_name_values),
                "environment": environment_values[0] if len(environment_values) == 1 else None,
                "environment_values": list(environment_values),
                "account_scope": scope_values[0] if len(scope_values) == 1 else None,
                "account_scope_values": list(scope_values),
                "operating_state": operating_state_values[0] if len(operating_state_values) == 1 else None,
                "operating_state_values": list(operating_state_values),
                "provider": provider_values[0] if len(provider_values) == 1 else None,
                "provider_values": list(provider_values),
                "platform": platform_values[0] if len(platform_values) == 1 else None,
                "platform_values": list(platform_values),
                "broker_server": server_values[0] if len(server_values) == 1 else None,
                "broker_server_values": list(server_values),
                "currency": currency_values[0] if len(currency_values) == 1 else None,
                "currency_values": list(currency_values),
                "source_evidence": list(row["source_evidence"]),
            }
        )

    projected.sort(
        key=lambda row: str(
            row.get("account_id")
            or row.get("account_name")
            or (row.get("account_id_values") or [""])[0]
            or (row.get("account_name_values") or [""])[0]
        ).casefold()
    )

    # Attach the inventory at the end rather than mutating each account row.
    # The caller constructs the account_context payload from this projection.
    return tuple(projected)



def _identity_account_reference_values(obj: Any) -> tuple[str, ...]:
    """Return only explicit account identifiers represented by one evidence object.

    The enrichment path uses account identifiers as the only join key. Provider,
    platform, account name, state and currency are never used to manufacture an
    account relationship.
    """
    names = (
        "account_id",
        "broker_account_id",
        "gateway_account_id",
        "provider_account_id",
        "authenticated_account_id",
        "accountId",
        "brokerAccountId",
        "providerAccountId",
        "account_number",
        "accountNumber",
        "login",
        "provider_account_key",
        "providerAccountKey",
        "native_identifier",
        "nativeIdentifier",
    )
    values: list[str] = []
    for name in names:
        raw = _read_semantic(obj, name)
        for value in _identity_scalar_values(raw):
            if value not in values:
                values.append(value)
    return tuple(values)


def _identity_enrichment_values(obj: Any, *names: str) -> tuple[str, ...]:
    """Read explicit account-linked attribute observations without inference."""
    # Use the same bounded account-aware reader used for ACCOUNT rows.  This is
    # important when a HISTORY/ACTIVITY record preserves explicit account context
    # inside its canonical payload rather than on the transport root.
    return _identity_account_semantic_values(obj, *names)


def _identity_enrich_account_rows_from_claim_evidence(
    context: AnalyticsContext,
    account_rows: Sequence[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    """Enrich explicit ACCOUNT rows using explicitly account-linked evidence.

    Some provider connectors preserve account ID on multiple evidence families
    while carrying account name/state/currency on a different record than the
    canonical ACCOUNT record. This method may consolidate those values only
    when the secondary evidence explicitly carries the same account identifier.
    It never joins on provider, platform, account name, or temporal proximity.
    """
    if not account_rows:
        return tuple()

    mutable_rows: list[dict[str, Any]] = [
        {key: (list(value) if isinstance(value, list) else value) for key, value in row.items()}
        for row in account_rows
    ]

    by_account_id: dict[str, dict[str, Any]] = {}
    for row in mutable_rows:
        for account_id in row.get("account_id_values") or ():
            token = str(account_id).strip().casefold()
            if token:
                by_account_id[token] = row

    if not by_account_id:
        return tuple(mutable_rows)

    # Deliberately restrictive aliases. Generic fields such as `state` and
    # `currency` are excluded on non-ACCOUNT evidence because they may refer to
    # an order/execution/instrument rather than to the account itself.
    field_aliases: dict[str, tuple[str, ...]] = {
        "account_name_values": ("account_name", "broker_account_name", "accountName", "account_label"),
        "environment_values": ("account_environment", "accountEnvironment", "account_type", "accountType", "account_scope"),
        "operating_state_values": (
            "account_operating_state",
            "accountOperatingState",
            "operating_state",
            "operatingState",
            "account_state",
            "accountState",
            "account_status",
            "accountStatus",
            "operating_status",
            "operatingStatus",
            "trading_status",
            "tradingStatus",
            "state_name",
            "stateName",
            "status_name",
            "statusName",
        ),
        "provider_values": ("provider_name", "provider", "broker", "providerName", "brokerProvider"),
        "platform_values": ("provider_platform", "platform", "providerPlatform"),
        "broker_server_values": ("broker_server", "brokerServer", "account_server", "accountServer"),
        "currency_values": (
            "account_currency",
            "accountCurrency",
            "account_currency_code",
            "accountCurrencyCode",
            "currency_code",
            "currencyCode",
            "base_currency",
            "baseCurrency",
            "deposit_currency",
            "depositCurrency",
        ),
    }

    for evidence_type, collection in context.evidence.items():
        canonical_type = _canonical_evidence_type(evidence_type) or str(evidence_type).upper()
        for obj in collection:
            references = _identity_account_reference_values(obj)
            if not references:
                # Some provider adapters (notably cTrader) expose the account
                # identity on provider-native aliases such as provider_id or
                # provider_reference rather than the canonical broker_account_id
                # field. Accept those aliases only when the value exactly matches
                # an already-materialized ACCOUNT identifier. This keeps the join
                # deterministic and prevents provider/object identifiers from
                # inventing account relationships.
                provider_alias_candidates = []
                for alias in (
                    "provider_id",
                    "provider_reference",
                    "provider_account",
                    "account_reference",
                ):
                    raw = _read_semantic(obj, alias)
                    provider_alias_candidates.extend(_identity_scalar_values(raw))
                references = tuple(
                    dict.fromkeys(
                        value
                        for value in provider_alias_candidates
                        if str(value).strip().casefold() in by_account_id
                    )
                )
            if not references:
                continue

            extracted: dict[str, tuple[str, ...]] = {}
            for field, aliases in field_aliases.items():
                effective_aliases = aliases
                # Generic names such as `state`/`currency` are safe only on
                # explicit ACCOUNT evidence; never borrow them from trades,
                # executions, positions, instruments or other evidence types.
                if canonical_type == "ACCOUNT":
                    if field == "account_name_values":
                        effective_aliases = (*effective_aliases, "name", "display_name", "label")
                    elif field == "environment_values":
                        effective_aliases = (*effective_aliases, "environment", "account_environment")
                    elif field == "operating_state_values":
                        effective_aliases = (
                            *effective_aliases,
                            "state",
                            "status",
                            "state_name",
                            "stateName",
                            "status_name",
                            "statusName",
                        )
                    elif field == "broker_server_values":
                        effective_aliases = (*effective_aliases, "server", "server_name")
                    elif field == "currency_values":
                        effective_aliases = (
                            *effective_aliases,
                            "currency",
                            "base_currency",
                            "baseCurrency",
                        )
                extracted[field] = _identity_enrichment_values(obj, *effective_aliases)

                # Several provider adapters preserve account-level state/currency
                # on other explicitly account-linked evidence records. This is
                # particularly important for cTrader, where historical TRADE /
                # ORDER / DEAL / POSITION / HISTORY records can carry the explicit
                # account context while the dedicated ACCOUNT envelope may only
                # contain provider + account id.
                #
                # We may borrow generic ``state`` only when its value is an
                # established account environment token (LIVE/DEMO/PAPER/SIMULATION).
                # This prevents order/position lifecycle states such as OPEN/CLOSED
                # from being misclassified as account operating state.
                if canonical_type != "ACCOUNT" and field == "operating_state_values":
                    generic_states = _identity_enrichment_values(obj, "state", "status")
                    for raw_state in generic_states:
                        normalized_state = _canonical_account_environment(raw_state)
                        if normalized_state in {"LIVE", "DEMO", "PAPER", "SIMULATION"}:
                            if normalized_state not in extracted[field]:
                                extracted[field] = (
                                    *extracted[field],
                                    normalized_state,
                                )

                # ``currency`` on an explicitly account-linked canonical evidence
                # record is an observed currency attribute, not a derived FX result.
                # Require an explicit account reference (already established above)
                # before enriching the account context with it.
                if canonical_type != "ACCOUNT" and field == "currency_values":
                    generic_currencies = _identity_enrichment_values(obj, "currency")
                    for raw_currency in generic_currencies:
                        token = str(raw_currency).strip().upper()
                        if token and token not in extracted[field]:
                            extracted[field] = (
                                *extracted[field],
                                token,
                            )
            if not any(extracted.values()):
                continue

            for reference in references:
                row = by_account_id.get(str(reference).strip().casefold())
                if row is None:
                    continue

                for field, values in extracted.items():
                    target = row.setdefault(field, [])
                    if not isinstance(target, list):
                        target = [target] if target else []
                        row[field] = target
                    for value in values:
                        if field == "environment_values":
                            normalized = _canonical_account_environment(value)
                            value = normalized or value
                        if field == "currency_values":
                            value = str(value).upper()
                        if value not in target:
                            target.append(value)

                sources = row.setdefault("source_evidence", [])
                if canonical_type and canonical_type not in sources:
                    sources.append(canonical_type)

    projected: list[Mapping[str, Any]] = []
    for row in mutable_rows:
        account_id_values = tuple(dict.fromkeys(str(v) for v in row.get("account_id_values") or () if str(v).strip()))
        account_name_values = tuple(dict.fromkeys(str(v) for v in row.get("account_name_values") or () if str(v).strip()))
        environment_values = tuple(dict.fromkeys(str(v) for v in row.get("environment_values") or () if str(v).strip()))
        account_scope_values = tuple(dict.fromkeys(str(v) for v in row.get("account_scope_values") or () if str(v).strip()))
        _identity_placeholder_tokens = {
            "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_OBSERVED",
            "N/A", "NA", "NONE", "NULL", "NOT SEPARATELY SUPPLIED",
            "ENVIRONMENT NOT SEPARATELY SUPPLIED",
        }
        operating_state_values = tuple(
            dict.fromkeys(
                str(v) for v in row.get("operating_state_values") or ()
                if str(v).strip() and str(v).strip().upper() not in _identity_placeholder_tokens
            )
        )
        provider_values = tuple(dict.fromkeys(str(v) for v in row.get("provider_values") or () if str(v).strip()))
        platform_values = tuple(dict.fromkeys(str(v) for v in row.get("platform_values") or () if str(v).strip()))
        broker_server_values = tuple(dict.fromkeys(str(v) for v in row.get("broker_server_values") or () if str(v).strip()))
        currency_values = tuple(
            dict.fromkeys(
                str(v).upper() for v in row.get("currency_values") or ()
                if str(v).strip() and str(v).strip().upper() not in _identity_placeholder_tokens
            )
        )

        projected.append({
            "account_id": account_id_values[0] if len(account_id_values) == 1 else None,
            "account_name": account_name_values[0] if len(account_name_values) == 1 else None,
            "account_id_values": list(account_id_values),
            "account_name_values": list(account_name_values),
            "environment": environment_values[0] if len(environment_values) == 1 else None,
            "environment_values": list(environment_values),
            "account_scope": account_scope_values[0] if len(account_scope_values) == 1 else None,
            "account_scope_values": list(account_scope_values),
            "operating_state": operating_state_values[0] if len(operating_state_values) == 1 else None,
            "operating_state_values": list(operating_state_values),
            "provider": provider_values[0] if len(provider_values) == 1 else None,
            "provider_values": list(provider_values),
            "platform": platform_values[0] if len(platform_values) == 1 else None,
            "platform_values": list(platform_values),
            "broker_server": broker_server_values[0] if len(broker_server_values) == 1 else None,
            "broker_server_values": list(broker_server_values),
            "currency": currency_values[0] if len(currency_values) == 1 else None,
            "currency_values": list(currency_values),
            "source_evidence": list(dict.fromkeys(row.get("source_evidence") or ("ACCOUNT",))),
        })

    projected.sort(
        key=lambda row: str(
            row.get("account_id")
            or row.get("account_name")
            or (row.get("account_id_values") or [""])[0]
            or (row.get("account_name_values") or [""])[0]
        ).casefold()
    )
    return tuple(projected)

def _identity_context_inventory(
    context: AnalyticsContext,
    accounts: Iterable[Any],
    account_rows: Sequence[Mapping[str, Any]],
) -> Mapping[str, Any]:
    evidence_type_counts: list[Mapping[str, Any]] = []
    for evidence_type, collection in context.evidence.items():
        count = len(collection)
        if count:
            evidence_type_counts.append(
                {"evidence_type": _canonical_evidence_type(evidence_type) or str(evidence_type).upper(), "count": count}
            )
    evidence_type_counts.sort(key=lambda row: str(row["evidence_type"]))

    evidence_pairs = [
        (
            _canonical_evidence_type(evidence_type) or str(evidence_type).upper(),
            obj,
        )
        for evidence_type, collection in context.evidence.items()
        for obj in collection
    ]
    provider_inventory = _risk_provider_evidence_inventory(evidence_pairs)

    return {
        "accounts": list(account_rows),
        "environments": sorted(
            {
                value
                for row in account_rows
                for value in (row.get("environment_values") or ())
                if value
            },
            key=str.casefold,
        ),
        "account_scopes": sorted(
            {
                value
                for row in account_rows
                for value in (row.get("account_scope_values") or ())
                if value
            },
            key=str.casefold,
        ),
        "operating_states": sorted(
            {
                value
                for row in account_rows
                for value in (row.get("operating_state_values") or ())
                if value
            },
            key=str.casefold,
        ),
        "currencies": sorted(
            {
                value
                for row in account_rows
                for value in (row.get("currency_values") or ())
                if value
            },
            key=str.casefold,
        ),
        "platforms": sorted(
            {
                value
                for row in account_rows
                for value in (row.get("platform_values") or ())
                if value
            },
            key=str.casefold,
        ),
        "providers": list(provider_inventory.get("providers") or ()),
        "evidence_types": evidence_type_counts,
        "total_registered_evidence": len(context.all_objects()),
        "account_evidence_count": len(tuple(accounts)),
        "unattributed_provider_evidence_count": int(
            provider_inventory.get("unattributed_provider_evidence_count", 0) or 0
        ),
    }


def _identity_consistency_output(
    account_rows: Sequence[Mapping[str, Any]],
) -> AnalyticsOutput:
    conflicts: list[Mapping[str, Any]] = []
    fields = (
        ("provider", "provider_values"),
        ("platform", "platform_values"),
        ("environment", "environment_values"),
        ("account_scope", "account_scope_values"),
        ("account_name", "account_name_values"),
    )

    for row in account_rows:
        identity_label = (
            (row.get("account_id_values") or [None])[0]
            or (row.get("account_name_values") or [None])[0]
        )
        for field_name, values_key in fields:
            values = tuple(dict.fromkeys(str(value).strip() for value in (row.get(values_key) or ()) if str(value).strip()))
            if len(values) > 1:
                conflicts.append(
                    {
                        "account": identity_label,
                        "attribute": field_name,
                        "values": list(values),
                        "source_evidence": list(row.get("source_evidence") or ("ACCOUNT",)),
                        "reason": "Multiple explicit values are represented for the same explicit account identity.",
                    }
                )

    # Chart-ready counts are projections of the explicit conflict records above.
    # A zero is emitted only for an attribute that was actually checked across
    # at least one canonical ACCOUNT row; no row means this function is not called.
    conflict_observations = [
        {
            "label": field.replace("_", " ").title(),
            "attribute": field,
            "value": sum(1 for conflict in conflicts if conflict.get("attribute") == field),
        }
        for field, _values_key in fields
    ]
    payload = {
        "consistent": not conflicts,
        "conflict_count": len(conflicts),
        "accounts_checked": len(account_rows),
        "attributes_checked": [field for field, _ in fields],
        "conflicts": conflicts,
        "observations": conflict_observations,
    }
    return _computed(
        "identity_consistency",
        payload,
        domain="IDENTITY_ANALYTICS",
        methodology=(
            "deterministic comparison of multiple explicitly represented identity attributes for the same explicit account identity; "
            "missing attributes are not treated as conflicts and no account relationships are inferred"
        ),
        required_inputs=("ACCOUNT",),
        source_evidence=("account",),
        metadata={
            "label": "Identity Consistency",
            "unit": "STATUS",
            "display_unit": "status",
            "visualization": {
                "kind": "CATEGORY_VALUE",
                "x_field": "label",
                "label_field": "label",
                "y_field": "value",
                "value_field": "value",
                "unit": "COUNT",
                "display_unit": "conflicts",
                "source_system": "DAS",
            },
        },
    )


def _identity_auth_account_reference_values(obj: Any) -> tuple[str, ...]:
    """Return only explicitly represented authentication→account references."""
    names = (
        "account_id",
        "broker_account_id",
        "gateway_account_id",
        "provider_account_id",
        "authenticated_account_id",
        "accountId",
        "brokerAccountId",
        "providerAccountId",
        "account_number",
    )
    values = list(_identity_explicit_values(obj, *names))
    for container_name in ("account", "account_context", "authentication_account_context"):
        nested = _read(obj, container_name)
        if nested is None:
            continue
        for value in _identity_explicit_values(nested, *names):
            if value not in values:
                values.append(value)
    return tuple(values)


def _identity_authentication_id(obj: Any) -> str | None:
    values = _identity_explicit_values(
        obj,
        "authentication_id",
        "authenticationId",
        "auth_id",
        "authId",
        "id",
        "name",
    )
    return values[0] if values else None


def _identity_subject_reference_values(obj: Any) -> tuple[str, ...]:
    names = (
        "subject_id",
        "user_id",
        "principal_id",
        "authenticated_principal_id",
        "authenticatedPrincipalId",
        "authentication_identity",
        "authenticated_principal",
        "principal",
    )
    values = list(_identity_explicit_values(obj, *names))
    for container_name in (
        "identity",
        "authenticated_principal_context",
        "subject_context",
    ):
        nested = _read(obj, container_name)
        if nested is None:
            continue
        for value in _identity_explicit_values(nested, *names):
            if value not in values:
                values.append(value)
    return tuple(values)


def _identity_auth_account_concordance(
    accounts: Sequence[Any],
    authentication: Sequence[Any],
) -> AnalyticsOutput:
    account_ids = {
        value.casefold()
        for obj in accounts
        for value in _identity_explicit_values(
            obj,
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "accountId",
            "brokerAccountId",
            "providerAccountId",
            "id",
            "number",
            "login",
        )
    }

    rows: list[Mapping[str, Any]] = []
    for obj in authentication:
        references = _identity_auth_account_reference_values(obj)
        if not references:
            continue
        authentication_id = _identity_authentication_id(obj)
        unique_refs = tuple(dict.fromkeys(references))
        if len(unique_refs) > 1:
            rows.append(
                {
                    "authentication": authentication_id,
                    "account_references": list(unique_refs),
                    "state": "DISCORDANT",
                    "reason": "Multiple explicit account references are represented by the same authentication record.",
                }
            )
            continue

        reference = unique_refs[0]
        state = "CONCORDANT" if reference.casefold() in account_ids else "UNRESOLVED"
        reason = (
            "The explicit authentication account identifier matches an explicit account evidence identifier."
            if state == "CONCORDANT"
            else "The authentication record explicitly references an account identifier that is not present in the materialized ACCOUNT evidence universe."
        )
        rows.append(
            {
                "authentication": authentication_id,
                "account_reference": reference,
                "state": state,
                "reason": reason,
            }
        )

    if not rows:
        return _unavailable(
            "authentication_account_concordance",
            domain="IDENTITY_ANALYTICS",
            reason="No explicit authentication-to-account relationship is represented; no relationship is inferred from names, providers, or matching context fields.",
            required_inputs=("AUTHENTICATION",),
        )

    counts = {state: sum(row.get("state") == state for row in rows) for state in ("CONCORDANT", "DISCORDANT", "UNRESOLVED")}
    concordance_observations = [
        {"label": state.title(), "state": state, "value": counts[state]}
        for state in ("CONCORDANT", "DISCORDANT", "UNRESOLVED")
    ]
    payload = {
        "relationship_count": len(rows),
        "concordant_count": counts["CONCORDANT"],
        "discordant_count": counts["DISCORDANT"],
        "unresolved_count": counts["UNRESOLVED"],
        "relationships": rows,
        "observations": concordance_observations,
    }
    return _computed(
        "authentication_account_concordance",
        payload,
        domain="IDENTITY_ANALYTICS",
        methodology=(
            "deterministic concordance check using only explicitly represented authentication account identifiers and explicit ACCOUNT identifiers; "
            "matching names or providers are never used to establish a relationship"
        ),
        required_inputs=("AUTHENTICATION",),
        source_evidence=("authentication", "account"),
        limitations=(
            "An explicit authentication account reference with no corresponding eligible ACCOUNT record is reported as UNRESOLVED rather than as a contradiction."
        ),
        metadata={
            "label": "Authentication-to-Account Concordance",
            "unit": "COUNT",
            "display_unit": "relationships",
            "visualization": {
                "kind": "CATEGORY_VALUE",
                "x_field": "label",
                "label_field": "label",
                "y_field": "value",
                "value_field": "value",
                "unit": "COUNT",
                "display_unit": "relationships",
                "source_system": "DAS",
            },
        },
    )


def _identity_relationship_graph(
    accounts: Sequence[Any],
    authentication: Sequence[Any],
    users: Sequence[Any],
) -> AnalyticsOutput:
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}

    def node(
        node_id: str,
        *,
        node_type: str,
        label: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        current = nodes.setdefault(
            node_id,
            {
                "id": node_id,
                "type": node_type,
                "label": label,
                "details": {},
            },
        )
        if details:
            current["details"].update({key: value for key, value in details.items() if value is not None})

    def edge(
        source: str,
        target: str,
        relationship: str,
        *,
        evidence_type: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        key = (source, target, relationship)
        record = edges.setdefault(
            key,
            {
                "id": f"edge:{len(edges) + 1}",
                "source": source,
                "target": target,
                "relationship": relationship,
                "label": relationship.replace("_", " ").title(),
                "evidence_type": evidence_type,
                "explicit": True,
                "details": {},
            },
        )
        if details:
            record["details"].update({key: value for key, value in details.items() if value is not None})

    for obj in accounts:
        account_ids = _identity_explicit_values(
            obj,
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "accountId",
            "brokerAccountId",
            "providerAccountId",
            "id",
            "number",
            "login",
        )
        account_names = _identity_explicit_values(
            obj,
            "account_name",
            "broker_account_name",
            "accountName",
            "name",
            "display_name",
            "label",
        )
        account_identifier = account_ids[0] if account_ids else (account_names[0] if account_names else None)
        if account_identifier is None:
            continue

        account_node_id = f"account:{account_identifier}"
        node(
            account_node_id,
            node_type="ACCOUNT",
            label=account_identifier,
            details={
                "account_id": account_ids[0] if account_ids else None,
                "account_name": account_names[0] if account_names else None,
            },
        )

        for provider in _identity_explicit_values(obj, "provider_name", "provider", "broker", "providerName"):
            provider_id = f"provider:{provider}"
            node(provider_id, node_type="PROVIDER", label=provider, details={"provider": provider})
            edge(account_node_id, provider_id, "account_to_provider", evidence_type="ACCOUNT")
        for platform in _identity_explicit_values(obj, "provider_platform", "platform", "providerPlatform"):
            platform_id = f"platform:{platform}"
            node(platform_id, node_type="PLATFORM", label=platform, details={"platform": platform})
            edge(account_node_id, platform_id, "account_to_platform", evidence_type="ACCOUNT")
        for environment in _identity_explicit_values(
            obj,
            "environment",
            "account_environment",
            "accountEnvironment",
            "account_type",
            "accountType",
        ):
            normalized_environment = _canonical_account_environment(environment) or environment
            environment_id = f"environment:{normalized_environment}"
            node(environment_id, node_type="ENVIRONMENT", label=str(normalized_environment), details={"environment": normalized_environment})
            edge(account_node_id, environment_id, "account_to_environment", evidence_type="ACCOUNT")

        for subject in _identity_subject_reference_values(obj):
            subject_id = f"subject:{subject}"
            node(subject_id, node_type="SUBJECT", label=subject, details={"subject_id": subject})
            edge(subject_id, account_node_id, "subject_to_account", evidence_type="ACCOUNT")

    for obj in authentication:
        authentication_identifier = _identity_authentication_id(obj)
        if authentication_identifier is None:
            continue
        authentication_node_id = f"authentication:{authentication_identifier}"
        node(
            authentication_node_id,
            node_type="AUTHENTICATION",
            label=authentication_identifier,
            details={"authentication_id": authentication_identifier},
        )

        for subject in _identity_subject_reference_values(obj):
            subject_id = f"subject:{subject}"
            node(subject_id, node_type="SUBJECT", label=subject, details={"subject_id": subject})
            edge(subject_id, authentication_node_id, "subject_to_authentication", evidence_type="AUTHENTICATION")

        for account_ref in _identity_auth_account_reference_values(obj):
            account_node_id = f"account:{account_ref}"
            node(account_node_id, node_type="ACCOUNT", label=account_ref, details={"account_id": account_ref})
            edge(authentication_node_id, account_node_id, "authentication_to_account", evidence_type="AUTHENTICATION")

    for obj in users:
        subject_values = _identity_explicit_values(
            obj,
            "subject_id",
            "user_id",
            "principal_id",
            "authenticated_principal_id",
            "authenticatedPrincipalId",
            "name",
            "display_name",
        )
        if not subject_values:
            continue
        subject_identifier = subject_values[0]
        subject_node_id = f"subject:{subject_identifier}"
        node(subject_node_id, node_type="SUBJECT", label=subject_identifier, details={"subject_id": subject_identifier})
        for account_ref in _identity_explicit_values(
            obj,
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "accountId",
            "brokerAccountId",
            "providerAccountId",
        ):
            account_node_id = f"account:{account_ref}"
            node(account_node_id, node_type="ACCOUNT", label=account_ref, details={"account_id": account_ref})
            edge(subject_node_id, account_node_id, "subject_to_account", evidence_type="USER")
        for authentication_ref in _identity_explicit_values(
            obj,
            "authentication_id",
            "authenticationId",
            "auth_id",
            "authId",
        ):
            authentication_node_id = f"authentication:{authentication_ref}"
            node(authentication_node_id, node_type="AUTHENTICATION", label=authentication_ref, details={"authentication_id": authentication_ref})
            edge(subject_node_id, authentication_node_id, "subject_to_authentication", evidence_type="USER")

    if not edges:
        return _unavailable(
            "identity_relationship_graph",
            domain="IDENTITY_ANALYTICS",
            reason="No explicit identity relationship edges are represented by the claim-scoped evidence.",
            required_inputs=("EXPLICIT_IDENTITY_RELATIONSHIPS",),
        )

    payload = {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "nodes": sorted(nodes.values(), key=lambda row: (str(row["type"]), str(row["label"]).casefold())),
        "edges": list(edges.values()),
        "relationship_classes": sorted({str(row["relationship"]) for row in edges.values()}),
    }
    return _computed(
        "identity_relationship_graph",
        payload,
        domain="IDENTITY_ANALYTICS",
        methodology=(
            "explicit relationship graph constructed only from relationship-bearing fields in canonical USER, ACCOUNT and AUTHENTICATION evidence; "
            "no inferred edges are created"
        ),
        required_inputs=("EXPLICIT_IDENTITY_RELATIONSHIPS",),
        source_evidence=("user", "account", "authentication"),
        metadata={
            "label": "Identity Relationship Graph",
            "visualization": {
                "kind": "RELATIONSHIP_GRAPH",
                "source_system": "DAS",
            },
        },
    )


def _identity_subject_observations(
    accounts: Iterable[Any],
    authentication: Iterable[Any],
    users: Iterable[Any],
) -> tuple[str, ...]:
    """Resolve explicit identity subjects from account/authentication evidence.

    Identity does not require a distinct USER record. A provider can expose the
    authenticated trading principal through ACCOUNT and AUTHENTICATION evidence.
    This resolver only consumes explicitly supplied identity fields and keeps USER
    as corroborating evidence when available.

    No person, operator, owner, or authority is inferred from broker/provider
    names, connectivity, account state, or other unrelated fields.
    """
    subjects: list[str] = []

    def add_subject(value: Any) -> None:
        if value is None:
            return
        text = str(value).strip()
        if text and text not in subjects:
            subjects.append(text)

    for obj in users:
        value = _read_semantic(
            obj,
            "subject_id",
            "user_id",
            "principal_id",
            "authenticated_principal_id",
            "login",
            "name",
        )
        if value is not None:
            add_subject(value)

    for obj in authentication:
        value = _read_semantic(
            obj,
            "subject_id",
            "user_id",
            "principal_id",
            "authenticated_principal_id",
            "authentication_identity",
            "authenticated_principal",
            "principal",
            "login",
            "name",
        )
        if value is not None:
            add_subject(value)

    for obj in accounts:
        account_id = _read_semantic(
            obj,
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "id",
            "number",
            "login",
        )
        account_name = _read_semantic(
            obj,
            "account_name",
            "broker_account_name",
            "name",
            "display_name",
            "label",
        )

        if account_name is not None and account_id is not None:
            add_subject(f"{account_name} ({account_id})")
        elif account_id is not None:
            add_subject(account_id)
        elif account_name is not None:
            add_subject(account_name)

    return tuple(subjects)


def identity_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    outputs: dict[str, AnalyticsOutput] = {}

    users = tuple(context.get("user"))
    accounts = tuple(context.get("account"))
    authentication = tuple(context.get("authentication"))

    source_basis = ("ACCOUNT",)

    subject_observations = _identity_subject_observations(
        accounts,
        authentication,
        users,
    )
    outputs["subjects"] = (
        _computed(
            "subjects",
            subject_observations,
            domain="IDENTITY_ANALYTICS",
            methodology=(
                "explicit authenticated-principal and account identity observations "
                "from USER, AUTHENTICATION, and ACCOUNT evidence"
            ),
            required_inputs=("AUTHENTICATION_OR_ACCOUNT",),
            source_evidence=("authentication", "account", "user"),
            limitations=(
                "Subject identity is limited to explicitly supplied principal, "
                "user, login, account-name, or account-identifier attributes; "
                "no separate human operator or ownership conclusion is inferred.",
            ),
        )
        if subject_observations
        else _unavailable(
            "subjects",
            domain="IDENTITY_ANALYTICS",
            reason=(
                "No explicit identity subject, authenticated principal, or "
                "account identity evidence was supplied."
            ),
            required_inputs=("AUTHENTICATION_OR_ACCOUNT",),
        )
    )

    account_rows = _identity_account_context_projection(accounts, context)
    account_rows = _identity_enrich_account_rows_from_claim_evidence(context, account_rows)
    account_identifiers: list[str] = []
    for row in account_rows:
        identifiers = tuple(row.get("account_id_values") or ()) or tuple(row.get("account_name_values") or ())
        if identifiers:
            account_identifiers.append(str(identifiers[0]))
    account_identifiers = list(dict.fromkeys(account_identifiers))

    outputs["accounts"] = (
        _computed(
            "accounts",
            tuple(account_identifiers),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers/names consolidated from ACCOUNT evidence",
            required_inputs=source_basis,
            source_evidence=source_basis,
        )
        if account_identifiers
        else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identity evidence supplied.",
            required_inputs=source_basis,
        )
    )

    ownership_values = [
        _read_semantic(obj, "ownership", "owner", "beneficial_owner")
        for obj in (*users, *accounts)
        if _read_semantic(obj, "ownership", "owner", "beneficial_owner") is not None
    ]
    outputs["ownership"] = (
        _computed(
            "ownership",
            tuple(ownership_values),
            domain="IDENTITY_ANALYTICS",
            methodology="explicitly observed ownership attributes only",
            required_inputs=("USER_OR_ACCOUNT",),
            source_evidence=("user", "account"),
        )
        if ownership_values
        else _unavailable(
            "ownership",
            domain="IDENTITY_ANALYTICS",
            reason="No explicit ownership attributes supplied.",
            required_inputs=("USER_OR_ACCOUNT",),
        )
    )

    authority_observations = _account_authority_observations(
        accounts,
        authentication,
    )
    outputs["authority"] = (
        _computed(
            "authority",
            authority_observations,
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "account-scoped authority/permission observations from explicit "
                "canonical account or authentication evidence"
            ),
            required_inputs=("AUTHENTICATION_OR_ACCOUNT",),
            source_evidence=("authentication", "account"),
            limitations=(
                "Authority is limited to explicitly supplied authority, role, "
                "permission, or account-permission attributes.",
            ),
        )
        if authority_observations
        else _unavailable(
            "authority",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit authority or permission evidence supplied.",
            required_inputs=("AUTHENTICATION_OR_ACCOUNT",),
        )
    )

    explicit_scope_values: list[str] = []
    for row in account_rows:
        candidates = tuple(row.get("account_scope_values") or ()) + tuple(row.get("environment_values") or ())
        for value in candidates:
            if value and value not in explicit_scope_values:
                explicit_scope_values.append(value)

    outputs["account_scope"] = (
        _computed(
            "account_scope",
            tuple(explicit_scope_values),
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "explicit account_scope/scope/account_type/environment/account_environment attributes only; "
                "environment is accepted as account scope only because it is itself explicitly represented"
            ),
            required_inputs=source_basis,
            source_evidence=source_basis,
        )
        if explicit_scope_values
        else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account scope, account type, environment, or account_environment attribute supplied.",
            required_inputs=source_basis,
        )
    )

    account_state_observations = _account_state_observations(account_rows)
    outputs["account_operating_state"] = (
        _computed(
            "account_operating_state",
            account_state_observations,
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "account-scoped operating state from explicit account identity plus explicitly account-linked operating-state or environment attributes"
            ),
            required_inputs=source_basis,
            source_evidence=tuple(sorted({
                source
                for row in account_state_observations
                for source in (row.get("source_evidence") or source_basis)
            })) or source_basis,
        )
        if account_state_observations
        else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason=(
                "No explicit account identity/name paired with an explicit account "
                "operating state or environment was supplied."
            ),
            required_inputs=source_basis,
        )
    )

    context_inventory = _identity_context_inventory(context, accounts, account_rows)
    outputs["account_context"] = (
        _computed(
            "account_context",
            context_inventory,
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "claim-scoped Identity account context inventory built from explicit ACCOUNT fields and explicit provider attribution on canonical evidence"
            ),
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("account", "claim_scoped_evidence"),
            limitations=(
                "Account identity, environment, provider, platform, operating state and currency are surfaced only when explicitly represented. "
                "No ownership, provider relationship, account relationship, authentication relationship, or currency value is inferred."
            ),
        )
        if account_rows or context.all_objects()
        else _unavailable(
            "account_context",
            domain="ACCOUNT_CONTEXT",
            reason="No claim-scoped evidence was supplied for the Identity account context inventory.",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        )
    )

    # ------------------------------------------------------------------
    # Identity Evidence Coverage — claim-scoped, deterministic, and owned by DAS.
    # Identity has two primary required evidence classes in the canonical Claim
    # Operations contract: ACCOUNT and AUTHENTICATION. USER and BROKER are
    # supporting evidence classes and do not block the required coverage ratio.
    # ------------------------------------------------------------------
    required_classes = ("ACCOUNT", "AUTHENTICATION")
    supporting_classes = ("USER", "BROKER")
    coverage_rows: list[Mapping[str, Any]] = []
    covered_required = 0
    for evidence_class in (*required_classes, *supporting_classes):
        semantic_key = {
            "ACCOUNT": "account",
            "AUTHENTICATION": "authentication",
            "USER": "user",
            "BROKER": "broker",
        }[evidence_class]
        observed_count = len(context.get(semantic_key))
        required = evidence_class in required_classes
        covered = observed_count > 0
        if required and covered:
            covered_required += 1
        coverage_rows.append(
            {
                "evidence_class": evidence_class,
                "required": required,
                "observed_count": observed_count,
                "covered": covered,
                "coverage": 1.0 if covered else 0.0,
            }
        )

    identity_coverage_ratio = covered_required / len(required_classes)
    outputs["identity_evidence_coverage"] = _computed(
        "identity_evidence_coverage",
        {
            "coverage_ratio": identity_coverage_ratio,
            "required_evidence_count": len(required_classes),
            "covered_required_evidence_count": covered_required,
            "missing_required_evidence_classes": [
                row["evidence_class"] for row in coverage_rows if row["required"] and not row["covered"]
            ],
            "observations": coverage_rows,
            "claim_scoped_evidence_count": len(context.all_objects()),
        },
        domain="IDENTITY_ANALYTICS",
        methodology=(
            "required Identity evidence coverage calculated from the canonical claim-scoped evidence universe using the Claim Operations requirement classes ACCOUNT and AUTHENTICATION; supporting USER and BROKER evidence is disclosed separately"
        ),
        required_inputs=required_classes,
        source_evidence=("account", "authentication", "user", "broker"),
        limitations=(
            "Coverage measures observed evidence classes only. It does not establish authenticity, ownership, authority, completeness or verification sufficiency."
        ),
        metadata={
            "label": "Identity Evidence Coverage",
            "unit": "RATE",
            "display_unit": "%",
            "visualization": {
                "kind": "COVERAGE_SERIES",
                "x_field": "evidence_class",
                "y_field": "coverage",
                "label_field": "evidence_class",
                "value_field": "coverage",
                "unit": "RATE",
                "display_unit": "%",
                "source_system": "DAS",
            },
        },
    )

    if account_rows:
        outputs["identity_consistency"] = _identity_consistency_output(account_rows)
    else:
        outputs["identity_consistency"] = _unavailable(
            "identity_consistency",
            domain="IDENTITY_ANALYTICS",
            reason="No explicit account identity records are available for consistency comparison.",
            required_inputs=("ACCOUNT",),
        )

    outputs["authentication_account_concordance"] = _identity_auth_account_concordance(
        accounts,
        authentication,
    )
    outputs["identity_relationship_graph"] = _identity_relationship_graph(
        accounts,
        authentication,
        users,
    )

    return outputs


def _read_semantic(obj: Any, *names: str) -> Any:
    """Read explicitly supplied semantic fields from canonical evidence.

    Canonical Registry evidence may be represented either as mappings or as
    immutable dataclass/object graphs. DAS is allowed to traverse those
    canonical containers, but it never creates a value from an unrelated
    semantic field.
    """
    if obj is None:
        return None

    target_names = tuple(dict.fromkeys(str(name) for name in names if name))
    if not target_names:
        return None

    # The canonical evidence graph is intentionally bounded. This avoids
    # walking arbitrary runtime/provider objects while still supporting the
    # nested typed sections used by Evidence Registry serialization.
    container_names = (
        "identity",
        "provider",
        "instrument",
        "execution",
        "timing",
        "metadata",
        "provenance",
        "custom_fields",
        "canonical_payload",
        "provenance_payload",
        "synchronization",
        "session",
        "authentication",
        "connection",
        "endpoint",
        "lifecycle",
        "network",
    )

    def read_direct(current: Any) -> Any:
        for name in target_names:
            if isinstance(current, Mapping):
                value = current.get(name)
            else:
                value = getattr(current, name, None)
            if value is not None:
                return value
        return None

    direct = read_direct(obj)
    if direct is not None:
        return direct

    queue: list[tuple[Any, int]] = []
    for container_name in container_names:
        container = _read(obj, container_name, default=None)
        if container is not None:
            queue.append((container, 0))

    seen: set[int] = set()

    while queue:
        current, depth = queue.pop(0)
        if current is None or depth > 4 or id(current) in seen:
            continue
        seen.add(id(current))

        direct = read_direct(current)
        if direct is not None:
            return direct

        if isinstance(current, Mapping):
            children = current.values()
        elif hasattr(current, "__dataclass_fields__"):
            children = (
                getattr(current, field_name, None)
                for field_name in current.__dataclass_fields__
            )
        elif hasattr(current, "__dict__"):
            children = vars(current).values()
        else:
            children = ()

        for child in children:
            if child is None:
                continue
            if isinstance(child, Mapping):
                queue.append((child, depth + 1))
            elif hasattr(child, "__dataclass_fields__"):
                queue.append((child, depth + 1))
            elif isinstance(child, (list, tuple, set)):
                for item in child:
                    if isinstance(item, (Mapping,)) or hasattr(
                        item, "__dataclass_fields__"
                    ):
                        queue.append((item, depth + 1))
            elif hasattr(child, "__dict__"):
                queue.append((child, depth + 1))

    return None


def _parse_timestamp(value: Any) -> float | None:
    """Return a sortable timestamp for explicitly supplied datetime values."""
    if value is None:
        return None

    if isinstance(value, datetime):
        return value.timestamp()

    if isinstance(value, (int, float)):
        return float(value)

    # Canonical evidence timestamps may be wrapped as {'value': ...}.
    if isinstance(value, Mapping):
        for wrapper in ("value", "timestamp", "datetime", "isoformat"):
            if wrapper in value:
                parsed = _parse_timestamp(value.get(wrapper))
                if parsed is not None:
                    return parsed

    text = str(value).strip()
    if not text:
        return None

    normalized = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized).timestamp()
    except ValueError:
        return None


def _latest_value(
    objects: Iterable[Any],
    *,
    value_names: tuple[str, ...],
    timestamp_names: tuple[str, ...] = (
        "event_time",
        "timestamp",
        "updated_at",
        "modified_at",
        "observed_at",
        "captured_at",
        "synchronized_at",
        "authenticated_at",
        "connected_at",
        "disconnected_at",
        "established_at",
        "closed_at",
    ),
) -> Any:
    """Return an explicit value from the most recent supplied observation."""
    best_value: Any = None
    best_timestamp: float | None = None
    fallback_seen = False

    for obj in objects:
        value = _read_semantic(obj, *value_names)
        if value is None:
            continue

        fallback_seen = True
        timestamp = _parse_timestamp(
            _read_semantic(obj, *timestamp_names)
        )

        if timestamp is None:
            if best_value is None:
                best_value = value
            continue

        if best_timestamp is None or timestamp >= best_timestamp:
            best_timestamp = timestamp
            best_value = value

    return best_value if fallback_seen else None


def _normalize_boolean_state(value: Any) -> str | None:
    """Normalize an explicitly supplied authentication boolean/state."""
    if isinstance(value, bool):
        return "AUTHENTICATED" if value else "NOT_AUTHENTICATED"

    if isinstance(value, (int, float)) and value in (0, 1):
        return "AUTHENTICATED" if bool(value) else "NOT_AUTHENTICATED"

    raw = getattr(value, "value", value)
    text = str(raw).strip().upper()
    if not text:
        return None

    if text in {
        "TRUE",
        "YES",
        "1",
        "ACTIVE",
        "AUTHORIZED",
        "AUTHENTICATED",
        "AUTHENTICATED_STATE",
        "LOGGED_IN",
        "LOGGEDIN",
    }:
        return "AUTHENTICATED"

    if text in {
        "FALSE",
        "NO",
        "0",
        "INACTIVE",
        "UNAUTHORIZED",
        "UNAUTHENTICATED",
        "NOT_AUTHENTICATED",
        "LOGGED_OUT",
        "LOGGEDOUT",
    }:
        return "NOT_AUTHENTICATED"

    return text


def _normalize_status(value: Any) -> str | None:
    """Normalize an explicitly supplied status for deterministic DAS output."""
    raw = getattr(value, "value", value)
    if raw is None:
        return None

    text = str(raw).strip().upper()
    if not text:
        return None

    # Canonical UNKNOWN/UNAVAILABLE-style enum values are placeholders rather
    # than positive observations. They must not block a more authoritative
    # explicit connection observation later in the precedence chain.
    if text in {
        "UNKNOWN",
        "UNAVAILABLE",
        "UNOBSERVED",
        "NOT_OBSERVED",
        "UNSUPPORTED",
        "N/A",
        "NA",
        "NONE",
        "NULL",
    }:
        return None

    return text


def _derive_gateway_status(
    gateways: Iterable[Any],
    connections: Iterable[Any] = (),
) -> tuple[Any, str | None, tuple[str, ...]]:
    """Resolve gateway status from informative gateway/connection evidence."""
    gateway_list = tuple(gateways)
    connection_list = tuple(connections)

    explicit = _latest_value(
        gateway_list,
        value_names=(
            "gateway_status",
            "gateway_state",
            "connection_status",
            "connection_state",
            "operating_state",
            "status",
            "state",
        ),
    )
    normalized_gateway = _normalize_status(explicit)
    if normalized_gateway is not None:
        return (
            normalized_gateway,
            "latest explicit gateway status",
            ("gateway",),
        )

    # A canonical CONNECTION record is an explicit observation of the actual
    # channel state and may establish gateway connectivity when the gateway
    # object only carries a placeholder such as UNKNOWN.
    explicit_connection = _latest_value(
        connection_list,
        value_names=(
            "gateway_status",
            "gateway_state",
            "connection_status",
            "connection_state",
            "operating_state",
            "status",
            "state",
        ),
    )
    normalized_connection = _normalize_status(explicit_connection)
    if normalized_connection is not None:
        return (
            normalized_connection,
            "latest explicit connection status used for gateway connectivity",
            ("connections",),
        )

    observations: list[tuple[float, str, str]] = []

    for source_name, objects in (
        ("gateway", gateway_list),
        ("connections", connection_list),
    ):
        for obj in objects:
            connected_at = _parse_timestamp(
                _read_semantic(obj, "connected_at", "established_at")
            )
            disconnected_at = _parse_timestamp(
                _read_semantic(obj, "disconnected_at", "closed_at")
            )

            if connected_at is not None:
                observations.append(
                    (connected_at, "CONNECTED", source_name)
                )
            if disconnected_at is not None:
                observations.append(
                    (disconnected_at, "DISCONNECTED", source_name)
                )

    if not observations:
        return None, None, ()

    observations.sort(key=lambda item: item[0])
    _timestamp, state, source = observations[-1]
    return state, "latest explicit gateway connectivity timestamp", (source,)


def _derive_authentication_state(
    auth: Iterable[Any],
    sessions: Iterable[Any] = (),
) -> tuple[Any, str | None, tuple[str, ...]]:
    """Resolve authentication state from explicit authentication/session evidence."""
    auth_list = tuple(auth)
    session_list = tuple(sessions)

    explicit = _latest_value(
        auth_list,
        value_names=(
            "authentication_state",
            "authentication_status",
            "authenticated_state",
            "state",
            "status",
        ),
        timestamp_names=(
            "event_time",
            "timestamp",
            "updated_at",
            "modified_at",
            "observed_at",
            "captured_at",
            "authenticated_at",
            "updated_at",
        ),
    )
    if explicit is not None:
        return (
            _normalize_status(explicit),
            "latest explicit authentication state",
            ("authentication",),
        )

    boolean_states: list[tuple[str, str]] = []
    for obj in auth_list:
        value = _read_semantic(
            obj,
            "authenticated",
            "is_authenticated",
            "logged_in",
            "is_logged_in",
        )
        if value is None:
            continue
        state = _normalize_boolean_state(value)
        if state is not None:
            boolean_states.append((state, "authentication"))

    # Session evidence explicitly establishes session authentication state in
    # the Infrastructure evidence contract. Use it only when the dedicated
    # AUTHENTICATION records do not expose their own state/flag.
    if not boolean_states:
        for obj in session_list:
            value = _read_semantic(
                obj,
                "authentication_state",
                "authenticated",
                "is_authenticated",
                "logged_in",
                "is_logged_in",
            )
            if value is None:
                continue

            state = _normalize_boolean_state(value)
            if state is not None:
                boolean_states.append((state, "sessions"))

    if not boolean_states:
        return None, None, ()

    unique_states = tuple(dict.fromkeys(state for state, _source in boolean_states))
    sources = tuple(dict.fromkeys(source for _state, source in boolean_states))

    if len(unique_states) == 1:
        state = unique_states[0]
        method = (
            "explicit authenticated flag"
            if sources == ("authentication",)
            else "explicit session authentication state"
        )
        return state, method, sources

    return "MIXED", "mixed explicit authentication observations", sources


def _derive_sync_state(
    context: AnalyticsContext,
    evidence_objects: Iterable[Any],
) -> tuple[Any, tuple[str, ...] | None]:
    """Resolve synchronization state from explicit Registry/evidence metadata."""
    candidates: list[tuple[Any, str]] = []

    for key in (
        "synchronization_status",
        "sync_state",
        "synchronization_state",
        "sync_status",
    ):
        value = context.metadata.get(key)
        if value is not None:
            candidates.append((value, f"metadata.{key}"))

    # The Gateway translators place synchronization state on the canonical
    # EvidenceMetadata object. The recursive semantic reader also supports the
    # serialized mapping form used by persisted Registry snapshots.
    for obj in evidence_objects:
        value = _read_semantic(
            obj,
            "synchronization_status",
            "sync_state",
            "synchronization_state",
            "sync_status",
        )
        if value is not None:
            candidates.append((value, "canonical_evidence"))

    if not candidates:
        return None, None

    normalized: list[str] = []
    sources: list[str] = []

    for value, source in candidates:
        state = _normalize_status(value)
        if state is None:
            continue
        normalized.append(state)
        sources.append(source)

    if not normalized:
        return None, None

    unique = tuple(dict.fromkeys(normalized))
    state = unique[0] if len(unique) == 1 else "MIXED"
    return state, tuple(dict.fromkeys(sources))


def _context_objects(context: AnalyticsContext, *names: str) -> tuple[Any, ...]:
    """Return the first non-empty semantic evidence collection exposed by context."""
    for name in names:
        values = tuple(context.get(name) or ())
        if values:
            return values
    return ()


def _state_timeline(
    objects: Iterable[Any],
    *,
    source: str,
    state_names: tuple[str, ...],
    boolean_names: tuple[str, ...] = (),
    timestamp_names: tuple[str, ...] = (
        "event_time",
        "timestamp",
        "observed_at",
        "captured_at",
        "updated_at",
        "modified_at",
        "created_at",
    ),
) -> list[dict[str, Any]]:
    """Build a state timeline only from explicit state + timestamp observations."""
    observations: list[dict[str, Any]] = []
    for obj in objects:
        timestamp = _parse_timestamp(_read_semantic(obj, *timestamp_names))
        state = _normalize_status(_read_semantic(obj, *state_names))
        if state is None and boolean_names:
            state = _normalize_boolean_state(_read_semantic(obj, *boolean_names))
        if timestamp is None or state is None:
            continue
        observations.append({
            "timestamp": datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(),
            "state": state,
            "source": source,
        })
    observations.sort(key=lambda item: str(item["timestamp"]))
    return observations


def _availability_profile(objects: Iterable[Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Summarize explicit endpoint availability without treating missing values as unavailable."""
    observed = 0
    available = 0
    unavailable = 0
    for obj in objects:
        raw = _read_semantic(obj, "available", "is_available")
        if raw is None:
            continue
        state = _normalize_boolean_state(raw)
        if state is None:
            continue
        observed += 1
        if state == "AUTHENTICATED":
            available += 1
        elif state == "NOT_AUTHENTICATED":
            unavailable += 1
        else:
            normalized = str(state).upper()
            if normalized in {"AVAILABLE", "UP", "READY", "ONLINE", "CONNECTED"}:
                available += 1
            elif normalized in {"UNAVAILABLE", "DOWN", "OFFLINE", "DISCONNECTED"}:
                unavailable += 1
            else:
                observed -= 1
    if observed <= 0:
        return None, "No explicit endpoint availability observations were supplied."
    rate = available / observed
    return {
        "observed": observed,
        "available": available,
        "unavailable": unavailable,
        "availability_rate": rate,
    }, None


def infrastructure_analytics(
    context: AnalyticsContext,
) -> Mapping[str, AnalyticsOutput]:
    gateways = _context_objects(context, "gateway", "gateways")
    sessions = _context_objects(context, "session", "sessions")
    auth = _context_objects(context, "authentication", "authentications")
    connections = _context_objects(context, "connection", "connections")
    endpoints = _context_objects(context, "endpoint", "endpoints")
    terminals = _context_objects(context, "terminal", "terminals")
    servers = _context_objects(context, "server", "servers")

    outputs: dict[str, AnalyticsOutput] = {}

    gateway_status, gateway_method, gateway_sources = _derive_gateway_status(
        gateways,
        connections,
    )
    outputs["gateway_status"] = (
        _computed(
            "gateway_status",
            gateway_status,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology=gateway_method or "explicit gateway status",
            required_inputs=("GATEWAY_OR_CONNECTION",),
            source_evidence=gateway_sources or ("gateway",),
        )
        if gateway_status is not None
        else _unavailable(
            "gateway_status",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason=(
                "No explicit gateway/connection status or connectivity "
                "timestamp was supplied."
            ),
            required_inputs=("GATEWAY_OR_CONNECTION",),
        )
    )

    observation_counts = (
        ("gateway_observation_count", gateways, "gateway", "Gateway observations"),
        ("connection_observation_count", connections, "connection", "Connection observations"),
        ("endpoint_observation_count", endpoints, "endpoint", "Endpoint observations"),
        ("terminal_observation_count", terminals, "terminal", "Terminal observations"),
        ("server_observation_count", servers, "server", "Server observations"),
        ("authentication_observation_count", auth, "authentication", "Authentication observations"),
    )
    for key, collection, source, _label in observation_counts:
        outputs[key] = (
            _computed(
                key,
                len(collection),
                domain="INFRASTRUCTURE_ANALYTICS",
                methodology=f"count of claim-scoped {source} observations",
                required_inputs=(source.upper(),),
                source_evidence=(source,),
                metadata={"label": _label, "unit": "COUNT", "display_unit": "count", "source": "DAS"},
            )
            if collection
            else _unavailable(
                key,
                domain="INFRASTRUCTURE_ANALYTICS",
                reason=f"No {source} evidence supplied.",
                required_inputs=(source.upper(),),
            )
        )

    outputs["session_count"] = (
        _computed(
            "session_count",
            len(sessions),
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="count of claim-scoped session observations",
            required_inputs=("SESSIONS",),
            source_evidence=("sessions",),
            metadata={"label": "Session population", "unit": "COUNT", "display_unit": "sessions", "source": "DAS"},
        )
        if sessions
        else _unavailable(
            "session_count",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No session evidence supplied.",
            required_inputs=("SESSIONS",),
        )
    )

    authentication_state, authentication_method, authentication_sources = _derive_authentication_state(
        auth, sessions
    )
    outputs["authentication_state"] = (
        _computed(
            "authentication_state",
            authentication_state,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology=authentication_method or "explicit authentication state",
            required_inputs=("AUTHENTICATION_OR_SESSION",),
            source_evidence=authentication_sources or ("authentication",),
            metadata={"label": "Authentication state", "source": "DAS"},
        )
        if authentication_state is not None
        else _unavailable(
            "authentication_state",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason=(
                "No explicit authentication state, authenticated flag, "
                "or session authentication state was supplied."
            ),
            required_inputs=("AUTHENTICATION_OR_SESSION",),
        )
    )

    # Required infrastructure evidence coverage is class coverage, not object count.
    required_classes = ("gateway", "session", "authentication", "connection")
    observed_classes = tuple(
        name for name, collection in (
            ("gateway", gateways),
            ("session", sessions),
            ("authentication", auth),
            ("connection", connections),
        )
        if collection
    )
    outputs["infrastructure_evidence_coverage"] = _computed(
        "infrastructure_evidence_coverage",
        len(observed_classes) / len(required_classes),
        domain="INFRASTRUCTURE_ANALYTICS",
        methodology="required infrastructure evidence classes observed / required classes",
        required_inputs=("INFRASTRUCTURE_REQUIRED_EVIDENCE_CLASSES",),
        source_evidence=required_classes,
        limitations=(
            "Class coverage measures presence of required evidence classes; it does not assert content completeness within each class."
        ),
        metadata={
            "label": "Required infrastructure evidence coverage",
            "unit": "RATE",
            "display_unit": "%",
            "source": "DAS",
            "visualization": {
                "kind": "CATEGORY_VALUE",
                "x_field": "label",
                "y_field": "value",
                "label_field": "label",
                "value_field": "value",
                "unit": "RATE",
                "display_unit": "%",
                "source_system": "DAS",
            },
        },
    )

    endpoint_profile, endpoint_reason = _availability_profile(endpoints)
    outputs["endpoint_availability_profile"] = (
        _computed(
            "endpoint_availability_profile",
            endpoint_profile,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="explicit endpoint availability observations",
            required_inputs=("ENDPOINT_AVAILABILITY",),
            source_evidence=("endpoint",),
            metadata={"label": "Endpoint availability", "unit": "RATE", "display_unit": "%", "source": "DAS"},
        )
        if endpoint_profile is not None
        else _unavailable(
            "endpoint_availability_profile",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason=endpoint_reason or "Endpoint availability is unavailable.",
            required_inputs=("ENDPOINT_AVAILABILITY",),
        )
    )

    # Coverage of session authentication is separate from the authentication state label.
    session_auth_observed = 0
    authenticated_sessions = 0
    for obj in sessions:
        raw = _read_semantic(obj, "authentication_state", "authenticated", "is_authenticated", "logged_in", "is_logged_in")
        if raw is None:
            continue
        state = _normalize_status(raw) or _normalize_boolean_state(raw)
        if state is None:
            continue
        session_auth_observed += 1
        if str(state).upper() == "AUTHENTICATED":
            authenticated_sessions += 1

    if sessions and session_auth_observed:
        coverage = session_auth_observed / len(sessions)
        outputs["session_authentication_coverage"] = _computed(
            "session_authentication_coverage",
            coverage,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="sessions with explicit authentication state / session observations",
            required_inputs=("SESSIONS_WITH_AUTHENTICATION_STATE",),
            source_evidence=("sessions",),
            metadata={"label": "Session authentication coverage", "unit": "RATE", "display_unit": "%", "source": "DAS"},
        )
        outputs["authenticated_session_ratio"] = _computed(
            "authenticated_session_ratio",
            authenticated_sessions / session_auth_observed,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="authenticated sessions / sessions with explicit authentication state",
            required_inputs=("EXPLICIT_SESSION_AUTHENTICATION_STATE",),
            source_evidence=("sessions",),
            metadata={"label": "Authenticated session ratio", "unit": "RATE", "display_unit": "%", "source": "DAS"},
        )
    else:
        outputs["session_authentication_coverage"] = _unavailable(
            "session_authentication_coverage",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No explicit session authentication state was supplied.",
            required_inputs=("SESSIONS_WITH_AUTHENTICATION_STATE",),
        )
        outputs["authenticated_session_ratio"] = _unavailable(
            "authenticated_session_ratio",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No explicit session authentication state was supplied.",
            required_inputs=("EXPLICIT_SESSION_AUTHENTICATION_STATE",),
        )

    sync_state, sync_sources = _derive_sync_state(
        context,
        (*gateways, *sessions, *auth, *connections),
    )
    outputs["sync_state"] = (
        _computed(
            "sync_state",
            sync_state,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology=(
                "explicit Registry synchronization metadata"
                if sync_sources
                else "explicit synchronization state"
            ),
            required_inputs=("SYNCHRONIZATION_METADATA",),
            source_evidence=sync_sources or ("registry_metadata",),
            metadata={"label": "Synchronization state", "source": "DAS"},
        )
        if sync_state is not None
        else _unavailable(
            "sync_state",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason=(
                "No explicit synchronization status/state was supplied "
                "by the Registry context or canonical evidence metadata."
            ),
            required_inputs=("SYNCHRONIZATION_METADATA",),
        )
    )

    gateway_timeline = _state_timeline(
        (*gateways, *connections),
        source="GATEWAY / CONNECTION",
        state_names=(
            "gateway_status",
            "gateway_state",
            "connection_status",
            "connection_state",
            "operating_state",
            "status",
            "state",
        ),
        timestamp_names=(
            "event_time", "timestamp", "observed_at", "captured_at",
            "updated_at", "modified_at", "connected_at", "established_at",
            "disconnected_at", "closed_at",
        ),
    )
    outputs["gateway_connectivity_timeline"] = (
        _computed(
            "gateway_connectivity_timeline",
            gateway_timeline,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="explicit gateway/connection state observations ordered by canonical timestamp",
            required_inputs=("GATEWAY_CONNECTION_STATE_TIMELINE",),
            source_evidence=("gateway", "connections"),
            limitations=("Only observations carrying both an explicit state and timestamp are plotted.",),
            metadata={
                "label": "Gateway / connection state",
                "source": "DAS",
                "visualization": {
                    "kind": "STATE_TIMELINE",
                    "x_field": "timestamp",
                    "label_field": "timestamp",
                    "value_field": "state",
                    "source_system": "DAS",
                },
            },
        )
        if len(gateway_timeline) >= 2
        else _unavailable(
            "gateway_connectivity_timeline",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="Fewer than two explicit timestamped gateway/connection state observations were supplied.",
            required_inputs=("GATEWAY_CONNECTION_STATE_TIMELINE",),
        )
    )

    auth_timeline = _state_timeline(
        (*auth, *sessions),
        source="AUTHENTICATION / SESSION",
        state_names=(
            "authentication_state",
            "authentication_status",
            "authenticated_state",
            "state",
            "status",
        ),
        boolean_names=("authenticated", "is_authenticated", "logged_in", "is_logged_in"),
        timestamp_names=(
            "event_time", "timestamp", "observed_at", "captured_at",
            "updated_at", "modified_at", "authenticated_at",
        ),
    )
    outputs["session_authentication_timeline"] = (
        _computed(
            "session_authentication_timeline",
            auth_timeline,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="explicit authentication/session state observations ordered by canonical timestamp",
            required_inputs=("AUTHENTICATION_SESSION_STATE_TIMELINE",),
            source_evidence=("authentication", "sessions"),
            limitations=("Only observations carrying both an explicit state and timestamp are plotted.",),
            metadata={
                "label": "Session / authentication state",
                "source": "DAS",
                "visualization": {
                    "kind": "STATE_TIMELINE",
                    "x_field": "timestamp",
                    "label_field": "timestamp",
                    "value_field": "state",
                    "source_system": "DAS",
                },
            },
        )
        if len(auth_timeline) >= 2
        else _unavailable(
            "session_authentication_timeline",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="Fewer than two explicit timestamped authentication/session state observations were supplied.",
            required_inputs=("AUTHENTICATION_SESSION_STATE_TIMELINE",),
        )
    )

    return outputs


def governance_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """Compute governance-domain analytical facts from explicit claim-scoped evidence.

    DAS deliberately does not turn activity volume into a governance score.  The
    outputs describe evidence coverage, governed activity structure, governance
    process state, control evidence state, and explicitly supplied reconciliation
    / source-verification state. TVS remains the owner of governance assessment.
    """
    domain = "GOVERNANCE_ANALYTICS"

    def present(*keys: str) -> set[str]:
        return {key for key in keys if context.get(key)}

    def ratio_output(
        key: str,
        observed_classes: set[str],
        expected_classes: tuple[str, ...],
        *,
        required_inputs: tuple[str, ...],
        source_evidence: tuple[str, ...],
        description: str,
    ) -> AnalyticsOutput:
        if not observed_classes:
            return _unavailable(
                key,
                domain=domain,
                reason=(
                    f"No explicit evidence was supplied for {description}."
                ),
                required_inputs=required_inputs,
            )
        value = len(observed_classes) / len(expected_classes)
        return _computed(
            key,
            value,
            domain=domain,
            methodology=(
                f"observed applicable evidence classes / {len(expected_classes)} "
                f"declared {description} classes"
            ),
            required_inputs=required_inputs,
            source_evidence=source_evidence,
            limitations=(
                "Coverage measures evidence-class presence, not evidence quality or verification success."
            ),
        )

    def status_values(collection: tuple[Any, ...]) -> tuple[str, ...]:
        values: list[str] = []
        for item in collection:
            value = _read(
                item,
                "status",
                "state",
                "decision_status",
                "workflow_status",
                "review_status",
                "resolution_status",
            )
            if value is not None and str(value).strip():
                values.append(str(value).strip().upper().replace("-", "_"))
        return tuple(values)

    def process_state(
        key: str,
        collection_key: str,
        *,
        active_states: set[str],
        completed_states: set[str],
        rejected_states: set[str] | None = None,
        required_input: str,
    ) -> AnalyticsOutput:
        records = context.get(collection_key)
        if not records:
            return _unavailable(
                key,
                domain=domain,
                reason=f"No explicit {collection_key} evidence was supplied.",
                required_inputs=(required_input,),
            )

        states = status_values(records)
        if not states:
            return _insufficient(
                key,
                domain=domain,
                reason=(
                    f"{collection_key} records are present, but no explicit state/status "
                    "was supplied for deterministic process-state classification."
                ),
                required_inputs=(required_input,),
                source_evidence=(collection_key,),
            )

        unique = set(states)
        rejected_values = rejected_states or set()
        if len(unique) > 1:
            value = "MIXED"
        elif unique & rejected_values:
            value = "REJECTED"
        elif unique & active_states:
            value = "PENDING"
        elif unique <= completed_states:
            value = "COMPLETED"
        else:
            value = next(iter(unique))

        return _computed(
            key,
            value,
            domain=domain,
            methodology=f"classification of explicit {collection_key} record states",
            required_inputs=(required_input,),
            source_evidence=(collection_key,),
        )

    # --------------------------------------------------------------
    # Governance Evidence Coverage
    # --------------------------------------------------------------
    control_classes = ("configurations", "connections", "endpoints", "gateway", "sessions", "terminal")
    access_classes = ("authentication",)
    operational_classes = ("configurations", "sessions", "connections", "endpoints", "gateway", "terminal")
    governance_record_classes = ("audit_events", "policies", "approvals", "decisions", "workflows")
    evidence_classes = control_classes + access_classes + ("orders", "executions", "trades", "deals", "positions")

    outputs: dict[str, AnalyticsOutput] = {}

    # --------------------------------------------------------------
    # Account & Operating Environment
    # --------------------------------------------------------------
    # Governance remains a single DAS domain, but Plan B exposes the same
    # explicit account/environment context available to other operational
    # claims. This is contextual state only; it is not a Governance verdict.
    accounts = tuple(context.get("account"))
    source_basis = ("ACCOUNT",)
    account_rows = _identity_account_context_projection(accounts, context)
    account_rows = _identity_enrich_account_rows_from_claim_evidence(
        context,
        account_rows,
    )

    account_identifiers: list[str] = []
    for row in account_rows:
        identifiers = tuple(row.get("account_id_values") or ()) or tuple(
            row.get("account_name_values") or ()
        )
        if identifiers:
            account_identifiers.append(str(identifiers[0]))
    account_identifiers = list(dict.fromkeys(account_identifiers))

    outputs["accounts"] = (
        _computed(
            "accounts",
            tuple(account_identifiers),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers/names consolidated from claim-scoped ACCOUNT evidence",
            required_inputs=source_basis,
            source_evidence=source_basis,
        )
        if account_identifiers
        else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identity evidence supplied.",
            required_inputs=source_basis,
        )
    )

    explicit_scope_values: list[str] = []
    for row in account_rows:
        for value in tuple(row.get("account_scope_values") or ()) + tuple(
            row.get("environment_values") or ()
        ):
            if value and value not in explicit_scope_values:
                explicit_scope_values.append(str(value))

    outputs["account_scope"] = (
        _computed(
            "account_scope",
            tuple(explicit_scope_values),
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "explicit account_scope/scope/account_type/environment/account_environment "
                "attributes only"
            ),
            required_inputs=source_basis,
            source_evidence=source_basis,
        )
        if explicit_scope_values
        else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason=(
                "No explicit account scope, account type, environment, or "
                "account_environment attribute supplied."
            ),
            required_inputs=source_basis,
        )
    )

    account_state_observations = _account_state_observations(account_rows)
    outputs["account_operating_state"] = (
        _computed(
            "account_operating_state",
            account_state_observations,
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "account-scoped operating state from explicit account identity plus "
                "explicitly account-linked operating-state or environment attributes"
            ),
            required_inputs=source_basis,
            source_evidence=tuple(
                sorted(
                    {
                        source
                        for row in account_state_observations
                        for source in (row.get("source_evidence") or source_basis)
                    }
                )
            )
            or source_basis,
        )
        if account_state_observations
        else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason=(
                "No explicit account identity/name paired with an explicit account "
                "operating state or environment was supplied."
            ),
            required_inputs=source_basis,
        )
    )

    context_inventory = _identity_context_inventory(
        context,
        accounts,
        account_rows,
    )
    outputs["account_context"] = (
        _computed(
            "account_context",
            context_inventory,
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "claim-scoped Governance account context inventory built from explicit "
                "ACCOUNT fields and explicit provider attribution on canonical evidence"
            ),
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("account", "claim_scoped_evidence"),
            limitations=(
                "Account identity, environment, provider, platform, operating state and "
                "currency are surfaced only when explicitly represented. No ownership, "
                "provider relationship, account relationship, authentication relationship, "
                "or currency value is inferred."
            ),
        )
        if account_rows or context.all_objects()
        else _unavailable(
            "account_context",
            domain="ACCOUNT_CONTEXT",
            reason="No claim-scoped evidence was supplied for the Governance account context inventory.",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        )
    )

    # Evidence-context completeness: proportion of six explicit account context
    # dimensions represented across account rows. It measures observability of
    # account context, not governance effectiveness.
    context_dimensions = (
        "environment_values",
        "operating_state_values",
        "provider_values",
        "platform_values",
        "broker_server_values",
        "currency_values",
    )
    if account_rows:
        explicit_dimensions = sum(
            1
            for row in account_rows
            for field in context_dimensions
            if row.get(field)
        )
        denominator = len(account_rows) * len(context_dimensions)
        completeness = explicit_dimensions / denominator if denominator else 0.0
        outputs["account_context_completeness"] = _computed(
            "account_context_completeness",
            completeness,
            domain="ACCOUNT_CONTEXT",
            methodology=(
                "explicit account context dimensions represented per account row; "
                "dimensions are environment, operating state, provider, platform, "
                "broker server and currency; no field is inferred"
            ),
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
            limitations=(
                "This is an observability/completeness measure for explicit account "
                "context and is not a governance quality or verification score."
            ),
            metadata={"unit": "RATE", "display_unit": "%"},
        )
    else:
        outputs["account_context_completeness"] = _unavailable(
            "account_context_completeness",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account context rows were supplied.",
            required_inputs=("ACCOUNT",),
        )

    outputs["evidence_class_coverage"] = ratio_output(
        "evidence_class_coverage",
        present(*evidence_classes),
        evidence_classes,
        required_inputs=("GOVERNANCE_EVIDENCE_CLASSES",),
        source_evidence=evidence_classes,
        description="Governance evidence",
    )

    outputs["control_perimeter_coverage"] = ratio_output(
        "control_perimeter_coverage",
        present(*control_classes),
        control_classes,
        required_inputs=("CONTROL_PERIMETER_EVIDENCE",),
        source_evidence=control_classes,
        description="control perimeter",
    )

    outputs["access_authority_coverage"] = ratio_output(
        "access_authority_coverage",
        present(*access_classes),
        access_classes,
        required_inputs=("ACCESS_AUTHORITY_EVIDENCE",),
        source_evidence=access_classes,
        description="access / authority",
    )

    outputs["operational_environment_coverage"] = ratio_output(
        "operational_environment_coverage",
        present(*operational_classes),
        operational_classes,
        required_inputs=("OPERATIONAL_ENVIRONMENT_EVIDENCE",),
        source_evidence=operational_classes,
        description="operational environment",
    )

    outputs["governance_record_coverage"] = ratio_output(
        "governance_record_coverage",
        present(*governance_record_classes),
        governance_record_classes,
        required_inputs=("GOVERNANCE_RECORDS",),
        source_evidence=governance_record_classes,
        description="governance record",
    )

    # --------------------------------------------------------------
    # Governance Activity Analysis
    # --------------------------------------------------------------
    activity_classes = ("orders", "executions", "trades", "deals", "positions")
    observed_activity = present(*activity_classes)

    if not observed_activity:
        for key in (
            "governed_activity_count",
            "order_activity",
            "execution_activity",
            "trade_activity",
            "deal_activity",
            "position_activity",
        ):
            outputs[key] = _unavailable(
                key,
                domain=domain,
                reason="No governed-activity evidence was supplied.",
                required_inputs=("GOVERNED_ACTIVITY_EVIDENCE",),
            )
    else:
        activity_counts = {
            "orders": len(context.get("orders")),
            "executions": len(context.get("executions")),
            "trades": len(context.get("trades")),
            "deals": len(context.get("deals")),
            "positions": len(context.get("positions")),
        }
        total_activity = sum(activity_counts.values())
        outputs["governed_activity_count"] = _computed(
            "governed_activity_count",
            total_activity,
            domain=domain,
            methodology="sum of explicit claim-scoped governed activity evidence objects",
            required_inputs=("ORDER_EXECUTION_TRADE_DEAL_POSITION",),
            source_evidence=activity_classes,
        )
        for key, evidence_key in (
            ("order_activity", "orders"),
            ("execution_activity", "executions"),
            ("trade_activity", "trades"),
            ("deal_activity", "deals"),
            ("position_activity", "positions"),
        ):
            count = activity_counts[evidence_key]
            outputs[key] = _computed(
                key,
                count,
                domain=domain,
                methodology=f"count of explicit {evidence_key} evidence objects",
                required_inputs=(evidence_key.upper(),),
                source_evidence=(evidence_key,),
            ) if count else _unavailable(
                key,
                domain=domain,
                reason=f"No explicit {evidence_key} evidence was supplied.",
                required_inputs=(evidence_key.upper(),),
            )

    outputs["activity_class_coverage"] = ratio_output(
        "activity_class_coverage",
        observed_activity,
        activity_classes,
        required_inputs=("GOVERNED_ACTIVITY_EVIDENCE",),
        source_evidence=activity_classes,
        description="governed activity",
    )

    # --------------------------------------------------------------
    # Governance Process Analysis
    # --------------------------------------------------------------
    approval_states = {"PENDING", "OPEN", "SUBMITTED", "UNDER_REVIEW", "IN_REVIEW"}
    completed_approval = {"APPROVED", "COMPLETED", "CLOSED"}
    rejected = {"REJECTED", "DENIED", "DECLINED", "FAILED"}
    outputs["approval_state"] = process_state(
        "approval_state", "approvals",
        active_states=approval_states,
        completed_states=completed_approval,
        rejected_states=rejected,
        required_input="APPROVAL_RECORDS",
    )
    outputs["review_state"] = process_state(
        "review_state", "reviews",
        active_states={"PENDING", "OPEN", "UNDER_REVIEW", "IN_REVIEW"},
        completed_states={"COMPLETED", "CLOSED", "APPROVED"},
        rejected_states=rejected,
        required_input="REVIEW_RECORDS",
    )
    outputs["decision_state"] = process_state(
        "decision_state", "decisions",
        active_states={"PENDING", "OPEN", "UNDER_REVIEW", "IN_REVIEW"},
        completed_states={"APPROVED", "COMPLETED", "CLOSED"},
        rejected_states=rejected,
        required_input="DECISION_RECORDS",
    )
    outputs["workflow_state"] = process_state(
        "workflow_state", "workflows",
        active_states={"PENDING", "OPEN", "ACTIVE", "IN_PROGRESS", "UNDER_REVIEW"},
        completed_states={"COMPLETED", "CLOSED"},
        rejected_states=rejected,
        required_input="WORKFLOW_RECORDS",
    )
    outputs["challenge_state"] = process_state(
        "challenge_state", "challenges",
        active_states={"OPEN", "OPENED", "ACTIVE", "PENDING", "UNDER_REVIEW"},
        completed_states={"RESOLVED", "CLOSED", "COMPLETED", "WITHDRAWN"},
        required_input="CHALLENGE_RECORDS",
    )
    outputs["dispute_state"] = process_state(
        "dispute_state", "disputes",
        active_states={"OPEN", "OPENED", "ACTIVE", "PENDING", "UNDER_REVIEW"},
        completed_states={"RESOLVED", "CLOSED", "COMPLETED", "WITHDRAWN"},
        required_input="DISPUTE_RECORDS",
    )

    # --------------------------------------------------------------
    # Governance Control Analysis
    # --------------------------------------------------------------
    observed_control = present("controls")
    control_coverage_classes = ("configurations", "authentication", "connections", "endpoints", "gateway", "sessions", "terminal")
    observed_control_evidence = present(*control_coverage_classes)
    outputs["control_coverage"] = ratio_output(
        "control_coverage",
        observed_control_evidence,
        control_coverage_classes,
        required_inputs=("CONTROL_EVIDENCE",),
        source_evidence=control_coverage_classes,
        description="control",
    )

    if len(observed_control_evidence) == 0:
        outputs["control_completeness"] = _unavailable(
            "control_completeness",
            domain=domain,
            reason="No explicit control-perimeter evidence was supplied.",
            required_inputs=("CONTROL_EVIDENCE",),
        )
    else:
        outputs["control_completeness"] = _computed(
            "control_completeness",
            "COMPLETE" if len(observed_control_evidence) == len(control_coverage_classes) else "PARTIAL",
            domain=domain,
            methodology="classification of declared control-evidence class coverage",
            required_inputs=("CONTROL_EVIDENCE",),
            source_evidence=control_coverage_classes,
        )

    if context.get("controls"):
        outputs["control_evidence_state"] = _computed(
            "control_evidence_state",
            "OBSERVED",
            domain=domain,
            methodology="explicit control records are present in claim-scoped evidence",
            required_inputs=("CONTROLS",),
            source_evidence=("controls",),
        )
    elif observed_control_evidence:
        outputs["control_evidence_state"] = _computed(
            "control_evidence_state",
            "PERIMETER_ONLY",
            domain=domain,
            methodology="control-relevant perimeter evidence is present without explicit control records",
            required_inputs=("CONTROL_PERIMETER_EVIDENCE",),
            source_evidence=control_coverage_classes,
        )
    else:
        outputs["control_evidence_state"] = _unavailable(
            "control_evidence_state",
            domain=domain,
            reason="No explicit control or control-perimeter evidence was supplied.",
            required_inputs=("CONTROL_EVIDENCE",),
        )

    policy_records = context.get("policies")
    if policy_records:
        policy_statuses = status_values(policy_records)
        outputs["policy_evidence_state"] = _computed(
            "policy_evidence_state",
            "MIXED" if len(set(policy_statuses)) > 1 else (policy_statuses[0] if policy_statuses else "OBSERVED"),
            domain=domain,
            methodology="explicit policy-record state where supplied; otherwise OBSERVED",
            required_inputs=("POLICY_RECORDS",),
            source_evidence=("policies",),
        )
    else:
        outputs["policy_evidence_state"] = _unavailable(
            "policy_evidence_state",
            domain=domain,
            reason="No explicit policy evidence was supplied.",
            required_inputs=("POLICY_RECORDS",),
        )

    audit_records = context.get("audit_events")
    if audit_records:
        outputs["audit_evidence_state"] = _computed(
            "audit_evidence_state",
            "OBSERVED",
            domain=domain,
            methodology="explicit audit-event evidence is present; provenance verification is reported separately",
            required_inputs=("AUDIT_EVENTS",),
            source_evidence=("audit_events",),
        )
    else:
        outputs["audit_evidence_state"] = _unavailable(
            "audit_evidence_state",
            domain=domain,
            reason="No audit-event evidence was supplied.",
            required_inputs=("AUDIT_EVENTS",),
        )

    # --------------------------------------------------------------
    # Governance Integrity / Consistency
    # --------------------------------------------------------------
    def explicit_status(*metadata_keys: str) -> str | None:
        metadata = dict(context.metadata)
        for key, value in (context.scope.metadata or {}).items():
            metadata.setdefault(key, value)
        for key in metadata_keys:
            value = metadata.get(key)
            if isinstance(value, Mapping):
                value = value.get("status") or value.get("state") or value.get("reconciliation_status")
            if value is not None and str(value).strip():
                return str(value).strip().upper().replace("-", "_")
        for container_key in ("reconciliation_context", "reconciliation", "governance_reconciliation"):
            container = metadata.get(container_key)
            if isinstance(container, Mapping):
                value = None
                for key in metadata_keys:
                    value = container.get(key)
                    if value is not None:
                        break
                if value is None:
                    value = container.get("status") or container.get("state") or container.get("reconciliation_status")
                if value is not None and str(value).strip():
                    return str(value).strip().upper().replace("-", "_")
        return None

    activity_consistency = explicit_status("activity_consistency", "activity_reconciliation_status")
    control_consistency = explicit_status("control_consistency", "control_reconciliation_status")
    governance_consistency = explicit_status("governance_evidence_consistency", "governance_reconciliation_status")
    reconciliation = explicit_status("reconciliation_status")

    def consistency_output(key: str, value: str | None, source_hint: tuple[str, ...]) -> AnalyticsOutput:
        if value is None:
            return _unavailable(
                key,
                domain=domain,
                reason="No explicit reconciliation/consistency state was supplied; DAS does not infer it from counts.",
                required_inputs=("RECONCILIATION_STATE",),
            )
        return _computed(
            key,
            value,
            domain=domain,
            methodology="explicit reconciliation/consistency state supplied by upstream canonical context",
            required_inputs=("RECONCILIATION_STATE",),
            source_evidence=source_hint,
        )

    outputs["activity_consistency"] = consistency_output("activity_consistency", activity_consistency, activity_classes)
    outputs["control_consistency"] = consistency_output("control_consistency", control_consistency, control_coverage_classes)
    outputs["governance_evidence_consistency"] = consistency_output("governance_evidence_consistency", governance_consistency or reconciliation, governance_record_classes)

    # Audit-source verification is only COMPUTED when source semantics are
    # explicitly declared/verified. DAS never infers source ownership from the
    # mere presence of an audit event.
    verified_count = 0
    unverified_count = 0
    for record in audit_records:
        explicit = _read(
            record,
            "source_semantics_verified",
            "source_verified",
            default=None,
        )
        if explicit is True:
            verified_count += 1
        elif explicit is False:
            unverified_count += 1
    if not audit_records:
        outputs["audit_source_verification_state"] = _unavailable(
            "audit_source_verification_state",
            domain=domain,
            reason="No audit-event evidence was supplied, so source verification is unavailable.",
            required_inputs=("AUDIT_EVENTS",),
        )
    elif verified_count:
        value = "VERIFIED" if unverified_count == 0 else "PARTIALLY_VERIFIED"
        outputs["audit_source_verification_state"] = _computed(
            "audit_source_verification_state",
            value,
            domain=domain,
            methodology="explicit audit source-semantics verification flags",
            required_inputs=("AUDIT_SOURCE_SEMANTICS",),
            source_evidence=("audit_events",),
        )
    else:
        outputs["audit_source_verification_state"] = _insufficient(
            "audit_source_verification_state",
            domain=domain,
            reason="Audit events are present, but no explicit source-semantics verification flag was supplied.",
            required_inputs=("AUDIT_SOURCE_SEMANTICS",),
            source_evidence=("audit_events",),
        )

    outputs["governance_reconciliation_state"] = consistency_output(
        "governance_reconciliation_state",
        reconciliation,
        governance_record_classes,
    )

    # --------------------------------------------------------------
    # Evidence-grounded Governance analytical profiles
    # --------------------------------------------------------------
    # These are intentionally structural. They describe what the evidence
    # universe contains and what coverage is actually computed; they never
    # convert activity volume into a governance-quality score.
    def profile_output(
        key: str,
        rows: Sequence[Mapping[str, Any]],
        *,
        label: str,
        description: str,
        visualization_kind: str,
        required_inputs: tuple[str, ...],
        source_evidence: tuple[str, ...],
    ) -> AnalyticsOutput:
        if not rows:
            return _unavailable(
                key,
                domain=domain,
                reason=f"No explicit observations were supplied for {description}.",
                required_inputs=required_inputs,
            )
        payload = {
            "observations": list(rows),
            "observation_count": len(rows),
        }
        return _computed(
            key,
            payload,
            domain=domain,
            methodology=(
                f"evidence-grounded {description} profile using only explicitly observed "
                "claim-scoped classes; absent classes are omitted rather than converted to zero"
            ),
            required_inputs=required_inputs,
            source_evidence=source_evidence,
            limitations=(
                "Profile describes observed evidence composition and does not imply "
                "control effectiveness, governance quality or verification."
            ),
            metadata={
                "label": label,
                "unit": "COUNT",
                "display_unit": "count",
                "visualization": {
                    "kind": visualization_kind,
                    "source_system": "DAS",
                    "label_field": "label",
                    "value_field": "value",
                },
            },
        )

    governance_profile_classes = (
        ("configurations", "Configurations"),
        ("authentication", "Authentication"),
        ("connections", "Connections"),
        ("endpoints", "Endpoints"),
        ("gateway", "Gateway"),
        ("sessions", "Sessions"),
        ("terminal", "Terminal"),
        ("orders", "Orders"),
        ("executions", "Executions"),
        ("trades", "Trades"),
        ("deals", "Deals"),
        ("positions", "Positions"),
    )
    governance_evidence_rows = [
        {
            "label": label,
            "value": len(context.get(collection_key)),
            "category": str(collection_key).upper(),
        }
        for collection_key, label in governance_profile_classes
        if context.get(collection_key)
    ]
    outputs["governance_evidence_composition"] = profile_output(
        "governance_evidence_composition",
        governance_evidence_rows,
        label="Governance Evidence Composition",
        description="Governance evidence composition",
        visualization_kind="CATEGORY_VALUE",
        required_inputs=tuple(key.upper() for key, _ in governance_profile_classes),
        source_evidence=tuple(row["category"].lower() for row in governance_evidence_rows),
    )

    control_profile_classes = (
        ("configurations", "Configurations"),
        ("authentication", "Authentication"),
        ("connections", "Connections"),
        ("endpoints", "Endpoints"),
        ("gateway", "Gateway"),
        ("sessions", "Sessions"),
        ("terminal", "Terminal"),
    )
    control_rows = [
        {
            "label": label,
            "value": len(context.get(collection_key)),
            "category": str(collection_key).upper(),
        }
        for collection_key, label in control_profile_classes
        if context.get(collection_key)
    ]
    outputs["governance_control_surface_profile"] = profile_output(
        "governance_control_surface_profile",
        control_rows,
        label="Governance Control Surface",
        description="control-surface evidence composition",
        visualization_kind="CATEGORY_VALUE",
        required_inputs=tuple(key.upper() for key, _ in control_profile_classes),
        source_evidence=tuple(row["category"].lower() for row in control_rows),
    )

    activity_rows = [
        {
            "label": label,
            "value": len(context.get(collection_key)),
            "category": str(collection_key).upper(),
        }
        for collection_key, label in (
            ("orders", "Orders"),
            ("executions", "Executions"),
            ("trades", "Trades"),
            ("deals", "Deals"),
            ("positions", "Positions"),
        )
        if context.get(collection_key)
    ]
    outputs["governance_activity_mix"] = profile_output(
        "governance_activity_mix",
        activity_rows,
        label="Governed Activity Mix",
        description="governed activity composition",
        visualization_kind="CATEGORY_VALUE",
        required_inputs=tuple(key.upper() for key, _ in (("orders", "Orders"), ("executions", "Executions"), ("trades", "Trades"), ("deals", "Deals"), ("positions", "Positions"))),
        source_evidence=tuple(row["category"].lower() for row in activity_rows),
    )

    coverage_rows: list[Mapping[str, Any]] = []
    for key, label in (
        ("evidence_class_coverage", "Evidence Class Coverage"),
        ("control_perimeter_coverage", "Control Perimeter Coverage"),
        ("access_authority_coverage", "Access Authority Coverage"),
        ("operational_environment_coverage", "Operational Environment Coverage"),
        ("governance_record_coverage", "Governance Record Coverage"),
        ("activity_class_coverage", "Activity Class Coverage"),
        ("control_coverage", "Control Coverage"),
    ):
        output = outputs.get(key)
        if output is None or output.state is not AnalyticsOutputState.COMPUTED:
            continue
        value = output.value
        if isinstance(value, bool):
            continue
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            continue
        coverage_rows.append({
            "label": label,
            "value": numeric_value,
            "metric": key,
        })

    if coverage_rows:
        outputs["governance_coverage_profile"] = _computed(
            "governance_coverage_profile",
            {
                "observations": coverage_rows,
                "observation_count": len(coverage_rows),
            },
            domain=domain,
            methodology=(
                "profile of already-computed Governance coverage ratios; each point "
                "is a direct presentation of an existing DAS output and unavailable "
                "coverage states are omitted"
            ),
            required_inputs=("GOVERNANCE_COVERAGE_OUTPUTS",),
            source_evidence=tuple(row["metric"] for row in coverage_rows),
            limitations=(
                "Coverage values describe evidence-class availability, not evidence "
                "quality, control effectiveness or verification success. Values are stored as 0..1 rates."
            ),
            metadata={
                "label": "Governance Coverage Profile",
                "unit": "RATE",
                "display_unit": "ratio",
                "visualization": {
                    "kind": "COVERAGE_SERIES",
                    "source_system": "DAS",
                    "label_field": "label",
                    "value_field": "value",
                },
            },
        )
    else:
        outputs["governance_coverage_profile"] = _unavailable(
            "governance_coverage_profile",
            domain=domain,
            reason="No computed Governance coverage ratios are available.",
            required_inputs=("GOVERNANCE_COVERAGE_OUTPUTS",),
        )

    return outputs


def transparency_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """Deterministic Transparency analytics from canonical claim-scoped inputs.

    Transparency is an evidence-visibility domain. It may project explicit account
    context and audit-stream composition, but it never invents provider facts or
    merges system-audit and substantive governance records into one semantic class.
    """
    evidence_records = tuple(context.get("evidence_record") or ())
    account_records = tuple(context.get("account") or ())
    registry_snapshots = tuple(context.get("registry_snapshot") or ())
    metadata = context.metadata or {}

    audit_events = tuple(context.get("audit_events") or ())
    governance_audit_events = tuple(context.get("governance_audit_events") or ())
    if not audit_events:
        governance_history = metadata.get("governance_history")
        if isinstance(governance_history, Mapping):
            governance_audit_events = tuple(
                governance_history.get("audit_timeline") or governance_audit_events or ()
            )

    requirement_types = tuple(
        dict.fromkeys(
            str(value).strip().lower()
            for value in (
                metadata.get("transparency_requirement_types")
                or metadata.get("required_evidence_types")
                or ()
            )
            if str(value).strip()
        )
    )

    outputs: dict[str, AnalyticsOutput] = {}
    profile_visualization = {"kind": "CATEGORY_VALUE", "label_field": "label", "value_field": "value", "unit": "COUNT", "display_unit": "count"}
    coverage_visualization = {"kind": "COVERAGE_SERIES", "label_field": "label", "value_field": "value", "unit": "RATE", "display_unit": "%"}

    if evidence_records:
        outputs["evidence_availability"] = _computed(
            "evidence_availability",
            len(evidence_records),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="count of claim-scoped semantic evidence_record projections backed one-for-one by durable Evidence Registry records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"unit": "COUNT", "display_unit": "count"},
        )
    else:
        outputs["evidence_availability"] = _unavailable(
            "evidence_availability",
            domain="TRANSPARENCY_ANALYTICS",
            reason="No claim-scoped Evidence Registry records were supplied to the Transparency analytics boundary.",
            required_inputs=("EVIDENCE_RECORD",),
        )

    if requirement_types:
        observed_classes: set[str] = set()
        if evidence_records:
            observed_classes.add("evidence_record")
        if registry_snapshots:
            observed_classes.add("registry_snapshot")
        covered = sum(1 for required in requirement_types if required in observed_classes)
        outputs["disclosure_completeness"] = _computed(
            "disclosure_completeness",
            covered / len(requirement_types),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="required Transparency evidence-boundary classes observed in canonical claim-scoped materialization",
            required_inputs=tuple(str(item).upper() for item in requirement_types),
            source_evidence=("evidence_record", "registry_snapshot"),
            metadata={"unit": "RATE", "display_unit": "%"},
        )
    else:
        outputs["disclosure_completeness"] = _unavailable(
            "disclosure_completeness",
            domain="TRANSPARENCY_ANALYTICS",
            reason="Canonical Transparency evidence-boundary requirements were not supplied.",
            required_inputs=("TRANSPARENCY_REQUIREMENTS",),
        )

    canonical_enumerated = bool(metadata.get("canonical_audit_events_enumerated"))
    governance_enumerated = bool(metadata.get("governance_audit_events_enumerated"))
    enumerated_streams = int(canonical_enumerated) + int(governance_enumerated)
    expected_streams = 2
    if canonical_enumerated or governance_enumerated:
        outputs["audit_coverage"] = _computed(
            "audit_coverage",
            enumerated_streams / expected_streams,
            domain="TRANSPARENCY_ANALYTICS",
            methodology="availability coverage of the canonical UCS audit ledger and the claim Governance oversight audit stream; event counts are kept separate",
            required_inputs=("UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
            source_evidence=("audit_events", "governance_audit_events"),
            metadata={"unit": "RATE", "display_unit": "%"},
        )
    else:
        outputs["audit_coverage"] = _unavailable(
            "audit_coverage",
            domain="TRANSPARENCY_ANALYTICS",
            reason="Neither canonical UCS audit-ledger enumeration nor Governance oversight enumeration was supplied.",
            required_inputs=("UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
        )

    if evidence_records:
        def has_lineage(record: Any) -> bool:
            canonical_id = _read(record, "canonical_evidence_id", "registry_evidence_id", "evidence_id")
            sync_batch = _read(record, "synchronization_batch")
            sync_session = _read(record, "synchronization_session")
            registered_at = _read(record, "registered_at")
            return bool(canonical_id and (sync_batch or sync_session or registered_at))

        def has_provenance(record: Any) -> bool:
            return _read(record, "provenance", "provenance_id", "source_id", default=None) is not None or bool(_read(record, "provider", default=None))

        traceable_count = sum(1 for record in evidence_records if has_lineage(record))
        provenance_count = sum(1 for record in evidence_records if has_provenance(record))
        sync_count = sum(1 for record in evidence_records if _read(record, "synchronization_batch", "synchronization_session", default=None) is not None)
        registered_count = sum(1 for record in evidence_records if _read(record, "registered_at", default=None) is not None)

        outputs["traceability"] = _computed(
            "traceability", traceable_count / len(evidence_records),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="evidence_record projections carrying canonical identity plus explicit Registry registration/lineage fields",
            required_inputs=("EVIDENCE_RECORD_LINEAGE",),
            source_evidence=("evidence_record",),
            metadata={"unit": "RATE", "display_unit": "%"},
        )
        outputs["provenance_coverage"] = _computed(
            "provenance_coverage", provenance_count / len(evidence_records),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="claim-scoped evidence records carrying explicit provenance/provider attribution",
            required_inputs=("EVIDENCE_RECORD_PROVENANCE",),
            source_evidence=("evidence_record",),
            metadata={"unit": "RATE", "display_unit": "%"},
        )

        excluded_total = sum(len(values) for values in (context.get("excluded_evidence_by_type") or {}).values())
        mapped_evidence_count = metadata.get("mapped_evidence_count")
        try:
            mapped_evidence_count = int(mapped_evidence_count)
        except (TypeError, ValueError):
            mapped_evidence_count = len(evidence_records) + excluded_total
        mapped_evidence_count = max(mapped_evidence_count, len(evidence_records) + excluded_total)
        outputs["excluded_evidence_rate"] = _computed(
            "excluded_evidence_rate",
            excluded_total / mapped_evidence_count if mapped_evidence_count else 0.0,
            domain="TRANSPARENCY_ANALYTICS",
            methodology="claim-scoped excluded evidence divided by the mapped evidence universe retained by eligibility",
            required_inputs=("EVIDENCE_RECORD", "EXCLUDED_EVIDENCE"),
            source_evidence=("evidence_record",),
            metadata={"unit": "RATE", "display_unit": "%"},
        )
        outputs["evidence_record_coverage"] = _computed(
            "evidence_record_coverage",
            len(evidence_records) / mapped_evidence_count if mapped_evidence_count else 0.0,
            domain="TRANSPARENCY_ANALYTICS",
            methodology="eligible claim-scoped evidence records divided by mapped evidence records",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"unit": "RATE", "display_unit": "%"},
        )

        # Elite Transparency profile: separate the principal lineage dimensions so
        # reviewers can see exactly which part of the evidence chain is observable.
        outputs["transparency_traceability_profile"] = _computed(
            "transparency_traceability_profile",
            (
                {"label": "Canonical identity", "value": 1.0 * sum(1 for r in evidence_records if _read(r, "canonical_evidence_id", "registry_evidence_id", "evidence_id", default=None) is not None) / len(evidence_records)},
                {"label": "Registration timestamp", "value": registered_count / len(evidence_records)},
                {"label": "Synchronization lineage", "value": sync_count / len(evidence_records)},
                {"label": "Provenance attribution", "value": provenance_count / len(evidence_records)},
            ),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="bounded coverage of explicit evidence identity, registration, synchronization and provenance attributes",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"unit": "RATE", "display_unit": "%", "visualization": coverage_visualization},
        )

        by_type: dict[str, int] = {}
        for record in evidence_records:
            label = str(_read(record, "registry_evidence_type", "evidence_type", default="UNKNOWN") or "UNKNOWN").replace("_", " ").title()
            by_type[label] = by_type.get(label, 0) + 1
        outputs["transparency_evidence_composition_profile"] = _computed(
            "transparency_evidence_composition_profile",
            tuple({"label": label, "value": count} for label, count in sorted(by_type.items(), key=lambda item: (-item[1], item[0]))),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="claim-scoped Registry evidence records grouped by their explicit canonical evidence type",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"unit": "COUNT", "display_unit": "count", "visualization": profile_visualization},
        )
    else:
        for key, reason, inputs in (
            ("traceability", "No claim-scoped evidence records were supplied for lineage assessment.", ("EVIDENCE_RECORD",)),
            ("provenance_coverage", "No claim-scoped evidence records were supplied for provenance assessment.", ("EVIDENCE_RECORD_PROVENANCE",)),
            ("excluded_evidence_rate", "No claim-scoped evidence records were supplied for exclusion-rate assessment.", ("EVIDENCE_RECORD", "EXCLUDED_EVIDENCE")),
            ("evidence_record_coverage", "No claim-scoped evidence records were supplied for coverage assessment.", ("EVIDENCE_RECORD",)),
        ):
            outputs[key] = _unavailable(key, domain="TRANSPARENCY_ANALYTICS", reason=reason, required_inputs=inputs)

    # Audit source composition is state-aware: an unenumerated source is not
    # represented as an artificial zero. Only streams explicitly materialized at
    # the Claim Operations boundary enter the chart.
    audit_source_points: list[dict[str, Any]] = []
    if canonical_enumerated:
        audit_source_points.append(
            {"label": "UCS Audit Ledger", "value": len(audit_events)}
        )
    if governance_enumerated:
        audit_source_points.append(
            {"label": "Governance Oversight", "value": len(governance_audit_events)}
        )

    if audit_source_points:
        outputs["transparency_audit_source_profile"] = _computed(
            "transparency_audit_source_profile",
            tuple(audit_source_points),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="separate count profile for explicitly enumerated canonical UCS audit-ledger and Governance oversight streams; unenumerated streams are not converted to zero",
            required_inputs=("UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
            source_evidence=("audit_events", "governance_audit_events"),
            metadata={
                "unit": "COUNT",
                "display_unit": "count",
                "visualization": profile_visualization,
                "enumerated_streams": enumerated_streams,
                "expected_streams": expected_streams,
            },
        )

        outputs["transparency_audit_event_count"] = _computed(
            "transparency_audit_event_count",
            len(audit_events) + len(governance_audit_events),
            domain="TRANSPARENCY_ANALYTICS",
            methodology="count of explicitly enumerated claim-scoped audit events across the two supported audit streams without substituting workspace-wide events",
            required_inputs=("UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
            source_evidence=("audit_events", "governance_audit_events"),
            metadata={
                "unit": "COUNT",
                "display_unit": "count",
                "enumerated_streams": enumerated_streams,
                "expected_streams": expected_streams,
            },
        )
    else:
        outputs["transparency_audit_source_profile"] = _unavailable(
            "transparency_audit_source_profile",
            domain="TRANSPARENCY_ANALYTICS",
            reason="Neither canonical UCS audit-ledger nor Governance oversight audit events were explicitly enumerated for this claim version.",
            required_inputs=("UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
        )
        outputs["transparency_audit_event_count"] = _unavailable(
            "transparency_audit_event_count",
            domain="TRANSPARENCY_ANALYTICS",
            reason="Audit events were not explicitly enumerated for this claim version.",
            required_inputs=("UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
        )

    # Explicit account context is valid in Transparency because ACCOUNT evidence is
    # part of the claim-scoped evidence universe. Reuse the canonical Identity
    # account projection helpers so the frontend receives the same institutional
    # account-context schema instead of a Transparency-specific ad-hoc shape.
    if account_records:
        account_rows = _identity_account_context_projection(account_records, context)
        account_rows = _identity_enrich_account_rows_from_claim_evidence(context, account_rows)
        account_identifiers: list[str] = []
        for row in account_rows:
            identifiers = tuple(row.get("account_id_values") or ()) or tuple(row.get("account_name_values") or ())
            if identifiers:
                account_identifiers.append(str(identifiers[0]))
        account_identifiers = list(dict.fromkeys(account_identifiers))

        explicit_scope_values: list[str] = []
        for row in account_rows:
            for value in tuple(row.get("account_scope_values") or ()) + tuple(row.get("environment_values") or ()):
                if value and value not in explicit_scope_values:
                    explicit_scope_values.append(str(value))

        account_state_observations = _account_state_observations(account_rows)
        context_inventory = _identity_context_inventory(context, account_records, account_rows)
        operating_state_values = sorted(
            {
                str(value)
                for row in account_rows
                for value in (row.get("operating_state_values") or ())
                if value
            },
            key=str.casefold,
        )
        environment_values = sorted(
            {
                str(value)
                for row in account_rows
                for value in (row.get("environment_values") or ())
                if value
            },
            key=str.casefold,
        )
        currency_values = sorted(
            {
                str(value).upper()
                for row in account_rows
                for value in (row.get("currency_values") or ())
                if value
            },
            key=str.casefold,
        )

        outputs["accounts"] = _computed(
            "accounts",
            tuple(account_identifiers),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers/names consolidated from claim-scoped ACCOUNT evidence",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        ) if account_identifiers else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account identity evidence supplied.",
            required_inputs=("ACCOUNT",),
        )
        outputs["account_scope"] = _computed(
            "account_scope",
            tuple(explicit_scope_values),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account scope/environment attributes only",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        ) if explicit_scope_values else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account scope or environment attribute supplied.",
            required_inputs=("ACCOUNT",),
        )
        outputs["account_operating_state"] = _computed(
            "account_operating_state",
            account_state_observations,
            domain="ACCOUNT_CONTEXT",
            methodology="account-scoped operating state from explicit ACCOUNT identity plus explicit operating-state/environment attributes",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
            limitations=("Operating state is not inferred from provider identity, connectivity, or account type.",),
        ) if account_state_observations else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason="No identifiable account was paired with an explicit operating state or environment.",
            required_inputs=("ACCOUNT",),
        )
        outputs["account_context"] = _computed(
            "account_context",
            context_inventory,
            domain="ACCOUNT_CONTEXT",
            methodology="claim-scoped Transparency account context inventory built from explicit ACCOUNT fields and explicit provider attribution",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("account", "claim_scoped_evidence"),
            limitations=("Account identity, environment, provider, platform, operating state and currency are surfaced only when explicitly represented. No relationship is inferred.",),
        )
        completeness_dimensions = (
            bool(environment_values),
            bool(operating_state_values),
            bool(currency_values),
        )
        outputs["account_context_completeness"] = _computed(
            "account_context_completeness",
            sum(completeness_dimensions) / len(completeness_dimensions),
            domain="ACCOUNT_CONTEXT",
            methodology="coverage of explicit account environment, operating-state and currency dimensions",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
            metadata={"unit": "RATE", "display_unit": "%", "visualization": coverage_visualization},
        )
    else:
        for key in ("accounts", "account_scope", "account_operating_state", "account_context", "account_context_completeness"):
            outputs[key] = _unavailable(
                key,
                domain="ACCOUNT_CONTEXT",
                reason="No claim-scoped ACCOUNT observations were supplied.",
                required_inputs=("ACCOUNT",),
            )

    graph_nodes = [
        {"id": "registry", "label": "Registry Snapshot", "type": "REGISTRY"},
        {"id": "evidence", "label": "Evidence Records", "type": "EVIDENCE"},
        {"id": "audit", "label": "UCS Audit Ledger", "type": "AUDIT"},
        {"id": "governance", "label": "Governance Oversight", "type": "GOVERNANCE"},
        {"id": "verification", "label": "Verification Artifact", "type": "VERIFICATION"},
    ]
    graph_edges: list[dict[str, Any]] = []
    if registry_snapshots and evidence_records:
        graph_edges.append({"source": "registry", "target": "evidence", "label": "projects", "relationship": "registry_contains_evidence"})
    if audit_events and evidence_records:
        graph_edges.append({"source": "audit", "target": "evidence", "label": "records lifecycle", "relationship": "audit_records_evidence"})
    if governance_audit_events:
        graph_edges.append({"source": "governance", "target": "audit", "label": "oversight events", "relationship": "governance_oversees_audit"})
    if registry_snapshots and audit_events:
        graph_edges.append({"source": "registry", "target": "audit", "label": "registry boundary", "relationship": "registry_audit_boundary"})
    if context.get("verification_artifact") or context.get("verification_result"):
        graph_edges.append({"source": "verification", "target": "evidence", "label": "verifies claim evidence", "relationship": "verification_evidence"})
    if evidence_records or audit_events or governance_audit_events or registry_snapshots:
        outputs["transparency_visibility_graph"] = _computed(
            "transparency_visibility_graph",
            {"nodes": graph_nodes, "edges": graph_edges},
            domain="TRANSPARENCY_ANALYTICS",
            methodology="explicit relationship map across Registry boundary, evidence visibility, audit streams, governance oversight and verification artifacts",
            required_inputs=("EVIDENCE_RECORD", "REGISTRY_SNAPSHOT", "UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT"),
            source_evidence=("evidence_record", "registry_snapshot", "audit_events", "governance_audit_events"),
            metadata={"unit": "GRAPH", "visualization": {"kind": "RELATIONSHIP_GRAPH"}},
        )
    else:
        outputs["transparency_visibility_graph"] = _unavailable(
            "transparency_visibility_graph", domain="TRANSPARENCY_ANALYTICS", reason="No Transparency evidence, Registry, audit or governance inputs were supplied.", required_inputs=("EVIDENCE_RECORD", "REGISTRY_SNAPSHOT", "UCS_AUDIT_LEDGER", "GOVERNANCE_OVERSIGHT")
        )

    return outputs


def integrity_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """Compute claim-scoped Integrity analytics from canonical evidence facts.

    The Integrity Monitor is the upstream observation owner. DAS only interprets
    its structured scan plus Registry-derived evidence/provenance/hash projections.
    No scan, alert or authenticity conclusion is synthesized in the analytics layer.
    """
    domain = "INTEGRITY_ANALYTICS"
    evidence_records = tuple(context.get("evidence_record") or ())
    provenance_records = tuple(context.get("provenance") or ())
    hash_records = tuple(context.get("hash") or ())
    scans = tuple(context.get("integrity_scan") or ())
    scan = scans[0] if scans else None

    total = len(evidence_records)

    def identity_set(values: Iterable[Any]) -> set[str]:
        identities: set[str] = set()
        for obj in values:
            value = _read(
                obj,
                "canonical_evidence_id",
                "registry_evidence_id",
                "evidence_id",
                "id",
            )
            if value is None:
                continue
            token = str(value).strip()
            if token.startswith("evidence-record:"):
                token = token.split(":", 1)[1]
            elif token.startswith("provenance:") or token.startswith("hash:"):
                token = token.split(":", 1)[1]
            if token:
                identities.add(token)
        return identities

    evidence_ids = identity_set(evidence_records)
    provenance_ids = identity_set(provenance_records)
    hash_ids = identity_set(hash_records)
    provenance_aligned_count = len(evidence_ids & provenance_ids)
    hash_aligned_count = len(evidence_ids & hash_ids)
    both_count = len(evidence_ids & provenance_ids & hash_ids)

    def rate(key: str, value: float | None, *, inputs: tuple[str, ...], sources: tuple[str, ...], methodology: str, basis: Mapping[str, Any]) -> AnalyticsOutput:
        if value is None:
            return _unavailable(
                key,
                domain=domain,
                reason="The canonical Integrity evidence population is empty or the required control cannot be evaluated.",
                required_inputs=inputs,
            )
        return _computed(
            key,
            max(0.0, min(1.0, float(value))),
            domain=domain,
            methodology=methodology,
            required_inputs=inputs,
            source_evidence=sources,
            metadata={"unit": "RATE", "display_unit": "%", "basis": dict(basis)},
        )

    def count(key: str, value: int | None, *, inputs: tuple[str, ...], sources: tuple[str, ...], methodology: str, basis: Mapping[str, Any]) -> AnalyticsOutput:
        if value is None:
            return _unavailable(
                key,
                domain=domain,
                reason="The canonical Integrity Monitor output is not available for this claim version.",
                required_inputs=inputs,
            )
        return _computed(
            key,
            max(0, int(value)),
            domain=domain,
            methodology=methodology,
            required_inputs=inputs,
            source_evidence=sources,
            metadata={"unit": "COUNT", "display_unit": "count", "basis": dict(basis)},
        )

    outputs: dict[str, AnalyticsOutput] = {}

    outputs["evidence_record_count"] = (
        _computed(
            "evidence_record_count",
            total,
            domain=domain,
            methodology="claim-scoped durable Registry records projected one-for-one",
            required_inputs=("EVIDENCE_RECORD",),
            source_evidence=("evidence_record",),
            metadata={"unit": "COUNT", "display_unit": "count"},
        )
        if total
        else _unavailable(
            "evidence_record_count",
            domain=domain,
            reason="No claim-scoped Registry evidence records were supplied.",
            required_inputs=("EVIDENCE_RECORD",),
        )
    )

    outputs["provenance_coverage"] = rate(
        "provenance_coverage",
        provenance_aligned_count / total if total else None,
        inputs=("EVIDENCE_RECORD", "PROVENANCE"),
        sources=("evidence_record", "provenance"),
        methodology="canonical evidence identities with aligned Registry provenance / claim-scoped evidence identities",
        basis={"aligned_provenance_count": provenance_aligned_count, "evidence_record_count": total},
    )

    outputs["hash_coverage"] = rate(
        "hash_coverage",
        hash_aligned_count / total if total else None,
        inputs=("EVIDENCE_RECORD", "HASH"),
        sources=("evidence_record", "hash"),
        methodology="canonical evidence identities with aligned explicit evidence hashes / claim-scoped evidence identities",
        basis={"aligned_hash_count": hash_aligned_count, "evidence_record_count": total},
    )

    outputs["evidence_integrity_coverage"] = rate(
        "evidence_integrity_coverage",
        both_count / total if total else None,
        inputs=("EVIDENCE_RECORD", "PROVENANCE", "HASH"),
        sources=("evidence_record", "provenance", "hash"),
        methodology="canonical evidence identities with both aligned provenance and hash facts / claim-scoped evidence identities",
        basis={"aligned_both_count": both_count, "evidence_record_count": total},
    )

    scan_status = str(_read(scan, "status", default="UNKNOWN") or "UNKNOWN").strip().upper() if scan else None
    checks = _read(scan, "checks", default={}) or {}
    alert_counts = _read(scan, "alert_counts", default={}) or {}
    alerts = tuple(_read(scan, "alerts", default=()) or ()) if scan else ()

    # Account & Operating Environment is a reusable contextual DAS surface.
    # Integrity does not acquire or require ACCOUNT evidence as a separate Plane-A
    # obligation, but when explicit ACCOUNT evidence is present in the bounded
    # claim-scoped Registry universe we expose the same canonical account-context
    # schema used by Identity/Transparency rather than reporting a false
    # "STATE NOT MATERIALIZED" condition.
    account_records = tuple(context.get("account") or ())
    if account_records:
        account_rows = _identity_account_context_projection(account_records, context)
        account_rows = _identity_enrich_account_rows_from_claim_evidence(context, account_rows)

        account_identifiers: list[str] = []
        for row in account_rows:
            identifiers = tuple(row.get("account_id_values") or ()) or tuple(
                row.get("account_name_values") or ()
            )
            if identifiers:
                account_identifiers.append(str(identifiers[0]))
        account_identifiers = list(dict.fromkeys(account_identifiers))

        explicit_scope_values: list[str] = []
        for row in account_rows:
            for value in tuple(row.get("account_scope_values") or ()) + tuple(
                row.get("environment_values") or ()
            ):
                if value and str(value) not in explicit_scope_values:
                    explicit_scope_values.append(str(value))

        account_state_observations = _account_state_observations(account_rows)
        context_inventory = _identity_context_inventory(
            context, account_records, account_rows
        )
        environment_values = sorted(
            {
                str(value)
                for row in account_rows
                for value in (row.get("environment_values") or ())
                if value
            },
            key=str.casefold,
        )
        operating_state_values = sorted(
            {
                str(value)
                for row in account_rows
                for value in (row.get("operating_state_values") or ())
                if value
            },
            key=str.casefold,
        )
        currency_values = sorted(
            {
                str(value).upper()
                for row in account_rows
                for value in (row.get("currency_values") or ())
                if value
            },
            key=str.casefold,
        )

        outputs["accounts"] = (
            _computed(
                "accounts",
                tuple(account_identifiers),
                domain="ACCOUNT_CONTEXT",
                methodology="explicit account identifiers/names consolidated from claim-scoped ACCOUNT evidence",
                required_inputs=("ACCOUNT",),
                source_evidence=("account",),
            )
            if account_identifiers
            else _unavailable(
                "accounts",
                domain="ACCOUNT_CONTEXT",
                reason="No explicit account identity evidence supplied.",
                required_inputs=("ACCOUNT",),
            )
        )
        outputs["account_scope"] = (
            _computed(
                "account_scope",
                tuple(explicit_scope_values),
                domain="ACCOUNT_CONTEXT",
                methodology="explicit account scope/environment attributes only",
                required_inputs=("ACCOUNT",),
                source_evidence=("account",),
            )
            if explicit_scope_values
            else _unavailable(
                "account_scope",
                domain="ACCOUNT_CONTEXT",
                reason="No explicit account scope, account type, environment, or account_environment attribute supplied.",
                required_inputs=("ACCOUNT",),
            )
        )
        outputs["account_operating_state"] = (
            _computed(
                "account_operating_state",
                account_state_observations,
                domain="ACCOUNT_CONTEXT",
                methodology="account-scoped operating state from explicit account identity plus explicitly account-linked operating-state or environment attributes",
                required_inputs=("ACCOUNT",),
                source_evidence=tuple(
                    sorted(
                        {
                            source
                            for row in account_state_observations
                            for source in (row.get("source_evidence") or ("account",))
                        }
                    )
                ) or ("account",),
                limitations=(
                    "Operating state is not inferred from provider identity, connectivity, or account type.",
                ),
            )
            if account_state_observations
            else _unavailable(
                "account_operating_state",
                domain="ACCOUNT_CONTEXT",
                reason="No identifiable account was paired with an explicit operating state or environment.",
                required_inputs=("ACCOUNT",),
            )
        )
        outputs["account_context"] = _computed(
            "account_context",
            context_inventory,
            domain="ACCOUNT_CONTEXT",
            methodology="claim-scoped Integrity account context inventory built from explicit ACCOUNT fields and explicit provider attribution",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("account", "claim_scoped_evidence"),
            limitations=(
                "Account identity, environment, provider, platform, operating state and currency are surfaced only when explicitly represented. No relationship is inferred.",
            ),
        )
        completeness_dimensions = (
            bool(environment_values),
            bool(operating_state_values),
            bool(currency_values),
        )
        outputs["account_context_completeness"] = _computed(
            "account_context_completeness",
            sum(completeness_dimensions) / len(completeness_dimensions),
            domain="ACCOUNT_CONTEXT",
            methodology="coverage of explicit account environment, operating-state and currency dimensions",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
            metadata={
                "unit": "RATE",
                "display_unit": "%",
                "visualization": {"kind": "COVERAGE_SERIES"},
            },
        )
    else:
        for key in (
            "accounts",
            "account_scope",
            "account_operating_state",
            "account_context",
            "account_context_completeness",
        ):
            outputs[key] = _unavailable(
                key,
                domain="ACCOUNT_CONTEXT",
                reason="No claim-scoped ACCOUNT observations were supplied.",
                required_inputs=("ACCOUNT",),
            )

    if scan is None:
        outputs["integrity_scan_status"] = _unavailable(
            "integrity_scan_status",
            domain=domain,
            reason="Canonical claim integrity monitoring has not produced a scan for this claim version.",
            required_inputs=("INTEGRITY_SCAN",),
        )
    else:
        outputs["integrity_scan_status"] = _computed(
            "integrity_scan_status",
            scan_status or "UNKNOWN",
            domain=domain,
            methodology="direct status emitted by the claim-scoped Integrity Monitor",
            required_inputs=("INTEGRITY_SCAN",),
            source_evidence=("integrity_scan",),
            limitations=(
                "VALID means no alert was emitted by the currently implemented claim-scoped Integrity Monitor controls; it is not a universal authenticity finding.",
                "The scan does not independently rehash raw payloads, reconstruct post-lock database mutation history, perform provider server-side reconciliation, or replace the canonical Evidence Graph/Reconciliation subsystem.",
            ),
            metadata={
                "unit": "STATUS",
                "display_unit": "status",
                "coverage_profile": dict(_read(scan, "coverage_profile", default={}) or {}),
            },
        )

    outputs["integrity_alerts"] = count(
        "integrity_alerts",
        int(alert_counts.get("total", 0)) if scan is not None else None,
        inputs=("INTEGRITY_SCAN",),
        sources=("integrity_scan",),
        methodology="alert count emitted by the canonical claim-scoped Integrity Monitor",
        basis={"scan_status": scan_status},
    )
    outputs["integrity_high_severity_alerts"] = count(
        "integrity_high_severity_alerts",
        (
            int(alert_counts.get("high", 0))
            + int(alert_counts.get("critical", 0))
            + int(alert_counts.get("fatal", 0))
        ) if scan is not None else None,
        inputs=("INTEGRITY_SCAN",),
        sources=("integrity_scan",),
        methodology="HIGH + CRITICAL + FATAL alerts emitted by the canonical claim-scoped Integrity Monitor",
        basis={"scan_status": scan_status},
    )
    outputs["integrity_critical_alerts"] = count(
        "integrity_critical_alerts",
        int(alert_counts.get("critical", 0)) + int(alert_counts.get("fatal", 0)) if scan is not None else None,
        inputs=("INTEGRITY_SCAN",),
        sources=("integrity_scan",),
        methodology="CRITICAL + FATAL alerts emitted by the canonical claim-scoped Integrity Monitor",
        basis={"scan_status": scan_status},
    )
    outputs["integrity_warning_alerts"] = count(
        "integrity_warning_alerts",
        int(alert_counts.get("warning", 0)) if scan is not None else None,
        inputs=("INTEGRITY_SCAN",),
        sources=("integrity_scan",),
        methodology="WARNING alerts emitted by the canonical claim-scoped Integrity Monitor",
        basis={"scan_status": scan_status},
    )

    outputs["integrity_control_coverage"] = rate(
        "integrity_control_coverage",
        (
            sum(
                float(checks.get(key, 0.0) or 0.0)
                for key in (
                    "evidence_identity_coverage",
                    "provenance_coverage",
                    "hash_coverage",
                    "source_attribution_coverage",
                )
            ) / 4.0
            if scan is not None else None
        ),
        inputs=("EVIDENCE_RECORD", "PROVENANCE", "HASH", "INTEGRITY_SCAN"),
        sources=("evidence_record", "provenance", "hash", "integrity_scan"),
        methodology="equal-weight mean of explicit identity, provenance, hash and source-attribution coverage controls",
        basis={"controls": ("identity", "provenance", "hash", "source_attribution")},
    )
    outputs["provenance_hash_alignment_coverage"] = rate(
        "provenance_hash_alignment_coverage",
        both_count / total if total else None,
        inputs=("EVIDENCE_RECORD", "PROVENANCE", "HASH"),
        sources=("evidence_record", "provenance", "hash"),
        methodology="evidence identities simultaneously resolved to both provenance and hash projections",
        basis={"aligned_both_count": both_count, "evidence_record_count": total},
    )
    outputs["source_attribution_coverage"] = rate(
        "source_attribution_coverage",
        float(checks.get("source_attribution_coverage")) if scan is not None and checks.get("source_attribution_coverage") is not None else None,
        inputs=("EVIDENCE_RECORD", "INTEGRITY_SCAN"),
        sources=("evidence_record", "integrity_scan"),
        methodology="evidence records exposing explicit source/provider attribution in the canonical integrity projection",
        basis={"source_attribution_coverage": checks.get("source_attribution_coverage")},
    )

    for key, scan_key, label in (
        ("orphan_provenance_count", "orphan_provenance_count", "provenance objects without a matching evidence identity"),
        ("orphan_hash_count", "orphan_hash_count", "hash objects without a matching evidence identity"),
        ("duplicate_evidence_identifier_count", "duplicate_evidence_identifier_count", "repeated canonical evidence identifiers"),
        ("hash_reuse_across_identity_count", "reused_hash_value_count", "hash values associated with multiple evidence identities"),
    ):
        outputs[key] = count(
            key,
            int(checks.get(scan_key, 0) or 0) if scan is not None else None,
            inputs=("INTEGRITY_SCAN",),
            sources=("integrity_scan",),
            methodology=f"canonical Integrity Monitor count of {label}",
            basis={"scan_check": scan_key},
        )

    if scan is not None and total:
        impacted_ids: set[str] = set()
        for alert in alerts:
            for evidence_id in tuple(_read(alert, "evidence_ids", default=()) or ()):
                token = str(evidence_id).strip()
                if token:
                    impacted_ids.add(token)
        clear_ratio = max(0.0, min(1.0, (total - len(impacted_ids & evidence_ids)) / total))
        outputs["integrity_clear_record_coverage"] = rate(
            "integrity_clear_record_coverage",
            clear_ratio,
            inputs=("EVIDENCE_RECORD", "INTEGRITY_SCAN"),
            sources=("evidence_record", "integrity_scan"),
            methodology="claim-scoped evidence identities not implicated by a canonical Integrity Monitor alert",
            basis={"impacted_evidence_id_count": len(impacted_ids & evidence_ids), "evidence_record_count": total},
        )
    else:
        outputs["integrity_clear_record_coverage"] = _unavailable(
            "integrity_clear_record_coverage",
            domain=domain,
            reason="A populated evidence set and canonical Integrity Monitor result are required to calculate alert-free record coverage.",
            required_inputs=("EVIDENCE_RECORD", "INTEGRITY_SCAN"),
        )

    if scan is not None:
        severity_points = [
            {"label": "Warning", "value": int(alert_counts.get("warning", 0) or 0)},
            {"label": "High", "value": int(alert_counts.get("high", 0) or 0)},
            {"label": "Critical", "value": int(alert_counts.get("critical", 0) or 0)},
            {"label": "Fatal", "value": int(alert_counts.get("fatal", 0) or 0)},
        ]
        outputs["integrity_alert_severity_profile"] = _computed(
            "integrity_alert_severity_profile",
            severity_points,
            domain=domain,
            methodology="severity composition emitted by the canonical claim-scoped Integrity Monitor",
            required_inputs=("INTEGRITY_SCAN",),
            source_evidence=("integrity_scan",),
            metadata={
                "unit": "COUNT",
                "display_unit": "count",
                "visualization": {"kind": "COMPOSITION"},
            },
        )

        nodes = [
            {
                "id": "registry",
                "type": "EVIDENCE_REGISTRY",
                "label": "Canonical Evidence Registry",
                "details": {"evidence_records": total},
            },
            {
                "id": "provenance",
                "type": "INTEGRITY_CONTROL",
                "label": "Provenance Control",
                "details": {"coverage": checks.get("provenance_coverage")},
            },
            {
                "id": "hash",
                "type": "INTEGRITY_CONTROL",
                "label": "Hash Control",
                "details": {"coverage": checks.get("hash_coverage")},
            },
            {
                "id": "scan",
                "type": "INTEGRITY_MONITOR",
                "label": "Claim Integrity Monitor",
                "details": {"status": scan_status, "scan_id": _read(scan, "scan_id")},
            },
            {
                "id": "alerts",
                "type": "INTEGRITY_FINDINGS",
                "label": "Integrity Findings",
                "details": {"alert_count": int(alert_counts.get("total", 0) or 0)},
            },
            {
                "id": "tvs",
                "type": "TVS",
                "label": "TVS Verification",
                "details": {"consumer": "canonical verification interpretation"},
            },
        ]
        edges = [
            {"source": "registry", "target": "provenance", "relationship": "registry_supplies_provenance", "label": "supplies"},
            {"source": "registry", "target": "hash", "relationship": "registry_supplies_hash", "label": "supplies"},
            {"source": "registry", "target": "scan", "relationship": "monitor_scans_claim_evidence", "label": "scoped evidence"},
            {"source": "provenance", "target": "scan", "relationship": "integrity_control_input", "label": "provenance control"},
            {"source": "hash", "target": "scan", "relationship": "integrity_control_input", "label": "hash control"},
            {"source": "scan", "target": "alerts", "relationship": "emits_integrity_findings", "label": "findings"},
            {"source": "scan", "target": "tvs", "relationship": "feeds_verification_context", "label": "verification input"},
        ]
        outputs["integrity_control_graph"] = _computed(
            "integrity_control_graph",
            {"nodes": nodes, "edges": edges},
            domain=domain,
            methodology="explicit claim-scoped relationship map across Registry evidence, provenance, hash controls, Integrity Monitor findings and TVS consumption",
            required_inputs=("EVIDENCE_RECORD", "PROVENANCE", "HASH", "INTEGRITY_SCAN"),
            source_evidence=("evidence_record", "provenance", "hash", "integrity_scan"),
            metadata={"unit": "GRAPH", "visualization": {"kind": "RELATIONSHIP_GRAPH"}},
        )
    else:
        outputs["integrity_alert_severity_profile"] = _unavailable(
            "integrity_alert_severity_profile",
            domain=domain,
            reason="Canonical claim Integrity Monitor output is unavailable.",
            required_inputs=("INTEGRITY_SCAN",),
        )
        outputs["integrity_control_graph"] = _unavailable(
            "integrity_control_graph",
            domain=domain,
            reason="Canonical claim Integrity Monitor output is unavailable.",
            required_inputs=("EVIDENCE_RECORD", "PROVENANCE", "HASH", "INTEGRITY_SCAN"),
        )

    # Supporting Evidence Graph/Reconciliation remains a separate subsystem.
    # Do not fabricate it from the Integrity Monitor control graph.
    outputs["consistency"] = _unavailable(
        "consistency",
        domain=domain,
        reason="Canonical Evidence Graph/reconciliation semantics are not yet supplied to Integrity DAS.",
        required_inputs=("EVIDENCE_GRAPH",),
    )

    return outputs


def compliance_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """Compute deterministic Compliance evidence coverage from claim-scoped TTL inputs.

    Compliance DAS describes observable evidence/control coverage. It does not
    infer AML/KYC completion, licensing, jurisdictional authorization or legal
    compliance from unrelated operational records.
    """
    domain = "COMPLIANCE_ANALYTICS"
    source_basis = ("ACCOUNT",)

    def collection(*keys: str) -> tuple[Any, ...]:
        """Return the first populated canonical AnalyticsContext collection."""
        for key in keys:
            values = tuple(context.get(key) or ())
            if values:
                return values
        return ()

    def present(*keys: str) -> bool:
        return bool(collection(*keys))

    def rate_output(
        key: str,
        value: float,
        *,
        methodology: str,
        required_inputs: tuple[str, ...],
        source_evidence: tuple[str, ...],
        basis: Mapping[str, Any],
        label: str | None = None,
    ) -> AnalyticsOutput:
        ratio = max(0.0, min(1.0, float(value)))
        return _computed(
            key,
            ratio,
            domain=domain,
            methodology=methodology,
            required_inputs=required_inputs,
            source_evidence=source_evidence,
            metadata={
                "label": label or key.replace("_", " ").title(),
                "unit": "RATE",
                "display_unit": "%",
                "basis": dict(basis),
            },
        )

    def count_output(
        key: str,
        value: int | None,
        *,
        methodology: str,
        required_inputs: tuple[str, ...],
        source_evidence: tuple[str, ...],
        basis: Mapping[str, Any],
        label: str | None = None,
    ) -> AnalyticsOutput:
        return _computed(
            key,
            int(value or 0),
            domain=domain,
            methodology=methodology,
            required_inputs=required_inputs,
            source_evidence=source_evidence,
            metadata={
                "label": label or key.replace("_", " ").title(),
                "unit": "COUNT",
                "display_unit": "count",
                "basis": dict(basis),
            },
        )

    def unavailable(
        key: str,
        reason: str,
        required_inputs: tuple[str, ...],
    ) -> AnalyticsOutput:
        return _unavailable(
            key,
            domain=domain,
            reason=reason,
            required_inputs=required_inputs,
        )

    def class_coverage(
        key: str,
        semantic_classes: tuple[tuple[str, tuple[str, ...]], ...],
        *,
        methodology: str,
    ) -> AnalyticsOutput:
        observed: list[str] = []
        for canonical_name, aliases in semantic_classes:
            if present(*aliases):
                observed.append(canonical_name)

        total = len(semantic_classes)
        if not observed:
            return unavailable(
                key,
                f"No claim-scoped evidence was supplied for {key.replace('_', ' ')}.",
                tuple(name.upper() for name, _ in semantic_classes),
            )

        return rate_output(
            key,
            len(observed) / total,
            methodology=methodology,
            required_inputs=tuple(name.upper() for name, _ in semantic_classes),
            source_evidence=tuple(
                alias
                for _, aliases in semantic_classes
                for alias in aliases
            ),
            basis={
                "expected_classes": [name for name, _ in semantic_classes],
                "observed_classes": observed,
                "missing_classes": [
                    name for name, _ in semantic_classes if name not in observed
                ],
                "class_count": total,
                "observed_class_count": len(observed),
            },
        )

    accounts = collection("account")
    authentications = collection("authentication")
    broker_records = collection("broker")
    account_rows = _identity_account_context_projection(accounts, context)
    # Enrich only existing explicit ACCOUNT rows from secondary evidence that
    # carries the same explicit account identifier. This is the same bounded
    # account-context enrichment contract used by the other identity-aware
    # domains; it allows provider connectors such as cTrader to surface account
    # operating state/currency when those fields are carried on a different
    # account-linked canonical evidence record, without inferring relationships.
    account_rows = _identity_enrich_account_rows_from_claim_evidence(
        context,
        account_rows,
    )

    outputs: dict[str, AnalyticsOutput] = {}

    # ------------------------------------------------------------------
    # Account & Operating Environment
    # ------------------------------------------------------------------
    if accounts and account_rows:
        account_identifiers = tuple(
            row.get("account_id")
            or row.get("account_name")
            or (row.get("account_id_values") or [None])[0]
            or (row.get("account_name_values") or [None])[0]
            for row in account_rows
        )
        account_identifiers = tuple(
            dict.fromkeys(
                str(value).strip()
                for value in account_identifiers
                if value is not None and str(value).strip()
            )
        )

        outputs["accounts"] = (
            _computed(
                "accounts",
                account_identifiers,
                domain="ACCOUNT_CONTEXT",
                methodology="explicit account identifiers/names consolidated from claim-scoped ACCOUNT evidence and explicit account-linked context",
                required_inputs=source_basis,
                source_evidence=source_basis,
                limitations=(
                    "Account identity is limited to explicit account identifiers/names; "
                    "provider, environment, state and currency are not inferred."
                ),
            )
            if account_identifiers
            else unavailable(
                "accounts",
                "No explicit account identity evidence supplied.",
                source_basis,
            )
        )

        scope_values = tuple(
            dict.fromkeys(
                str(value).strip()
                for row in account_rows
                for value in (
                    tuple(row.get("account_scope_values") or ())
                    + tuple(row.get("environment_values") or ())
                )
                if value is not None and str(value).strip()
            )
        )
        outputs["account_scope"] = (
            _computed(
                "account_scope",
                scope_values,
                domain="ACCOUNT_CONTEXT",
                methodology="explicit account scope/environment/account-type values from account-linked evidence",
                required_inputs=source_basis,
                source_evidence=source_basis,
                limitations=(
                    "Environment/scope is surfaced only when explicitly represented."
                ),
            )
            if scope_values
            else unavailable(
                "account_scope",
                "No explicit account scope, environment or account-type attribute supplied.",
                source_basis,
            )
        )

        state_rows = []
        for row in account_rows:
            account_id = row.get("account_id") or row.get("account_name")
            state_values = tuple(row.get("operating_state_values") or ())
            environment_values = tuple(row.get("environment_values") or ())
            if account_id is None:
                continue
            if state_values or environment_values:
                state_rows.append(
                    {
                        "account": str(account_id),
                        "account_name": row.get("account_name"),
                        "account_id": row.get("account_id"),
                        "state": state_values[0] if len(state_values) == 1 else None,
                        "operating_state_values": list(state_values),
                        "environment": environment_values[0] if len(environment_values) == 1 else None,
                        "environment_values": list(environment_values),
                        "provider": row.get("provider"),
                        "platform": row.get("platform"),
                        "broker_server": row.get("broker_server"),
                        "currency": row.get("currency"),
                        "currency_values": list(row.get("currency_values") or ()),
                        "source_evidence": list(row.get("source_evidence") or ()),
                    }
                )

        outputs["account_operating_state"] = (
            _computed(
                "account_operating_state",
                tuple(state_rows),
                domain="ACCOUNT_CONTEXT",
                methodology="explicit account-linked operating state/environment observations; generic state values are accepted only when they normalize to LIVE/DEMO/PAPER/SIMULATION",
                required_inputs=source_basis,
                source_evidence=tuple(
                    sorted(
                        {
                            source
                            for row in state_rows
                            for source in (row.get("source_evidence") or source_basis)
                        }
                    )
                ) or source_basis,
                limitations=(
                    "Operating state is not inferred from provider identity, connectivity, "
                    "account type, order lifecycle or position lifecycle."
                ),
            )
            if state_rows
            else unavailable(
                "account_operating_state",
                "No explicit account-linked operating state or environment supplied.",
                source_basis,
            )
        )

        context_inventory = _identity_context_inventory(
            context,
            accounts,
            account_rows,
        )
        outputs["account_context"] = _computed(
            "account_context",
            context_inventory,
            domain="ACCOUNT_CONTEXT",
            methodology="claim-scoped Compliance account context inventory built from explicit ACCOUNT fields and explicit account-linked provider/currency context",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("account", "claim_scoped_evidence"),
            limitations=(
                "Account identity, environment, provider, platform, operating state, "
                "broker server and currency are surfaced only when explicitly represented "
                "on account-linked evidence. No relationship or value is inferred."
            ),
        )

        dimensions = (
            "environment_values",
            "operating_state_values",
            "provider_values",
            "platform_values",
            "broker_server_values",
            "currency_values",
        )
        denominator = len(account_rows) * len(dimensions)
        present_dimensions = sum(
            1
            for row in account_rows
            for field in dimensions
            if row.get(field)
        )
        outputs["account_context_completeness"] = rate_output(
            "account_context_completeness",
            present_dimensions / denominator if denominator else 0.0,
            methodology="explicit Compliance account context dimensions represented per account row; dimensions are environment, operating state, provider, platform, broker server and currency",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
            basis={
                "account_count": len(account_rows),
                "dimensions": dimensions,
                "represented_dimension_count": present_dimensions,
                "possible_dimension_count": denominator,
            },
            label="Account Context Completeness",
        )
    else:
        for key in (
            "accounts",
            "account_scope",
            "account_operating_state",
            "account_context",
            "account_context_completeness",
        ):
            outputs[key] = unavailable(
                key,
                "No claim-scoped ACCOUNT observations were supplied.",
                source_basis,
            )

    # ------------------------------------------------------------------
    # Existing Compliance coverage outputs
    # ------------------------------------------------------------------
    if accounts:
        outputs["account_identity_evidence_coverage"] = rate_output(
            "account_identity_evidence_coverage",
            1.0,
            methodology=(
                "explicit claim-scoped ACCOUNT evidence is present; the metric "
                "does not infer KYC completion or beneficial ownership approval"
            ),
            required_inputs=source_basis,
            source_evidence=source_basis,
            basis={
                "account_record_count": len(accounts),
                "semantic_boundary": "ACCOUNT evidence is not a KYC decision",
            },
        )
    else:
        outputs["account_identity_evidence_coverage"] = unavailable(
            "account_identity_evidence_coverage",
            "No claim-scoped ACCOUNT evidence supplied.",
            source_basis,
        )

    outputs["authentication_access_coverage"] = class_coverage(
        "authentication_access_coverage",
        (
            ("authentication", ("authentication",)),
            ("session", ("sessions", "session")),
            ("connection", ("connections", "connection")),
            ("endpoint", ("endpoints", "endpoint")),
            ("gateway", ("gateway", "gateways")),
        ),
        methodology="claim-scoped coverage across canonical authentication and access evidence classes",
    )

    provider_context = False
    provider_fields = (
        "provider_name",
        "provider",
        "provider_platform",
        "broker_account_id",
        "broker_server",
    )
    for record in accounts:
        if any(_read(record, field) not in (None, "") for field in provider_fields):
            provider_context = True
            break

    if broker_records or provider_context:
        outputs["broker_provider_verification_coverage"] = rate_output(
            "broker_provider_verification_coverage",
            1.0,
            methodology=(
                "explicit BROKER evidence or provider-identifying fields on "
                "claim-scoped ACCOUNT evidence establish provider context"
            ),
            required_inputs=("BROKER", "ACCOUNT"),
            source_evidence=("broker", "account"),
            basis={
                "broker_record_count": len(broker_records),
                "account_record_count": len(accounts),
                "provider_context_from_account": provider_context,
                "semantic_boundary": "provider corroboration does not establish licensing",
            },
        )
    else:
        outputs["broker_provider_verification_coverage"] = unavailable(
            "broker_provider_verification_coverage",
            "No explicit broker/provider evidence or provider context supplied.",
            ("BROKER", "ACCOUNT"),
        )

    outputs["operational_activity_monitoring_coverage"] = class_coverage(
        "operational_activity_monitoring_coverage",
        (
            ("activity", ("activity", "activities")),
            ("trade", ("trades", "trade")),
            ("order", ("orders", "order")),
            ("position", ("positions", "position")),
            ("execution", ("executions", "execution")),
            ("deal", ("deals", "deal")),
        ),
        methodology=(
            "claim-scoped coverage across observable operational/trading activity classes; "
            "activity is not treated as an AML determination"
        ),
    )

    outputs["account_control_coverage"] = class_coverage(
        "account_control_coverage",
        (
            ("balance", ("balances", "balance")),
            ("equity", ("equities", "equity")),
            ("margin", ("margins", "margin")),
            ("risk", ("risk", "risks")),
            ("portfolio", ("portfolio", "portfolios")),
        ),
        methodology=(
            "claim-scoped coverage across account, capital, risk, and portfolio state evidence classes"
        ),
    )

    outputs["system_control_evidence_coverage"] = class_coverage(
        "system_control_evidence_coverage",
        (
            ("configuration", ("configurations", "configuration")),
            ("authentication", ("authentication",)),
            ("gateway", ("gateway", "gateways")),
            ("session", ("sessions", "session")),
            ("connection", ("connections", "connection")),
            ("endpoint", ("endpoints", "endpoint")),
        ),
        methodology=(
            "claim-scoped coverage across canonical system and access-control evidence classes"
        ),
    )

    required = (("account", ("account",)), ("authentication", ("authentication",)))
    required_observed = [name for name, aliases in required if present(*aliases)]
    if required_observed:
        outputs["compliance_evidence_completeness"] = rate_output(
            "compliance_evidence_completeness",
            len(required_observed) / len(required),
            methodology=(
                "observed current required Compliance evidence classes divided by "
                "the canonical required Compliance evidence classes"
            ),
            required_inputs=("ACCOUNT", "AUTHENTICATION"),
            source_evidence=("account", "authentication"),
            basis={
                "required_classes": [name for name, _ in required],
                "observed_required_classes": required_observed,
                "missing_required_classes": [
                    name for name, _ in required if name not in required_observed
                ],
            },
        )
    else:
        outputs["compliance_evidence_completeness"] = unavailable(
            "compliance_evidence_completeness",
            "No current required Compliance evidence classes are observed.",
            ("ACCOUNT", "AUTHENTICATION"),
        )

    # ------------------------------------------------------------------
    # Elite Compliance analytical layer — evidence observability, not a
    # regulatory compliance score.
    # ------------------------------------------------------------------
    def metric_value(output: AnalyticsOutput | None) -> float:
        value = getattr(output, "value", None)
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    compliance_evidence_classes = (
        ("ACCOUNT", ("account",)),
        ("ACTIVITY", ("activity", "activities")),
        ("AUTHENTICATION", ("authentication",)),
        ("BALANCE", ("balances", "balance")),
        ("CONNECTION", ("connections", "connection")),
        ("DEAL", ("deals", "deal")),
        ("ENDPOINT", ("endpoints", "endpoint")),
        ("EQUITY", ("equities", "equity")),
        ("EXECUTION", ("executions", "execution")),
        ("GATEWAY", ("gateway", "gateways")),
        ("HISTORY", ("history", "histories")),
        ("MARGIN", ("margins", "margin")),
        ("ORDER", ("orders", "order")),
        ("POSITION", ("positions", "position")),
        ("TRADE", ("trades", "trade")),
    )

    observed_class_rows = [
        {
            "label": canonical_name,
            "value": len(collection(*aliases)),
            "observed": bool(collection(*aliases)),
        }
        for canonical_name, aliases in compliance_evidence_classes
    ]

    outputs["compliance_evidence_breadth"] = rate_output(
        "compliance_evidence_breadth",
        sum(1 for row in observed_class_rows if row["observed"]) / len(observed_class_rows),
        methodology="observed canonical Compliance evidence classes divided by the bounded 15-class Compliance evidence surface",
        required_inputs=tuple(name for name, _ in compliance_evidence_classes),
        source_evidence=tuple(alias for _, aliases in compliance_evidence_classes for alias in aliases),
        basis={
            "expected_class_count": len(compliance_evidence_classes),
            "observed_class_count": sum(1 for row in observed_class_rows if row["observed"]),
            "missing_classes": [
                row["label"] for row in observed_class_rows if not row["observed"]
            ],
        },
        label="Compliance Evidence Breadth",
    )

    # Explicit provider attribution across the complete claim-scoped evidence
    # population. Source-system names are intentionally not treated as providers.
    all_objects_method = getattr(context, "all_objects", None)
    all_objects = (
        tuple(all_objects_method())
        if callable(all_objects_method)
        else ()
    )

    explicit_provider_count = 0
    provider_values: set[str] = set()
    for obj in all_objects:
        provider = _read(
            obj,
            "provider_name",
            "provider",
            "broker",
            "broker_name",
            "brokerName",
        )
        if provider is None:
            continue
        token = str(provider).strip()
        if not token:
            continue
        explicit_provider_count += 1
        provider_values.add(token)

    if all_objects:
        outputs["provider_attribution_coverage"] = rate_output(
            "provider_attribution_coverage",
            explicit_provider_count / len(all_objects),
            methodology="claim-scoped evidence objects carrying an explicit provider/broker attribute divided by all claim-scoped evidence objects",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("claim_scoped_evidence",),
            basis={
                "evidence_object_count": len(all_objects),
                "explicit_provider_attributed_object_count": explicit_provider_count,
                "unattributed_object_count": len(all_objects) - explicit_provider_count,
            },
            label="Provider Attribution Coverage",
        )
        outputs["compliance_source_diversity"] = count_output(
            "compliance_source_diversity",
            len(provider_values),
            methodology="count of distinct explicitly named provider/broker values across claim-scoped evidence",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("claim_scoped_evidence",),
            basis={
                "distinct_provider_values": sorted(provider_values, key=str.casefold),
            },
            label="Compliance Source Diversity",
        )
    else:
        outputs["provider_attribution_coverage"] = unavailable(
            "provider_attribution_coverage",
            "No claim-scoped evidence objects were supplied.",
            ("CLAIM_SCOPED_EVIDENCE",),
        )
        outputs["compliance_source_diversity"] = unavailable(
            "compliance_source_diversity",
            "No claim-scoped evidence objects were supplied.",
            ("CLAIM_SCOPED_EVIDENCE",),
        )

    surface_definitions = (
        (
            "Identity / Access",
            ("account", "authentication"),
        ),
        (
            "Provider / Source Context",
            ("broker", "account"),
        ),
        (
            "Operational Monitoring",
            ("activity", "trades", "trade", "orders", "order", "executions", "execution", "deals", "deal", "positions", "position"),
        ),
        (
            "Account Controls",
            ("balances", "balance", "equities", "equity", "margins", "margin"),
        ),
        (
            "System Controls",
            ("configurations", "configuration", "gateway", "gateways", "sessions", "session", "connections", "connection", "endpoints", "endpoint"),
        ),
    )
    surface_rows: list[dict[str, Any]] = []
    for label, aliases in surface_definitions:
        observed = present(*aliases)
        surface_rows.append({"label": label, "value": 1.0 if observed else 0.0})

    outputs["compliance_control_surface_coverage"] = rate_output(
        "compliance_control_surface_coverage",
        sum(row["value"] for row in surface_rows) / len(surface_rows),
        methodology="bounded Compliance evidence/control surfaces observed divided by five canonical analytical control surfaces",
        required_inputs=("COMPLIANCE_CONTROL_SURFACES",),
        source_evidence=tuple(alias for _, aliases in surface_definitions for alias in aliases),
        basis={
            "expected_surfaces": [label for label, _ in surface_definitions],
            "observed_surfaces": [row["label"] for row in surface_rows if row["value"] > 0],
            "missing_surfaces": [row["label"] for row in surface_rows if row["value"] == 0],
        },
        label="Compliance Control Surface Coverage",
    )

    outputs["compliance_control_coverage_profile"] = _computed(
        "compliance_control_coverage_profile",
        [
            {"label": "Account Identity", "value": metric_value(outputs.get("account_identity_evidence_coverage"))},
            {"label": "Authentication & Access", "value": metric_value(outputs.get("authentication_access_coverage"))},
            {"label": "Provider Context", "value": metric_value(outputs.get("broker_provider_verification_coverage"))},
            {"label": "Operational Monitoring", "value": metric_value(outputs.get("operational_activity_monitoring_coverage"))},
            {"label": "Account Controls", "value": metric_value(outputs.get("account_control_coverage"))},
            {"label": "System Controls", "value": metric_value(outputs.get("system_control_evidence_coverage"))},
            {"label": "Evidence Breadth", "value": metric_value(outputs.get("compliance_evidence_breadth"))},
            {"label": "Control Surfaces", "value": metric_value(outputs.get("compliance_control_surface_coverage"))},
            {"label": "Account Context", "value": metric_value(outputs.get("account_context_completeness"))},
        ],
        domain=domain,
        methodology="compact profile of canonical Compliance coverage outputs already computed by DAS; no additional score is inferred",
        required_inputs=(
            "ACCOUNT",
            "AUTHENTICATION",
            "BROKER",
            "ACTIVITY",
            "TRADE",
            "ORDER",
            "POSITION",
            "EXECUTION",
            "DEAL",
            "BALANCE",
            "EQUITY",
            "MARGIN",
            "GATEWAY",
            "SESSION",
            "CONNECTION",
            "ENDPOINT",
        ),
        source_evidence=("DAS_COMPLIANCE_OUTPUTS",),
        limitations=(
            "Profile is an analytical comparison of observable evidence/control coverage. "
            "It is not a legal or regulatory compliance score."
        ),
        metadata={
            "unit": "RATE",
            "display_unit": "%",
            "visualization": {
                "kind": "COMPOSITION",
                "label_field": "label",
                "value_field": "value",
                "unit": "RATE",
                "display_unit": "%",
                "source_system": "DAS",
            },
        },
    )

    outputs["compliance_evidence_class_profile"] = _computed(
        "compliance_evidence_class_profile",
        observed_class_rows,
        domain=domain,
        methodology="count profile across the bounded Compliance evidence class surface",
        required_inputs=tuple(name for name, _ in compliance_evidence_classes),
        source_evidence=tuple(alias for _, aliases in compliance_evidence_classes for alias in aliases),
        limitations=(
            "Counts represent observed canonical evidence objects. Object counts do not establish "
            "AML/KYC completion, licensing, jurisdictional authorization or regulatory compliance."
        ),
        metadata={
            "unit": "COUNT",
            "display_unit": "count",
            "visualization": {
                "kind": "CATEGORY_VALUE",
                "label_field": "label",
                "value_field": "value",
                "unit": "COUNT",
                "display_unit": "count",
                "source_system": "DAS",
            },
        },
    )

    compliance_nodes = [
        {
            "id": "claim_evidence",
            "type": "CLAIM_EVIDENCE",
            "label": "Claim Evidence",
            "details": {
                "evidence_object_count": len(all_objects),
                "observed_class_count": sum(1 for row in observed_class_rows if row["observed"]),
            },
        },
        {
            "id": "account_context",
            "type": "ACCOUNT_CONTEXT",
            "label": "Account Context",
            "details": {
                "account_count": len(account_rows),
                "context_completeness": metric_value(outputs.get("account_context_completeness")),
            },
        },
        {
            "id": "authentication_access",
            "type": "ACCESS_CONTROL",
            "label": "Authentication & Access",
            "details": {
                "coverage": metric_value(outputs.get("authentication_access_coverage")),
                "authentication_records": len(authentications),
                "session_records": len(collection("sessions", "session")),
                "connection_records": len(collection("connections", "connection")),
            },
        },
        {
            "id": "provider_context",
            "type": "PROVIDER_CONTEXT",
            "label": "Provider Context",
            "details": {
                "distinct_providers": len(provider_values),
                "provider_attribution_coverage": metric_value(outputs.get("provider_attribution_coverage")),
            },
        },
        {
            "id": "operational_monitoring",
            "type": "OPERATIONAL_CONTROLS",
            "label": "Operational Monitoring",
            "details": {
                "coverage": metric_value(outputs.get("operational_activity_monitoring_coverage")),
                "trade_count": len(collection("trades", "trade")),
                "order_count": len(collection("orders", "order")),
                "execution_count": len(collection("executions", "execution")),
                "deal_count": len(collection("deals", "deal")),
                "position_count": len(collection("positions", "position")),
            },
        },
        {
            "id": "account_controls",
            "type": "ACCOUNT_CONTROLS",
            "label": "Account Controls",
            "details": {
                "coverage": metric_value(outputs.get("account_control_coverage")),
                "balance_count": len(collection("balances", "balance")),
                "equity_count": len(collection("equities", "equity")),
                "margin_count": len(collection("margins", "margin")),
            },
        },
        {
            "id": "system_controls",
            "type": "SYSTEM_CONTROLS",
            "label": "System Controls",
            "details": {
                "coverage": metric_value(outputs.get("system_control_evidence_coverage")),
                "gateway_count": len(collection("gateway", "gateways")),
                "session_count": len(collection("sessions", "session")),
                "connection_count": len(collection("connections", "connection")),
                "endpoint_count": len(collection("endpoints", "endpoint")),
            },
        },
        {
            "id": "regulatory_boundary",
            "type": "COMPLIANCE_BOUNDARY",
            "label": "Regulatory Evidence Boundary",
            "details": {
                "dedicated_regulatory_evidence_observed": any(
                    present(key)
                    for key in (
                        "aml",
                        "kyc",
                        "licensing",
                        "licenses",
                        "regulatory",
                        "regulatory_compliance",
                        "jurisdiction",
                        "jurisdictions",
                    )
                ),
                "semantic_boundary": "Operational evidence does not itself establish AML/KYC/licensing/jurisdictional authorization.",
            },
        },
        {
            "id": "tvs",
            "type": "TVS",
            "label": "TVS Verification",
            "details": {
                "consumer": "canonical verification interpretation",
                "analytics_owner": "DAS",
            },
        },
    ]

    compliance_edges = [
        ("claim_evidence", "account_context", "evidence_supports_account_context", "account context"),
        ("claim_evidence", "authentication_access", "evidence_supports_access_controls", "access controls"),
        ("claim_evidence", "provider_context", "evidence_supports_provider_context", "provider context"),
        ("claim_evidence", "operational_monitoring", "evidence_supports_operational_controls", "operational controls"),
        ("claim_evidence", "account_controls", "evidence_supports_account_controls", "account controls"),
        ("claim_evidence", "system_controls", "evidence_supports_system_controls", "system controls"),
        ("account_context", "regulatory_boundary", "contextual_input", "contextual input"),
        ("authentication_access", "regulatory_boundary", "contextual_input", "contextual input"),
        ("provider_context", "regulatory_boundary", "contextual_input", "contextual input"),
        ("operational_monitoring", "regulatory_boundary", "contextual_input", "contextual input"),
        ("account_controls", "regulatory_boundary", "contextual_input", "contextual input"),
        ("system_controls", "regulatory_boundary", "contextual_input", "contextual input"),
        ("regulatory_boundary", "tvs", "feeds_verification_context", "verification context"),
    ]

    outputs["compliance_control_graph"] = _computed(
        "compliance_control_graph",
        {
            "nodes": compliance_nodes,
            "edges": [
                {
                    "source": source,
                    "target": target,
                    "relationship": relationship,
                    "label": label,
                    "explicit": True,
                }
                for source, target, relationship, label in compliance_edges
            ],
        },
        domain=domain,
        methodology="explicit claim-scoped analytical/control topology connecting observed evidence surfaces to the Compliance evidence boundary and TVS",
        required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        source_evidence=("account", "authentication", "broker", "claim_scoped_evidence"),
        limitations=(
            "The graph represents canonical analytical/control dependencies only. "
            "It does not infer legal compliance, misconduct, or regulatory authorization."
        ),
        metadata={
            "unit": "GRAPH",
            "visualization": {
                "kind": "RELATIONSHIP_GRAPH",
                "source_system": "DAS",
            },
        },
    )

    return outputs


def reputation_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    """Compute deterministic Reputation analytics from claim-scoped evidence only.

    Reputation is deliberately descriptive rather than scored. The engine reports
    evidence coverage, source diversity, explicit independence metadata when
    supplied, temporal coverage and an explicit-relationship graph. It never
    promotes a generic review count into an independence or trust verdict.
    """

    reviews = context.get("reviews")
    references = context.get("references")
    counterparties = context.get("counterparties")
    validations = context.get("external_validations")

    domain = "REPUTATION_ANALYTICS"
    reputation_collections = {
        "review": reviews,
        "reference": references,
        "counterparty_record": counterparties,
        "external_validation": validations,
    }

    def explicit_text(obj: Any, *names: str) -> str | None:
        value = _read(obj, *names, default=None)
        if value is not None and not isinstance(value, (Mapping, list, tuple, set)):
            text = str(value).strip()
            return text or None
        for container_name in ("metadata", "custom_fields", "canonical_metadata"):
            container = _read(obj, container_name, default=None)
            if not isinstance(container, Mapping):
                continue
            value = _read(container, *names, default=None)
            if value is not None and not isinstance(value, (Mapping, list, tuple, set)):
                text = str(value).strip()
                return text or None
        return None

    def explicit_timestamp(obj: Any) -> str | None:
        value = _read(
            obj,
            "timestamp",
            "reviewed_at",
            "referenced_at",
            "observed_at",
            "validated_at",
            "validation_date",
            "effective_date",
            "occurred_at",
            "created_at",
            "updated_at",
            default=None,
        )
        if value is None:
            metadata = _read(obj, "metadata", default=None)
            if isinstance(metadata, Mapping):
                value = _read(
                    metadata,
                    "timestamp",
                    "reviewed_at",
                    "referenced_at",
                    "observed_at",
                    "validated_at",
                    "validation_date",
                    "effective_date",
                    "occurred_at",
                    "created_at",
                    "updated_at",
                    default=None,
                )
        if value is None:
            return None
        return value.isoformat() if isinstance(value, datetime) else str(value)

    def explicit_source_key(obj: Any) -> str | None:
        provider = _read(obj, "provider", default=None)
        # IEAN records carry the actual participating source in explicit
        # participant/reviewer/reference/validator fields. Prefer that identity
        # over the common source engine (IEAN_EXTERNAL_ACQUISITION), otherwise all
        # participants would collapse into a single analytical source.
        candidates = (
            explicit_text(
                obj,
                "participant_id",
                "source_id",
                "provider_id",
                "source_key",
                "reviewer_id",
                "validator_id",
            ),
            explicit_text(
                obj,
                "participant_display_name",
                "reviewer_name",
                "reference_provider_name",
                "counterparty_name",
                "validator_name",
                "source_name",
                "provider_name",
            ),
            _read(obj, "source_id", "provider_id", "source_key", default=None),
            _read(obj, "source_name", "provider_name", default=None),
            _read(obj, "source_engine", "source_system", default=None),
            explicit_text(obj, "source_engine", "source_system"),
        )
        if isinstance(provider, Mapping):
            candidates += (
                provider.get("provider_id"),
                provider.get("provider_name"),
                provider.get("source_id"),
            )
        for candidate in candidates:
            if candidate is None:
                continue
            value = str(candidate).strip()
            if value:
                return value
        return None

    source_counts: dict[str, int] = {}
    for collection in reputation_collections.values():
        for item in collection:
            source = explicit_source_key(item)
            if source is not None:
                source_counts[source] = source_counts.get(source, 0) + 1
    source_keys = set(source_counts)

    # Independent-source count is accepted only when explicitly supplied by the
    # Registry / reasoning context. Source diversity is a separate observable and
    # is never relabeled as independence.
    explicit_independent_count = _read(
        context.metadata,
        "independent_source_count",
        default=None,
    )
    if explicit_independent_count is None:
        eligibility_metadata = _read(context.metadata, "eligibility", default=None)
        if isinstance(eligibility_metadata, Mapping):
            explicit_independent_count = _read(
                eligibility_metadata,
                "independent_source_count",
                default=None,
            )
    try:
        explicit_independent_count = (
            int(explicit_independent_count)
            if explicit_independent_count is not None
            else None
        )
    except (TypeError, ValueError):
        explicit_independent_count = None

    if explicit_independent_count is None:
        independence_state = "UNRESOLVED"
    elif explicit_independent_count >= 2:
        independence_state = "ESTABLISHED"
    else:
        independence_state = "INSUFFICIENT"

    if not reviews:
        review_state = "MISSING REQUIRED REVIEW"
    elif explicit_independent_count is not None and explicit_independent_count >= 2:
        review_state = "PRESENT · INDEPENDENCE ESTABLISHED"
    elif explicit_independent_count is not None and explicit_independent_count < 2:
        review_state = "PRESENT · INDEPENDENT SOURCE REQUIREMENT NOT MET"
    elif len(reviews) < 2:
        review_state = f"PRESENT · {len(reviews)} REVIEW OBJECTS · 2 INDEPENDENT SOURCES REQUIRED"
    else:
        review_state = "PRESENT · INDEPENDENCE UNRESOLVED"

    observed_class_count = sum(bool(items) for items in reputation_collections.values())
    class_total = len(reputation_collections)
    class_coverage_ratio = observed_class_count / class_total if class_total else 0.0
    counterparty_scores = _values(
        counterparties, "score", "counterparty_score", "rating"
    )

    evidence_profile_rows = [
        {
            "label": "Review",
            "value": len(reviews),
            "role": "PRIMARY / REQUIRED",
            "minimum_independent_sources": 2,
            "state": "OBSERVED" if reviews else "MISSING",
        },
        {
            "label": "Reference",
            "value": len(references),
            "role": "CORROBORATING / SUPPORTING",
            "minimum_independent_sources": 2,
            "state": "OBSERVED" if references else "NOT OBSERVED",
        },
        {
            "label": "Counterparty Record",
            "value": len(counterparties),
            "role": "SUPPORTING",
            "minimum_independent_sources": 2,
            "state": "OBSERVED" if counterparties else "NOT OBSERVED",
        },
        {
            "label": "External Validation",
            "value": len(validations),
            "role": "CORROBORATING / SUPPORTING",
            "minimum_independent_sources": 2,
            "state": "OBSERVED" if validations else "NOT OBSERVED",
        },
    ]

    temporal_observations = sorted(
        (
            {
                "timestamp": timestamp,
                "value": 1,
                "label": evidence_type.replace("_", " ").title(),
                "evidence_type": evidence_type,
            }
            for evidence_type, records in reputation_collections.items()
            for item in records
            if (timestamp := explicit_timestamp(item)) is not None
        ),
        key=lambda item: str(item["timestamp"]),
    )

    outputs: dict[str, AnalyticsOutput] = {
        "review_count": (
            _computed(
                "review_count",
                len(reviews),
                domain=domain,
                methodology="count of explicit claim-scoped REVIEW evidence",
                required_inputs=("REVIEWS",),
                source_evidence=("reviews",),
                limitations=(
                    "A review count does not establish the canonical minimum of two independent sources by itself.",
                ),
            )
            if reviews
            else _unavailable(
                "review_count",
                domain=domain,
                reason=(
                    "No claim-scoped REVIEW Registry evidence is supplied. "
                    "Governance reviews belonging to other claims are not eligible "
                    "for this Reputation requirement unless independently represented "
                    "as canonical claim-scoped REVIEW evidence."
                ),
                required_inputs=("REVIEWS",),
            )
        ),
        "reference_count": (
            _computed(
                "reference_count",
                len(references),
                domain=domain,
                methodology="count of explicit claim-scoped REFERENCE evidence",
                required_inputs=("REFERENCES",),
                source_evidence=("references",),
            )
            if references
            else _unavailable(
                "reference_count",
                domain=domain,
                reason="No claim-scoped REFERENCE evidence supplied.",
                required_inputs=("REFERENCES",),
            )
        ),
        "external_validation": (
            _computed(
                "external_validation",
                tuple(
                    _read(
                        item,
                        "result",
                        "validation_status",
                        "status",
                        "validation",
                    )
                    for item in validations
                ),
                domain=domain,
                methodology="explicit external validation observations",
                required_inputs=("EXTERNAL_VALIDATIONS",),
                source_evidence=("external_validations",),
            )
            if validations
            else _unavailable(
                "external_validation",
                domain=domain,
                reason="No claim-scoped EXTERNAL_VALIDATION evidence supplied.",
                required_inputs=("EXTERNAL_VALIDATIONS",),
            )
        ),
        "external_validation_count": (
            _computed(
                "external_validation_count",
                len(validations),
                domain=domain,
                methodology="count of explicit claim-scoped external validation observations",
                required_inputs=("EXTERNAL_VALIDATIONS",),
                source_evidence=("external_validations",),
            )
            if validations
            else _unavailable(
                "external_validation_count",
                domain=domain,
                reason="No claim-scoped EXTERNAL_VALIDATION evidence supplied.",
                required_inputs=("EXTERNAL_VALIDATIONS",),
            )
        ),
        "counterparty_score": (
            _computed(
                "counterparty_score",
                sum(counterparty_scores) / len(counterparty_scores),
                domain=domain,
                methodology="mean of explicitly supplied counterparty scores",
                required_inputs=("COUNTERPARTIES",),
                source_evidence=("counterparties",),
            )
            if counterparty_scores
            else _unavailable(
                "counterparty_score",
                domain=domain,
                reason="No explicit counterparty score evidence supplied.",
                required_inputs=("COUNTERPARTIES",),
            )
        ),
        "reputation_evidence_coverage_profile": _computed(
            "reputation_evidence_coverage_profile",
            {
                "rows": evidence_profile_rows,
                "required_primary_class_count": class_total,
                "observed_class_count": observed_class_count,
                "class_count": class_total,
                "class_coverage_ratio": class_coverage_ratio,
            },
            domain=domain,
            methodology="claim-scoped Reputation evidence-class observation against the canonical Reputation contract",
            required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
            source_evidence=("reviews", "references", "counterparties", "external_validations"),
            limitations=(
                "Class presence is descriptive and does not establish source independence or institutional sufficiency.",
            ),
            metadata={"unit": "CATEGORY", "visualization": {"kind": "CATEGORY_VALUE", "source_system": "DAS"}},
        ),
        "reputation_signal_composition_profile": _computed(
            "reputation_signal_composition_profile",
            {
                "Review": len(reviews),
                "Reference": len(references),
                "Counterparty Record": len(counterparties),
                "External Validation": len(validations),
            },
            domain=domain,
            methodology="composition of observed claim-scoped Reputation evidence classes",
            required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
            source_evidence=("reviews", "references", "counterparties", "external_validations"),
            metadata={"unit": "COUNT", "visualization": {"kind": "COMPOSITION", "source_system": "DAS"}},
        ),
        "reputation_source_profile": _computed(
            "reputation_source_profile",
            source_counts,
            domain=domain,
            methodology="composition of distinct explicitly supplied Reputation source identifiers or source names",
            required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
            source_evidence=("reviews", "references", "counterparties", "external_validations"),
            limitations=(
                "Source composition is descriptive and does not establish independence.",
            ),
            metadata={"unit": "SOURCE", "visualization": {"kind": "CATEGORY_VALUE", "source_system": "DAS"}},
        ),
        "reputation_source_diversity_count": _computed(
            "reputation_source_diversity_count",
            len(source_keys),
            domain=domain,
            methodology="count of distinct explicitly supplied Reputation source identifiers or source names",
            required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
            source_evidence=("reviews", "references", "counterparties", "external_validations"),
            limitations=(
                "Source diversity is not equivalent to independence; independence must be explicitly established by the Registry or reasoning layer.",
            ),
        ),
        "reputation_independent_source_count": (
            _computed(
                "reputation_independent_source_count",
                explicit_independent_count,
                domain=domain,
                methodology="explicit independent-source count supplied by the Registry/reasoning context",
                required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
                source_evidence=("independence_context",),
            )
            if explicit_independent_count is not None
            else _unavailable(
                "reputation_independent_source_count",
                domain=domain,
                reason="No explicit canonical independent-source count was supplied; DAS does not infer independence from providers, names or source diversity.",
                required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
            )
        ),
        "reputation_independence_state": _computed(
            "reputation_independence_state",
            independence_state,
            domain=domain,
            methodology="state derived only from an explicitly supplied independent-source count",
            required_inputs=("REVIEWS",),
            source_evidence=("independence_context",),
            limitations=(
                "UNRESOLVED means no canonical independence count was explicitly supplied.",
            ),
        ),
        "reputation_review_requirement_state": _computed(
            "reputation_review_requirement_state",
            review_state,
            domain=domain,
            methodology="deterministic observation state for the canonical required REVIEW class",
            required_inputs=("REVIEWS",),
            source_evidence=("reviews",),
        ),
        "reputation_temporal_profile": _computed(
            "reputation_temporal_profile",
            tuple(temporal_observations),
            domain=domain,
            methodology="explicit timestamp observations across Reputation evidence classes",
            required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
            source_evidence=("reviews", "references", "counterparties", "external_validations"),
            limitations=(
                "Missing timestamps are not imputed and therefore do not appear in the temporal series.",
            ),
            metadata={
                "unit": "OBSERVATION",
                "visualization": {
                    "kind": "TIME_SERIES",
                    "x_field": "timestamp",
                    "y_field": "value",
                    "source_system": "DAS",
                },
            },
        ),
    }

    # Explicit relationship graph. Relationship edges are created only from
    # relationship identifiers/fields actually present on the Registry record.
    root_id = f"reputation_claim:{context.claim_id or 'current'}"
    nodes: list[dict[str, Any]] = [
        {
            "id": root_id,
            "type": "REPUTATION_CLAIM",
            "label": "Reputation Claim",
            "details": {"claim_id": context.claim_id, "scope": "CLAIM_SCOPED"},
        }
    ]
    edges: list[dict[str, Any]] = []
    known_nodes = {root_id}

    def add_node(node_id: str, node_type: str, label: str, details: Mapping[str, Any] | None = None) -> None:
        if node_id in known_nodes:
            return
        nodes.append({
            "id": node_id,
            "type": node_type,
            "label": label,
            "details": dict(details or {}),
        })
        known_nodes.add(node_id)

    def add_edge(source: str, target: str, relationship: str, label: str) -> None:
        if not source or not target or source == target:
            return
        if any(edge["source"] == source and edge["target"] == target and edge["relationship"] == relationship for edge in edges):
            return
        edges.append({
            "source": source,
            "target": target,
            "relationship": relationship,
            "label": label,
            "explicit": True,
        })

    relationship_specs = {
        "review": (
            (
                "participant_id",
                "source_id",
                "source_name",
                "provider_id",
                "provider_name",
                "reviewer_id",
                "reviewer_name",
                "reviewer",
            ),
            "REVIEWER_SOURCE",
            "Review → Source",
        ),
        "reference": (
            (
                "relationship_id",
                "reference_target_id",
                "counterparty_id",
                "subject_id",
                "entity_id",
                "reference_provider_name",
                "relationship_to_institution",
            ),
            "REFERENCE_RELATIONSHIP",
            "Reference → Relationship",
        ),
        "counterparty_record": (
            (
                "claim_id",
                "source_claim_id",
                "counterparty_id",
                "counterparty_name",
                "relationship_type",
            ),
            "COUNTERPARTY_CLAIM",
            "Counterparty → Relationship",
        ),
        "external_validation": (
            (
                "identity_id",
                "subject_id",
                "entity_id",
                "account_id",
                "member_id",
                "validator_id",
                "validator_name",
                "reference_number",
            ),
            "VALIDATION_IDENTITY",
            "Validation → Identity",
        ),
    }

    for evidence_type, records in reputation_collections.items():
        node_type = evidence_type.upper()
        for index, item in enumerate(records):
            evidence_id = explicit_text(item, "canonical_evidence_id", "evidence_id")
            record_id = evidence_id or f"{evidence_type}:{index + 1}"
            record_node_id = f"{evidence_type}:{record_id}"
            label = evidence_type.replace("_", " ").title()
            add_node(
                record_node_id,
                node_type,
                f"{label} {index + 1}",
                {
                    "evidence_id": evidence_id or record_id,
                    "evidence_type": node_type,
                    "timestamp": explicit_timestamp(item),
                    "source": explicit_source_key(item),
                },
            )

            relation_candidates, relationship, relationship_label = relationship_specs[evidence_type]
            related_id = None
            for relation_name in relation_candidates:
                related_id = explicit_text(item, relation_name)
                if related_id:
                    break
            if related_id:
                relation_node_type = "SOURCE" if evidence_type == "review" else (
                    "RELATIONSHIP" if evidence_type == "reference" else (
                        "COUNTERPARTY" if evidence_type == "counterparty_record" else "VALIDATOR" if evidence_type == "external_validation" else "IDENTITY"
                    )
                )
                relation_label = related_id
                relation_node_id = f"{relation_node_type.lower()}:{related_id}"
                add_node(relation_node_id, relation_node_type, relation_label, {"explicit_reference": relation_name})
                if evidence_type == "counterparty_record" and related_id == str(context.claim_id):
                    relation_node_id = root_id
                add_edge(record_node_id, relation_node_id, relationship, relationship_label)

    if edges:
        outputs["reputation_relationship_graph"] = _computed(
            "reputation_relationship_graph",
            {"nodes": nodes, "edges": edges},
            domain=domain,
            methodology="explicit claim-scoped Reputation relationship topology; only relationships represented by canonical evidence fields are rendered",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
            source_evidence=("reviews", "references", "counterparties", "external_validations"),
            limitations=(
                "The graph never infers relationships from matching names, providers or shared attributes; it uses only explicit attestation/source/relationship fields present on canonical evidence.",
            ),
            metadata={
                "unit": "GRAPH",
                "visualization": {
                    "kind": "RELATIONSHIP_GRAPH",
                    "source_system": "DAS",
                },
            },
        )
    else:
        outputs["reputation_relationship_graph"] = _unavailable(
            "reputation_relationship_graph",
            domain=domain,
            reason="No explicit Reputation relationship edges are currently represented by claim-scoped evidence.",
            required_inputs=("CLAIM_SCOPED_EVIDENCE",),
        )

    # Keep the legacy compatibility surface: `reputation_score` remains intentionally
    # unavailable because the canonical system does not define an objective scoring
    # methodology for Reputation.
    outputs["reputation_score"] = _unavailable(
        "reputation_score",
        domain=domain,
        reason="Reputation scoring is an assessment and requires an explicit canonical methodology.",
        required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
    )

    return outputs
