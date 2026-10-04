from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from ..base_adapter import BaseProviderReportAdapter
from ...models import (
    AcquisitionImplementationStatus,
    AcquisitionMethod,
    AcquisitionSupport,
    ArtifactFormat,
    AuthenticationMethod,
    EvidenceClass,
    ReportDefinition,
    ReportingCapability,
)

OP_BUY = 0
OP_SELL = 1
OP_BUYLIMIT = 2
OP_SELLLIMIT = 3
OP_BUYSTOP = 4
OP_SELLSTOP = 5
OP_BALANCE = 6
OP_CREDIT = 7

_ORDER_TYPES = {
    OP_BUY: "buy",
    OP_SELL: "sell",
    OP_BUYLIMIT: "buy limit",
    OP_SELLLIMIT: "sell limit",
    OP_BUYSTOP: "buy stop",
    OP_SELLSTOP: "sell stop",
    OP_BALANCE: "balance",
    OP_CREDIT: "credit",
}

_PENDING_TYPES = {OP_BUYLIMIT, OP_SELLLIMIT, OP_BUYSTOP, OP_SELLSTOP}
_MARKET_TYPES = {OP_BUY, OP_SELL}
_SUMMARY_LABELS = {
    "deposit/withdrawal",
    "credit facility",
    "closed trade p/l",
    "floating p/l",
    "balance",
    "equity",
    "margin",
    "free margin",
}
_STAT_LABELS = {
    "gross profit",
    "gross loss",
    "total net profit",
    "profit factor",
    "expected payoff",
    "absolute drawdown",
    "maximal drawdown",
    "relative drawdown",
    "total trades",
    "short positions (won %)",
    "long positions (won %)",
    "profit trades (% of total)",
    "loss trades (% of total)",
    "largest profit trade",
    "largest loss trade",
    "average profit trade",
    "average loss trade",
    "maximum consecutive wins ($)",
    "maximum consecutive losses ($)",
    "maximal consecutive profit (count)",
    "maximal consecutive loss (count)",
    "average consecutive wins",
    "average consecutive losses",
}


def _label(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().rstrip(":")).lower()


