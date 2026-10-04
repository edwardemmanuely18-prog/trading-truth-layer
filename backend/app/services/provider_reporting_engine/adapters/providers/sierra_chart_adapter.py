from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone
from typing import Any, Iterable

from ..base_adapter import BaseProviderReportAdapter
from ...models import (
    AcquisitionImplementationStatus,
    AcquisitionMethod,
    AcquisitionSupport,
    ArtifactFormat,
    AuthenticationMethod,
    EvidenceClass,
    ReportArtifact,
    ReportDefinition,
    ReportingCapability,
)


_REPORTING_SUPPORT = (
    AcquisitionSupport(
        method=AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
        status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
        source_kind="AUTHENTICATED_SIERRA_PROVIDER_REPORT_EXPORT",
        source_authority="PROVIDER_REPORT",
        provider_generated_artifact=True,
        required_connection_fields=("existing_provider_connection",),
        description=(
            "Acquires Sierra Chart's provider-generated Trade Activity Log report artifact "
            "through the existing canonical Provider Connection. It does not use the Desktop "
            "Trading Engine DTC/API synchronization path."
        ),
    ),
)

_MANUAL_SUPPORT = (
    AcquisitionSupport(
        method=AcquisitionMethod.MANUAL_UPLOAD,
        status=AcquisitionImplementationStatus.PORTAL_ONLY,
        source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
        source_authority="PROVIDER_REPORT",
        provider_generated_artifact=True,
        required_connection_fields=(),
        description="Accept a provider-generated Sierra Chart report artifact supplied by the user.",
    ),
)


