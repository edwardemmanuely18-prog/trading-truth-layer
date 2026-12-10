from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..base_adapter import BaseProviderReportAdapter
from ...models import (
    AcquisitionImplementationStatus,
    AcquisitionMethod,
    AcquisitionSupport,
    ArtifactFormat,
    AuthenticationMethod,
    EvidenceClass,
    ParsedReport,
    ReportDefinition,
    ReportingCapability,
)


class MT5ReportAdapter(BaseProviderReportAdapter):
    """MetaTrader 5 provider-specific reporting semantics (V1.15).

    All parsing, mapping, normalization, UEA transport and registry work remain
    shared. This adapter only interprets MT5's native report vocabulary/layout.
    """

    provider_id = "mt5"
    provider_name = "MetaTrader 5"
    provider_aliases = ("MetaTrader 5", "MT5", "mt5")
    platform_kind = "PLATFORM"

    _SOURCE_TYPES = (
        "ACCOUNT",
        "ORDER",
        "DEAL",
        "POSITION",
        "BALANCE",
        "EQUITY",
        "MARGIN",
        "DEPOSIT",
        "WITHDRAWAL",
        "INSTRUMENT",
        "CASH_FUNDING_TRANSACTION",
        "ACTIVITY",
        "DIVIDEND_INCOME",
        "FEE_COMMISSION",
        "ADJUSTMENT",
        "PROVIDER_SOURCE_RECORD",
    )

    reports = (
        ReportDefinition(
            report_id="mt5_trading_report",
            display_name="MT5 Trading Report Core",
            status="CORE",
            formats=(ArtifactFormat.PDF, ArtifactFormat.HTML, ArtifactFormat.CSV),
            acquisition_methods=(
                AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
            ),
            evidence_types=_SOURCE_TYPES,
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "MetaTrader 5 trading report covering account identity, orders, "
                "deals, positions, financial snapshot and funding activity."
            ),
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
                    status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
                    source_kind="AUTHENTICATED_PROVIDER_REPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=("existing_provider_connection",),
                    description=(
                        "Acquires the provider-controlled MT5 trading report through "
                        "the existing authenticated Provider Connection."
                    ),
                ),
            ),
        ),
        ReportDefinition(
            report_id="mt5_detailed_trading_report",
            display_name="MT5 Detailed Trading Report Core",
            status="CORE",
            formats=(ArtifactFormat.PDF, ArtifactFormat.HTML, ArtifactFormat.CSV),
            acquisition_methods=(
                AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
            ),
            evidence_types=(
                "ACCOUNT", "ORDER", "DEAL", "POSITION", "BALANCE", "EQUITY", "MARGIN",
                "DEPOSIT", "WITHDRAWAL", "INSTRUMENT", "CASH_FUNDING_TRANSACTION",
                "ACTIVITY", "DIVIDEND_INCOME", "FEE_COMMISSION", "ADJUSTMENT",
                "PROVIDER_SOURCE_RECORD",
            ),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Detailed MT5 account-history report with header, orders, deals, "
                "positions, working orders, summary and details."
            ),
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
                    status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
                    source_kind="AUTHENTICATED_PROVIDER_REPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=("existing_provider_connection",),
                    description=(
                        "Acquires the provider-controlled MT5 detailed report "
                        "through the authenticated reporting service attached "
                        "to the existing Provider Connection."
                    ),
                ),
            ),
        ),
        ReportDefinition(
            report_id="mt5_trading_report_statistics",
            display_name="MT5 Trading Report Statistics Supplementary",
            status="SUPPLEMENTARY",
            formats=(ArtifactFormat.PDF, ArtifactFormat.HTML, ArtifactFormat.CSV),
            acquisition_methods=(AcquisitionMethod.PORTAL_EXPORT, AcquisitionMethod.MANUAL_UPLOAD),
            evidence_types=("PROVIDER_SOURCE_RECORD",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_REPORT",
            description="Provider-calculated performance and risk statistics; preserved as derived evidence.",
            acquisition_support=(
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                ),
                AcquisitionSupport(
                    method=AcquisitionMethod.MANUAL_UPLOAD,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                ),
            ),
        ),
    )

    capability = ReportingCapability(
        provider_id="mt5",
        provider_name="MetaTrader 5",
        platform_kind="PLATFORM",
        acquisition_methods=(
            AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT,
        ),
        authentication_methods=(AuthenticationMethod.NONE,),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("MetaTrader 5", "MT5", "mt5"),
        read_only=True,
        requires_existing_provider_connection=True,
        description="MT5 native reporting surfaces with existing-connection acquisition.",
    )

    _SUMMARY_LABELS = {
        "balance": "BALANCE",
        "equity": "EQUITY",
        "margin": "MARGIN",
        "free margin": "MARGIN",
        "margin level": "MARGIN",
        "floating p/l": "EQUITY",
        "credit facility": "ACCOUNT",
        "deposits": "BALANCE",
        "withdrawals": "BALANCE",
        "deposit": "BALANCE",
        "withdrawal": "BALANCE",
    }

    _STAT_LABELS = {
        "total net profit", "closed trade p/l", "closed p/l", "netto p/l", "gross profit", "gross loss", "profit factor", "expected payoff",
        "recovery factor", "sharpe ratio", "balance drawdown absolute", "balance drawdown maximal",
        "balance drawdown relative", "total trades", "short trades (won %)", "long trades (won %)",
        "profit trades (% of total)", "loss trades (% of total)", "largest profit trade", "largest loss trade",
        "average profit trade", "average loss trade", "maximum consecutive wins ($)",
        "maximum consecutive losses ($)", "maximal consecutive profit (count)",
        "maximal consecutive loss (count)", "average consecutive wins", "average consecutive losses",
    }

    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]:
        mapping = {
            "account": ("ACCOUNT",),
            "balance": ("BALANCE",),
            "equity": ("EQUITY",),
            "margin": ("MARGIN",),
            "order": ("ORDER",),
            "working_order": ("ORDER",),
            "deal": ("DEAL",),
            "position": ("POSITION",),
            "deposit": ("DEPOSIT",),
            "withdrawal": ("WITHDRAWAL",),
            "dividend": ("DIVIDEND_INCOME",),
            "commission": ("FEE_COMMISSION",),
            "fee": ("FEE_COMMISSION",),
            "instrument": ("INSTRUMENT",),
            "symbol": ("INSTRUMENT",),
            "activity": ("ACTIVITY",),
            "cash_funding_transaction": ("CASH_FUNDING_TRANSACTION",),
            "credit": ("CASH_FUNDING_TRANSACTION",),
            "adjustment": ("ADJUSTMENT",),
            "correction": ("ADJUSTMENT",),
            "provider_statistic": ("PROVIDER_SOURCE_RECORD",),
            "report_metadata": ("PROVIDER_SOURCE_RECORD",),
            "provider_source_record": ("PROVIDER_SOURCE_RECORD",),
            "statement": ("ACCOUNT",),
        }
        if report_id == "mt5_trading_report_statistics":
            return {**mapping, "statistics": ("PROVIDER_SOURCE_RECORD",)}
        return mapping

    def prepare_parsed_report(self, parsed: ParsedReport, *, artifact=None, definition=None):
        if parsed.mime_type == ArtifactFormat.HTML.value:
            return self._prepare_html(parsed, artifact=artifact)
        if parsed.mime_type == ArtifactFormat.PDF.value:
            return self._prepare_pdf(parsed)
        if parsed.mime_type == ArtifactFormat.JSON.value:
            return self._prepare_runtime(parsed)
        if parsed.mime_type == ArtifactFormat.CSV.value:
            return self._prepare_csv(parsed)
        return parsed

    def _prepare_html(self, parsed: ParsedReport, *, artifact=None) -> ParsedReport:
        header: dict[str, Any] = {}
        summary: dict[str, Any] = {}
        out: list[dict[str, Any]] = []
        current_section: str | None = None

        for row in parsed.rows:
            row = dict(row or {})
            section = str(row.get("section") or current_section or "").strip()
            if row.get("record_type") == "section":
                current_section = str(row.get("section") or row.get("value") or "").strip()
                continue
            row["section"] = section

            if row.get("record_type") == "html_key_value":
                field = self._label(row.get("field"))
                value = row.get("value")

                # The shared HTML parser may represent MT5 report summary cells
                # as html_key_value rows rather than table-row cells. Header fields
                # are handled first; report financial semantics remain provider-
                # specific here in the MT5 adapter.
                if field in {
                    "name",
                    "account",
                    "company",
                    "date",
                    "server",
                    "currency",
                    "environment",
                    "type",
                    "login",
                    "leverage",
                }:
                    header[field] = value
                    continue

                if field in self._SUMMARY_LABELS:
                    summary[field] = value
                    continue

                if field in self._STAT_LABELS:
                    # MT5 reports the closed/trading result as provider-derived
                    # report statistics. Only the authoritative total result is
                    # promoted to the EQUITY snapshot; the remaining statistics
                    # stay in the immutable provider report artifact and are not
                    # emitted as blank PROVIDER_SOURCE_RECORD evidence.
                    if field in {
                        "total net profit",
                        "closed trade p/l",
                        "closed p/l",
                        "netto p/l",
                    }:
                        summary["realized_pnl"] = value
                    continue

                continue

            raw = [str(v) for v in row.get("raw_cells", [])]
            pairs = self._label_pairs(raw)
            pair_labels = {self._label(k) for k in pairs}

            # MT5's Deals section contains both actual deal rows and the financial
            # summary rows that follow the deal table. Process timestamped deal
            # rows before considering label/value summary semantics.
            if section.lower() == "deals" and self._looks_datetime(raw[0] if raw else ""):
                out.extend(self._deal_records(raw, header))
                continue

            if pair_labels & set(self._SUMMARY_LABELS):
                for label, value in pairs.items():
                    canonical = self._label(label)
                    if canonical not in self._SUMMARY_LABELS:
                        continue
                    summary[canonical] = value
                continue

            if section.lower() in {"positions"} and len(raw) >= 13 and self._looks_datetime(raw[0]):
                out.append(self._position_record(raw, header))
                continue
            if section.lower() in {"orders", "working orders"} and len(raw) >= 9 and self._looks_datetime(raw[0]):
                out.append(self._order_record(raw, header, working=(section.lower() == "working orders")))
                continue
            if section.lower() in {"results", "balance drawdown:", "details"} or pair_labels & self._STAT_LABELS:
                for label, value in pairs.items():
                    canonical_label = self._label(label)
                    if canonical_label in self._STAT_LABELS:
                        if canonical_label in {"total net profit", "closed trade p/l", "closed p/l", "netto p/l"}:
                            summary["realized_pnl"] = value
                            continue
                        out.append({
                            "record_type": "provider_statistic",
                            "evidence_type": "PROVIDER_SOURCE_RECORD",
                            "section": section,
                            "statistic": label.rstrip(":"),
                            "value": _number(value),
                            "_evidence_class": EvidenceClass.PROVIDER_DERIVED,
                            **self._context_from_header(header),
                        })
                continue

            # Unknown visual report rows are retained in the immutable source artifact,
            # but are not promoted into blank canonical evidence records. This prevents
            # untyped UI entries while preserving the original report bytes for audit.

        # One authoritative account snapshot + explicit financial snapshots.
        # Funding totals are provider-report-derived aggregates over the native
        # balance DEAL rows already preserved above; no synthetic transaction is
        # created when the source report contains no funding event.
        deposit_rows = [
            row for row in out
            if row.get("record_type") == "DEPOSIT" and _number(row.get("amount")) is not None
        ]
        withdrawal_rows = [
            row for row in out
            if row.get("record_type") == "WITHDRAWAL" and _number(row.get("amount")) is not None
        ]

        def _summary_funding(label: str):
            raw_value = summary.get(label)
            if raw_value in (None, ""):
                return None, 0
            return _aggregate_value(raw_value)

        deposit_aggregate, deposit_aggregate_count = _summary_funding("deposits")
        withdrawal_aggregate, withdrawal_aggregate_count = _summary_funding("withdrawals")

        # Native MT5 balance deals are the authoritative transaction-level source
        # for funding enrichment. The shared HTML parser normally exposes them as
        # DEAL rows, but keep a provider-specific artifact fallback because a
        # parser variant may preserve the immutable artifact while omitting a
        # timestamped row from the structured projection. This does not bypass the
        # parser for ordinary evidence; it only recovers the provider-native
        # funding reference needed to enrich the already-authorized DEPOSIT record.
        native_funding = self._native_balance_funding_from_rows(out)
        if not native_funding and artifact is not None:
            native_funding = self._native_balance_funding_from_html_artifact(artifact)

        deposits_total = (
            sum(_number(row.get("amount")) or 0.0 for row in deposit_rows)
            if deposit_rows else deposit_aggregate
        )
        withdrawals_total = (
            sum(_number(row.get("amount")) or 0.0 for row in withdrawal_rows)
            if withdrawal_rows else withdrawal_aggregate
        )
        deposit_count = len(deposit_rows) if deposit_rows else deposit_aggregate_count
        withdrawal_count = len(withdrawal_rows) if withdrawal_rows else withdrawal_aggregate_count

        # Prefer native transaction identifiers when a DEPOSIT row already exists.
        # This keeps the transaction-level provider reference even when the report
        # mapper also exposes an aggregate funding total.
        if native_funding and deposit_rows:
            for deposit_row in deposit_rows:
                deposit_row.setdefault("source_deal_id", native_funding.get("source_deal_id"))
                deposit_row.setdefault("provider_reference", native_funding.get("provider_reference"))
                deposit_row.setdefault("native_identifier", native_funding.get("provider_reference"))
                deposit_row.setdefault("transaction_time", native_funding.get("transaction_time"))
                deposit_row.setdefault("source_record_type", "DEAL")
                deposit_row.setdefault("source_collection", "deals")
                deposit_row.setdefault("amount_source_field", "profit")

        # If the provider report exposes only aggregate funding totals, retain them
        # as provider-reported funding evidence. Never synthesize a zero transaction.
        if not deposit_rows and deposits_total is not None and (deposits_total != 0 or deposit_count > 0):
            enriched_deposit = {
                "record_type": "DEPOSIT",
                "evidence_type": "DEPOSIT",
                "activity_kind": "deposit",
                "amount": deposits_total,
                "count": deposit_count,
                "reported_aggregate": True,
                **self._context_from_header(header),
            }
            if native_funding:
                enriched_deposit.update({
                    "source_deal_id": native_funding.get("source_deal_id"),
                    "provider_reference": native_funding.get("provider_reference"),
                    "native_identifier": native_funding.get("provider_reference"),
                    "transaction_time": native_funding.get("transaction_time"),
                    "source_record_type": "DEAL",
                    "source_collection": "deals",
                    "amount_source_field": "profit",
                })
            out.append(enriched_deposit)
        if not withdrawal_rows and withdrawals_total is not None and (withdrawals_total != 0 or withdrawal_count > 0):
            out.append({
                "record_type": "WITHDRAWAL",
                "evidence_type": "WITHDRAWAL",
                "activity_kind": "withdrawals",
                "amount": withdrawals_total,
                "count": withdrawal_count,
                "reported_aggregate": True,
                **self._context_from_header(header),
            })

        context = self._context_from_header(header)
        report_timestamp = _mt5_datetime_iso(header.get("date"))
        account = self._account_record(header, summary)
        out.insert(0, account)

        balance_payload = {
            "balance": _number(summary.get("balance")),
            "deposits": deposits_total,
            "withdrawals": withdrawals_total,
            "deposit_count": deposit_count,
            "withdrawal_count": withdrawal_count,
        }
        realized_pnl = _number(summary.get("realized_pnl"))
        equity_payload = {
            "equity": _number(summary.get("equity")),
            "balance": _number(summary.get("balance")),
            "unrealized_pnl": _number(summary.get("floating p/l")),
            "realized_pnl": realized_pnl,
            # Keep provider-reported total P/L available through the shared
            # financial/profit aliases without changing the shared adapter layer.
            "realized_profit": realized_pnl,
            "profit": realized_pnl,
            "net_pnl": realized_pnl,
            "realized_pnl_source": "MT5_PROVIDER_REPORTED_TOTAL_NET_PROFIT",
        }
        margin_value = _number(summary.get("margin"))
        margin_payload = {
            "margin": margin_value,
            "used_margin": margin_value,
            "free_margin": _number(summary.get("free margin")),
            "margin_level": _percent(summary.get("margin level")),
        }
        for evidence_type, payload in (
            ("BALANCE", balance_payload),
            ("EQUITY", equity_payload),
            ("MARGIN", margin_payload),
        ):
            if any(value is not None for value in payload.values()):
                out.append({
                    "record_type": evidence_type,
                    "evidence_type": evidence_type,
                    **payload,
                    **context,
                    # ACCOUNT/BALANCE/EQUITY/MARGIN are report snapshots, so
                    # their semantic timestamp is the provider report's own Date.
                    "timestamp": report_timestamp,
                    "observed_at": report_timestamp,
                    "snapshot_at": report_timestamp,
                })

        parsed.rows = out
        parsed.columns = tuple(sorted({key for row in out for key in row.keys()}))
        parsed.metadata.update({
            "report_source": "MT5_HTML_TRADING_REPORT",
            "account_id": _extract_account_id(header.get("account")),
            "account_number": _extract_account_id(header.get("account")),
            "provider_account_id": _extract_account_id(header.get("account")),
            "report_reference": self._report_reference(header),
            "account_currency": self._account_currency(header),
            "broker_server": self._account_server(header),
            "broker_company": header.get("company"),
            "broker_account_name": header.get("name"),
            "account_state": self._account_environment(header),
            "broker_account_type": self._account_type(header),
            "leverage": self._account_leverage(header),
            "report_generated_at": header.get("date"),
        })
        return parsed

    def _prepare_pdf(self, parsed: ParsedReport) -> ParsedReport:
        page_texts = [str(row.get("text") or "") for row in parsed.rows]
        text = "\n".join(page_texts)
        header = self._parse_pdf_header(text)
        summary: dict[str, Any] = {}
        for label in (
            "balance", "equity", "margin", "free margin", "margin level",
            "credit", "floating p/l", "total net profit", "closed trade p/l",
            "dividends", "corrections",
        ):
            value = self._find_pdf_value(text, label)
            if value is not None:
                summary[label] = value
        for label in ("deposits", "withdrawals"):
            amount, count = self._find_pdf_aggregate(text, label)
            if amount is not None or count is not None:
                summary[label] = f"{amount if amount is not None else 0} ({count if count is not None else 0})"

        out: list[dict[str, Any]] = [
            self._account_record(header, summary, source="MT5_PDF_TRADING_REPORT")
        ]

        if summary.get("balance") is not None:
            out.append({
                "record_type": "BALANCE", "evidence_type": "BALANCE",
                "balance": _number(summary["balance"]), **self._context_from_header(header),
            })
        if summary.get("equity") is not None:
            out.append({
                "record_type": "EQUITY", "evidence_type": "EQUITY",
                "equity": _number(summary["equity"]),
                "balance": _number(summary.get("balance")),
                "unrealized_pnl": _number(summary.get("floating p/l")),
                **self._context_from_header(header),
            })
        if any(summary.get(k) is not None for k in ("margin", "free margin", "margin level")):
            out.append({
                "record_type": "MARGIN", "evidence_type": "MARGIN",
                "margin": _number(summary.get("margin")),
                "used_margin": _number(summary.get("margin")),
                "free_margin": _number(summary.get("free margin")),
                "margin_level": _percent(summary.get("margin level")),
                **self._context_from_header(header),
            })

        for aggregate, evidence_type in (("deposits", "DEPOSIT"), ("withdrawals", "WITHDRAWAL")):
            value = summary.get(aggregate)
            if value is not None:
                amount, count = _aggregate_value(value)
                out.append({
                    "record_type": evidence_type,
                    "evidence_type": evidence_type,
                    "activity_kind": aggregate,
                    "amount": amount,
                    "count": count,
                    "reported_aggregate": True,
                    **self._context_from_header(header),
                })

        # The visual MT5 report explicitly exposes provider-reported aggregate
        # credit, dividend and correction values even when their amount is zero.
        for aggregate, evidence_type in (
            ("credit", "CASH_FUNDING_TRANSACTION"),
            ("dividends", "DIVIDEND_INCOME"),
            ("corrections", "ADJUSTMENT"),
        ):
            value = summary.get(aggregate)
            if value is not None:
                out.append({
                    "record_type": evidence_type,
                    "evidence_type": evidence_type,
                    "activity_kind": aggregate,
                    "amount": _number(value),
                    "reported_aggregate": True,
                    **self._context_from_header(header),
                })

        # Preserve the provider's five visual report sections as structured,
        # provider-source records. These calculations are not converted into TTL
        # derived calculations.
        for page_no, page_text in enumerate(page_texts, start=1):
            clean = re.sub(r"\s+", " ", page_text).strip()
            section_match = re.search(r"(?:^|\n)\s*(\d+\.\s*(?:Summary|Profit & Loss|Long & Short|Symbols|Risks))", page_text, re.I)
            section = section_match.group(1) if section_match else f"PDF_PAGE_{page_no}"
            section_lower = section.lower()
            record: dict[str, Any] = {
                "record_type": "provider_source_record",
                "evidence_type": "PROVIDER_SOURCE_RECORD",
                "report_section": section,
                "page": page_no,
                "raw_text": page_text,
                **self._context_from_header(header),
            }
            if "profit & loss" in section_lower:
                for label in ("profit", "dividends", "swaps", "loss", "commissions"):
                    value = self._find_pdf_value(page_text, label)
                    if value is not None:
                        record[f"{label.replace(' ', '_')}_value"] = _number(value)
            elif "long & short" in section_lower:
                record.update(_parse_pdf_long_short(page_text))
            elif "symbols" in section_lower:
                symbol_metrics = _parse_pdf_symbols(page_text)
                record.update(symbol_metrics)
                symbol = symbol_metrics.get("symbol")
                if symbol:
                    out.append({
                        "record_type": "INSTRUMENT",
                        "evidence_type": "INSTRUMENT",
                        "symbol": symbol,
                        "deal_count": symbol_metrics.get("deal_count"),
                        "profit_factor": symbol_metrics.get("profit_factor"),
                        "fees": symbol_metrics.get("fees"),
                        "provider_reference": symbol,
                        **self._context_from_header(header),
                    })
            elif "risks" in section_lower:
                record.update(_parse_pdf_risks(page_text))
            elif "summary" in section_lower:
                record["gain"] = _percent(self._find_pdf_value(page_text, "gain"))
                record["trading_activity"] = _percent(self._find_pdf_value(page_text, "trading activity"))
                record["growth"] = _percent(self._find_pdf_value(page_text, "growth"))
                record["drawdown"] = _percent(self._find_pdf_value(page_text, "drawdown"))
                record["gross_profit"] = _number(self._find_pdf_value(page_text, "gross profit"))
                record["gross_loss"] = _number(self._find_pdf_value(page_text, "gross loss"))
            out.append(record)

        parsed.rows = out
        parsed.columns = tuple(sorted({key for row in out for key in row.keys()}))
        parsed.metadata.update({
            "report_source": "MT5_PDF_TRADING_REPORT",
            "account_id": _extract_account_id(header.get("account")),
            "account_number": _extract_account_id(header.get("account")),
            "provider_account_id": _extract_account_id(header.get("account")),
            "report_reference": self._report_reference(header),
            "account_currency": header.get("currency"),
            "broker_server": header.get("server"),
            "broker_company": header.get("company"),
            "broker_account_name": header.get("name"),
            "account_state": header.get("environment"),
            "broker_account_type": header.get("account_type"),
            "leverage": self._account_leverage(header),
            "report_generated_at": header.get("date"),
        })
        return parsed

    @staticmethod
    def _runtime_funding_records(rows: list[dict[str, Any]], context: dict[str, Any]) -> list[dict[str, Any]]:
        """Derive MT5 funding evidence from provider runtime cash/balance rows."""
        records: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        for row in rows:
            item = dict(row or {})
            record_type = str(item.get("record_type") or "").upper()
            source_collection = str(item.get("source_collection") or "").lower()
            deal_type = str(
                item.get("deal_type") or item.get("type") or item.get("event_type")
                or item.get("activity_kind") or ""
            ).strip().lower()
            funding_tokens = {"balance", "deposit", "withdrawal", "cash", "cash_in", "cash_out", "funding", "transfer", "credit", "debit"}
            looks_like_funding = (
                record_type in {"DEAL", "ACTIVITY", "CASH_FUNDING_TRANSACTION"}
                or source_collection in {"deals", "activity", "history", "transactions", "funding"}
                or deal_type in funding_tokens
            )
            if not looks_like_funding:
                continue
            amount = None
            amount_key = None
            for key in ("profit", "amount", "transaction_amount", "cash_amount", "balance_change", "change", "delta", "value", "credit", "debit"):
                parsed_amount = _number(item.get(key))
                if parsed_amount is not None:
                    amount, amount_key = parsed_amount, key
                    break
            normalized_type = deal_type.replace("_", " ").strip()
            # MetaTrader 5 runtime deal rows may expose DEAL_TYPE_* as numeric
            # enum values rather than the human-readable report labels.
            runtime_deal_type_aliases = {
                "2": "balance",
                "3": "credit",
                "4": "charge",
                "5": "correction",
                "6": "bonus",
                "12": "interest",
                "15": "dividend",
                "16": "dividend franked",
            }
            normalized_type = runtime_deal_type_aliases.get(normalized_type, normalized_type)
            if normalized_type.startswith("deal_type_"):
                normalized_type = normalized_type[len("deal_type_"):].replace("_", " ")
            if normalized_type in {"deposit", "cash in", "funding", "credit"} and amount is not None:
                activity_type = "DEPOSIT"; amount = abs(amount)
            elif normalized_type in {"withdrawal", "cash out", "debit"} and amount is not None:
                activity_type = "WITHDRAWAL"; amount = abs(amount)
            elif normalized_type == "balance" and amount is not None:
                activity_type = "DEPOSIT" if amount > 0 else "WITHDRAWAL" if amount < 0 else None
                amount = abs(amount)
            elif source_collection in {"transactions", "funding"} and amount is not None:
                activity_type = "DEPOSIT" if amount > 0 else "WITHDRAWAL" if amount < 0 else None
                amount = abs(amount)
            else:
                activity_type = None
            if activity_type is None or amount is None:
                continue
            provider_reference = None
            for key in ("deal_id", "deal", "ticket", "transaction_id", "id", "reference", "provider_reference", "native_identifier"):
                candidate = item.get(key)
                if candidate not in (None, ""):
                    provider_reference = str(candidate).strip()
                    break
            timestamp = None
            for key in ("time", "timestamp", "datetime", "date_time", "transaction_time", "created_at", "event_time"):
                candidate = item.get(key)
                if candidate not in (None, ""):
                    timestamp = candidate
                    break
            dedupe_key = (activity_type, provider_reference or "", str(timestamp or ""))
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            records.append({
                **item,
                "record_type": activity_type,
                "evidence_type": activity_type,
                "activity_kind": "deposit" if activity_type == "DEPOSIT" else "withdrawal",
                "amount": amount,
                "transaction_time": timestamp,
                "source_deal_id": provider_reference,
                "provider_reference": provider_reference,
                "source_record_type": record_type or None,
                "source_collection": source_collection or None,
                "amount_source_field": amount_key,
                **MT5ReportAdapter._context_from_header(context),
            })
        return records

    @staticmethod
    def _augment_runtime_payload(payload: Any) -> Any:
        """Normalize MT5 runtime cash collections at the provider boundary."""
        if not isinstance(payload, dict):
            return payload
        augmented = dict(payload)
        source_rows: list[Any] = []
        for key in ("transactions", "transaction_history", "funding", "funding_transactions", "cash_funding", "cash_transactions"):
            value = augmented.get(key)
            if isinstance(value, list):
                source_rows.extend(value)
            elif isinstance(value, dict):
                source_rows.append(value)
        if source_rows:
            existing_activity = augmented.get("activity")
            activity = list(existing_activity) if isinstance(existing_activity, list) else ([] if existing_activity is None else [existing_activity])
            for item in source_rows:
                if isinstance(item, dict):
                    candidate = dict(item)
                    candidate.setdefault("record_type", "ACTIVITY")
                    candidate.setdefault("source_collection", "transactions")
                    activity.append(candidate)
            augmented["activity"] = activity
        return augmented

    def _prepare_runtime(self, parsed: ParsedReport) -> ParsedReport:
        rows = [dict(r) for r in parsed.rows]
        accounts = [r for r in rows if r.get("record_type") == "ACCOUNT"]
        financials = [r for r in rows if r.get("record_type") == "FINANCIAL_SNAPSHOT"]
        context = dict(accounts[0]) if accounts else {}
        financial = dict(financials[0]) if financials else {}
        account = self._runtime_account_record(context, financial)
        out = [account]
        out.extend(rows)
        for etype, key in (("BALANCE", "balance"), ("EQUITY", "equity"), ("MARGIN", "margin")):
            if financial.get(key) is not None or (etype == "MARGIN" and any(financial.get(k) is not None for k in ("free_margin", "margin_level"))):
                item = {"record_type": etype, "evidence_type": etype, **financial}
                if etype == "MARGIN":
                    item.update({k: financial.get(k) for k in ("margin", "free_margin", "margin_level", "margin_initial", "margin_maintenance")})
                out.append(item)
        out.extend(self._runtime_funding_records(rows, context))
        parsed.rows = out
        parsed.columns = tuple(sorted({key for row in out for key in row.keys()}))
        account_id = context.get("login") or context.get("account_id")
        parsed.metadata.update({
            "account_id": account_id,
            "provider_account_id": account_id,
            "provider_reference": account_id,
            "report_reference": self._report_reference({"account": account_id}),
            "account_currency": context.get("currency"),
            "broker_server": context.get("server"),
            "broker_company": context.get("company"),
            "broker_account_name": context.get("name"),
            "account_state": _runtime_environment(context),
            "broker_account_type": _runtime_account_type(context),
            "account_login": context.get("login"),
            "leverage": context.get("leverage"),
        })
        return parsed

    def _prepare_csv(self, parsed: ParsedReport) -> ParsedReport:
        # MT5 CSV exports vary by localized column names. Preserve source rows and
        # add only stable semantic hints where the section vocabulary is explicit.
        out: list[dict[str, Any]] = []
        for row in parsed.rows:
            item = dict(row)
            item["record_type"] = item.get("record_type") or _infer_csv_record_type(item)
            out.append(item)
        parsed.rows = out
        parsed.columns = tuple(sorted({key for row in out for key in row.keys()}))
        parsed.metadata["report_source"] = "MT5_CSV_EXPORT"
        return parsed

    def acquire_authenticated_provider_report(
        self,
        *,
        request,
        connection,
        report,
    ):
        """Acquire the provider-controlled MT5 report through the reporting service.

        This is the only authenticated acquisition entry point exposed by the
        MT5 Provider Reporting adapter. It does not call the Desktop Trading
        Engine adapter or its account/history acquisition APIs.
        """
        from .mt5_report_source import acquire_mt5_provider_report
        from ...models import ReportArtifact
        from datetime import datetime, timezone
        import hashlib
        from uuid import uuid4

        result = acquire_mt5_provider_report(
            request=request,
            connection=connection,
            report=report,
        )

        content = result.get("content")
        if not isinstance(content, (bytes, bytearray, memoryview)):
            raise TypeError(
                "MT5 authenticated provider-report source must return bytes."
            )

        normalized_content = bytes(content)
        metadata = dict(result.get("metadata") or {})
        metadata.setdefault(
            "source_kind",
            "AUTHENTICATED_MT5_PROVIDER_REPORT_SERVICE",
        )
        metadata.setdefault(
            "source_authority",
            "PROVIDER_REPORT",
        )
        metadata.setdefault(
            "provider_generated_artifact",
            True,
        )
        metadata.setdefault(
            "direct_from_authenticated_account",
            True,
        )
        metadata.setdefault(
            "user_mediated",
            False,
        )

        return ReportArtifact(
            artifact_id=str(uuid4()),
            report_id=request.report_id,
            provider_id=request.provider_id,
            provider_account_id=(
                result.get("provider_account_id")
                or request.account_id
            ),
            acquisition_method=request.acquisition_method,
            mime_type=str(
                result.get("mime_type")
                or "text/html"
            ),
            filename=str(
                result.get("filename")
                or f"{request.report_id}.html"
            ),
            content=normalized_content,
            sha256=hashlib.sha256(
                normalized_content
            ).hexdigest(),
            acquired_at=datetime.now(timezone.utc),
            user_mediated=False,
            immutable=True,
            metadata=metadata,
        )

    # ---------- MT5-specific layout helpers ----------

    @staticmethod
    def _label(value: Any) -> str:
        return re.sub(r"\s+", " ", str(value or "").strip().rstrip(":")).lower()

    @classmethod
    def _label_pairs(cls, raw: list[str]) -> dict[str, str]:
        pairs: dict[str, str] = {}
        i = 0
        while i + 1 < len(raw):
            label = raw[i].strip()
            value = raw[i + 1].strip()
            if label.endswith(":") or cls._label(label) in cls._STAT_LABELS or cls._label(label) in cls._SUMMARY_LABELS:
                pairs[label] = value
                i += 2
            else:
                i += 1
        return pairs

    @staticmethod
    def _context_from_header(header: dict[str, Any]) -> dict[str, Any]:
        account_id = _extract_account_id(header.get("account"))
        environment = MT5ReportAdapter._account_environment(header)
        margin_mode, hedging_enabled, netting_enabled = MT5ReportAdapter._account_mode(header)
        account_name = header.get("name")
        currency = MT5ReportAdapter._account_currency(header)
        server = MT5ReportAdapter._account_server(header)
        account_type = MT5ReportAdapter._account_type(header)
        leverage = MT5ReportAdapter._account_leverage(header)
        report_reference = MT5ReportAdapter._report_reference(header)
        return {
            # Canonical account identity aliases.
            "account_name": account_name,
            "account_number": account_id,
            "account_id": account_id,
            "provider_account_id": account_id,
            "provider_account_key": account_id,
            "provider_reference": account_id,
            # Report-instance identity / provenance.
            "report_reference": report_reference,
            "report_generated_at": header.get("date"),
            # Provider/account configuration.
            "account_currency": currency,
            "currency": currency,
            "broker_server": server,
            "server_name": server,
            "broker_company": header.get("company"),
            "broker": header.get("company") or server,
            "account_environment": environment,
            "environment": environment,
            "account_state": environment,
            "broker_account_type": account_type,
            "account_type": account_type,
            "margin_mode": margin_mode,
            "hedging_enabled": hedging_enabled,
            "netting_enabled": netting_enabled,
            "leverage": leverage,
        }

    @staticmethod
    def _report_reference(header: dict[str, Any]) -> str | None:
        account_id = _extract_account_id(header.get("account"))
        generated_at = str(header.get("date") or "").strip()
        if not account_id:
            return None
        # This is a report-instance source reference, not a fabricated broker ticket.
        return f"MT5-REPORT:{account_id}:{generated_at}" if generated_at else f"MT5-REPORT:{account_id}"

    def _account_record(self, header: dict[str, Any], summary: dict[str, Any], source: str = "MT5_HTML_TRADING_REPORT") -> dict[str, Any]:
        context = self._context_from_header(header)
        report_timestamp = _mt5_datetime_iso(header.get("date"))
        return {
            "record_type": "ACCOUNT",
            "evidence_type": "ACCOUNT",
            "source": source,
            **context,
            # Preserve the original MT5 header token as source evidence.
            "name": header.get("name"),
            "account": header.get("account"),
            "company": header.get("company"),
            "date": header.get("date"),
            # MT5 ACCOUNT is a provider report snapshot. Use the report-generated
            # timestamp as the semantic observation time rather than the later
            # TTL synchronization time.
            "timestamp": report_timestamp,
            "observed_at": report_timestamp,
            "snapshot_at": report_timestamp,
            "balance": _number(summary.get("balance")),
            "equity": _number(summary.get("equity")),
            "margin": _number(summary.get("margin")),
            "used_margin": _number(summary.get("margin")),
            "free_margin": _number(summary.get("free margin")),
            "margin_level": _percent(summary.get("margin level")),
            "credit": _number(summary.get("credit facility")),
            "floating_profit": _number(summary.get("floating p/l")),
            "unrealized_pnl": _number(summary.get("floating p/l")),
            "leverage": MT5ReportAdapter._account_leverage(header),
        }

    @staticmethod
    def _summary_record(label: str, value: Any, header: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any]:
        report_timestamp = _mt5_datetime_iso(header.get("date"))
        return {
            "record_type": MT5ReportAdapter._SUMMARY_LABELS.get(label, "PROVIDER_SOURCE_RECORD"),
            "evidence_type": MT5ReportAdapter._SUMMARY_LABELS.get(label, "PROVIDER_SOURCE_RECORD"),
            "field": label,
            "value": _percent(value) if label == "margin level" else _number(value),
            "timestamp": report_timestamp,
            "observed_at": report_timestamp,
            "snapshot_at": report_timestamp,
            **MT5ReportAdapter._context_from_header(header),
        }

    @staticmethod
    def _position_record(raw: list[str], header: dict[str, Any]) -> dict[str, Any]:
        # Canonicalize MT5's native dotted timestamps inside the provider adapter.
        # Shared mapper/normalizer modules must remain provider-neutral.
        opened_at = _mt5_datetime_iso(raw[0])
        closed_at = _mt5_datetime_iso(raw[8]) if len(raw) > 8 and raw[8] else None
        position_id = str(raw[1]).strip() if len(raw) > 1 and raw[1] else None
        return {
            "record_type": "POSITION", "evidence_type": "POSITION",
            "time": raw[0], "timestamp": opened_at, "opened_at": opened_at,
            "position": position_id, "position_id": position_id,
            "symbol": raw[2], "type": raw[3], "side": raw[3], "volume": raw[4],
            "open_price": raw[5], "stop_loss": raw[6] or None, "take_profit": raw[7] or None,
            "close_time": raw[8] or None, "closed_at": closed_at,
            "close_price": raw[9] or None, "commission": raw[10] or None,
            "swap": raw[11] or None, "profit": raw[12] or None,
            **MT5ReportAdapter._context_from_header(header),
            "provider_reference": position_id,
        }

    @staticmethod
    def _order_record(raw: list[str], header: dict[str, Any], working: bool = False) -> dict[str, Any]:
        order_id = str(raw[1]).strip() if len(raw) > 1 and raw[1] else None
        created_at = _mt5_datetime_iso(raw[0])
        updated_at = _mt5_datetime_iso(raw[8]) if len(raw) > 8 and raw[8] else None
        return {
            "record_type": "ORDER", "evidence_type": "ORDER",
            "open_time": raw[0], "created_at": created_at, "timestamp": created_at,
            "order": order_id, "order_id": order_id, "ticket_id": order_id,
            "symbol": raw[2], "type": raw[3], "volume": raw[4], "price": raw[5],
            "stop_loss": raw[6] or None, "take_profit": raw[7] or None,
            "time": raw[8] or None, "updated_at": updated_at,
            "state": raw[9] if len(raw) > 9 else None,
            "comment": raw[10] if len(raw) > 10 else None,
            "working_order": working,
            **MT5ReportAdapter._context_from_header(header),
            "provider_reference": order_id,
        }

    @staticmethod
    def _native_balance_funding_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Return the first provider-native MT5 balance funding event from parsed rows."""
        for row in rows:
            record_type = str(row.get("record_type") or "").upper()
            deal_type = str(row.get("deal_type") or row.get("type") or "").strip().lower()
            normalized_type = deal_type.replace(" ", "_")
            if normalized_type.startswith("deal_type_"):
                normalized_type = normalized_type[len("deal_type_"):]
            if record_type == "DEPOSIT" and row.get("source_deal_id"):
                return {
                    "source_deal_id": str(row.get("source_deal_id")),
                    "provider_reference": str(row.get("provider_reference") or row.get("source_deal_id")),
                    "transaction_time": row.get("transaction_time") or row.get("executed_at") or row.get("timestamp") or row.get("time"),
                }
            if record_type == "DEAL" and normalized_type == "balance":
                amount = _number(row.get("profit"))
                if amount is None or amount == 0:
                    continue
                if amount > 0:
                    deal_id = row.get("deal_id") or row.get("deal") or row.get("provider_reference")
                    if deal_id:
                        return {
                            "source_deal_id": str(deal_id),
                            "provider_reference": str(row.get("provider_reference") or deal_id),
                            "transaction_time": row.get("executed_at") or row.get("timestamp") or row.get("time"),
                        }
        return None

    @staticmethod
    def _native_balance_funding_from_html_artifact(artifact: Any) -> dict[str, Any] | None:
        """Recover MT5's native balance deal reference from the immutable HTML artifact."""
        content = getattr(artifact, "content", None)
        if not content:
            return None
        try:
            text = content.decode("utf-8", errors="replace") if isinstance(content, (bytes, bytearray)) else str(content)
        except Exception:
            return None

        # MT5's service emits a deterministic Deals table. We only inspect rows
        # whose type cell is DEAL_TYPE_BALANCE and never infer funding from totals.
        row_pattern = re.compile(r"<tr>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
        cell_pattern = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
        tag_pattern = re.compile(r"<[^>]+>")
        for row_html in row_pattern.findall(text):
            cells = []
            for cell_html in cell_pattern.findall(row_html):
                cell_text = tag_pattern.sub("", cell_html)
                cell_text = re.sub(r"&(?:amp|lt|gt|quot|#39|nbsp);", " ", cell_text, flags=re.IGNORECASE)
                cells.append(re.sub(r"\s+", " ", cell_text).strip())
            if len(cells) < 12:
                continue
            if cells[0].lower() == "time" or cells[3].strip().lower() != "deal_type_balance":
                continue
            amount = _number(cells[11])
            if amount is None or amount <= 0:
                continue
            deal_id = cells[1].strip()
            if not deal_id:
                continue
            return {
                "source_deal_id": deal_id,
                "provider_reference": deal_id,
                "transaction_time": _mt5_datetime_iso(cells[0]),
            }
        return None

    @staticmethod
    def _deal_records(raw: list[str], header: dict[str, Any]) -> list[dict[str, Any]]:
        """Preserve every MT5 deal row and derive funding/adjustment evidence from it."""
        if len(raw) < 8:
            return []

        deal_type = str(raw[3] or "").strip().lower()
        if deal_type.startswith("deal_type_"):
            deal_type = deal_type[len("deal_type_"):]
        amount = _number(raw[11]) if len(raw) > 11 else None
        deal_id = str(raw[1]).strip() if len(raw) > 1 and raw[1] else None
        executed_at = _mt5_datetime_iso(raw[0])
        order_id = str(raw[7]).strip() if len(raw) > 7 and raw[7] else None

        record = {
            "record_type": "DEAL",
            "evidence_type": "DEAL",
            "time": raw[0],
            "timestamp": executed_at,
            "executed_at": executed_at,
            "deal": deal_id,
            "deal_id": deal_id,
            "execution_id": deal_id,
            "symbol": raw[2] if len(raw) > 2 else None,
            "type": raw[3],
            "deal_type": deal_type,
            "direction": raw[4] if len(raw) > 4 else None,
            "side": raw[3],
            "volume": raw[5] if len(raw) > 5 else None,
            "price": raw[6] if len(raw) > 6 else None,
            "order": order_id,
            "order_id": order_id,
            "commission": raw[8] if len(raw) > 8 else None,
            "fee": raw[9] if len(raw) > 9 else None,
            "swap": raw[10] if len(raw) > 10 else None,
            "profit": raw[11] if len(raw) > 11 else None,
            "balance": raw[12] if len(raw) > 12 else None,
            "comment": raw[13] if len(raw) > 13 else None,
            **MT5ReportAdapter._context_from_header(header),
            "provider_reference": deal_id,
        }

        # The supplied HTML has the exact MT5 layout: Time, Deal, Symbol, Type,
        # Direction, Volume, Price, Order, hidden Cost, Commission, Fee, Swap,
        # Profit, Balance, Comment. Keep the canonical DEAL even for non-trading
        # operations, then derive explicit account-activity evidence from the same
        # provider-native deal reference.
        records = [record]

        if deal_type == "balance" and amount is not None:
            activity_type = "DEPOSIT" if amount > 0 else "WITHDRAWAL" if amount < 0 else "ACTIVITY"
            if activity_type != "ACTIVITY":
                records.append({
                    **record,
                    "record_type": activity_type,
                    "evidence_type": activity_type,
                    "activity_kind": "deposit" if activity_type == "DEPOSIT" else "withdrawal",
                    "amount": abs(amount),
                    "source_deal_id": deal_id,
                    "provider_reference": str(deal_id) if deal_id else None,
                })
        elif deal_type in {"credit", "bonus"} and amount is not None:
            records.append({
                **record,
                "record_type": "CASH_FUNDING_TRANSACTION",
                "evidence_type": "CASH_FUNDING_TRANSACTION",
                "activity_kind": deal_type,
                "amount": amount,
                "source_deal_id": deal_id,
                "provider_reference": str(deal_id) if deal_id else None,
            })
        elif deal_type in {"charge", "correction", "interest", "tax"} and amount is not None:
            records.append({
                **record,
                "record_type": "ADJUSTMENT",
                "evidence_type": "ADJUSTMENT",
                "activity_kind": deal_type,
                "amount": amount,
                "source_deal_id": deal_id,
                "provider_reference": str(deal_id) if deal_id else None,
            })
        elif "dividend" in deal_type and amount is not None:
            records.append({
                **record,
                "record_type": "DIVIDEND_INCOME",
                "evidence_type": "DIVIDEND_INCOME",
                "activity_kind": deal_type,
                "amount": amount,
                "source_deal_id": deal_id,
                "provider_reference": str(deal_id) if deal_id else None,
            })

        commission = _number(raw[8]) if len(raw) > 8 else None
        fee = _number(raw[9]) if len(raw) > 9 else None
        if (commission not in (None, 0.0) or fee not in (None, 0.0)) and deal_id:
            records.append({
                **record,
                "record_type": "FEE_COMMISSION",
                "evidence_type": "FEE_COMMISSION",
                "activity_kind": "commission_fee",
                "amount": abs((commission or 0.0) + (fee or 0.0)),
                "source_deal_id": deal_id,
                "provider_reference": str(deal_id),
            })

        return records

    @staticmethod
    def _parse_pdf_header(text: str) -> dict[str, Any]:
        lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
        header: dict[str, Any] = {}
        if lines:
            match = re.search(r"^(.*?)\s+(\d{5,})(?:DEMO)?$", lines[0], re.IGNORECASE)
            if match:
                header["name"] = match.group(1).strip()
                header["account"] = match.group(2)
                header["environment"] = "demo" if lines[0].upper().endswith("DEMO") else "live"
        if len(lines) > 1 and ("MetaQuotes" in lines[1] or "MetaQuotes" in lines[0]):
            header["company"] = lines[1] if "MetaQuotes" in lines[1] else lines[0]
        for line in lines[:10]:
            if re.fullmatch(r"[A-Z]{3}", line):
                header["currency"] = line
                break
        leverage = _extract_leverage_from_text("\n".join(lines[:40]))
        if leverage is not None:
            header["leverage"] = leverage
        return header

    @staticmethod
    def _find_pdf_value(text: str, label: str) -> str | None:
        norm = label.lower().rstrip(":")
        lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
        for i, line in enumerate(lines):
            low = line.lower().rstrip(":")
            if low == norm and i + 1 < len(lines):
                candidate = lines[i + 1]
                if (
                    candidate.lower() not in {"year", "total:", "currency", "gain", "trading activity"}
                    and not candidate.lower().startswith("total:")
                ):
                    return candidate
            if low.startswith(norm + ":"):
                tail = line.split(":", 1)[1].strip()
                if tail:
                    return tail
            if i + 1 < len(lines) and lines[i + 1].lower().rstrip(":") == norm:
                # Some visual MT5 PDF layouts place a chart total above the field
                # label. Do not mistake that aggregate for the metric itself; only
                # accept a plain numeric candidate here.
                candidate = line
                if re.fullmatch(r"[+\-]?\d[\d\s,]*(?:\.\d+)?%?", candidate):
                    return candidate
        return None

    @staticmethod
    def _find_pdf_aggregate(text: str, label: str) -> tuple[float | None, int | None]:
        lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines() if line.strip()]
        norm = label.lower()
        for i, line in enumerate(lines):
            if line.lower().rstrip(":") == norm:
                if i == 0:
                    return None, None
                candidate = lines[i - 1]
                match = re.match(r"^([+\-]?\d[\d\s,\.]*)(?:\s*\((\d+)\))?$", candidate)
                if match:
                    return _number(match.group(1)), int(match.group(2)) if match.group(2) else None
        return None, None
    @staticmethod
    def _runtime_account_record(account: dict[str, Any], financial: dict[str, Any]) -> dict[str, Any]:
        merged = {**account, **financial}
        environment = _runtime_environment(account)
        margin_mode, hedging_enabled, netting_enabled = _runtime_account_mode(account)
        return {
            "record_type": "ACCOUNT", "evidence_type": "ACCOUNT",
            "login": account.get("login"), "account_id": account.get("login"),
            "account_number": account.get("login"),
            "provider_account_key": account.get("login"),
            "name": account.get("name"), "account_name": account.get("name"),
            "server": account.get("server"), "server_name": account.get("server"),
            "company": account.get("company"), "broker_company": account.get("company"),
            "currency": account.get("currency"), "account_currency": account.get("currency"),
            "environment": environment, "account_environment": environment, "account_state": environment,
            "account_type": margin_mode, "margin_mode": margin_mode,
            "hedging_enabled": hedging_enabled, "netting_enabled": netting_enabled,
            "balance": merged.get("balance"), "equity": merged.get("equity"),
            "margin": merged.get("margin"), "used_margin": merged.get("margin"),
            "free_margin": merged.get("margin_free", merged.get("buying_power")),
            "margin_level": merged.get("margin_level"), "credit": merged.get("credit"),
            "floating_profit": merged.get("profit"), "unrealized_pnl": merged.get("profit"),
            "leverage": account.get("leverage"),
        }

    @staticmethod
    def _account_currency(header: dict[str, Any]) -> Any:
        return header.get("currency") or _header_account_part(header.get("account"), 1)

    @staticmethod
    def _account_server(header: dict[str, Any]) -> Any:
        return _header_account_part(header.get("account"), 2)

    @staticmethod
    def _account_environment(header: dict[str, Any]) -> Any:
        value = header.get("environment")
        if value:
            return value
        text = str(header.get("account") or "").lower()
        if "demo" in text:
            return "demo"
        if "contest" in text:
            return "contest"
        return "live" if text else None

    @staticmethod
    def _account_type(header: dict[str, Any]) -> Any:
        """Return the provider-reported MT5 account mode token when available."""
        value = header.get("account_type")
        if value not in (None, ""):
            return value
        return _header_account_part(header.get("account"), 4)

    @staticmethod
    def _account_mode(header: dict[str, Any]) -> tuple[str | None, bool | None, bool | None]:
        """Normalize MT5 Hedge/Netting account mode without inference from balances."""
        raw = str(MT5ReportAdapter._account_type(header) or "").strip().lower()
        if not raw:
            return None, None, None
        normalized = raw.replace("_", " ").replace("-", " ").strip()
        if normalized in {"hedge", "hedging"}:
            return "hedging", True, False
        if normalized in {"netting", "net"}:
            return "netting", False, True
        return raw, None, None

    @staticmethod
    def _account_leverage(header: dict[str, Any]) -> str | None:
        """Return leverage only when the authorized MT5 report explicitly provides it."""
        value = header.get("leverage")
        if value not in (None, ""):
            return _normalize_leverage(value)

        # Some report variants expose leverage in free-form header text.
        for candidate in (
            header.get("name"),
            header.get("account"),
            header.get("company"),
            header.get("date"),
        ):
            leverage = _extract_leverage_from_text(str(candidate or ""))
            if leverage is not None:
                return leverage
        return None

    @staticmethod
    def _looks_datetime(value: str) -> bool:
        return bool(re.match(r"^\d{4}[./-]\d{2}[./-]\d{2}\s+\d{2}:\d{2}:\d{2}", str(value)))


