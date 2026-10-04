"""
Trading Truth Layer (TTL)
Provider Reporting Engine
Interactive Brokers (IBKR) report source / semantic preparation.

Owns IBKR-specific interpretation of provider-generated Activity/Flex
artifacts after the shared ReportParser has produced a ParsedReport.

This module does not acquire from Desktop Trading Engine and does not write
to UEA, Evidence Registry, or Explorer.
"""
from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from typing import Any

from ...models import ParsedReport


def _norm_key(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    return text


def _text(value: Any) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _normalize_ibkr_report_datetime(value: Any) -> str | None:
    """Normalize IBKR Flex ``whenGenerated``/date-time values for UEA timing."""
    text = _text(value)
    if not text:
        return None
    if re.fullmatch(r"\d{8};\d{6}", text):
        return (
            f"{text[0:4]}-{text[4:6]}-{text[6:8]}T"
            f"{text[9:11]}:{text[11:13]}:{text[13:15]}"
        )
    if re.fullmatch(r"\d{8}\s+\d{6}", text):
        return (
            f"{text[0:4]}-{text[4:6]}-{text[6:8]}T"
            f"{text[9:11]}:{text[11:13]}:{text[13:15]}"
        )
    if re.fullmatch(r"\d{8}", text):
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}T00:00:00"
    return text


def _section_for_tag(tag: str) -> str | None:
    return {
        "accountinformation": "account",
        "account_information": "account",
        "netassetvalue": "equity",
        "net_asset_value": "equity",
        "cashreport": "balance",
        "cash_report": "balance",
        "cashtransactions": "cash_transaction",
        "cash_transactions": "cash_transaction",
        "openpositions": "position",
        "open_positions": "position",
        "positions": "position",
        "forexbalances": "position",
        "forex_balances": "position",
        "netstockpositionsummary": "position",
        "net_stock_position_summary": "position",
        "trades": "trade",
        "tradeconfirmations": "trade",
        "trade_confirmations": "trade",
        "orders": "order",
        "executions": "execution",
        "deals": "deal",
        "transactionactivity": "transaction",
        "transaction_activity": "transaction",
        "statementoffunds": "activity",
        "statement_of_funds": "activity",
        "stmtfunds": "activity",
        "stmt_funds": "activity",
        "equitysummarybyreportdateinbase": "balance",
        "equity_summary_by_report_date_in_base": "balance",
        "marginreport": "margin",
        "margin_report": "margin",
        "marginsummary": "margin",
        "margin_summary": "margin",
        "commissiondetails": "fee",
        "commission_details": "fee",
        "transactionfees": "fee",
        "transaction_fees": "fee",
        "fees": "fee",
        "dividends": "dividend",
        "interest": "interest",
        "interestaccruals": "interest",
        "interest_accruals": "interest",
        "performance": "performance",
        "securitiesinfo": "instrument",
        "securities_info": "instrument",
        "securitiesinformation": "instrument",
        "financialinstrumentinformation": "instrument",
        "financial_instrument_information": "instrument",
    }.get(tag)


_CONTAINER_TAGS = {
    "flex_query_response",
    "flex_statements",
    "flex_statement",
    "cash_report",
    "cash_transactions",
    "open_positions",
    "stmt_funds",
    "equity_summary_in_base",
    "positions",
    "trades",
    "orders",
    "executions",
    "deals",
    "transaction_activity",
    "financial_instrument_information",
    "change_in_position_values",
}