def _number(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace(" ", "").replace(",", "")
    text = text.rstrip("%")
    if not text or not re.search(r"\d", text):
        return None
    text = re.sub(r"[^\d.+\-Ee]", "", text)
    try:
        return float(text)
    except ValueError:
        return None


def _percent(value: Any) -> float | None:
    return _number(value)


def _mt4_datetime(value: Any) -> datetime | None:
    """Parse MT4 server timestamps without inventing a timezone."""
    text = str(value or "").strip()
    if not text:
        return None
    for fmt in (
        "%Y.%m.%d %H:%M:%S",
        "%Y.%m.%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y %B %d, %H:%M:%S",
        "%Y %B %d, %H:%M",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def _context_account_id(header: dict[str, Any]) -> str | None:
    value = header.get("account")
    match = re.search(r"(\d{5,})", str(value or ""))
    return match.group(1) if match else (str(value).strip() if value else None)

def _canonical_reporting_environment(value: Any) -> str | None:
    """Normalize the canonical ProviderConnection environment to TTL values.

    The authoritative value comes from the canonical ProviderConnection, not
    from MT4 report text. MT4 account-history reports do not reliably encode
    the live/demo state in every record.
    """
    if value is None:
        return None

    raw = getattr(value, "value", value)
    normalized = str(raw).strip().lower()
    if not normalized:
        return None

    aliases = {
        "live": "live",
        "production": "live",
        "prod": "live",
        "demo": "demo",
        "paper": "demo",
        "sandbox": "demo",
        "test": "demo",
        "testing": "demo",
        "simulation": "demo",
    }
    return aliases.get(normalized, normalized)


def _parse_aggregate(value: Any) -> tuple[float | None, int | None]:
    text = str(value or "").strip()
    match = re.match(r"^([+\-]?\d[\d\s,\.]*)(?:\s*\((\d+)\))?$", text)
    if not match:
        return _number(text), None
    return _number(match.group(1)), int(match.group(2)) if match.group(2) else None


def _looks_datetime(value: Any) -> bool:
    return _mt4_datetime(value) is not None


def _cells(row: dict[str, Any]) -> list[str]:
    raw = row.get("raw_cells")
    if isinstance(raw, list):
        return [str(v).strip() for v in raw]
    values = []
    for key in sorted(
        (key for key in row if re.match(r"^column_\d+$", str(key))),
        key=lambda k: int(str(k).split("_")[-1]),
    ):
        values.append(str(row[key]).strip())
    return values


class MT4ReportAdapter(BaseProviderReportAdapter):
    provider_id = "mt4"
    provider_name = "MetaTrader 4"
    provider_aliases = ("MetaTrader 4", "MT4", "mt4")
    platform_kind = "PLATFORM"

    reports = (
        ReportDefinition(
            report_id="mt4_detailed_account_history",
            display_name="MT4 Detailed Account History Report",
            status="CORE",
            formats=(ArtifactFormat.HTML, ArtifactFormat.CSV, ArtifactFormat.PDF),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,),
            evidence_types=(
                "ACCOUNT",
                "BALANCE",
                "EQUITY",
                "MARGIN",
                "TRADE",
                "ORDER",
                "DEPOSIT",
                "WITHDRAWAL",
                "CASH_FUNDING_TRANSACTION",
                "PROVIDER_SOURCE_RECORD",
            ),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE, EvidenceClass.PROVIDER_DERIVED),
            source_authority="PROVIDER_REPORT",
            description=(
                "MT4 Account History Detailed Report covering account identity, "
                "closed/open trades, working orders, funding, financial snapshot, "
                "and provider statistical results."
            ),
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
                    status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
                    source_kind="AUTHENTICATED_MT4_PROVIDER_REPORT_BRIDGE",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=("existing_provider_connection",),
                    description=(
                        "Acquires MT4 account-history reporting data through the "
                        "TTL read-only Expert Advisor bridge running inside the "
                        "authenticated MT4 terminal."
                    ),
                ),
            ),
        ),
    )

    capability = ReportingCapability(
        provider_id="mt4",
        provider_name="MetaTrader 4",
        platform_kind="PLATFORM",
        acquisition_methods=(AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,),
        authentication_methods=(AuthenticationMethod.NONE,),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("MetaTrader 4", "MT4", "mt4"),
        read_only=True,
        requires_existing_provider_connection=True,
        description="MT4 native account-history reporting through an authenticated terminal bridge.",
    )

    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]:
        return {
            "account": ("ACCOUNT",),
            "balance": ("BALANCE",),
            "equity": ("EQUITY",),
            "margin": ("MARGIN",),
            "trade": ("TRADE",),
            "open_trade": ("TRADE",),
            "order": ("ORDER",),
            "working_order": ("ORDER",),
            "deposit": ("DEPOSIT",),
            "withdrawal": ("WITHDRAWAL",),
            "credit": ("CASH_FUNDING_TRANSACTION",),
            "provider_statistic": ("PROVIDER_SOURCE_RECORD",),
            "report_metadata": ("PROVIDER_SOURCE_RECORD",),
            "statement": ("ACCOUNT",),
        }

    def acquire_authenticated_provider_report(self, *, request, connection, report):
        from .mt4_report_source import acquire_mt4_provider_report
        result = acquire_mt4_provider_report(
            request=request,
            connection=connection,
            report=report,
        )
        from ...models import ReportArtifact
        content = result["content"]
        metadata = dict(result.get("metadata") or {})
        environment = _canonical_reporting_environment(
            getattr(connection, "environment", None)
        )
        if environment is not None:
            metadata.setdefault("environment", environment)
            metadata.setdefault("account_environment", environment)
            metadata.setdefault("account_state", environment)

        return ReportArtifact.new(
            request=request,
            provider_account_id=result.get("provider_account_id") or request.account_id,
            content=content,
            filename=result.get("filename") or "MT4-report.html",
            mime_type=result.get("mime_type") or "text/html",
            user_mediated=False,
            metadata=metadata,
            source_timestamp=result.get("source_timestamp"),
        )

    def prepare_parsed_report(self, parsed, *, artifact=None, definition=None):
        if parsed.mime_type == ArtifactFormat.HTML.value:
            parsed = self._prepare_html(parsed)
        elif parsed.mime_type == ArtifactFormat.CSV.value:
            out = []
            for row in parsed.rows:
                item = dict(row)
                item["record_type"] = item.get("record_type") or "provider_source_record"
                out.append(item)
            parsed.rows = out
            parsed.columns = tuple(sorted({k for row in out for k in row}))

        # MT4 Account History does not reliably encode DEMO/LIVE per row.
        # The canonical ProviderConnection environment is authoritative and
        # must be propagated to every synchronized evidence row.
        environment = _canonical_reporting_environment(
            (getattr(artifact, "metadata", {}) or {}).get("environment")
            or (getattr(artifact, "metadata", {}) or {}).get("account_environment")
        )
        if environment is not None:
            parsed.metadata = dict(getattr(parsed, "metadata", {}) or {})
            parsed.metadata["environment"] = environment
            parsed.metadata["account_environment"] = environment
            parsed.metadata["account_state"] = environment

            for row in parsed.rows:
                if not isinstance(row, dict):
                    continue
                if row.get("environment") in (None, ""):
                    row["environment"] = environment
                if row.get("account_environment") in (None, ""):
                    row["account_environment"] = environment
                if row.get("account_state") in (None, ""):
                    row["account_state"] = environment

            parsed.columns = tuple(
                sorted(
                    set(parsed.columns)
                    | {"environment", "account_environment", "account_state"}
                )
            )

        return parsed

    @classmethod
    def _parse_header(cls, rows: list[dict[str, Any]]) -> dict[str, Any]:
        header: dict[str, Any] = {}
        for row in rows:
            raw = _cells(row)
            if not raw:
                continue
            # Header cells can arrive as single strings such as "Account: 175889063".
            for cell in raw:
                if ":" not in cell:
                    continue
                left, right = cell.split(":", 1)
                label = _label(left)
                if label in {"account", "name", "currency", "leverage", "server", "company", "date"}:
                    header[label] = right.strip()
        # MT4 official report header places the report date in a right-aligned
        # cell without a "Date:" label.
        if "date" not in header:
            for row in rows[:3]:
                for cell in _cells(row):
                    match = re.search(
                        r"(\d{4}\s+[A-Za-z]+\s+\d{1,2},\s+\d{2}:\d{2}(?::\d{2})?)",
                        cell,
                    )
                    if match:
                        header["date"] = match.group(1)
                        break
                if "date" in header:
                    break
        return header

    @classmethod
    def _pairs(cls, raw: list[str]) -> dict[str, str]:
        pairs: dict[str, str] = {}
        for idx, cell in enumerate(raw):
            label = _label(cell)
            if label in _SUMMARY_LABELS or label in _STAT_LABELS:
                if idx + 1 < len(raw):
                    pairs[label] = raw[idx + 1]
            elif cell.rstrip().endswith(":") and idx + 1 < len(raw):
                pairs[label] = raw[idx + 1]
        return pairs

    @classmethod
    def _trade_record(cls, raw: list[str], header: dict[str, Any], *, open_trade: bool = False) -> dict[str, Any] | None:
        if len(raw) < 5 or not raw[0]:
            return None
        ticket = str(raw[0]).strip()
        open_time = _mt4_datetime(raw[1] if len(raw) > 1 else None)
        trade_type = _label(raw[2] if len(raw) > 2 else "")
        if trade_type in {"balance", "credit"}:
            return None
        close_time = _mt4_datetime(raw[8] if len(raw) > 8 else None)
        record_type = "TRADE"
        return {
            "record_type": record_type,
            "evidence_type": record_type,
            "ticket": ticket,
            "ticket_id": ticket,
            "order_id": ticket,
            "provider_reference": ticket,
            "open_time": raw[1] if len(raw) > 1 else None,
            "created_at": open_time,
            "opened_at": open_time,
            "timestamp": open_time,
            "close_time": raw[8] if len(raw) > 8 else None,
            "closed_at": close_time,
            "symbol": raw[4] if len(raw) > 4 else None,
            "type": trade_type,
            "side": trade_type if trade_type in {"buy", "sell"} else None,
            "volume": _number(raw[3]) if len(raw) > 3 else None,
            "open_price": _number(raw[5]) if len(raw) > 5 else None,
            "stop_loss": _number(raw[6]) if len(raw) > 6 else None,
            "take_profit": _number(raw[7]) if len(raw) > 7 else None,
            "close_price": _number(raw[9]) if len(raw) > 9 else None,
            "commission": _number(raw[10]) if len(raw) > 10 else None,
            "taxes": _number(raw[11]) if len(raw) > 11 else None,
            "swap": _number(raw[12]) if len(raw) > 12 else None,
            "profit": _number(raw[13]) if len(raw) > 13 else None,
            "trade_state": "OPEN" if open_trade else "CLOSED",
            **cls._context_from_header(header),
        }

    @classmethod
    def _balance_record(cls, raw: list[str], header: dict[str, Any]) -> list[dict[str, Any]]:
        if len(raw) < 4:
            return []
        text = " ".join(raw).lower()
        if "balance" not in text and "deposit" not in text and "withdraw" not in text:
            return []
        ticket = str(raw[0]).strip() if raw[0] else None
        timestamp = _mt4_datetime(raw[1] if len(raw) > 1 else None)
        amount = None
        for candidate in reversed(raw):
            amount = _number(candidate)
            if amount is not None:
                break
        if amount is None:
            return []
        activity = "deposit" if amount > 0 else "withdrawal" if amount < 0 else None
        if activity is None:
            return []
        evidence_type = "DEPOSIT" if activity == "deposit" else "WITHDRAWAL"
        return [{
            "record_type": evidence_type,
            "evidence_type": evidence_type,
            "activity_kind": activity,
            "amount": abs(amount),
            "source_deal_id": ticket,
            "provider_reference": ticket,
            "native_identifier": ticket,
            "transaction_time": timestamp,
            "timestamp": timestamp,
            "opened_at": timestamp,
            "source_record_type": "BALANCE",
            "source_collection": "closed_transactions",
            **cls._context_from_header(header),
            "provider_reference": ticket,
            "native_identifier": ticket,
        }]

    @classmethod
    def _account_snapshot(cls, header: dict[str, Any], summary: dict[str, str]) -> dict[str, Any]:
        account_id = _context_account_id(header)
        return {
            "record_type": "ACCOUNT",
            "evidence_type": "ACCOUNT",
            "account_id": account_id,
            "login": account_id,
            "name": header.get("name"),
            "currency": header.get("currency"),
            "leverage": _number(header.get("leverage")),
            "report_generated_at": _mt4_datetime(header.get("date")),
            "timestamp": _mt4_datetime(header.get("date")),
            "observed_at": _mt4_datetime(header.get("date")),
            "account_environment": None,
            **cls._context_from_header(header),
        }

    @classmethod
    def _context_from_header(cls, header: dict[str, Any]) -> dict[str, Any]:
        account_id = _context_account_id(header)
        generated_at = _mt4_datetime(header.get("date"))
        return {
            "account_name": header.get("name"),
            "account_id": account_id,
            "provider_account_id": account_id,
            "provider_reference": account_id,
            "account_currency": header.get("currency"),
            "report_generated_at": generated_at,
            "broker_server": header.get("server"),
            "broker_company": header.get("company"),
            "leverage": _number(header.get("leverage")),
        }

    @classmethod
    def _summary_records(cls, pairs: dict[str, str], header: dict[str, Any], funding: dict[str, float]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        report_time = _mt4_datetime(header.get("date"))
        for label, value in pairs.items():
            num = _number(value)
            if label == "deposit/withdrawal":
                net = num
                if net is not None:
                    funding["net"] = net
                continue
            if num is None and label != "profit factor":
                continue
            if label == "closed trade p/l":
                out.append({
                    "record_type": "EQUITY",
                    "evidence_type": "EQUITY",
                    "realized_pnl": num,
                    "report_statistic": label,
                    "timestamp": report_time,
                    "observed_at": report_time,
                    **cls._context_from_header(header),
                })
            elif label == "floating p/l":
                out.append({
                    "record_type": "EQUITY",
                    "evidence_type": "EQUITY",
                    "unrealized_pnl": num,
                    "report_statistic": label,
                    "timestamp": report_time,
                    "observed_at": report_time,
                    **cls._context_from_header(header),
                })
            elif label == "balance":
                out.append({
                    "record_type": "BALANCE",
                    "evidence_type": "BALANCE",
                    "balance": num,
                    "timestamp": report_time,
                    "observed_at": report_time,
                    **cls._context_from_header(header),
                })
            elif label == "equity":
                out.append({
                    "record_type": "EQUITY",
                    "evidence_type": "EQUITY",
                    "equity": num,
                    "timestamp": report_time,
                    "observed_at": report_time,
                    **cls._context_from_header(header),
                })
            elif label in {"margin", "free margin"}:
                out.append({
                    "record_type": "MARGIN",
                    "evidence_type": "MARGIN",
                    "margin": num if label == "margin" else None,
                    "free_margin": num if label == "free margin" else None,
                    "timestamp": report_time,
                    "observed_at": report_time,
                    **cls._context_from_header(header),
                })
            elif label == "credit facility":
                out.append({
                    "record_type": "ACCOUNT",
                    "evidence_type": "ACCOUNT",
                    "credit": num,
                    "timestamp": report_time,
                    "observed_at": report_time,
                    **cls._context_from_header(header),
                })
        return out

    def _prepare_html(self, parsed):
        header = self._parse_header(parsed.rows)
        current_section = ""
        out: list[dict[str, Any]] = []
        summary_pairs: dict[str, str] = {}
        deposits = 0.0
        withdrawals = 0.0

        for row in parsed.rows:
            section = str(row.get("section") or current_section or "").strip()
            if row.get("record_type") == "section":
                current_section = str(row.get("value") or row.get("section") or "").strip()
                continue

            raw = _cells(row)
            if not raw:
                continue

            pairs = self._pairs(raw)
            summary_pairs.update(pairs)
            low_section = section.lower()

            if "closed transactions" in low_section:
                balance_rows = self._balance_record(raw, header)
                if balance_rows:
                    for item in balance_rows:
                        if item["evidence_type"] == "DEPOSIT":
                            deposits += item["amount"]
                        else:
                            withdrawals += item["amount"]
                        out.append(item)
                    continue

                trade = self._trade_record(raw, header, open_trade=False)
                if trade:
                    out.append(trade)
                continue

            if "open trades" in low_section:
                if raw and _label(raw[0]) == "no transactions":
                    continue
                trade = self._trade_record(raw, header, open_trade=True)
                if trade:
                    out.append(trade)
                continue

            if "working orders" in low_section:
                if raw and _label(raw[0]) == "no transactions":
                    continue
                if len(raw) >= 8:
                    order_id = str(raw[0]).strip()
                    opened_at = _mt4_datetime(raw[1])
                    out.append({
                        "record_type": "ORDER",
                        "evidence_type": "ORDER",
                        "order_id": order_id,
                        "ticket_id": order_id,
                        "provider_reference": order_id,
                        "created_at": opened_at,
                        "timestamp": opened_at,
                        "open_time": raw[1],
                        "type": _label(raw[2]),
                        "volume": _number(raw[3]),
                        "symbol": raw[4],
                        "price": _number(raw[5]),
                        "stop_loss": _number(raw[6]),
                        "take_profit": _number(raw[7]),
                        "market_price": _number(raw[9] if len(raw) > 9 else None),
                        "working_order": True,
                        **self._context_from_header(header),
                    })
                continue

            for label, value in pairs.items():
                if label in _STAT_LABELS:
                    out.append({
                        "record_type": "provider_statistic",
                        "evidence_type": "PROVIDER_SOURCE_RECORD",
                        "section": section,
                        "statistic": label,
                        "value": value,
                        "value_number": _number(value),
                        "timestamp": _mt4_datetime(header.get("date")),
                        "observed_at": _mt4_datetime(header.get("date")),
                        **self._context_from_header(header),
                    })

        report_time = _mt4_datetime(header.get("date"))

        account = self._account_snapshot(header, summary_pairs)
        credit = _number(summary_pairs.get("credit facility"))
        if credit is not None:
            account["credit"] = credit

        balance = _number(summary_pairs.get("balance"))
        if balance is not None:
            out.append({
                "record_type": "BALANCE",
                "evidence_type": "BALANCE",
                "balance": balance,
                "deposits": deposits,
                "withdrawals": withdrawals,
                "timestamp": report_time,
                "observed_at": report_time,
                **self._context_from_header(header),
            })

        equity = _number(summary_pairs.get("equity"))
        realized = _number(summary_pairs.get("closed trade p/l"))
        unrealized = _number(summary_pairs.get("floating p/l"))
        if equity is not None or realized is not None or unrealized is not None:
            out.append({
                "record_type": "EQUITY",
                "evidence_type": "EQUITY",
                "equity": equity,
                "balance": balance,
                "realized_pnl": realized,
                "unrealized_pnl": unrealized,
                "timestamp": report_time,
                "observed_at": report_time,
                **self._context_from_header(header),
            })

        margin = _number(summary_pairs.get("margin"))
        free_margin = _number(summary_pairs.get("free margin"))
        if margin is not None or free_margin is not None:
            out.append({
                "record_type": "MARGIN",
                "evidence_type": "MARGIN",
                "margin": margin,
                "free_margin": free_margin,
                "timestamp": report_time,
                "observed_at": report_time,
                **self._context_from_header(header),
            })

        out.insert(0, account)
        parsed.rows = out
        parsed.columns = tuple(sorted({key for row in out for key in row}))
        parsed.metadata.update({
            "account_currency": header.get("currency"),
            "broker_account_name": header.get("name"),
            "broker_server": header.get("server"),
            "broker_company": header.get("company"),
            "account_id": _context_account_id(header),
            "report_generated_at": report_time,
            "report_source": "MT4_ACCOUNT_HISTORY_REPORT",
        })
        return parsed


# Backward-compatible alias used by some existing registries/imports.
MT4Adapter = MT4ReportAdapter