def _mt5_datetime_iso(value: Any) -> str | None:
    """Convert MT5's native ``YYYY.MM.DD HH:MM:SS`` timestamps to ISO-8601.

    This provider-specific conversion belongs in the MT5 adapter so the shared
    parser, mapper and normalizer never need to know MT5's textual date format.
    """
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return value.isoformat()
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    text = str(value).strip()
    if not text:
        return None
    iso_text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed_iso = datetime.fromisoformat(iso_text)
        if parsed_iso.tzinfo is None or parsed_iso.utcoffset() is None:
            return parsed_iso.isoformat()
        return parsed_iso.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        pass
    for fmt in (
        "%Y.%m.%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            # Provider-report textual dates do not carry an offset. Preserve
            # them as source wall time until the report timezone is established.
            return datetime.strptime(text, fmt).isoformat()
        except ValueError:
            continue
    return None


def _as_dict(value: Any) -> dict[str, Any]:
    """Normalize MT5 account/runtime objects to a plain mapping.

    The Desktop Trading Engine may return a dict, MetaTrader5 namedtuple-like
    object, dataclass instance, or another attribute-bearing object. Reporting
    code must consume the shared acquisition contract without assuming one
    concrete runtime representation.
    """
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)

    as_dict = getattr(value, "_asdict", None)
    if callable(as_dict):
        try:
            return dict(as_dict())
        except Exception:
            pass

    try:
        from dataclasses import asdict as dataclass_asdict, is_dataclass

        if is_dataclass(value) and not isinstance(value, type):
            return dict(dataclass_asdict(value))
    except Exception:
        pass

    try:
        return {
            str(name): getattr(value, name)
            for name in dir(value)
            if not name.startswith("_") and not callable(getattr(value, name, None))
        }
    except Exception:
        return {}