def _flatten_xml_element(
    element: ET.Element,
    *,
    context: dict[str, Any] | None = None,
    parent_section: str | None = None,
) -> list[dict[str, Any]]:
    """
    Flatten IBKR Flex XML into leaf/provider-record rows.

    Container nodes are not emitted as evidence rows. Context from enclosing
    FlexStatement/section nodes is propagated to descendants so account identity
    and currency survive hierarchical traversal.
    """
    context = dict(context or {})
    current_tag = _norm_key(element.tag)
    own_section = _section_for_tag(current_tag)
    section = own_section or parent_section

    # Provider context carried by enclosing statements / record containers.
    for key, value in element.attrib.items():
        nk = _norm_key(key)
        text = _text(value)
        if text is not None:
            context[nk] = text

    children = list(element)
    if not children:
        # Leaf-with-attributes record.
        if element.attrib:
            row: dict[str, Any] = {
                "record_type": current_tag,
                "section": section or current_tag,
                "provider_xml_tag": element.tag,
            }
            row.update({_norm_key(k): _text(v) for k, v in element.attrib.items()})
            # Restore inherited identity/context as semantic aliases.
            for key in ("account_id", "currency", "base_currency"):
                if key not in row and context.get(key) not in (None, ""):
                    row[key] = context[key]
            if row.get("currency") in (None, "") and context.get("currency") not in (None, ""):
                row["currency"] = context["currency"]
            return [row]
        return []

    rows: list[dict[str, Any]] = []

    # An element whose children are scalar fields and/or attributes is a
    # provider record. Container sections such as <Trades> and <OpenPositions>
    # are intentionally excluded from this branch.
    scalar_children = [child for child in children if len(list(child)) == 0]
    is_container = current_tag in _CONTAINER_TAGS
    is_record = bool(element.attrib) and not is_container

    if is_record or scalar_children and own_section and current_tag not in _CONTAINER_TAGS:
        row = {
            "record_type": current_tag,
            "section": section or current_tag,
            "provider_xml_tag": element.tag,
        }
        row.update({_norm_key(k): _text(v) for k, v in element.attrib.items()})
        for child in scalar_children:
            value = _text(child.text)
            row[_norm_key(child.tag)] = value
        for key in ("account_id", "currency", "base_currency"):
            if row.get(key) in (None, "") and context.get(key) not in (None, ""):
                row[key] = context[key]
        rows.append(row)

        # Process any nested children under a true record while retaining
        # the current row's context.
        nested_children = [child for child in children if len(list(child)) > 0]
        for child in nested_children:
            rows.extend(
                _flatten_xml_element(
                    child,
                    context={**context, **{_norm_key(k): _text(v) for k, v in element.attrib.items()}},
                    parent_section=section,
                )
            )
        return rows

    # Container node: recurse only.
    child_context = dict(context)
    for child in children:
        rows.extend(
            _flatten_xml_element(
                child,
                context=child_context,
                parent_section=section,
            )
        )
    return rows


def _parse_ibkr_flex_xml(content: bytes) -> list[dict[str, Any]]:
    text = content.decode("utf-8-sig", errors="replace")
    start = text.find("<FlexQueryResponse")
    end = text.rfind("</FlexQueryResponse>")
    if start < 0 or end < 0:
        raise ValueError("IBKR Flex XML does not contain a complete FlexQueryResponse document.")
    xml_bytes = text[start:end + len("</FlexQueryResponse>")].encode("utf-8")
    root = ET.fromstring(xml_bytes)

    rows = _flatten_xml_element(root)

    # Preserve the FlexStatement report-level observation context explicitly.
    # The generic XML flattener intentionally does not emit container records, and
    # depending on the exact Flex XML shape/namespace, the FlexStatement node can
    # therefore be absent from the flattened row list. The provider report's
    # `whenGenerated` value is authoritative report-level timing and must not be
    # allowed to disappear before prepare_ibkr_parsed_report() enriches the package.
    flex_statement_context: dict[str, Any] | None = None
    for element in root.iter():
        local_name = str(element.tag).rsplit("}", 1)[-1].lower()
        if local_name != "flexstatement":
            continue

        when_generated = (
            element.attrib.get("whenGenerated")
            or element.attrib.get("when_generated")
        )
        account_id = (
            element.attrib.get("accountId")
            or element.attrib.get("account_id")
        )

        if when_generated or account_id:
            flex_statement_context = {
                "record_type": "flex_statement",
                "section": "report",
                "provider_xml_tag": "FlexStatement",
            }
            if account_id:
                flex_statement_context["account_id"] = account_id
            if when_generated:
                flex_statement_context["when_generated"] = when_generated
            break

    if flex_statement_context is not None:
        rows.insert(0, flex_statement_context)

    return rows

def _parse_ibkr_delimited_text(content: bytes) -> list[dict[str, Any]]:
    text = content.decode("utf-8-sig", errors="replace")
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []

    sample = "\n".join(lines[:5])
    candidates = [",", "\t", "|", ";"]
    delimiter = max(
        candidates,
        key=lambda candidate: sample.count(candidate),
    )

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows = [dict(row) for row in reader]
    return rows