def _normalize_header(value: Any) -> str:
    """Normalize Sierra's mixed camel-case/spaced export headers to canonical keys."""
    raw = str(value or "").strip()
    if not raw:
        return "column"
    # Sierra's saved Trade Activity export uses headers such as ActivityType,
    # DateTime, InternalOrderID, FillExecutionServiceID, etc. Convert camel case
    # before applying the canonical alias map.
    raw = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", raw)
    raw = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", raw)
    text = re.sub(r"[^a-z0-9]+", "_", raw.strip().lower()).strip("_")
    aliases = {
        "activity_type": "activity_type",
        "activitytype": "activity_type",
        "date_time": "datetime",
        "datetime": "datetime",
        "date_time_utc": "datetime",
        "trans_date_time": "trans_datetime",
        "transdatetime": "trans_datetime",
        "transaction_date_time": "trans_datetime",
        "symbol": "symbol",
        "order_action_source": "order_action_source",
        "orderactionsourc": "order_action_source",
        "internal_order_id": "internal_order_id",
        "internalorderid": "internal_order_id",
        "service_order_id": "service_order_id",
        "serviceorderid": "service_order_id",
        "parent_internal_order_id": "parent_internal_order_id",
        "parentinternalorderid": "parent_internal_order_id",
        "fill_execution_service_id": "fill_execution_service_id",
        "fillexecutionserviceid": "fill_execution_service_id",
        "execution_service_id": "fill_execution_service_id",
        "exchange_order_id": "exchange_order_id",
        "exchangeorderid": "exchange_order_id",
        "client_order_id": "client_order_id",
        "clientorderid": "client_order_id",
        "order_type": "order_type",
        "ordertype": "order_type",
        "quantity": "quantity",
        "buy_sell": "buy_sell",
        "buysell": "buy_sell",
        "price": "price",
        "price2": "price2",
        "price_2": "price2",
        "order_status": "order_status",
        "orderstatus": "order_status",
        "fill_price": "fill_price",
        "fillprice": "fill_price",
        "filled_quantity": "filled_quantity",
        "filledquantity": "filled_quantity",
        "trade_account": "account_id",
        "tradeaccount": "account_id",
        "account": "account_id",
        "account_id": "account_id",
        "open_close": "open_close",
        "openclose": "open_close",
        "position_quantity": "position_quantity",
        "positionquantity": "position_quantity",
        "high_during_position": "high_during_position",
        "highduringposition": "high_during_position",
        "low_during_position": "low_during_position",
        "lowduringposition": "low_during_position",
        "note": "note",
        "account_balance": "account_balance",
        "accountbalance": "account_balance",
        "time_in_force": "time_in_force",
        "timeinforce": "time_in_force",
        "username": "username",
        "is_automated": "is_automated",
        "isautomated": "is_automated",
        "trade_type": "trade_type",
        "tradetype": "trade_type",
        "entry_date_time": "entry_datetime",
        "entrydatetime": "entry_datetime",
        "exit_date_time": "exit_datetime",
        "exitdatetime": "exit_datetime",
        "entry_price": "entry_price",
        "exit_price": "exit_price",
        "trade_quantity": "trade_quantity",
        "maximum_open_quantity": "maximum_open_quantity",
        "maximum_closed_quantity": "maximum_closed_quantity",
        "profit_loss": "profit",
        "profitloss": "profit",
        "cumulative_profit_loss": "cumulative_profit_loss",
        "commission": "commission",
        "high_price_while_open": "high_price_while_open",
        "low_price_while_open": "low_price_while_open",
        "duration": "duration",
        "net_p_l": "net_pnl",
        "net_p_l_": "net_pnl",
        "net_pl": "net_pnl",
        "running_p_l": "running_pnl",
        "running_pl": "running_pnl",
        "total_profit": "total_profit",
        "total_loss": "total_loss",
        "num_trades": "num_trades",
        "percent_profitable": "percent_profitable",
        "flat_to_flat_percent_profitable": "flat_to_flat_percent_profitable",
        "avg_trade": "avg_trade",
        "avg_winner": "avg_winner",
        "avg_loser": "avg_loser",
        "largest_winner": "largest_winner",
        "largest_loser": "largest_loser",
        "drawdown": "drawdown",
        "runup": "runup",
        "equity_peak": "equity_peak",
        "equity_valley": "equity_valley",
        "flat_to_flat_max_open_profit": "flat_to_flat_max_open_profit",
        "flat_to_flat_max_open_loss": "flat_to_flat_max_open_loss",
        "open_quantity": "open_quantity",
        "daily_p_l": "daily_pnl",
        "daily_pl": "daily_pnl",
        "open_p_l": "open_pnl",
        "open_pl": "open_pnl",
        "closed_p_l": "closed_pnl",
        "closed_pl": "closed_pnl",
        "daily_net_p_l": "daily_net_pnl",
        "daily_net_pl": "daily_net_pnl",
        "last_trade_p_l": "last_trade_pnl",
        "last_trade_pl": "last_trade_pnl",
        "last_price_used": "last_price_used",
        "order_fills_start_date_time": "order_fills_start_datetime",
        "order_fills_start_datetime": "order_fills_start_datetime",
        "total_quantity_filled": "total_quantity_filled",
        "total_filled_quantity": "total_quantity_filled",
        "total_flattoflat_trades": "total_flat_to_flat_trades",
        "total_flat_to_flat_trades": "total_flat_to_flat_trades",
        "percent_winners": "percent_winners",
        "percent_of_total_trades": "percent_of_total_trades",
        "high_price_during_position": "high_during_position",
        "low_price_during_position": "low_during_position",
        "daily_profit_loss": "daily_pnl",
        "open_profit_loss": "open_pnl",
        "net_profit_loss": "net_pnl",
        "profit_loss_value": "profit",
        "last_trade_profit_loss": "last_trade_pnl",
        "currency": "currency",
        "currency_display": "currency_display",
        "chart": "chart",
        "period": "period",
        "statistics": "metric_name",
        "statistic": "metric_name",
        "all_trades": "all_trades",
        "long_trades": "long_trades",
        "short_trades": "short_trades",
        "daily_trades": "daily_trades",
        "average_trade_profit_loss": "avg_trade",
        "average_winning_trade": "avg_winner",
        "average_losing_trade": "avg_loser",
        "largest_winning_trade": "largest_winner",
        "largest_losing_trade": "largest_loser",
        "maximum_open_profit": "maximum_open_profit",
        "maximum_open_loss": "maximum_open_loss",
        "entry_efficiency": "entry_efficiency",
        "exit_efficiency": "exit_efficiency",
        "total_efficiency": "total_efficiency",
        "open_avg_price": "open_avg_price",
        "total_fills_daily": "total_fills_daily",
        "closed_p_l": "closed_pnl",
        "symbol_account": "symbol_account",
        "date": "trade_date",
        "time": "trade_time",
        "trade_date": "trade_date",
        "trade_time": "trade_time",
        "trade_datetime": "trade_datetime",
        "trade_date_time": "trade_datetime",
        "closed_trades_profit_loss": "closed_trades_profit_loss",
        "closed_trades_total_profit": "total_profit",
        "closed_trades_total_loss": "total_loss",
        "profit_factor": "profit_factor",
        "highest_running_profit": "highest_running_profit",
        "highest_price_during_positions": "high_during_position",
        "lowest_price_during_positions": "low_during_position",
        "total_commissions": "commission",
        "total_trades": "total_trades",
        "total_filled_quantity": "total_quantity_filled",
        "winners": "percent_winners",
        "percent_winner": "percent_winners",
        "average_quantity_per_flat_to_flat_losing_trade": "avg_quantity_flat_to_flat_losing_trade",
        "maximum_open_position_quantity": "maximum_open_position_quantity",
        "number_of_open_trades": "number_of_open_trades",
        "open_trades_open_quantity": "open_trades_open_quantity",
        "open_profit_loss": "open_pnl",
        "total_profit_loss": "profit",
        "trade_type": "trade_type",
        "trade_type_code": "trade_type_code",
        "trade_quantity": "trade_quantity",
        "max_open_quantity": "maximum_open_quantity",
        "max_closed_quantity": "maximum_closed_quantity",
        "flat_to_flat_profit_loss": "flat_to_flat_profit_loss",
        "flat_to_flat_max_open_profit": "flat_to_flat_max_open_profit",
        "flat_to_flat_max_open_loss": "flat_to_flat_max_open_loss",
        "maximum_open_profit": "maximum_open_profit",
        "maximum_open_loss": "maximum_open_loss",
        "maximum_open_quantity": "maximum_open_quantity",
        "maximum_closed_quantity": "maximum_closed_quantity",
        "high_price_while_open": "high_price_while_open",
        "low_price_while_open": "low_price_while_open",
        "trade_duration": "duration",
        "entry_efficiency": "entry_efficiency",
        "exit_efficiency": "exit_efficiency",
        "total_efficiency": "total_efficiency",
        "daily_date": "daily_date",
        "first_fill": "first_fill",
        "last_fill": "last_fill",
        "account_name": "account_name",
        "daily_profit_loss": "daily_pnl",
        "profit_loss": "profit",
        "net_profit_loss": "net_pnl",
        "total_profit_loss": "profit",
        "percent_profitable": "percent_profitable",
        "flat_to_flat_percent_profitable": "flat_to_flat_percent_profitable",
        "average_quantity_per_flat_to_flat_losing_trade": "avg_quantity_flat_to_flat_losing_trade",
        "largest_trade_quantity": "largest_trade_quantity",
        "largest_flat_to_flat_trade_quantity": "largest_flat_to_flat_trade_quantity",
        "maximum_open_position_quantity": "maximum_open_position_quantity",
        "last_trade_profit_loss": "last_trade_pnl",
        "expectancy": "expectancy",
        "number_of_open_trades": "number_of_open_trades",
        "open_trades_open_quantity": "open_trades_open_quantity",
        "daily_net_profit_loss": "daily_net_pnl",
        "open_avg_price": "open_avg_price",
        "total_fills_daily": "total_fills_daily",
        "runup_daily": "runup_daily",
        "drawdown_daily": "drawdown_daily",
        "closed_profit_loss": "closed_pnl",
        "net_profit_loss_daily": "daily_net_pnl",
    }
    # Sierra's currency-denominated statistics/trade columns often carry a
    # trailing "(C)", which normalizes to "_c". Reuse the base alias so
    # Profit/Loss (C), Commission (C), Daily Profit/Loss (C), etc. map to the
    # same semantic keys as their non-suffixed counterparts.
    base_text = text[:-2] if text.endswith("_c") else text
    return aliases.get(text, aliases.get(base_text, text or "column"))


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    text = str(value).strip().replace(",", "")
    if not text or not re.search(r"[0-9]", text):
        return None
    cleaned = text.replace("%", "").replace("$", "")
    cleaned = cleaned.replace("(", "-").replace(")", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    text = str(value or "").strip()
    if not text:
        return None

    # Sierra Chart Trades exports may append BP (Beginning Position)
    # or EP (Ending Position) to Entry/Exit timestamps, e.g.
    # "2026-08-21 08:34:30.925 BP" and "2026-08-21 08:36:03.350 EP".
    # Those suffixes are provider annotations, not part of the timestamp.
    text = re.sub(r"\s+(?:BP|EP)\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+\[(?:BP|EP)\]\s*$", "", text, flags=re.IGNORECASE)

    candidates = (text, text.replace("/", "-"))
    for candidate in candidates:
        try:
            parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
        except ValueError:
            pass
    for fmt in (
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%m/%d/%Y %H:%M:%S.%f",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
    ):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _cells_from_text_rows(rows: list[dict[str, Any]]) -> list[list[str]]:
    """Parse Sierra saved-report rows across tab, pipe, and comma delimiters.

    Sierra's normal Save Log As format is tab-delimited, but the supplied
    Period Trade Stats artifact is pipe-delimited. The source parser must
    preserve that provider variation rather than treating the entire header
    as one field.
    """
    cells: list[list[str]] = []
    for row in rows:
        text = row.get("text")
        if text is None:
            continue
        line = str(text).rstrip("\r\n")
        if not line.strip():
            continue

        if "\t" in line:
            delimiter = "\t"
        elif "|" in line:
            delimiter = "|"
        else:
            delimiter = ","

        try:
            parsed = next(csv.reader([line], delimiter=delimiter, quotechar='"'))
        except csv.Error:
            parsed = line.split(delimiter)

        # Some Sierra Period Stats exports use a tab-delimited file where the
        # first header cell itself is rendered as ``Period | None``. Split only
        # that first field so chart names and other provider text containing
        # pipes remain intact.
        if delimiter == "\t" and parsed and "|" in parsed[0]:
            first_parts = [part.strip() for part in str(parsed[0]).split("|", 1)]
            parsed = first_parts + parsed[1:]

        cells.append([str(value).strip() for value in parsed])
    return cells


def _header_score(row: Iterable[str]) -> int:
    known = {
        "activity_type", "datetime", "trans_datetime", "symbol", "order_action_source",
        "internal_order_id", "service_order_id", "order_type", "quantity", "buy_sell",
        "price", "price2", "fill_price", "filled_quantity", "order_status", "account_id",
        "open_close", "parent_internal_order_id", "position_quantity", "fill_execution_service_id",
        "high_during_position", "low_during_position", "account_balance", "exchange_order_id",
        "client_order_id", "time_in_force", "username", "is_automated", "trade_type",
        "entry_datetime", "exit_datetime", "entry_price", "exit_price", "trade_quantity",
        "profit", "cumulative_profit_loss", "commission", "high_price_while_open",
        "low_price_while_open", "duration", "metric_name", "net_pnl", "running_pnl",
        "total_profit", "total_loss", "num_trades", "percent_winners", "avg_trade",
        "avg_winner", "avg_loser", "largest_winner", "largest_loser", "drawdown", "runup",
        "equity_peak", "equity_valley", "flat_to_flat_max_open_profit", "flat_to_flat_max_open_loss",
        "chart", "daily_pnl", "open_pnl", "open_quantity", "closed_pnl", "daily_net_pnl",
        "last_trade_pnl", "last_price_used", "order_fills_start_datetime", "account",
        "period", "all_trades", "long_trades", "short_trades", "daily_trades",
        "open_avg_price", "total_fills_daily",
    }
    return sum(1 for value in row if _normalize_header(value) in known)


def _find_header(cells: list[list[str]]) -> tuple[int, list[str]] | None:
    best: tuple[int, list[str], int] | None = None
    for index, row in enumerate(cells):
        score = _header_score(row)
        if score >= 2 and (best is None or score > best[2]):
            best = (index, row, score)
    return (best[0], best[1]) if best else None


def _coerce_common_fields(row: dict[str, Any]) -> dict[str, Any]:
    for key in {
        "quantity", "filled_quantity", "position_quantity", "price", "price2", "fill_price",
        "average_price", "open_price", "current_price", "market_value", "exposure",
        "signed_exposure", "unrealized_pnl", "realized_pnl", "margin_used", "leverage",
        "commission", "profit", "net_pnl", "daily_pnl", "open_pnl", "closed_pnl", "daily_net_pnl",
        "account_balance", "cash_balance", "available_funds", "margin_requirement", "account_value",
        "trade_quantity", "maximum_open_quantity", "maximum_closed_quantity", "cumulative_profit_loss",
        "flat_to_flat_profit_loss", "flat_to_flat_maximum_open_profit", "flat_to_flat_maximum_open_loss",
        "maximum_open_profit", "maximum_open_loss", "entry_efficiency", "exit_efficiency", "total_efficiency",
        "high_during_position", "low_during_position", "high_price_while_open", "low_price_while_open",
        "total_profit", "total_loss", "num_trades", "percent_profitable", "flat_to_flat_percent_profitable",
        "avg_trade", "avg_winner", "avg_loser", "largest_winner", "largest_loser", "drawdown", "runup",
        "percent_winners", "percent_of_total_trades", "equity_peak", "equity_valley", "open_quantity",
        "last_trade_pnl", "last_price_used", "total_quantity_filled", "total_flat_to_flat_trades",
        "bid_price", "ask_price", "last_market_price", "requested_price", "source_position_quantity",
        "trade_fee", "closed_trade_profit_loss", "balance_adjustment_amount", "balance_delta",
        "amount", "fee_amount", "adjustment_amount",
        "trade_quantity", "maximum_open_quantity", "maximum_closed_quantity",
        "flat_to_flat_profit_loss", "flat_to_flat_max_open_profit", "flat_to_flat_max_open_loss",
        "maximum_open_profit", "maximum_open_loss", "entry_efficiency", "exit_efficiency",
        "total_efficiency", "largest_trade_quantity", "largest_flat_to_flat_trade_quantity",
        "maximum_open_position_quantity", "avg_quantity_flat_to_flat_losing_trade",
        "expectancy", "number_of_open_trades", "open_trades_open_quantity",
        "runup_daily", "drawdown_daily", "daily_net_pnl", "percent_profitable",
        "flat_to_flat_percent_profitable", "first_fill", "last_fill", "total_trades",
        "profit_factor", "highest_running_profit", "avg_quantity_flat_to_flat_losing_trade",
        "number_of_open_trades", "open_trades_open_quantity", "largest_trade_quantity",
        "largest_flat_to_flat_trade_quantity", "maximum_open_position_quantity",
    }:
        if key in row:
            value = _number(row.get(key))
            if value is not None:
                row[key] = value

    for key in ("datetime", "trans_datetime", "entry_datetime", "exit_datetime"):
        if key in row:
            parsed = _parse_datetime(row.get(key))
            if parsed is not None:
                row[key] = parsed.isoformat()
                if key == "datetime":
                    row.setdefault("timestamp", row[key])

    # Prefer Sierra's transaction timestamp when it is a real timestamp.
    # TransDateTime is the provider event/transaction timestamp for order/fill
    # rows; the exported zero-time value on Info/Position rows is ignored by the
    # datetime parser and therefore falls back to DateTime.
    trans_timestamp = row.get("trans_datetime")
    if trans_timestamp not in (None, ""):
        row["timestamp"] = trans_timestamp
    return row


def _ensure_sierra_provider_identifiers(
    row: dict[str, Any],
    *,
    evidence_type: str,
) -> dict[str, Any]:
    """
    Populate the generic provider-identifier aliases consumed by the shared
    Provider Reporting -> RawEvidence transport boundary.

    Sierra's native Trade Activity export does not name these fields using the
    UEA transport vocabulary.  For example, an ORDER exposes InternalOrderID
    / ServiceOrderID, a Fills row exposes FillExecutionServiceID, and a
    Positions row generally has no standalone position identifier.  The
    provider boundary is the correct place to translate those native facts.

    No shared UEA validation rule is weakened and no identifier is invented
    where a deterministic provider-scoped identifier cannot be justified.
    """
    activity = str(row.get("activity_type") or "").strip().lower()
    source = str(row.get("order_action_source") or "")
    note = str(row.get("note") or "")
    combined = " | ".join(value for value in (source, note) if value)

    internal_order_id = row.get("internal_order_id")
    service_order_id = row.get("service_order_id")
    fill_execution_id = row.get("fill_execution_service_id")
    exchange_order_id = row.get("exchange_order_id")
    client_order_id = row.get("client_order_id")
    parent_internal_order_id = row.get("parent_internal_order_id")
    account_id = str(row.get("account_id") or row.get("trade_account") or row.get("account") or "").strip()
    if account_id and row.get("account_id") in (None, ""):
        row["account_id"] = account_id
    symbol = str(row.get("symbol") or "").strip()

    # Sierra position rows often reference the fill's InternalOrderID only in
    # the free-text source. Preserve that provider-native relationship.
    referenced_internal = None
    match = re.search(
        r"(?:Fill of InternalOrderID|internal order ID)\s*[: ]\s*(\d+)",
        combined,
        flags=re.IGNORECASE,
    )
    if match:
        referenced_internal = match.group(1)

    if evidence_type == "ORDER":
        row.setdefault("order_id", internal_order_id or service_order_id or exchange_order_id or client_order_id)
        row.setdefault("ticket_id", service_order_id or internal_order_id)
        row.setdefault("external_id", exchange_order_id or client_order_id)
        row.setdefault("parent_order_id", parent_internal_order_id)

        # Sierra exposes the fill execution identifier directly on a filled
        # order row. Preserve it as an explicit execution relationship.
        if fill_execution_id not in (None, ""):
            row.setdefault("execution_id", fill_execution_id)

        # Sierra positions are scoped by Trading Account + Symbol in the
        # Trade Activity position surface. Reuse the same deterministic
        # provider-scoped identity for order -> position linkage.
        if account_id or symbol:
            row.setdefault("position_id", f"sierra-position:{account_id}:{symbol}")

        quantity = _number(row.get("quantity"))
        filled_quantity = _number(row.get("filled_quantity"))
        if quantity is not None and filled_quantity is not None:
            row["remaining_quantity"] = max(quantity - filled_quantity, 0.0)
            row["remaining_quantity_source"] = (
                "deterministic_from_sierra_quantity_and_filled_quantity"
            )

        fill_price = row.get("fill_price")
        status = str(row.get("order_status") or "").strip().lower()
        if fill_price not in (None, "") and filled_quantity not in (None, 0):
            if status in {"filled", "partially filled", "partial fill", "partialfilled"}:
                row.setdefault("average_fill_price", _number(fill_price))
                row.setdefault("average_fill_price_source", "provider_reported_fill_price")

        order_type = str(row.get("order_type") or "").strip().lower()
        price = row.get("price")
        if price not in (None, "") and order_type == "limit":
            row.setdefault("limit_price", _number(price))
        elif price not in (None, "") and "stop" in order_type:
            row.setdefault("stop_price", _number(price))

    elif evidence_type == "EXECUTION":
        # FillExecutionServiceID is Sierra's strongest native execution/fill
        # identifier. Fall back only through Sierra order identifiers that are
        # actually present on the exported fill row.
        row.setdefault(
            "execution_id",
            fill_execution_id or service_order_id or internal_order_id or exchange_order_id,
        )
        row.setdefault("order_id", internal_order_id or service_order_id or exchange_order_id)
        row.setdefault("ticket_id", service_order_id or internal_order_id)
        row.setdefault("external_id", fill_execution_id or exchange_order_id or client_order_id)

        if account_id or symbol:
            row.setdefault("position_id", f"sierra-position:{account_id}:{symbol}")

        signed_position = _number(row.get("position_quantity"))
        if signed_position is not None:
            row["market_position"] = signed_position
            row["position_quantity_signed"] = signed_position

        if row.get("open_close") not in (None, ""):
            row["entry_exit_classification"] = row.get("open_close")

        if row.get("fill_price") is not None:
            row["execution_price"] = row.get("fill_price")

    elif evidence_type == "POSITION":
        # Sierra's Position activity does not expose a dedicated PositionID.
        # The provider semantics are account + symbol position state, so use a
        # deterministic provider-scoped position identity.
        stable_position_id = None
        if account_id or symbol:
            stable_position_id = f"sierra-position:{account_id}:{symbol}"

        row.setdefault("position_id", stable_position_id or referenced_internal)
        row.setdefault("position_source_internal_order_id", referenced_internal)
        row.setdefault("order_id", referenced_internal or internal_order_id or service_order_id)
        row.setdefault("external_id", stable_position_id or referenced_internal)

        # Preserve optional POSITION economics only when the Sierra report
        # explicitly supplied the corresponding field. Never derive these
        # values from unrelated order/fill rows.
        for target, aliases in {
            "average_price": ("average_price", "open_avg_price"),
            "open_price": ("open_price", "average_price", "open_avg_price"),
            "current_price": ("current_price", "last_price_used"),
            "market_value": ("market_value",),
            "exposure": ("exposure", "signed_exposure"),
            "unrealized_pnl": ("unrealized_pnl", "open_pnl"),
            "realized_pnl": ("realized_pnl", "closed_pnl"),
            "margin_used": ("margin_used", "used_margin"),
            "leverage": ("leverage",),
        }.items():
            if row.get(target) in (None, ""):
                for alias in aliases:
                    if row.get(alias) not in (None, ""):
                        row[target] = row[alias]
                        break

        signed = row.get("position_quantity")
        signed_num = _number(signed)
        if signed_num is not None:
            row["position_quantity_signed"] = signed_num
            row["market_position"] = signed_num
            row["quantity"] = abs(signed_num)
            row["side"] = (
                "Buy" if signed_num > 0 else
                "Sell" if signed_num < 0 else
                "Flat"
            )
            row["buy_sell"] = row["side"]
            row["direction"] = (
                "Long" if signed_num > 0 else
                "Short" if signed_num < 0 else
                "Flat"
            )
            row["position_status"] = "Open" if signed_num != 0 else "Flat"
            row["status"] = row["position_status"]

    return row





def _sierra_position_key(row: dict[str, Any]) -> str | None:
    """Return a deterministic account+symbol key for Sierra position lifecycle correlation."""
    account = str(
        row.get("account_id")
        or row.get("trade_account")
        or row.get("account")
        or ""
    ).strip()
    symbol = str(row.get("symbol") or "").strip()
    if not account and not symbol:
        return None
    return f"{account}:{symbol}"


def _sierra_execution_timestamp(row: dict[str, Any]) -> datetime | None:
    """Return the provider transaction timestamp carried by a Sierra fill/execution row."""
    # TransDateTime is the provider transaction/event timestamp for Sierra
    # order/fill rows. Fall back only to the activity row's DateTime/timestamp
    # when TransDateTime is absent or unparsable.
    for key in ("trans_datetime", "datetime", "timestamp"):
        parsed = _parse_datetime(row.get(key))
        if parsed is not None:
            return parsed
    return None


def _sierra_execution_events(
    rows: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Index Sierra provider execution events by their native InternalOrderID."""
    events: dict[str, list[dict[str, Any]]] = {}

    for row in rows:
        if str(row.get("evidence_type") or "").upper() != "EXECUTION":
            continue

        internal_id = str(row.get("internal_order_id") or "").strip()
        action = str(row.get("open_close") or "").strip().lower()
        event_timestamp = _sierra_execution_timestamp(row)

        if not internal_id or action not in {"open", "close"} or event_timestamp is None:
            continue

        events.setdefault(internal_id, []).append(
            {
                "action": action,
                "timestamp": event_timestamp,
                "execution_id": (
                    row.get("execution_id")
                    or row.get("fill_execution_service_id")
                    or internal_id
                ),
            }
        )

    return events


def _select_sierra_lifecycle_event(
    events: list[dict[str, Any]] | None,
    *,
    action: str,
) -> dict[str, Any] | None:
    """Select a deterministic provider-native Open/Close event for one InternalOrderID."""
    if not events:
        return None

    candidates = [event for event in events if event.get("action") == action]
    if not candidates:
        return None

    if action == "open":
        return min(candidates, key=lambda event: event["timestamp"])
    return max(candidates, key=lambda event: event["timestamp"])


def _correlate_sierra_position_lifecycle(rows: list[dict[str, Any]]) -> None:
    """
    Correlate Sierra POSITION observations with provider-native Fills.

    The Sierra POSITION row that changes the position quantity retains the
    provider's ``Fill of InternalOrderID: <id>`` relationship. The matching
    Fills row contains the provider-native ``OpenClose`` classification and
    ``TransDateTime``. This helper indexes those Fills first, then resolves
    each POSITION row through its explicit provider InternalOrderID.

    Service-position updates and later zero-quantity housekeeping/removal rows
    do not carry an InternalOrderID. They inherit the lifecycle state already
    established by the preceding provider-linked POSITION event for the same
    account+symbol.

    No Desktop/DTC/Gateway state is consulted and no generic observation
    timestamp is converted into a lifecycle endpoint.
    """
    execution_events = _sierra_execution_events(rows)
    lifecycle_by_key: dict[str, dict[str, Any]] = {}

    for row in rows:
        if str(row.get("evidence_type") or "").upper() != "POSITION":
            continue

        key = _sierra_position_key(row)
        if key is None:
            continue

        quantity = _number(row.get("position_quantity"))
        if quantity is None:
            quantity = _number(row.get("source_position_quantity"))
        if quantity is None:
            continue

        state = lifecycle_by_key.setdefault(
            key,
            {
                "opened_at": None,
                "closed_at": None,
                "open_execution_id": None,
                "close_execution_id": None,
            },
        )

        internal_id = str(
            row.get("position_source_internal_order_id")
            or ""
        ).strip()

        linked_events = execution_events.get(internal_id)
        open_event = _select_sierra_lifecycle_event(
            linked_events,
            action="open",
        )
        close_event = _select_sierra_lifecycle_event(
            linked_events,
            action="close",
        )

        if quantity != 0:
            # A POSITION row linked to an Open fill starts the provider-native
            # lifecycle. If a prior lifecycle is already completed, this is a
            # new lifecycle for the same account+symbol.
            if open_event is not None:
                if state.get("closed_at") is not None:
                    state.update(
                        {
                            "opened_at": None,
                            "closed_at": None,
                            "open_execution_id": None,
                            "close_execution_id": None,
                        }
                    )
                state["opened_at"] = open_event["timestamp"]
                state["open_execution_id"] = open_event["execution_id"]

            # An open POSITION must never expose a close timestamp.
            row.pop("closed_at", None)

            if state.get("opened_at") is not None:
                row["opened_at"] = state["opened_at"].isoformat()
                row["position_lifecycle_source"] = (
                    "sierra_provider_fill_openclose_correlation"
                )
                if state.get("open_execution_id") not in (None, ""):
                    row["position_open_execution_id"] = state["open_execution_id"]

        else:
            # A provider-linked Close fill becomes the lifecycle endpoint only
            # on the POSITION row that confirms the resulting quantity is zero.
            if close_event is not None:
                state["closed_at"] = close_event["timestamp"]
                state["close_execution_id"] = close_event["execution_id"]

            if state.get("opened_at") is not None:
                row["opened_at"] = state["opened_at"].isoformat()
            if state.get("closed_at") is not None:
                row["closed_at"] = state["closed_at"].isoformat()

            if row.get("opened_at") is not None or row.get("closed_at") is not None:
                row["position_lifecycle_source"] = (
                    "sierra_provider_fill_openclose_correlation"
                )
                if state.get("open_execution_id") not in (None, "") and row.get("opened_at") is not None:
                    row["position_open_execution_id"] = state["open_execution_id"]
                if state.get("close_execution_id") not in (None, "") and row.get("closed_at") is not None:
                    row["position_close_execution_id"] = state["close_execution_id"]


def _activity_evidence_type(activity: str, *, default: str = "ACTIVITY") -> str:
    """Map Sierra's documented Trade Activity Type values to canonical evidence types."""
    text = str(activity or "").strip().lower()
    compact = re.sub(r"[^a-z0-9]+", "", text)
    exact = {
        "orders": "ORDER",
        "order": "ORDER",
        "orderstatuschanges": "ORDER",
        "fills": "EXECUTION",
        "fill": "EXECUTION",
        "orderfills": "EXECUTION",
        "positions": "POSITION",
        "position": "POSITION",
        "positionupdates": "POSITION",
        "accountbalance": "BALANCE",
        "accountbalances": "BALANCE",
        "accountbalanceupdates": "BALANCE",
        "info": "ACTIVITY",
        "audittrail": "ACTIVITY",
        "allactivity": "ACTIVITY",
    }
    if compact in exact:
        return exact[compact]
    if "accountbalance" in compact or "balanceupdate" in compact:
        return "BALANCE"
    if "fill" in compact:
        return "EXECUTION"
    if "position" in compact:
        return "POSITION"
    if "order" in compact or "pending" in compact or "cancel" in compact or "modify" in compact:
        return "ORDER"
    return default


def _extract_provider_text_fields(row: dict[str, Any]) -> None:
    """Extract deterministic provider-native details embedded in Sierra free text."""
    source = str(row.get("order_action_source") or "")
    note = str(row.get("note") or "")
    combined = " | ".join(value for value in (source, note) if value)

    patterns: tuple[tuple[str, str, type], ...] = (
        (r"DTC client #(\d+)", "dtc_client_id", str),
        (r"Username:([^|\s]+)", "source_username", str),
        (r"Bid:\s*([-+]?\d+(?:\.\d+)?)", "bid_price", float),
        (r"Ask:\s*([-+]?\d+(?:\.\d+)?)", "ask_price", float),
        (r"Last:\s*([-+]?\d+(?:\.\d+)?)", "last_market_price", float),
        (r"Requested Price:\s*([-+]?\d+(?:\.\d+)?)", "requested_price", float),
        (r"Current Position quantity:\s*([-+]?\d+(?:\.\d+)?)", "source_position_quantity", float),
        (r"Updated (?:Internal|Service) Position Quantity to\s*([-+]?\d+(?:\.\d+)?)", "source_position_quantity", float),
        # Sierra emits a final Position row such as "Removing Position with quantity of 0"
        # with a blank PositionQuantity column. Preserve the explicit provider-reported
        # zero so downstream POSITION normalization can deterministically expose
        # quantity=0, side/direction=Flat, and position_status=Flat.
        (r"Removing Position with quantity of\s*([-+]?\d+(?:\.\d+)?)", "source_position_quantity", float),
        (r"Transaction ID:\s*([^\s|]+)", "transaction_id", str),
    )
    for pattern, key, caster in patterns:
        match = re.search(pattern, combined, flags=re.IGNORECASE)
        if not match:
            continue
        try:
            row[key] = caster(match.group(1))
        except (TypeError, ValueError):
            row[key] = match.group(1)

    server_match = re.search(
        r"(?:Sierra Chart\.\s*)?(\d{1,3}(?:\.\d{1,3}){3})\b",
        combined,
        flags=re.IGNORECASE,
    )
    if server_match:
        row.setdefault("server_name", server_match.group(1))
        row.setdefault("broker_server", server_match.group(1))

    username_match = re.search(r"Username[:\s]+([^|\s]+)", combined, flags=re.IGNORECASE)
    if username_match:
        row.setdefault("username", username_match.group(1))
        row.setdefault("source_username", username_match.group(1))

    symbol_match = re.search(
        r"(?:Symbol[:\s]+|Qty[:\s]*[-+]?\d+(?:\.\d+)?\.?\s+)([A-Za-z0-9._/-]+)",
        combined,
        flags=re.IGNORECASE,
    )
    if symbol_match:
        parsed_symbol = symbol_match.group(1).rstrip(".,;:|)")
        if row.get("symbol") in (None, ""):
            row["symbol"] = parsed_symbol

    activity_text = re.sub(
        r"[^a-z0-9]+",
        "",
        str(row.get("activity_type") or "").strip().lower(),
    )
    if row.get("source_position_quantity") is not None and "position" in activity_text:
        if row.get("position_quantity") in (None, ""):
            row["position_quantity"] = row.get("source_position_quantity")
        if row.get("position_quantity_signed") in (None, ""):
            row["position_quantity_signed"] = row.get("source_position_quantity")

    currency_match = re.search(r"(?:Currency|currency)[:\s]+([A-Z]{3})\b", combined)
    if currency_match:
        row["currency"] = currency_match.group(1)

    fee_match = re.search(r"Trade Fee:\s*([-+]?\d+(?:\.\d+)?)\s*([A-Z]{3})?", combined, flags=re.IGNORECASE)
    if fee_match:
        row["trade_fee"] = float(fee_match.group(1))
        if fee_match.group(2):
            row["trade_fee_currency"] = fee_match.group(2).upper()

    pnl_match = re.search(
        r"Closed Trade Profit/Loss:\s*([-+]?\d+(?:\.\d+)?)\s*([A-Z]{3})?",
        combined,
        flags=re.IGNORECASE,
    )
    if pnl_match:
        row["closed_trade_profit_loss"] = float(pnl_match.group(1))
        if pnl_match.group(2):
            row.setdefault("currency", pnl_match.group(2).upper())
        row["realized_pnl"] = float(pnl_match.group(1))

    adjustment_match = re.search(
        r"Cash balance adjustment:\s*([-+]?\d+(?:\.\d+)?)\s*([A-Z]{3})?",
        combined,
        flags=re.IGNORECASE,
    )
    if adjustment_match:
        row["balance_adjustment_amount"] = float(adjustment_match.group(1))
        if adjustment_match.group(2):
            row["balance_adjustment_currency"] = adjustment_match.group(2).upper()
            row.setdefault("currency", adjustment_match.group(2).upper())
        row["activity_kind"] = "BALANCE_ADJUSTMENT"

    # Explicit financial activity semantics must win over generic balance/session
    # labels so BALANCE and FEE evidence retain their provider meaning.
    lower_combined = combined.lower()
    if row.get("trade_fee") is not None:
        row["activity_kind"] = "TRADE_FEE"
    elif row.get("closed_trade_profit_loss") is not None:
        row["activity_kind"] = "CLOSED_TRADE_PNL"
    elif row.get("balance_adjustment_amount") is not None:
        row["activity_kind"] = "BALANCE_ADJUSTMENT"
    elif "account balance data request" in lower_combined:
        row.setdefault("activity_kind", "BALANCE_SNAPSHOT")
    elif "connected to server" in lower_combined:
        row.setdefault("activity_kind", "CONNECTION_ESTABLISHED")
    elif "disconnected from server" in lower_combined:
        row.setdefault("activity_kind", "CONNECTION_CLOSED")
    elif "open orders" in lower_combined:
        row.setdefault("activity_kind", "OPEN_ORDERS_SYNC")
    elif "trade positions" in lower_combined:
        row.setdefault("activity_kind", "POSITIONS_SYNC")
    elif "trade simulation mode" in lower_combined:
        row.setdefault("activity_kind", "SIMULATION_STATE")
    elif "transaction id" in lower_combined:
        row.setdefault("activity_kind", "BALANCE_TRANSACTION")



_SIERRA_OPERATIONAL_INFO_PATTERNS = (
    r"^connected to server$",
    r"^disconnected from server$",
    r"^begin of full open orders update from service",
    r"^end of full open orders update from service",
    r"^flagging orders waiting for service update",
    r"^setting orders waiting for service update",
    r"^open orders request for trading service",
    r"^requested open orders from trading service$",
    r"trade positions reported by dtc server",
    r"no trade positions reported by dtc server",
    r"received first trade positions report from dtc server",
    r"received last trade positions report from dtc server",
    r"trade simulation mode has been ",
    r"flagging to reload trades list in charts",
    r"^account balance adjustment complete\.",
    r"^current account balance data request$",
)


def _is_operational_sierra_info(row: dict[str, Any]) -> bool:
    """Identify Sierra session/refresh telemetry that should not become ACTIVITY evidence."""
    source = str(row.get("order_action_source") or "").strip()
    note = str(row.get("note") or "").strip()
    message = " | ".join(part for part in (source, note) if part).strip().lower()
    if not message:
        return False
    return any(
        re.search(pattern, message, flags=re.IGNORECASE)
        for pattern in _SIERRA_OPERATIONAL_INFO_PATTERNS
    )


def _typed_activity_rows(cells: list[list[str]], *, include_only_fills: bool = False) -> list[dict[str, Any]]:
    found = _find_header(cells)
    if found is None:
        return []
    header_index, header = found
    headers = [_normalize_header(value) for value in header]
    output: list[dict[str, Any]] = []
    for row_index, values in enumerate(cells[header_index + 1 :], start=header_index + 1):
        if not any(str(value).strip() for value in values):
            continue
        row: dict[str, Any] = {
            "record_type": "sierra_activity",
            "source_row_index": row_index,
            "sierra_report_surface": "trade_activity",
        }
        for index, value in enumerate(values):
            if index < len(headers):
                row[headers[index]] = str(value).strip()

        evidence_type = _activity_evidence_type(row.get("activity_type"))
        _ensure_sierra_provider_identifiers(row, evidence_type=evidence_type)
        if include_only_fills and evidence_type != "EXECUTION":
            continue
        row["evidence_type"] = evidence_type
        if row.get("account_id") in (None, "", "None", "none", "No account specified"):
            trade_account = row.get("trade_account")
            row["account_id"] = (
                None
                if str(trade_account or "").strip().lower() in {"", "none", "no account specified"}
                else trade_account
            )
        _extract_provider_text_fields(row)

        if evidence_type == "POSITION":
            signed = _number(row.get("position_quantity"))
            if signed is None:
                signed = _number(row.get("source_position_quantity"))
            if signed is not None:
                row["position_quantity"] = signed
                row["position_quantity_signed"] = signed
                row["market_position"] = signed
                row["quantity"] = abs(signed)
                row["side"] = "Buy" if signed > 0 else ("Sell" if signed < 0 else "Flat")
                row["buy_sell"] = row["side"]
                row["direction"] = "Long" if signed > 0 else ("Short" if signed < 0 else "Flat")
                row["position_status"] = "Open" if signed != 0 else "Flat"
                row["status"] = row["position_status"]

        # Sierra's Info rows are often session/refresh telemetry. Suppress only
        # known operational messages; preserve any non-operational provider Info
        # as ACTIVITY evidence.
        if evidence_type == "ACTIVITY" and _is_operational_sierra_info(row):
            continue

        # Preserve Sierra fee/P&L semantics as explicit row fields. These are
        # provider-reported values and must not be reconstructed downstream.
        if row.get("trade_fee") is not None:
            row.setdefault("fee_amount", row.get("trade_fee"))
            row.setdefault("amount", row.get("trade_fee"))
            row.setdefault("commission", row.get("trade_fee"))
        if row.get("trade_fee_currency") not in (None, ""):
            row.setdefault("currency", row.get("trade_fee_currency"))
            row.setdefault("account_currency", row.get("trade_fee_currency"))
        if row.get("closed_trade_profit_loss") is not None:
            row.setdefault("closed_trade_profit_loss", row.get("closed_trade_profit_loss"))
            row.setdefault("realized_pnl", row.get("closed_trade_profit_loss"))

        if evidence_type == "BALANCE" and row.get("fill_execution_service_id") not in (None, ""):
            # Sierra's Trade Activity export uses the FillExecutionServiceID
            # column on Account Balance rows for the balance transaction sequence
            # identifier. Preserve the native column and expose the semantic alias.
            row.setdefault("transaction_id", row.get("fill_execution_service_id"))
        row = _coerce_common_fields(row)
        row["provider_reference"] = (
            row.get("fill_execution_service_id")
            or row.get("service_order_id")
            or row.get("exchange_order_id")
            or row.get("internal_order_id")
            or row.get("transaction_id")
            or row.get("account_id")
        )
        if evidence_type == "BALANCE" and row.get("account_balance") not in (None, ""):
            row.setdefault("balance", row["account_balance"])
            row.setdefault("cash_balance", row["account_balance"])
        output.append(row)
    # Cross-correlate only on explicit Sierra-native identifiers already present
    # in the same Trade Activity export. This is not heuristic matching.
    orders_by_fill_id: dict[str, dict[str, Any]] = {}
    orders_by_internal_order: dict[str, dict[str, Any]] = {}
    executions_by_internal_order: dict[str, dict[str, Any]] = {}
    positions_by_internal_order: dict[str, dict[str, Any]] = {}

    def _merge_provider_context(target: dict[str, Any], source: dict[str, Any]) -> None:
        # Preserve the strongest non-empty provider context seen across all
        # explicit order rows for the same Sierra identifier. A later
        # "Filled" row can legitimately omit the server/client annotation
        # present on an earlier "New" row, so last-row-wins would lose data.
        for field in (
            "server_name",
            "broker_server",
            "username",
            "source_username",
            "parent_order_id",
            "position_quantity",
            "client_order_id",
            "time_in_force",
        ):
            if target.get(field) in (None, "") and source.get(field) not in (None, ""):
                target[field] = source[field]

    for candidate in output:
        fill_id = str(candidate.get("fill_execution_service_id") or "").strip()
        internal_id = str(candidate.get("internal_order_id") or "").strip()

        if candidate.get("evidence_type") == "ORDER" and internal_id:
            existing_internal = orders_by_internal_order.get(internal_id)
            if existing_internal is None:
                orders_by_internal_order[internal_id] = candidate
            else:
                _merge_provider_context(existing_internal, candidate)
                status = str(candidate.get("order_status") or "").strip().lower()
                existing_status = str(existing_internal.get("order_status") or "").strip().lower()
                if status == "filled" or existing_status != "filled":
                    orders_by_internal_order[internal_id] = candidate
                    _merge_provider_context(orders_by_internal_order[internal_id], existing_internal)

        if fill_id and candidate.get("evidence_type") == "ORDER":
            existing = orders_by_fill_id.get(fill_id)
            if existing is None:
                orders_by_fill_id[fill_id] = candidate
            else:
                _merge_provider_context(existing, candidate)
                status = str(candidate.get("order_status") or "").strip().lower()
                existing_status = str(existing.get("order_status") or "").strip().lower()
                if status == "filled" or existing_status != "filled":
                    previous = dict(existing)
                    orders_by_fill_id[fill_id] = candidate
                    _merge_provider_context(orders_by_fill_id[fill_id], previous)

        if not internal_id:
            match = re.search(
                r"(?:Fill of InternalOrderID|internal order ID)\s*[: ]\s*(\d+)",
                " | ".join(str(candidate.get(k) or "") for k in ("order_action_source", "note")),
                flags=re.IGNORECASE,
            )
            internal_id = match.group(1) if match else ""

        if internal_id and candidate.get("evidence_type") == "EXECUTION":
            executions_by_internal_order[internal_id] = candidate
        elif internal_id and candidate.get("evidence_type") == "POSITION":
            positions_by_internal_order[internal_id] = candidate

    # Resolve provider-native POSITION lifecycle timestamps before projecting
    # execution/position relationships back onto individual rows.
    _correlate_sierra_position_lifecycle(output)

    for row in output:
        evidence_type = row.get("evidence_type")
        fill_id = str(row.get("fill_execution_service_id") or "").strip()
        internal_id = str(row.get("internal_order_id") or row.get("position_source_internal_order_id") or "").strip()

        if evidence_type == "EXECUTION":
            order_context = orders_by_fill_id.get(fill_id) or orders_by_internal_order.get(internal_id)
            if order_context:
                for field in ("server_name", "broker_server", "username", "source_username", "parent_order_id"):
                    if row.get(field) in (None, "") and order_context.get(field) not in (None, ""):
                        row[field] = order_context[field]
                if row.get("market_position") in (None, "") and order_context.get("position_quantity") not in (None, ""):
                    row["market_position"] = _number(order_context.get("position_quantity"))
                    row["market_position_source"] = "sierra_order_row_explicit_identifier_context"

            position_context = positions_by_internal_order.get(internal_id)
            if position_context and position_context.get("position_quantity") is not None:
                row["market_position"] = _number(position_context.get("position_quantity"))
                row["market_position_source"] = "sierra_position_row_fill_of_internal_order_id"

        elif evidence_type == "POSITION":
            # Final defensive normalization for Sierra Position rows. The raw
            # provider parser already extracts Updated Internal/Service Position
            # Quantity, while _correlate_sierra_position_lifecycle above supplies
            # only provider-native lifecycle timestamps that were deterministically
            # correlated from the same Trade Activity artifact.
            if row.get("position_quantity") in (None, "") and row.get("source_position_quantity") not in (None, ""):
                row["position_quantity"] = row.get("source_position_quantity")
            signed_num = _number(row.get("position_quantity"))
            if signed_num is not None:
                row["position_quantity_signed"] = signed_num
                row["market_position"] = signed_num
                row["quantity"] = abs(signed_num)
                row["side"] = "Buy" if signed_num > 0 else ("Sell" if signed_num < 0 else "Flat")
                row["buy_sell"] = row["side"]
                row["direction"] = "Long" if signed_num > 0 else ("Short" if signed_num < 0 else "Flat")
                row["position_status"] = "Open" if signed_num != 0 else "Flat"
                row["status"] = row["position_status"]

            for target, aliases in {
                "average_price": ("average_price", "open_avg_price"),
                "open_price": ("open_price", "average_price", "open_avg_price"),
                "current_price": ("current_price", "last_price_used"),
                "market_value": ("market_value",),
                "exposure": ("exposure", "signed_exposure"),
                "unrealized_pnl": ("unrealized_pnl", "open_pnl"),
                "realized_pnl": ("realized_pnl", "closed_pnl"),
                "margin_used": ("margin_used", "used_margin"),
                "leverage": ("leverage",),
            }.items():
                if row.get(target) in (None, ""):
                    for alias in aliases:
                        if row.get(alias) not in (None, ""):
                            row[target] = row[alias]
                            break

            execution_context = executions_by_internal_order.get(internal_id)
            if execution_context:
                if row.get("execution_id") in (None, "") and execution_context.get("execution_id") not in (None, ""):
                    row["execution_id"] = execution_context["execution_id"]
                    row["execution_id_source"] = "sierra_fill_row_same_internal_order_id"
                if row.get("order_id") in (None, "") and internal_id:
                    row["order_id"] = internal_id

    previous_balance: dict[str, float] = {}
    expanded: list[dict[str, Any]] = []
    for row in output:
        if row.get("evidence_type") == "BALANCE" and row.get("account_balance") not in (None, ""):
            account = str(row.get("account_id") or "")
            current = _number(row.get("account_balance"))
            if current is not None and account:
                if account in previous_balance:
                    row["balance_delta"] = current - previous_balance[account]
                    row["balance_delta_source"] = "deterministic_sequence_of_provider_account_balance_values"
                previous_balance[account] = current

            note = str(row.get("order_action_source") or "") + " | " + str(row.get("note") or "")
            if row.get("balance_adjustment_amount") is not None:
                adjustment = dict(row)
                adjustment["evidence_type"] = "ADJUSTMENT"
                adjustment["record_type"] = "sierra_adjustment"
                adjustment["activity_kind"] = "BALANCE_ADJUSTMENT"
                adjustment["amount"] = row.get("balance_adjustment_amount")
                adjustment["adjustment_amount"] = row.get("balance_adjustment_amount")
                adjustment["source_evidence_type"] = "BALANCE"
                adjustment["provider_reference"] = row.get("transaction_id") or row.get("provider_reference")
                expanded.append(adjustment)
            if row.get("trade_fee") is not None:
                fee = dict(row)
                fee["evidence_type"] = "FEE_COMMISSION"
                fee["record_type"] = "sierra_fee"
                fee["activity_kind"] = "TRADE_FEE"
                fee["amount"] = row.get("trade_fee")
                fee["fee_amount"] = row.get("trade_fee")
                fee["commission"] = row.get("trade_fee")
                fee["source_evidence_type"] = "BALANCE"
                fee["provider_reference"] = row.get("transaction_id") or row.get("provider_reference")
                expanded.append(fee)
        expanded.append(row)
    return expanded



def _trade_side_from_type(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if "long" in text or text in {"buy", "b", "long trade"}:
        return "Buy"
    if "short" in text or text in {"sell", "s", "short trade"}:
        return "Sell"
    return None


def _stable_trade_reference(row: dict[str, Any], row_index: int) -> str:
    """Deterministic provider-derived trade reference for Sierra Trades rows."""
    import hashlib
    parts = [
        row.get("symbol"),
        row.get("account_id"),
        row.get("trade_type"),
        row.get("entry_datetime"),
        row.get("exit_datetime"),
        row.get("entry_price"),
        row.get("exit_price"),
        row.get("trade_quantity"),
        row.get("profit"),
        row.get("commission"),
        row_index,
    ]
    payload = "|".join("" if value is None else str(value) for value in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]
    return f"sierra-trade:{digest}"


def _finalize_trade_row(row: dict[str, Any], row_index: int) -> dict[str, Any]:
    _coerce_common_fields(row)
    if row.get("account_id") in (None, "", "None", "none", "No account specified"):
        row["account_id"] = None

    # UEA canonical semantic validation requires a TRADE event timestamp.
    # Sierra's Trades surface does not expose a generic "timestamp" column;
    # the entry timestamp is the primary semantic event time, with the exit
    # timestamp as a deterministic fallback for an exit-only/closed row.
    row.setdefault(
        "timestamp",
        row.get("entry_datetime") or row.get("exit_datetime"),
    )
    row.setdefault("quantity", row.get("trade_quantity"))
    row.setdefault("volume", row.get("trade_quantity"))
    row.setdefault("side", _trade_side_from_type(row.get("trade_type")))

    # Sierra's Trades surface gives one provider-calculated entry price and
    # one provider-calculated exit price per trade. Average entry/exit are
    # therefore safe aliases to those explicit provider values for this
    # single-entry/single-exit Trade row; record the derivation explicitly.
    if row.get("entry_price") not in (None, ""):
        row.setdefault("average_entry_price", _number(row.get("entry_price")))
        row.setdefault("average_entry_price_source", "provider_trade_entry_price")
    if row.get("exit_price") not in (None, ""):
        row.setdefault("average_exit_price", _number(row.get("exit_price")))
        row.setdefault("average_exit_price_source", "provider_trade_exit_price")
    if row.get("profit") not in (None, ""):
        row.setdefault("realized_pnl", _number(row.get("profit")))
        row.setdefault("net_pnl", _number(row.get("profit")))
    if row.get("exit_datetime") not in (None, ""):
        row.setdefault("trade_status", "Closed")
        row.setdefault("status", "Closed")
    elif row.get("entry_datetime") not in (None, ""):
        row.setdefault("trade_status", "Open")
        row.setdefault("status", "Open")
    reference = _stable_trade_reference(row, row_index)
    # Sierra does not expose a standalone native Trade ID in this saved Trades
    # surface. UEA still requires a provider/native identifier for TRADE, so
    # create a deterministic provider-derived trade identifier and explicitly
    # mark its provenance as derived rather than native.
    row.setdefault("trade_id", reference)
    row.setdefault("trade_reference", reference)
    row.setdefault("provider_trade_id", None)
    row.setdefault("trade_identifier_source", "DERIVED_FROM_PROVIDER_TRADE_ROW")
    row.setdefault("trade_identifier_native", False)
    row.setdefault("provider_reference", reference)
    row.setdefault("native_identifier", reference)
    return row


def _clean_trade_symbol(value: Any, account_id: Any = None) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    account = str(account_id or "").strip()
    if account and text.endswith(f" ({account})"):
        text = text[: -(len(account) + 3)].strip()
    # Sierra may emit XAUUSD (TTLTEST01) even when Account is a separate column.
    match = re.match(r"^(.*?)\s+\(([^)]+)\)$", text)
    if match and (not account or match.group(2).strip() == account):
        return match.group(1).strip()
    return text


def _parse_stats_value(value: Any) -> Any:
    numeric = _number(value)
    return numeric if numeric is not None else str(value).strip()


def _typed_trades_rows(cells: list[list[str]]) -> list[dict[str, Any]]:
    found = _find_header(cells)
    if found is None:
        return _typed_label_value_rows(
            cells,
            report_surface="trades",
            evidence_type="TRADE",
            aggregate=True,
        )

    header_index, header = found
    headers = [_normalize_header(value) for value in header]
    output: list[dict[str, Any]] = []

    for row_index, values in enumerate(
        cells[header_index + 1 :],
        start=header_index + 1,
    ):
        if not any(str(value).strip() for value in values):
            continue

        first = str(values[0] or "").strip().lower()
        joined_row_text = " ".join(str(value or "").strip().lower() for value in values if str(value or "").strip())
        if (
            first in {"total", "totals"}
            or first.startswith("total:")
            or joined_row_text.startswith("total:")
        ):
            continue

        row = {
            "record_type": "sierra_trades",
            "sierra_report_surface": "trades",
            "evidence_type": "TRADE",
            "source_row_index": row_index,
        }

        for index, value in enumerate(values):
            if index >= len(headers):
                continue
            key = headers[index]
            if key == "column":
                continue
            text = str(value).strip()
            if text == "":
                continue
            row[key] = text

        _coerce_common_fields(row)
        _apply_sierra_report_aliases(row)

        if row.get("account_id") in (None, ""):
            row["account_id"] = row.get("account") or row.get("trade_account")

        row["symbol"] = _clean_trade_symbol(
            row.get("symbol"),
            row.get("account_id"),
        )

        # Sierra labels trade times with BP/EP suffixes. Preserve the provider
        # timestamp in the canonical entry/exit fields while keeping the
        # suffix-specific raw strings in the source record.
        if row.get("entry_datetime") in (None, "") and row.get("trade_date") and row.get("trade_time"):
            row["entry_datetime"] = f"{row['trade_date']} {row['trade_time']}"

        output.append(_finalize_trade_row(row, row_index))

    return output


_SIERRA_REPORT_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    # P/L and point-in-time statistics.
    "daily_pnl": ("daily_profit_loss", "daily_p_l", "daily_pl"),
    "open_pnl": ("open_profit_loss", "open_p_l", "open_pl"),
    "closed_pnl": ("closed_profit_loss", "closed_p_l", "closed_pl"),
    "daily_net_pnl": ("daily_net_profit_loss", "daily_net_p_l", "daily_net_pl"),
    "last_trade_pnl": ("last_trade_profit_loss", "last_trade_p_l", "last_trade_pl"),
    "last_price_used": ("last_price", "last_trade_price"),
    "total_profit": ("closed_trades_total_profit", "total_profit_loss"),
    "total_loss": ("closed_trades_total_loss", "total_loss_amount", "total_loss"),
    # Counts and quantity.
    "open_quantity": ("open_trades_open_quantity", "open_position_quantity"),
    "open_avg_price": ("open_average_price", "open_avg"),
    "total_fills_daily": ("total_fills", "daily_fills", "number_of_fills", "fills"),
    "num_trades": ("total_trades", "number_of_trades", "number_of_trade", "num_trades"),
    "total_quantity_filled": ("total_filled_quantity", "total_quantity"),
    "total_flat_to_flat_trades": ("total_flattoflat_trades", "total_flat_to_flat"),
    # Provider terminology variants.
    "percent_profitable": ("percent_profitable", "percent_winners"),
    "flat_to_flat_percent_profitable": (
        "flat_to_flat_percent_profitable",
        "flattoflat_percent_profitable",
    ),
    "drawdown": ("maximum_drawdown", "max_drawdown", "drawdown", "drawdown_daily"),
    "runup": ("maximum_runup", "max_runup", "runup", "runup_daily"),
    "equity_peak": ("peak_equity", "highest_equity", "equity_high"),
    "equity_valley": ("valley_equity", "lowest_equity", "equity_low"),
    "maximum_open_profit": ("max_open_profit",),
    "maximum_open_loss": ("max_open_loss",),
    "average_trade": ("average_trade_profit_loss",),
    "avg_winner": ("average_winning_trade",),
    "avg_loser": ("average_losing_trade",),
    "largest_winner": ("largest_winning_trade",),
    "largest_loser": ("largest_losing_trade",),
    "order_fills_start_datetime": ("order_fills_start_date_time",),
    "first_fill": ("first_fill_time",),
    "last_fill": ("last_fill_time",),
    "commission": ("total_commissions",),
}


def _apply_sierra_report_aliases(row: dict[str, Any]) -> dict[str, Any]:
    """Promote equivalent Sierra report labels to stable canonical UI keys.

    This is deliberately provider-boundary normalization: it preserves the
    original normalized field and only adds a canonical alias when the canonical
    key is absent. No values are calculated here.
    """
    for canonical, candidates in _SIERRA_REPORT_FIELD_ALIASES.items():
        if row.get(canonical) not in (None, ""):
            continue
        for candidate in candidates:
            value = row.get(candidate)
            if value not in (None, ""):
                row[canonical] = value
                break

    # Sierra Trade Statistics can explicitly report symbol/account scope without
    # exposing a concrete instrument. Preserve that provider scope separately;
    # do not relabel a scope as a concrete symbol.

    # Account statistics/other structured surfaces may normalize the native
    # account column to account_id. Retain the provider value as account_name
    # only when the report itself supplied a distinct account_name.
    if row.get("account_name") in (None, "") and row.get("broker_account_name") not in (None, ""):
        row["account_name"] = row["broker_account_name"]

    return row


def _parse_trade_statistics(cells: list[list[str]]) -> list[dict[str, Any]]:
    """Parse Sierra's vertical Trade Statistics table into one CUSTOM record.

    The actual Sierra export contains:
      - a metadata header block,
      - a four-column group header (All/Long/Short/Daily),
      - metric rows,
      - and two small frequency tables at the end.

    This must be represented as one provider-derived evidence record rather
    than one evidence record per metric.
    """
    aggregate: dict[str, Any] = {
        "record_type": "sierra_trade_statistics",
        "sierra_report_surface": "trade_statistics",
        "evidence_type": "CUSTOM",
    }

    group_header_index: int | None = None
    group_headers: list[str] = []

    for idx, row in enumerate(cells):
        normalized = [_normalize_header(value) for value in row]
        token_set = set(normalized)
        if {
            "all_trades",
            "long_trades",
            "short_trades",
            "daily_trades",
        }.issubset(token_set):
            group_header_index = idx
            group_headers = normalized
            break

    if group_header_index is None:
        return []

    # Provider report metadata before the main statistics header.
    for row in cells[:group_header_index]:
        if not row:
            continue
        label = str(row[0]).strip()
        label_norm = _normalize_header(label)

        if label_norm in {"trade_statistics"}:
            continue

        if label_norm.startswith("all_symbols"):
            aggregate["symbol_scope"] = "All Symbols"
            if len(row) > 1:
                filtered = str(row[1]).strip()
                match = re.search(r"filtered\s*:\s*(-?\d+)", filtered, re.IGNORECASE)
                if match:
                    aggregate["num_fills_filtered"] = int(match.group(1))
            if len(row) > 2 and str(row[2]).strip():
                aggregate["first_fill"] = str(row[2]).strip()
            if len(row) > 3 and str(row[3]).strip():
                aggregate["last_fill"] = str(row[3]).strip()
            if len(row) > 4 and str(row[4]).strip():
                aggregate["daily_date"] = str(row[4]).strip()
            continue

        if label_norm == "all_accounts":
            aggregate["account_scope"] = "All Accounts"
            continue

        if "currency_value" in label_norm or label_norm == "currency":
            aggregate["currency"] = "USD" if "C" in label else str(label).strip()
            aggregate["currency_display"] = str(label).strip()
            continue

        # Preserve any other provider metadata line as a flat, auditable field.
        if len(row) >= 2 and str(row[1]).strip():
            key = label_norm
            aggregate[key] = _parse_stats_value(row[1])

    primary_groups = [
        "all_trades",
        "long_trades",
        "short_trades",
        "daily_trades",
    ]
    aggregate["statistics_groups"] = list(primary_groups)
    aggregate["provider_reference"] = (
        f"trade_statistics:{aggregate.get('symbol_scope') or 'unknown'}:"
        f"{aggregate.get('account_scope') or 'unknown'}"
    )

    secondary_header: list[str] | None = None

    for row in cells[group_header_index + 1 :]:
        if not any(str(value).strip() for value in row):
            continue

        normalized = [_normalize_header(value) for value in row]
        compact = {value for value in normalized if value not in {"column", ""}}

        if {
            "frequency",
            "average_profit_loss",
            "avg_next_trade",
        }.issubset(compact):
            secondary_header = normalized
            continue

        label = str(row[0] or "").strip()
        if not label:
            continue

        label_key = _normalize_header(label)
        values = [str(value).strip() for value in row[1:]]

        # A final "Open Trades: ..." line is a label/value provider metric.
        # Keep the exact metric semantics instead of interpreting it as one of
        # the four main statistics groups.
        if len(values) == 1:
            numeric = _number(values[0])
            aggregate[label_key] = numeric if numeric is not None else values[0]
            continue

        if secondary_header and len(values) >= 3:
            for idx, value in enumerate(values[:3], start=1):
                group = secondary_header[idx] if idx < len(secondary_header) else f"column_{idx}"
                if not value:
                    continue
                numeric = _number(value)
                aggregate[
                    f"{label_key}_{group}"
                ] = numeric if numeric is not None else value
            continue

        # Primary metric table: first value is metric label, remaining values
        # correspond to All/Long/Short/Daily.
        for idx, group in enumerate(primary_groups, start=1):
            if idx >= len(row):
                break
            value = str(row[idx]).strip()
            if not value:
                continue
            numeric = _number(value)
            converted = numeric if numeric is not None else value
            aggregate[f"{label_key}_{group}"] = converted
            if group == "all_trades":
                aggregate.setdefault(label_key, converted)

    # Normalize equivalent Sierra labels before applying the Explorer aliases.
    _apply_sierra_report_aliases(aggregate)

    # The Trade Statistics surface reports closed-trades P/L as its primary
    # realized statistic. Expose that same provider value under the generic
    # Closed P/L contract without inventing or recomputing anything.
    if aggregate.get("closed_pnl") in (None, "") and aggregate.get("closed_trades_profit_loss") is not None:
        aggregate["closed_pnl"] = aggregate["closed_trades_profit_loss"]

    # Stable direct aliases for the Explorer. Only copy an explicitly provider-
    # reported value; never calculate a metric from another metric.
    for alias, source_key in {
        "profit": "closed_trades_profit_loss",
        "net_pnl": "closed_trades_profit_loss",
        "commission": "total_commissions",
        "num_trades": "total_trades",
        "total_quantity_filled": "total_filled_quantity",
        "percent_profitable": "percent_profitable",
        "drawdown": "maximum_drawdown",
        "runup": "maximum_runup",
    }.items():
        if alias not in aggregate and source_key in aggregate:
            aggregate[alias] = aggregate[source_key]

    return [aggregate]


def _parse_chart_statistics(cells: list[list[str]]) -> list[dict[str, Any]]:
    found = _find_header(cells)
    if found is None:
        return []

    header_index, header = found
    headers = [_normalize_header(value) for value in header]
    detail_rows: list[dict[str, Any]] = []
    totals_row: dict[str, Any] | None = None

    for row_index, values in enumerate(
        cells[header_index + 1 :],
        start=header_index + 1,
    ):
        if not any(str(value).strip() for value in values):
            continue

        first = str(values[0] or "").strip()
        first_norm = _normalize_header(first)

        row = {
            "record_type": "sierra_trade_statistics_for_charts",
            "sierra_report_surface": "trade_statistics_for_charts",
            "evidence_type": "CUSTOM",
            "source_row_index": row_index,
        }

        for index, value in enumerate(values):
            if index >= len(headers):
                continue
            key = headers[index]
            text = str(value).strip()
            if text:
                row[key] = _parse_stats_value(text)

        _coerce_common_fields(row)
        _apply_sierra_report_aliases(row)

        if first.startswith("Totals (") or "totals" in first_norm:
            row["row_role"] = "TOTALS"
            row["symbol"] = None
            row["chart"] = None
            totals_row = row
            continue

        if not row.get("symbol"):
            continue

        row["row_role"] = "DETAIL"
        row["provider_reference"] = (
            f"trade_statistics_for_charts:{row_index}:"
            f"{row.get('symbol')}:{row.get('account') or row.get('account_id') or 'unknown'}"
        )
        detail_rows.append(row)

    # Deterministic scope projection from provider detail rows. A single unique
    # value remains concrete; multiple values become an explicit aggregate scope.
    symbols = {str(row.get("symbol")).strip() for row in detail_rows if row.get("symbol") not in (None, "")}
    accounts = {str(row.get("account_id") or row.get("account")).strip() for row in detail_rows if (row.get("account_id") or row.get("account")) not in (None, "")}
    for row in detail_rows:
        if row.get("row_role") == "DETAIL":
            row.setdefault("symbol_scope", row.get("symbol"))
            row.setdefault("account_scope", row.get("account_id") or row.get("account"))

    # Preserve the provider totals as one additional aggregate record only when
    # Sierra actually supplied it. This prevents metric-by-metric CUSTOM spam.
    if totals_row:
        totals_row["provider_reference"] = "trade_statistics_for_charts:totals"
        if len(accounts) == 1:
            totals_row["account_id"] = next(iter(accounts))
        if len(symbols) == 1:
            totals_row["symbol_scope"] = next(iter(symbols))
        elif len(symbols) > 1:
            totals_row["symbol_scope"] = "All Symbols"
        if len(accounts) == 1:
            totals_row["account_scope"] = next(iter(accounts))
        elif len(accounts) > 1:
            totals_row["account_scope"] = "All Accounts"
        detail_rows.append(totals_row)

    return detail_rows


def _parse_structured_statistics_rows(
    cells: list[list[str]],
    *,
    report_surface: str,
) -> list[dict[str, Any]]:
    found = _find_header(cells)
    if found is None:
        return []

    header_index, header = found
    headers = [_normalize_header(value) for value in header]
    output: list[dict[str, Any]] = []

    for row_index, values in enumerate(
        cells[header_index + 1 :],
        start=header_index + 1,
    ):
        if not any(str(value).strip() for value in values):
            continue

        row = {
            "record_type": f"sierra_{report_surface}",
            "sierra_report_surface": report_surface,
            "evidence_type": "CUSTOM",
            "source_row_index": row_index,
        }

        for index, value in enumerate(values):
            if index >= len(headers):
                continue
            key = headers[index]
            text = str(value).strip()
            if text:
                row[key] = _parse_stats_value(text)

        _coerce_common_fields(row)

        if row.get("account_id") in (None, ""):
            row["account_id"] = row.get("account") or row.get("trade_account")

        _apply_sierra_report_aliases(row)

        if report_surface == "account_statistics":
            symbol = _clean_trade_symbol(row.get("symbol"), row.get("account_id"))
            if symbol:
                row["symbol"] = symbol
                row.setdefault("symbol_scope", symbol)
            if row.get("account_id") not in (None, ""):
                row.setdefault("account_scope", row.get("account_id"))
            row.setdefault("row_role", "DETAIL")
            row["provider_reference"] = (
                f"account_statistics:{row_index}:"
                f"{row.get('symbol') or 'unknown'}:"
                f"{row.get('account_id') or 'unknown'}"
            )

        elif report_surface == "period_trade_statistics":
            period = row.get("period")
            row["provider_reference"] = (
                f"period_trade_statistics:{row_index}:{period or 'unknown'}"
            )

        output.append(row)

    return output


def _typed_report_surface_rows(
    cells: list[list[str]],
    *,
    report_surface: str,
    evidence_type: str = "CUSTOM",
) -> list[dict[str, Any]]:
    if report_surface == "trades":
        return _typed_trades_rows(cells)

    if report_surface == "trade_statistics":
        return _parse_trade_statistics(cells)

    if report_surface == "trade_statistics_for_charts":
        return _parse_chart_statistics(cells)

    if report_surface in {"period_trade_statistics", "account_statistics"}:
        return _parse_structured_statistics_rows(
            cells,
            report_surface=report_surface,
        )

    found = _find_header(cells)
    if found is None:
        return _typed_label_value_rows(
            cells,
            report_surface=report_surface,
            evidence_type=evidence_type,
            aggregate=True,
        )

    header_index, header = found
    headers = [_normalize_header(value) for value in header]
    output: list[dict[str, Any]] = []

    for row_index, values in enumerate(
        cells[header_index + 1 :],
        start=header_index + 1,
    ):
        if not any(str(value).strip() for value in values):
            continue

        row = {
            "record_type": f"sierra_{report_surface}",
            "sierra_report_surface": report_surface,
            "evidence_type": evidence_type,
            "source_row_index": row_index,
        }

        for index, value in enumerate(values):
            if index >= len(headers):
                continue
            key = headers[index]
            text = str(value).strip()
            if text:
                row[key] = text

        _coerce_common_fields(row)
        _apply_sierra_report_aliases(row)
        output.append(row)

    return output


def _typed_header_rows(
    cells: list[list[str]],
    *,
    report_surface: str,
    evidence_type: str = "CUSTOM",
) -> list[dict[str, Any]]:
    return _typed_report_surface_rows(cells, report_surface=report_surface, evidence_type=evidence_type)

def _typed_label_value_rows(
    cells: list[list[str]],
    *,
    report_surface: str,
    evidence_type: str,
    aggregate: bool = False,
) -> list[dict[str, Any]]:
    if aggregate:
        aggregate_row: dict[str, Any] = {
            "record_type": f"sierra_{report_surface}",
            "sierra_report_surface": report_surface,
            "evidence_type": evidence_type,
        }
        for index, values in enumerate(cells):
            if len(values) < 2:
                continue
            label = str(values[0]).strip()
            value = str(values[1]).strip()
            if not label or not value:
                continue
            key = _normalize_header(label)
            numeric = _number(value)
            aggregate_row[key] = numeric if numeric is not None else value
        _apply_sierra_report_aliases(aggregate_row)
        return [aggregate_row] if len(aggregate_row) > 3 else []

    output: list[dict[str, Any]] = []
    for index, row in enumerate(cells):
        if len(row) < 2:
            continue
        label = str(row[0]).strip()
        value = str(row[1]).strip()
        if not label or not value:
            continue
        item = {
            "record_type": f"sierra_{report_surface}",
            "sierra_report_surface": report_surface,
            "evidence_type": evidence_type,
            "source_row_index": index,
            "metric": label,
            "value": value,
        }
        numeric = _number(value)
        if numeric is not None:
            item["value_numeric"] = numeric
        _apply_sierra_report_aliases(item)
        output.append(item)
    return output

def _typed_mapping_rows(rows: list[dict[str, Any]], *, report_id: str) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for index, original in enumerate(rows):
        row = {_normalize_header(key): value for key, value in dict(original).items()}
        if row.get("record_type") in (None, ""):
            row["record_type"] = "sierra_report_row"
        row.setdefault("source_row_index", index)
        row = _coerce_common_fields(row)

        if report_id == "sierra_trade_activity_log":
            row["evidence_type"] = _activity_evidence_type(row.get("activity_type"), default="ACTIVITY")
            row["sierra_report_surface"] = "trade_activity"
        elif report_id == "sierra_order_fills":
            row["evidence_type"] = "EXECUTION"
            row["sierra_report_surface"] = "order_fills"
        elif report_id == "sierra_trade_statistics":
            row["evidence_type"] = "CUSTOM"
            row["sierra_report_surface"] = "trade_statistics"
        elif report_id == "sierra_trade_statistics_charts":
            row["evidence_type"] = "CUSTOM"
            row["sierra_report_surface"] = "trade_statistics_for_charts"
        elif report_id == "sierra_trades":
            row["evidence_type"] = "TRADE"
            row["sierra_report_surface"] = "trades"
        elif report_id == "sierra_period_trade_statistics":
            row["evidence_type"] = "CUSTOM"
            row["sierra_report_surface"] = "period_trade_statistics"
        elif report_id == "sierra_account_statistics":
            row["evidence_type"] = "CUSTOM"
            row["sierra_report_surface"] = "account_statistics"
        _ensure_sierra_provider_identifiers(
            row,
            evidence_type=str(row.get("evidence_type") or "CUSTOM"),
        )
        if str(row.get("evidence_type") or "").upper() == "CUSTOM":
            _apply_sierra_report_aliases(row)
        output.append(row)
    return output


# User-confirmed Sierra Chart Provider Reporting server routing.
#
# These values are reporting/provenance context for the currently validated
# Sierra account setup. They are intentionally kept separate from the Desktop
# Trading Engine DTC endpoint (127.0.0.1) because Provider Reporting reads
# Sierra-generated reports/statements, not the Desktop DTC transport.
_SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE: dict[str, str] = {
    "ORDER": "197.250.51.239",
    "POSITION": "197.250.226.172",
    "BALANCE": "197.250.226.172",
    "FEE_COMMISSION": "197.250.226.172",
    "ADJUSTMENT": "197.250.226.172",
    "EXECUTION": "127.0.0.1",
    "TRADE": "127.0.0.1",
    "CUSTOM": "127.0.0.1",
}


def _sierra_reporting_broker_server(evidence_type: Any, report_id: Any = None) -> str | None:
    """Return the validated Sierra Provider Reporting server for an evidence surface.

    This is deliberately evaluated at the provider-report boundary. It prevents
    the Desktop DTC endpoint from leaking into reporting evidence when the saved
    Sierra report itself omits broker/server metadata.
    """
    name = str(evidence_type or "").strip().upper()
    if name in _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE:
        return _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE[name]

    report = str(report_id or "").strip().lower()
    if report in {"sierra_order_fills"}:
        return _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE["EXECUTION"]
    if report in {"sierra_trade_statistics", "sierra_trade_statistics_charts",
                  "sierra_trades", "sierra_period_trade_statistics",
                  "sierra_account_statistics"}:
        return _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE["CUSTOM"] if report != "sierra_trades" else _SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE["TRADE"]
    return None


def _environment(value: Any) -> str | None:
    raw = getattr(value, "value", value)
    text = str(raw or "").strip().lower()
    if not text:
        return None
    if text in {"production", "prod"}:
        return "live"
    if text in {"paper", "sandbox", "simulation", "test", "testing"}:
        return "demo"
    return text


def _connection_provider_context(connection: Any) -> dict[str, Any]:
    """Return authoritative Sierra connection context from the existing connection.

    Reporting must preserve the distinction between:
      - broker_server: the actual configured DTC host/address used by the
        existing Provider Connection; and
      - server_name: Sierra's descriptive/native DTC server name.

    A report artifact may omit both fields, but the reporting layer may enrich
    them from the existing Provider Connection context. It must not substitute
    a descriptive server name for the configured network endpoint.
    """
    context: dict[str, Any] = {}

    def put(key: str, value: Any) -> None:
        if value not in (None, "") and context.get(key) in (None, ""):
            context[key] = value

    def first_mapping_value(mapping: Any, keys: tuple[str, ...]) -> Any:
        if not isinstance(mapping, dict):
            return None
        for key in keys:
            value = mapping.get(key)
            if value not in (None, ""):
                return value
        return None

    def is_descriptive_server_name(value: Any) -> bool:
        text = str(value or "").strip().lower()
        return text in {
            "sierra chart dtc server",
            "sierra chart server",
        }

    def provider_server_surfaces(value: Any) -> tuple[Any, Any]:
        """Return (server_name, server_endpoint) from the existing live provider."""
        connector = getattr(value, "connector", None)
        adapter = getattr(connector, "adapter", None)
        bridge = getattr(adapter, "bridge", None)
        if bridge is None:
            return None, None

        endpoint = getattr(bridge, "host", None)
        server_name = None

        # _build_server() is the existing Desktop adapter normalization surface.
        # Use its descriptive server identity only for server_name; never use it
        # as broker_server unless it contains an actual network endpoint.
        builder = getattr(adapter, "_build_server", None)
        if callable(builder):
            try:
                built = builder()
            except Exception:
                built = None
            if isinstance(built, dict):
                server_name = first_mapping_value(
                    built,
                    ("server_name", "name", "server"),
                )
                endpoint = endpoint or first_mapping_value(
                    built,
                    ("server_address", "address", "host"),
                )

        # Fall back to the bridge's native server response without replacing an
        # already-known configured DTC host.
        if server_name in (None, "") or endpoint in (None, ""):
            reader = getattr(bridge, "server", None)
            if callable(reader):
                try:
                    native = reader()
                except Exception:
                    native = None
                if isinstance(native, dict):
                    server_name = server_name or first_mapping_value(
                        native,
                        ("server_name", "name", "server"),
                    )
                    endpoint = endpoint or first_mapping_value(
                        native,
                        ("server_address", "address", "host"),
                    )
                elif native not in (None, ""):
                    server_name = server_name or native

        return (
            None if server_name in (None, "") else server_name,
            None if endpoint in (None, "") else endpoint,
        )

    configuration = getattr(connection, "configuration", {}) or {}
    credentials = (
        configuration.get("credentials", {})
        if isinstance(configuration, dict)
        else {}
    )

    # The Sierra Provider Connection stores the actual DTC network endpoint as
    # dtc_host/host. This is the authoritative value for canonical broker_server.
    if isinstance(credentials, dict):
        put(
            "broker_server",
            first_mapping_value(credentials, ("dtc_host", "host")),
        )
        put(
            "server_name",
            first_mapping_value(credentials, ("server_name",)),
        )

        # Backward-compatible fallback for existing connection records that
        # stored the endpoint under broker_server/server.
        if context.get("broker_server") in (None, ""):
            candidate = first_mapping_value(
                credentials,
                ("broker_server", "server"),
            )
            if not is_descriptive_server_name(candidate):
                put("broker_server", candidate)

    if isinstance(configuration, dict):
        put(
            "broker_server",
            first_mapping_value(configuration, ("dtc_host", "host")),
        )
        put(
            "server_name",
            first_mapping_value(configuration, ("server_name",)),
        )

        if context.get("broker_server") in (None, ""):
            candidate = first_mapping_value(
                configuration,
                ("broker_server", "server"),
            )
            if not is_descriptive_server_name(candidate):
                put("broker_server", candidate)

    # ProviderConnection.provider is normally the provider name string. A
    # RuntimeConnection exposes the live provider object. Use an existing
    # runtime/provider only for additional authoritative context.
    runtime_provider = getattr(connection, "provider", None)
    runtime_server_name, runtime_endpoint = provider_server_surfaces(runtime_provider)

    if runtime_endpoint not in (None, ""):
        put("broker_server", str(runtime_endpoint))

    if runtime_server_name not in (None, ""):
        put("server_name", str(runtime_server_name))

    # Recover the already-existing runtime through Provider Connections when the
    # durable ProviderConnection does not itself carry a live provider object.
    if (
        context.get("broker_server") in (None, "")
        or context.get("server_name") in (None, "")
    ):
        try:
            from app.services.provider_connections.service import (
                provider_connections_service,
            )

            connection_id = getattr(connection, "id", None) or getattr(
                connection,
                "connection_id",
                None,
            )
            workspace_id = getattr(connection, "workspace_id", None)
            runtime = None

            registry = getattr(provider_connections_service, "registry", None)
            if registry is not None and connection_id:
                try:
                    if registry.exists(str(connection_id)):
                        runtime = registry.get(str(connection_id))
                except Exception:
                    runtime = None

            runtime_provider = (
                getattr(runtime, "provider", None)
                if runtime is not None
                else None
            )

            runtime_server_name, runtime_endpoint = provider_server_surfaces(
                runtime_provider
            )
            if runtime_endpoint not in (None, ""):
                put("broker_server", str(runtime_endpoint))
            if runtime_server_name not in (None, ""):
                put("server_name", str(runtime_server_name))

            # If the registered runtime is stale/disconnected, use the canonical
            # Provider Connections loader as the final existing-system fallback.
            if (
                (
                    context.get("broker_server") in (None, "")
                    or context.get("server_name") in (None, "")
                )
                and connection_id
                and workspace_id is not None
            ):
                loader = getattr(
                    provider_connections_service,
                    "_load_connection",
                    None,
                )
                if callable(loader):
                    try:
                        runtime = loader(
                            workspace_id=int(workspace_id),
                            connection_id=str(connection_id),
                            connect=True,
                        )
                    except Exception:
                        runtime = None

                    runtime_provider = (
                        getattr(runtime, "provider", None)
                        if runtime is not None
                        else None
                    )
                    runtime_server_name, runtime_endpoint = provider_server_surfaces(
                        runtime_provider
                    )
                    if runtime_endpoint not in (None, ""):
                        put("broker_server", str(runtime_endpoint))
                    if runtime_server_name not in (None, ""):
                        put("server_name", str(runtime_server_name))
        except Exception:
            pass

    # Never let the descriptive fallback become the canonical broker/server value.
    broker_server = context.get("broker_server")
    if is_descriptive_server_name(broker_server):
        context.pop("broker_server", None)

    return context
class SierraChartReportAdapter(BaseProviderReportAdapter):
    provider_id = "sierra_chart"
    provider_name = "Sierra Chart"
    provider_aliases = ("Sierra Chart", "sierra_chart", "sierrachart")
    platform_kind = "PLATFORM"

    def __init__(self):
        # Provider-report context cache used only when a later Sierra report
        # surface omits an account-level value that was explicitly observed
        # earlier in the same adapter synchronization run.
        self._observed_account_currency: dict[str, str] = {}

    reports = (
        ReportDefinition(
            report_id="sierra_trade_activity_log",
            display_name="Sierra Chart Trade Activity Log",
            status="CORE",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("ORDER", "EXECUTION", "POSITION", "BALANCE", "ACTIVITY"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Sierra's Trade Activity tab. Native provider rows include order status changes, fills, "
                "position updates and account-balance updates when supported by the connected trading service."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="sierra_order_fills",
            display_name="Sierra Chart Order Fills",
            status="CORE",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("EXECUTION",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Trade Activity export filtered to Fill activity. Each row represents an individual provider fill "
                "and preserves Sierra's fill identifiers and execution fields."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="sierra_trade_statistics",
            display_name="Sierra Chart Trade Statistics",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_DERIVED_REPORT",
            description=(
                "Sierra's provider-calculated Trade Statistics surface. It summarizes All Trades, Long Trades, "
                "Short Trades and Daily Trades plus profitability, quantity, commission, drawdown/runup and equity metrics."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="sierra_trade_statistics_charts",
            display_name="Sierra Chart Trade Statistics for Charts",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_DERIVED_REPORT",
            description=(
                "Sierra's Chart Stats surface. It provides current-position and closed-trade statistics per "
                "Symbol/Account/Chart combination, including daily and cumulative P/L and drawdown/runup values."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="sierra_trades",
            display_name="Sierra Chart Trades",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("TRADE",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_DERIVED_REPORT",
            description=(
                "Sierra's Trades tab. Each row is a provider-calculated trade with entry/exit times and prices, "
                "quantity, P/L, MFE/MAE, efficiency, commission, duration, account and cumulative statistics."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="sierra_period_trade_statistics",
            display_name="Sierra Chart Period Trade Statistics",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_DERIVED_REPORT",
            description=(
                "Sierra's Period Trade Stats tab. It reports time-period P/L, trade counts, win/loss statistics, "
                "drawdown/runup, equity peak/valley and FlatToFlat maximum open profit/loss."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
        ReportDefinition(
            report_id="sierra_account_statistics",
            display_name="Sierra Chart Account Statistics",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.TEXT, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_DERIVED_REPORT",
            description=(
                "Sierra's Account Statistics surface, consolidated per Symbol and Trading Account, with Daily P/L, "
                "Open P/L, Net P/L, total P/L, trade counts and total filled quantity."
            ),
            machine_readable=True,
            acquisition_support=_REPORTING_SUPPORT + _MANUAL_SUPPORT,
        ),
    )

    capability = ReportingCapability(
        provider_id="sierra_chart",
        provider_name="Sierra Chart",
        platform_kind="PLATFORM",
        acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT, AcquisitionMethod.MANUAL_UPLOAD),
        authentication_methods=(AuthenticationMethod.NONE,),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("Sierra Chart", "sierra_chart", "sierrachart"),
        read_only=True,
        requires_existing_provider_connection=True,
        description=(
            "Sierra Chart native Trade Activity Log reporting. Reporting acquisition uses provider-generated saved "
            "report artifacts and remains separate from the Desktop Trading Engine API/DTC synchronization path."
        ),
    )

    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]:
        return {
            "activity": ("ACTIVITY",),
            "order": ("ORDER",),
            "execution": ("EXECUTION",),
            "fill": ("EXECUTION",),
            "position": ("POSITION",),
            "balance": ("BALANCE",),
            "account": ("ACCOUNT",),
            "trade": ("TRADE",),
            "statistics": ("CUSTOM",),
            "trade_statistic": ("CUSTOM",),
            "chart_statistic": ("CUSTOM",),
            "account_statistic": ("CUSTOM",),
            "trade_statistics": ("CUSTOM",),
            "period_trade_statistics": ("CUSTOM",),
            "period_statistic": ("CUSTOM",),
            "trades": ("TRADE",),
            "performance": ("CUSTOM",),
            "statement": ("ACCOUNT", "BALANCE"),
        }

    def report_connection_context(self, connection):
        """Expose authoritative existing Sierra connection context to report connectors."""
        return _connection_provider_context(connection)

    def acquire_authenticated_provider_report(self, *, request, connection, report):
        from .sierra_chart_report_source import acquire_sierra_chart_provider_report

        result = acquire_sierra_chart_provider_report(
            request=request,
            connection=connection,
            report=report,
        )
        metadata = dict(result.get("metadata") or {})

        # Preserve explicitly configured connection context when the provider
        # report artifact itself does not repeat the account-level value. This is
        # context propagation, not a reconstructed reporting value.
        configuration = getattr(connection, "configuration", {}) or {}
        if isinstance(configuration, dict):
            credentials = configuration.get("credentials", {})
            if not isinstance(credentials, dict):
                credentials = {}
            for target, keys in {
                "account_name": ("account_name", "broker_account_name"),
                "account_currency": ("account_currency", "currency"),
                "currency": ("currency", "account_currency"),
                "username": ("username", "user_name", "user"),
            }.items():
                if metadata.get(target) in (None, ""):
                    for key in keys:
                        value = credentials.get(key) or configuration.get(key)
                        if value not in (None, ""):
                            metadata[target] = value
                            break

        # The saved Sierra report may omit account infrastructure metadata.
        # Preserve only non-server connection context here. Broker/server is
        # assigned later at the row/evidence boundary from the validated
        # reporting map, keeping mixed report surfaces deterministic.
        for key, value in _connection_provider_context(connection).items():
            if key in {"broker_server", "server_name"}:
                continue
            if metadata.get(key) in (None, "") and value not in (None, ""):
                metadata[key] = value

        environment = _environment(getattr(connection, "environment", None))
        if environment:
            metadata.setdefault("environment", environment)
            metadata.setdefault("account_environment", environment)
            metadata.setdefault("account_state", environment)
        return ReportArtifact.new(
            request=request,
            provider_account_id=result.get("provider_account_id") or request.account_id,
            content=result["content"],
            filename=result.get("filename") or "SierraChart-report.txt",
            mime_type=result.get("mime_type") or ArtifactFormat.TEXT.value,
            user_mediated=False,
            metadata=metadata,
        )

    def prepare_parsed_report(self, parsed, *, artifact, definition):
        rows = [dict(row or {}) for row in parsed.rows]
        if artifact.mime_type == ArtifactFormat.TEXT.value:
            cells = _cells_from_text_rows(rows)
            if definition.report_id == "sierra_trade_activity_log":
                rows = _typed_activity_rows(cells)
            elif definition.report_id == "sierra_order_fills":
                rows = _typed_activity_rows(cells, include_only_fills=True)
            elif definition.report_id == "sierra_trade_statistics":
                rows = _typed_report_surface_rows(cells, report_surface="trade_statistics")
            elif definition.report_id == "sierra_trade_statistics_charts":
                rows = _typed_report_surface_rows(cells, report_surface="trade_statistics_for_charts")
            elif definition.report_id == "sierra_trades":
                rows = _typed_report_surface_rows(cells, report_surface="trades", evidence_type="TRADE")
            elif definition.report_id == "sierra_period_trade_statistics":
                rows = _typed_report_surface_rows(cells, report_surface="period_trade_statistics")
            elif definition.report_id == "sierra_account_statistics":
                rows = _typed_report_surface_rows(cells, report_surface="account_statistics")
        else:
            rows = _typed_mapping_rows(rows, report_id=definition.report_id)

        configured_account = (
            getattr(artifact, "provider_account_id", None)
            or (artifact.metadata or {}).get("provider_account_id")
        )
        observed_accounts = {
            str(row.get("account_id") or "").strip()
            for row in rows
            if row.get("account_id") not in (None, "")
        }
        observed_accounts.discard("")
        if configured_account and observed_accounts and str(configured_account) not in observed_accounts:
            raise ValueError(
                "Sierra Chart report account mismatch: "
                f"configured account={configured_account}; observed accounts={sorted(observed_accounts)}"
            )

        environment = _environment((artifact.metadata or {}).get("environment"))
        configured_account_name = (artifact.metadata or {}).get("account_name") or (artifact.metadata or {}).get("broker_account_name")
        report_generated_at = (artifact.metadata or {}).get("report_generated_at") or (artifact.metadata or {}).get("report_when_generated")

        # Resolve report-level context before applying it to each row.
        # These values may be absent on sparse Sierra Trades rows, so each
        # value is resolved from the strongest provider-supplied row/artifact
        # evidence before propagation.
        observed_currency = next((
            row.get("currency") or row.get("account_currency")
            for row in rows
            if row.get("currency") or row.get("account_currency")
        ), None)
        observed_currency = (
            observed_currency
            or (artifact.metadata or {}).get("currency")
            or (artifact.metadata or {}).get("account_currency")
        )
        if observed_currency in (None, "") and configured_account:
            observed_currency = self._observed_account_currency.get(str(configured_account))
        if observed_currency not in (None, "") and configured_account:
            self._observed_account_currency[str(configured_account)] = str(observed_currency)
        observed_server = next((
            row.get("server_name") or row.get("broker_server")
            for row in rows
            if row.get("server_name") or row.get("broker_server")
        ), None)
        observed_server = (
            observed_server
            or (artifact.metadata or {}).get("broker_server")
            or (artifact.metadata or {}).get("server_name")
        )
        observed_username = next((
            row.get("username") or row.get("source_username")
            for row in rows
            if row.get("username") or row.get("source_username")
        ), None)
        observed_username = (
            observed_username
            or (artifact.metadata or {}).get("username")
            or (artifact.metadata or {}).get("user_name")
        )
        observed_symbol = next((
            row.get("symbol") for row in rows if row.get("symbol")
        ), None)

        for row in rows:
            row.setdefault("provider_id", self.provider_id)
            row.setdefault("provider_name", self.provider_name)

            # Provider Reporting server routing is intentionally distinct from
            # Desktop Trading Engine DTC. Apply the validated reporting value
            # after evidence classification so mixed Trade Activity reports can
            # carry different server context per evidence type.
            reporting_server = _sierra_reporting_broker_server(
                row.get("evidence_type"),
                definition.report_id,
            )
            if reporting_server:
                row["broker_server"] = reporting_server
                # server_name is a separate provider-native descriptive field.
                # Do not overwrite it with the network endpoint.
                row["reporting_broker_server"] = reporting_server
                row["broker_server_source"] = "validated_sierra_reporting_context"

            # POSITION rows are normalized only from Sierra/provider-native
            # position facts. PositionQuantity is a signed position fact; expose
            # both signed and absolute quantity plus deterministic side/direction
            # and lifecycle status. Do not manufacture price/PnL/margin/exposure
            # fields that are not present in the report artifact.
            if str(row.get("evidence_type") or "").upper() == "POSITION":
                signed_position = _number(
                    row.get("position_quantity")
                    if row.get("position_quantity") not in (None, "")
                    else row.get("source_position_quantity")
                )
                if signed_position is not None:
                    row["position_quantity"] = signed_position
                    row["position_quantity_signed"] = signed_position
                    row["market_position"] = signed_position
                    row["quantity"] = abs(signed_position)
                    row["side"] = (
                        "Buy" if signed_position > 0
                        else "Sell" if signed_position < 0
                        else "Flat"
                    )
                    row["buy_sell"] = row["side"]
                    row["direction"] = (
                        "Long" if signed_position > 0
                        else "Short" if signed_position < 0
                        else "Flat"
                    )
                    row["position_status"] = "Open" if signed_position != 0 else "Flat"
                    row["status"] = row["position_status"]
            if configured_account:
                row.setdefault("provider_account_id", configured_account)
                row.setdefault("account_id", configured_account)
            if configured_account_name:
                row.setdefault("account_name", configured_account_name)
            if report_generated_at:
                row.setdefault("report_generated_at", report_generated_at)
                row.setdefault("report_when_generated", report_generated_at)
                row.setdefault("timestamp", report_generated_at)
            if environment:
                row.setdefault("environment", environment)
                row.setdefault("account_environment", environment)
                row.setdefault("account_state", environment)
            if observed_currency:
                row.setdefault("currency", observed_currency)
                row.setdefault("account_currency", observed_currency)
            if observed_server:
                if row.get("server_name") in (None, ""):
                    row["server_name"] = observed_server
                if row.get("broker_server") in (None, ""):
                    row["broker_server"] = observed_server
            if observed_username:
                if row.get("username") in (None, ""):
                    row["username"] = observed_username
                if row.get("source_username") in (None, ""):
                    row["source_username"] = observed_username
            row.setdefault("source", "SIERRA_CHART_PROVIDER_REPORT")
            row.setdefault("provenance_level", "PROVIDER_NATIVE_REPORT")
            if row.get("sierra_report_surface") in {"trade_activity", "order_fills"}:
                row.setdefault("source_authority", "PROVIDER_REPORT")
            else:
                row.setdefault("source_authority", "PROVIDER_PLATFORM_DERIVED_REPORT")

        # Mixed Trade Activity exports can legitimately contain multiple
        # reporting server contexts. Only publish a single report-level server
        # when all rows agree; per-row values remain authoritative otherwise.
        row_servers = sorted({
            str(row.get("broker_server")).strip()
            for row in rows
            if row.get("broker_server") not in (None, "")
        })
        report_level_server = row_servers[0] if len(row_servers) == 1 else None

        parsed.rows = rows
        parsed.columns = tuple(sorted({key for row in rows for key in row.keys()}))
        parsed.metadata.update({
            "sierra_report_surface": rows[0].get("sierra_report_surface") if rows else None,
            "provider_account_id": configured_account,
            "account_name": configured_account_name,
            "environment": environment,
            "report_generated_at": report_generated_at,
            "account_currency": observed_currency,
            "currency": observed_currency,
            "broker_server": report_level_server,
            "server_name": report_level_server,
            "reporting_broker_server": report_level_server,
            "reporting_broker_server_map": dict(_SIERRA_REPORTING_BROKER_SERVER_BY_EVIDENCE),
            "username": observed_username,
            "primary_symbol": observed_symbol,
        })
        return parsed


__all__ = ["SierraChartReportAdapter"]