def _normalize_leverage(value: Any) -> str | None:
    """Normalize report-provided leverage without inferring it from margin."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"(?<!\d)1\s*:\s*(\d+)(?!\d)", text)
    if match:
        return f"1:{match.group(1)}"
    match = re.search(r"(?<!\d)(\d+)\s*:\s*1(?!\d)", text)
    if match:
        return f"{match.group(1)}:1"
    # Preserve a provider-formatted leverage token such as "100x".
    match = re.search(r"(?<!\d)(\d+)\s*[xX](?!\w)", text)
    if match:
        return f"{match.group(1)}x"
    return text

def _extract_leverage_from_text(text: str) -> str | None:
    if not text:
        return None
    patterns = (
        r"\bLeverage\s*[:=]\s*([^\s,;|]+)",
        r"\bLeverage\s+([^\s,;|]+)",
        r"\b(1\s*:\s*\d+)\b",
        r"\b(\d+\s*[xX])\b",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return _normalize_leverage(match.group(1))
    return None


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "").replace(",", "")
    text = text.rstrip("%")
    try:
        return float(text)
    except ValueError:
        return None


def _percent(value: Any) -> float | None:
    number = _number(value)
    return number


def _aggregate_value(value: Any) -> tuple[float | None, int | None]:
    text = str(value or "").strip()
    match = re.match(r"^([+\-\d\s,\.]+?)(?:\s*\((\d+)\))?$", text)
    if not match:
        return _number(text), None
    amount = _number(match.group(1))
    count = int(match.group(2)) if match.group(2) is not None else None
    return amount, count


def _extract_account_id(value: Any) -> str | None:
    if value is None:
        return None
    match = re.search(r"\b(\d{5,})\b", str(value))
    return match.group(1) if match else None


def _header_account_part(value: Any, index: int) -> str | None:
    text = str(value or "")
    match = re.search(r"\((.*?)\)", text)
    if not match:
        return None
    parts = [part.strip() for part in match.group(1).split(",")]
    return parts[index - 1] if 0 <= index - 1 < len(parts) else None


def _runtime_environment(account: dict[str, Any]) -> str | None:
    mode = account.get("trade_mode")
    if mode == 0 or str(mode) == "0":
        return "demo"
    if mode == 2 or str(mode) == "2":
        return "live"
    if mode == 1 or str(mode) == "1":
        return "contest"
    return account.get("environment")


def _runtime_account_type(account: dict[str, Any]) -> str | None:
    mode, _, _ = _runtime_account_mode(account)
    return mode or account.get("account_type")


def _runtime_account_mode(account: dict[str, Any]) -> tuple[str | None, bool | None, bool | None]:
    mode = account.get("margin_mode")
    if mode in (2, "2"):
        return "hedging", True, False
    if mode in (0, 1, "0", "1"):
        return "netting", False, True
    raw = str(account.get("account_type") or "").strip().lower()
    if raw in {"hedge", "hedging"}:
        return "hedging", True, False
    if raw in {"netting", "net"}:
        return "netting", False, True
    return None, None, None



def _parse_pdf_long_short(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    patterns = {
        "long": r"(\d+)\s*\(([\d.]+)%\)\s*Long",
        "short": r"(\d+)\s*\(([\d.]+)%\)\s*Short",
        "net_pnl": r"Netto P/L:\s*([+\-\d\s,\.]+)",
        "average_pnl": r"Average P/L:\s*([+\-\d\s,\.]+)",
        "average_pnl_pct": r"Average P/L:\s*[-+\d\s,\.]+\s*\n+Average P/L:\s*([-+\d.]+)%",
        "commissions": r"Commissions:\s*([+\-\d\s,\.]+)",
        "average_profit": r"Average Profit:\s*([+\-\d\s,\.]+)",
        "trades": r"Trades:\s*(\d+)",
        "win_trades": r"Win Trades:\s*(\d+)",
        "win_trades_pct": r"Win Trades:\s*\d+\s+([\d.]+)%",
    }
    for key, pattern in patterns.items():
        m = re.search(pattern, text, re.I)
        if not m:
            continue
        result[key] = tuple(_number(g) if "." in g or " " in g or "," in g or g.replace("-", "", 1).isdigit() else g for g in m.groups()) if len(m.groups()) > 1 else _number(m.group(1))
    return result


def _parse_pdf_symbols(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    m = re.search(r"(?:\n|^)\s*([A-Z0-9_.-]+)\s*\n(\d+)\s*\n\1\s*\nProfit Factor by Symbols\s*\n\1\s+([\d.]+)", text, re.I)
    if m:
        result["symbol"] = m.group(1)
        result["deal_count"] = int(m.group(2))
        result["profit_factor"] = _number(m.group(3))
    m = re.search(r"Netto Profit by Symbols\s*\n\s*([A-Z0-9_.-]+)\s*\n\s*Fees by Symbols\s*\n\s*\1\s+([+\-\d\s,\.]+)", text, re.I)
    if m:
        result["symbol"] = m.group(1)
        result["fees"] = _number(m.group(2))
    return result


def _parse_pdf_risks(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    patterns = {
        "balance": r"\n([\d\s,\.]+)\nBalance",
        "drawdown": r"\n([\d\s,\.%-]+)\nDrawdown",
        "deposit_load": r"\n([\d\s,\.%-]+)\nDeposit Load",
        "best_trade": r"Best trade:\s*([+\-\d\s,\.]+)",
        "worst_trade": r"Worst trade:\s*([+\-\d\s,\.]+)",
        "max_consecutive_wins": r"Max\. consecutive wins:\s*(\d+)",
        "max_consecutive_losses": r"Max\. consecutive losses:\s*(\d+)",
        "max_consecutive_profit": r"Max\. consecutive profit:\s*([+\-]?\d[\d ,\.]*)(?=\n|$)",
        "max_consecutive_loss": r"Max\. consecutive loss:\s*([+\-]?\d[\d ,\.]*)(?=\n|$)",
    }
    for key, pattern in patterns.items():
        m = re.search(pattern, text, re.I)
        if m:
            result[key] = _number(m.group(1))
    return result


def _infer_csv_record_type(row: dict[str, Any]) -> str:
    keys = {str(k).lower() for k in row}
    if "position" in keys:
        return "POSITION"
    if "order" in keys:
        return "ORDER"
    if "deal" in keys or "ticket" in keys:
        return "DEAL"
    if "balance" in keys and ("equity" in keys or "margin" in keys):
        return "FINANCIAL_SNAPSHOT"
    return "PROVIDER_SOURCE_RECORD"