_CANONICAL_ALIASES = {
    "clientaccountid": "account_id",
    "client_account_id": "account_id",
    "accountid": "account_id",
    "account": "account_id",
    "accountalias": "account_alias",
    "currencyprimary": "currency",
    "currency_primary": "currency",
    "functionalcurrency": "currency",
    "functional_currency": "currency",
    "basecurrency": "base_currency",
    "reportdate": "report_date",
    "fromdate": "from_date",
    "todate": "to_date",
    "dateopened": "date_opened",
    "datefunded": "date_funded",
    "tradedate": "trade_date",
    "tradetime": "trade_time",
    "datetime": "timestamp",
    "date_time": "timestamp",
    "orderid": "order_id",
    "order_id": "order_id",
    "iborderid": "order_id",
    "execid": "execution_id",
    "ext_exec_id": "execution_id",
    "ibcommission": "commission",
    "ib_commission": "commission",
    "ibexecutionid": "execution_id",
    "execid": "execution_id",
    "exec_id": "execution_id",
    "ib_execution_id": "execution_id",
    "tradeid": "trade_id",
    "quantity": "quantity",
    "price": "price",
    "tradeprice": "trade_price",
    "trade_money": "trade_money",
    "trademoney": "trade_money",
    "proceeds": "proceeds",
    "netcash": "net_cash",
    "net_cash": "net_cash",
    "amount": "amount",
    "commission": "commission",
    "taxes": "taxes",
    "ibcommissioncurrency": "commission_currency",
    "commissioncurrency": "commission_currency",
    "tax": "tax",
    "buysell": "side",
    "orderreference": "order_reference",
    "orderplacementtime": "order_placement_time",
    "ordertime": "order_time",
    "ordertype": "order_type",
    "symbol": "symbol",
    "description": "description",
    "assetclass": "asset_class",
    "assetcategory": "asset_class",
    "asset_category": "asset_class",
    "market": "market",
    "exchange": "exchange",
    "conid": "conid",
    "securityid": "security_id",
    "securityidtype": "security_id_type",
    "isin": "isin",
    "figi": "figi",
    "listingexchange": "listing_exchange",
    "exchorderid": "exchange_order_id",
    "transactiontype": "transaction_type",
    "reportdate": "report_date",
    "ordertime": "order_time",
    "underlyingconid": "underlying_conid",
    "underlyingsymbol": "underlying_symbol",
    "settledate": "settle_date",
    "markprice": "mark_price",
    "openprice": "open_price",
    "costbasisprice": "cost_basis_price",
    "costbasismoney": "cost_basis",
    "positionvalue": "position_value",
    "value": "value",
    "unrealizedpnl": "unrealized_pnl",
    "unrealizedprofit": "unrealized_profit",
    "unrealizedloss": "unrealized_loss",
    "totalrealizedpnl": "realized_pnl",
    "realizedpnl": "realized_pnl",
    "fifopnlrealized": "realized_pnl",
    "mtmpnl": "mtm_pnl",
    "netliquidation": "equity",
    "netliquidationvalue": "net_liquidation_value",
    "equitywithloanvalue": "equity_with_loan_value",
    "total": "total",
    "totalvalue": "equity",
    "cost": "cost",
    "closeprice": "close_price",
    "opencloseindicator": "open_close_indicator",
    "fifounrealizedpnl": "unrealized_pnl",
    "side": "side",
    "multiplier": "multiplier",
    "percentofnav": "percent_of_nav",
    "initialmargin": "initial_margin",
    "maintenance": "maintenance_margin",
    "maintenance_margin": "maintenance_margin",
    "availablefunds": "available_funds",
    "excessliquidity": "excess_liquidity",
    "equitywithloanvalue": "equity_with_loan_value",
    "netliquidationvalue": "net_liquidation_value",
    "cash": "cash",
    "cashlong": "cash_long",
    "cashshort": "cash_short",
    "startingcash": "starting_cash",
    "endingcash": "ending_cash",
    "endingsettledcash": "ending_settled_cash",
    "deposits": "deposits",
    "withdrawals": "withdrawals",
    "type": "transaction_type",
    "activitycode": "activity_code",
    "report_reference": "report_reference",
    "name": "account_name",
}


def _canonicalize(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = dict(row or {})
    for key, value in list(row.items()):
        nk = _norm_key(key)
        canonical = _CANONICAL_ALIASES.get(nk)
        if canonical and out.get(canonical) in (None, ""):
            out[canonical] = value
    if out.get("currency") in (None, ""):
        out["currency"] = (
            out.get("currency_primary")
            or out.get("fx_currency")
            or out.get("functional_currency")
            or out.get("base_currency")
        )
    if out.get("account_currency") in (None, ""):
        out["account_currency"] = out.get("base_currency") or out.get("currency")
    return out


def _number(value: Any) -> float | None:
    try:
        if value in (None, ""):
            return None
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _infer_evidence_type(row: dict[str, Any]) -> str | None:
    explicit = str(row.get("evidence_type") or "").strip().upper()
    if explicit:
        return explicit

    tag = str(row.get("provider_xml_tag") or "").lower()
    record_type = str(row.get("record_type") or "").lower()
    section = str(
        row.get("section")
        or row.get("category")
        or ""
    ).lower()

    if tag in {"accountinformation", "account_information"} or record_type in {"account", "accountinformation"}:
        return "ACCOUNT"
    if tag in {
        "equitysummarybyreportdateinbase",
        "equity_summary_by_report_date_in_base",
    } or record_type == "equity_summary_by_report_date_in_base":
        # IBKR daily cash snapshot. The provider field ``cash`` is an
        # authoritative cash-balance value for that report date.
        if row.get("cash") not in (None, ""):
            return "BALANCE"
        return None
    if "margin" in section or "margin" in record_type or "margin" in tag:
        return "MARGIN"
    if tag in {"netassetvalue", "net_asset_value"} or "equity" in section or "equity" in record_type:
        return "EQUITY"
    if "performance" in section or "performance" in record_type or tag == "performance":
        return "EQUITY"
    if tag in {"securitiesinfo", "securities_info", "securityinfo", "financialinstrumentinformation", "financial_instrument_information"}:
        return "INSTRUMENT"
    if "cashreportcurrency" in tag or record_type == "cash_report_currency":
        # CashReportCurrency contains period-level starting cash, commissions,
        # and funding totals. Keep it as BALANCE only when there is an actual
        # cash/balance value to expose; otherwise it must not masquerade as a
        # balance snapshot.
        if row.get("starting_cash") not in (None, "") or row.get("cash") not in (None, ""):
            return "BALANCE"
        return None
    if (
        record_type in {"statement_of_funds_line", "statementoffundsline"}
        or tag in {"statementoffundsline", "statement_of_funds_line"}
        or section in {"statement_of_funds", "statement_of_funds_line", "stmt_funds", "stmtfunds", "activity"}
    ):
        return "ACTIVITY"
    if "balance" in section or record_type in {"cash_report", "balance"}:
        return "BALANCE"
    if tag in {"openposition", "netstockposition", "netstockpositionsummary"} or "position" in section or "position" in record_type:
        return "POSITION"
    if tag in {"order", "orders"} or "order" == record_type:
        return "ORDER"
    if tag in {"execution", "executions"} or "execution" == record_type:
        return "EXECUTION"
    if tag in {"deal", "deals"} or "deal" == record_type:
        return "DEAL"
    if tag in {"trade", "trades"} or "trade" in section or record_type == "trade":
        return "TRADE"
    if "cash_transaction" in section or "transaction" in section:
        code = str(
            row.get("activity_code")
            or row.get("transaction_type")
            or row.get("type")
            or ""
        ).strip().upper()
        description = str(row.get("description") or "").upper()
        if code in {"DEP", "DEPOSIT"}:
            return "DEPOSIT"
        if code in {"WITH", "WITHDRAWAL"}:
            return "WITHDRAWAL"
        if "DIVIDEND" in description or code == "DIV":
            return "DIVIDEND_INCOME"
        return "CUSTOM"
    if "change_in_position_value" in record_type or "changeinpositionvalue" in tag:
        return "ADJUSTMENT"
    if "fee" in section or "commission" in section:
        return "FEE_COMMISSION"
    if "dividend" in section:
        return "DIVIDEND_INCOME"
    if "interest" in section:
        return "CUSTOM"
    return None


def prepare_ibkr_parsed_report(
    parsed: ParsedReport,
    *,
    artifact,
    definition,
) -> ParsedReport:
    """
    Preserve provider rows while adding stable semantic hints required by the
    canonical mapper. No financial value is invented; provider totals are
    converted into typed funding evidence only when the reported value is
    explicitly non-zero.
    """
    if artifact.mime_type == "application/xml":
        rows = _parse_ibkr_flex_xml(artifact.content)
    elif artifact.mime_type in {"text/plain", "text/tab-separated-values"}:
        rows = _parse_ibkr_delimited_text(artifact.content)
    else:
        rows = [dict(row or {}) for row in parsed.rows]

    prepared: list[dict[str, Any]] = []
    account_ids: set[str] = set()
    account_name = None
    account_type = None
    account_currency = None
    report_generated_at = None
    report_reference = None

    # FlexStatement is the provider report's own observation context. Read it
    # before processing child records so snapshot-only records such as
    # OpenPosition can inherit the provider-generated observation timestamp.
    for candidate in rows:
        candidate_tag = str(candidate.get("provider_xml_tag") or "").lower()
        if candidate_tag == "flexstatement":
            report_generated_at = _normalize_ibkr_report_datetime(
                candidate.get("when_generated")
                or candidate.get("report_generated_at")
            )
            report_reference = candidate.get("account_id") or report_reference
            break

    # The canonical ProviderConnection environment is injected into the artifact
    # metadata by IBKRReportAdapter and is authoritative for every evidence row.
    # IBKR Activity/Flex XML does not reliably expose paper/live per record.
    artifact_metadata = getattr(artifact, "metadata", {}) or {}
    environment = str(
        artifact_metadata.get("environment")
        or artifact_metadata.get("account_environment")
        or ""
    ).strip().lower() or None
    if environment in {"paper", "sandbox", "development", "demo"}:
        environment = "demo"
    elif environment == "live":
        environment = "live"
    elif environment is not None:
        raise ValueError(f"Unsupported IBKR reporting environment: {environment!r}")
    account_state = environment

    for raw in rows:
        row = _canonicalize(raw)

        if report_generated_at is not None:
            row.setdefault("report_generated_at", report_generated_at)

        if environment is not None:
            row.setdefault("environment", environment)
            row.setdefault("account_environment", environment)
            row.setdefault("account_state", account_state)

        if row.get("account_id") not in (None, ""):
            account_id = str(row["account_id"]).strip()
            account_ids.add(account_id)
            row.setdefault("provider_account_id", account_id)
            row.setdefault("provider_account_key", account_id)
            row.setdefault("account_number", account_id)

        if row.get("currency") not in (None, ""):
            row.setdefault("account_currency", row["currency"])

        # IBKR's daily cash snapshot reports the balance as ``cash`` rather
        # than a generic ``balance`` field. Promote the provider-native cash
        # value without changing its source meaning.
        if (
            str(row.get("provider_xml_tag") or "").lower()
            in {"equitysummarybyreportdateinbase", "equity_summary_by_report_date_in_base"}
            and row.get("cash") not in (None, "")
        ):
            row.setdefault("balance", row.get("cash"))
            row.setdefault("cash_balance", row.get("cash"))
            row.setdefault("balance_source_field", "cash")

        # IBKR OpenPosition records do not provide an actual position ID and
        # currently emit an empty openDateTime. They are provider-reported
        # point-in-time snapshots, so the FlexStatement whenGenerated timestamp
        # is the authoritative observation time for this row. This is not the
        # synchronization time and does not invent an event timestamp.
        if (
            str(row.get("provider_xml_tag") or "").lower() == "openposition"
            and report_generated_at is not None
        ):
            row.setdefault("timestamp", report_generated_at)
            row.setdefault("observed_at", report_generated_at)
            row.setdefault("position_observation_source", "IBKR_FLEX_WHEN_GENERATED")

        # CashReportCurrency supplies a period-start cash balance rather than
        # an ending/current balance. Preserve it explicitly and expose it as a
        # balance only with its source semantics attached.
        if (
            str(row.get("provider_xml_tag") or "").lower() == "cashreportcurrency"
            and row.get("starting_cash") not in (None, "")
        ):
            row.setdefault("balance", row.get("starting_cash"))
            row.setdefault("cash_balance", row.get("starting_cash"))
            row.setdefault("balance_source_field", "starting_cash")
            row.setdefault("balance_period_start", row.get("from_date"))
            if row.get("from_date") not in (None, ""):
                row.setdefault("balance_timestamp", row.get("from_date"))

        if str(row.get("provider_xml_tag") or "").lower() in {"accountinformation", "account_information"}:
            # IBKR emits account name as the XML attribute ``name``. The
            # canonical alias above maps it to ``account_name`` so the value
            # survives the provider-reporting and UEA boundaries explicitly.
            account_name = row.get("account_name") or row.get("name") or account_name
            account_type = row.get("account_type") or account_type
            account_currency = row.get("currency") or account_currency
            row.setdefault("account_name", account_name)
            row.setdefault("account_type", account_type)

        evidence_type = _infer_evidence_type(row)
        if evidence_type:
            row["evidence_type"] = evidence_type

        tag = str(row.get("provider_xml_tag") or "").lower()

        # A FlexStatement carries report-level metadata; keep it out of the
        # evidence rows but use it to enrich package metadata.
        if tag == "flexstatement":
            report_reference = row.get("account_id") or report_reference
            report_generated_at = (
                _normalize_ibkr_report_datetime(
                    row.get("when_generated") or row.get("report_generated_at")
                )
                or report_generated_at
            )
            continue

        prepared.append(row)

        # Convert only explicit non-zero CashReportCurrency totals into typed
        # funding records. Zero withdrawals remain absent, not fabricated.
        if tag == "cashreportcurrency":
            dep = _number(row.get("deposits"))
            wd = _number(row.get("withdrawals"))
            if dep is not None and dep != 0:
                funding = dict(row)
                funding["record_type"] = "deposit"
                funding["section"] = "cash_transaction"
                funding["evidence_type"] = "DEPOSIT"
                funding["amount"] = abs(dep)
                funding["provider_reference"] = (
                    f"cash_deposit:{row.get('account_id') or 'unknown'}:{dep}"
                )
                prepared.append(funding)
            if wd is not None and wd != 0:
                funding = dict(row)
                funding["record_type"] = "withdrawal"
                funding["section"] = "cash_transaction"
                funding["evidence_type"] = "WITHDRAWAL"
                funding["amount"] = abs(wd)
                funding["provider_reference"] = (
                    f"cash_withdrawal:{row.get('account_id') or 'unknown'}:{wd}"
                )
                prepared.append(funding)

    # BASE_SUMMARY is an IBKR cash-report scope label, not an ISO currency code.
    # When the account base currency is known from AccountInformation, preserve
    # the provider scope separately and expose the actual account currency.
    if account_currency:
        for row in prepared:
            if str(row.get("currency") or "").upper() == "BASE_SUMMARY":
                row["provider_cash_report_currency"] = row["currency"]
                row["currency"] = account_currency
                row["account_currency"] = account_currency

    # If AccountInformation was absent but a unique accountId is present in the
    # provider payload, create exactly one account evidence row from provider
    # identity context. This is derived provider data, not a fabricated value.
    if not any(str(row.get("evidence_type") or "").upper() == "ACCOUNT" for row in prepared):
        if len(account_ids) == 1:
            account_id = next(iter(account_ids))
            prepared.insert(
                0,
                {
                    "record_type": "account",
                    "section": "account",
                    "provider_xml_tag": "FlexStatement",
                    "evidence_type": "ACCOUNT",
                    "account_id": account_id,
                    "account_number": account_id,
                    "provider_account_id": account_id,
                    "provider_account_key": account_id,
                    "account_currency": account_currency,
                    "environment": environment,
                    "account_environment": environment,
                    "account_state": account_state,
                },
            )

    parsed.rows = prepared
    parsed.columns = tuple(sorted({key for row in prepared for key in row.keys()}))

    unique_account = next(iter(account_ids)) if len(account_ids) == 1 else None

    parsed.metadata.update(
        {
            "report_source": "IBKR_PROVIDER_REPORT",
            "provider_reporting_format": artifact.mime_type,
            "ibkr_report_id": definition.report_id,
            "provider_account_id": unique_account,
            "account_id": unique_account,
            "account_number": unique_account,
            "provider_account_key": unique_account,
            "broker_account_name": account_name,
            "broker_account_type": account_type,
            "account_currency": account_currency,
            "report_reference": report_reference,
            "report_generated_at": report_generated_at,
            "environment": environment,
            "account_environment": environment,
            "account_state": account_state,
            "ibkr_account_name": account_name,
            "ibkr_account_type": account_type,
        }
    )
    return parsed
