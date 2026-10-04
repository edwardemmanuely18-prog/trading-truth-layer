"""NinjaTrader Provider Reporting Adapter.

The adapter exposes synchronized evidence only.

All NinjaTrader reporting surfaces use the existing authenticated desktop bridge.
Trade Performance evidence is obtained from native NinjaTrader Trade objects and
bridge-generated performance/curve surfaces; Provider Reporting does not expose
manual upload as an acquisition method.

Provider credentials remain owned by the canonical ProviderConnection.
Provider Reporting does not create a parallel credential store, a second
verification path, or a second evidence registry.
"""

from __future__ import annotations

import json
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


class NinjaTraderReportAdapter(BaseProviderReportAdapter):
    """NinjaTrader-native Provider Reporting semantics."""

    provider_id = "ninjatrader"
    provider_name = "NinjaTrader"
    provider_aliases = ("NinjaTrader", "ninjatrader", "ninja trader")
    platform_kind = "PLATFORM"

    _RUNTIME_SUPPORT = (
        AcquisitionSupport(
            method=AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
            status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
            source_kind="AUTHENTICATED_NINJATRADER_DESKTOP_BRIDGE",
            source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
            provider_generated_artifact=False,
            required_connection_fields=("existing_provider_connection",),
            description=(
                "Uses the existing authenticated NinjaTrader desktop bridge for "
                "synchronized provider/platform evidence. No manual upload is used."
            ),
        ),
    )

    _TRADE_PERFORMANCE_SUPPORT = (
        AcquisitionSupport(
            method=AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
            status=AcquisitionImplementationStatus.CONNECTION_DEPENDENT,
            source_kind="AUTHENTICATED_NINJATRADER_TRADE_PERFORMANCE_BRIDGE",
            source_authority="PROVIDER_PLATFORM_TRADE_PERFORMANCE",
            provider_generated_artifact=False,
            required_connection_fields=("existing_provider_connection",),
            description=(
                "Uses native NinjaTrader Trade objects captured through the authenticated "
                "bridge and exposes synchronized trade/performance/curve evidence. "
                "No user-uploaded artifact is involved."
            ),
        ),
    )

    reports = (
        ReportDefinition(
            report_id="ninjatrader_account_summary",
            display_name="NinjaTrader Account Performance Summary",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,),
            evidence_types=("ACCOUNT", "BALANCE", "EQUITY", "MARGIN"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
            description=(
                "Authenticated NinjaTrader account and financial state acquired from "
                "the canonical desktop bridge."
            ),
            machine_readable=True,
            acquisition_support=_RUNTIME_SUPPORT,
        ),
        ReportDefinition(
            report_id="ninjatrader_executions",
            display_name="NinjaTrader Executions Core",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,),
            evidence_types=("EXECUTION",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
            description="Provider-native execution records from the authenticated account surface.",
            machine_readable=True,
            acquisition_support=_RUNTIME_SUPPORT,
        ),
        ReportDefinition(
            report_id="ninjatrader_orders",
            display_name="NinjaTrader Orders Core",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,),
            evidence_types=("ORDER",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
            description="Provider-native order records from the authenticated account surface.",
            machine_readable=True,
            acquisition_support=_RUNTIME_SUPPORT,
        ),
        ReportDefinition(
            report_id="ninjatrader_trades",
            display_name="NinjaTrader Trades Core",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,),
            evidence_types=("TRADE",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_PLATFORM_TRADE_PERFORMANCE",
            description=(
                "Completed native NinjaTrader Trade objects captured by the authenticated "
                "Account.AddTrade surface and synchronized without manual upload."
            ),
            machine_readable=True,
            acquisition_support=_TRADE_PERFORMANCE_SUPPORT,
        ),
        ReportDefinition(
            report_id="ninjatrader_analysis",
            display_name="NinjaTrader Account Performance Analysis",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_TRADE_PERFORMANCE",
            description=(
                "Synchronized NinjaTrader trade-performance statistics derived from the "
                "native Trade object values exposed to the authenticated bridge."
            ),
            machine_readable=True,
            acquisition_support=_TRADE_PERFORMANCE_SUPPORT,
        ),
        ReportDefinition(
            report_id="ninjatrader_graph",
            display_name="NinjaTrader Account Performance Graph",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,),
            evidence_types=("CUSTOM",),
            evidence_classes=(EvidenceClass.PROVIDER_DERIVED,),
            source_authority="PROVIDER_PLATFORM_TRADE_PERFORMANCE",
            description=(
                "Synchronized cumulative trade-performance series suitable for rendering "
                "the NinjaTrader Account Performance Graph without a user-uploaded file."
            ),
            machine_readable=True,
            acquisition_support=_TRADE_PERFORMANCE_SUPPORT,
        ),
    )

    capability = ReportingCapability(
        provider_id="ninjatrader",
        provider_name="NinjaTrader",
        platform_kind="PLATFORM",
        acquisition_methods=(
            AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME,
        ),
        authentication_methods=(AuthenticationMethod.NONE,),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("NinjaTrader", "ninjatrader", "ninja trader"),
        read_only=True,
        requires_existing_provider_connection=True,
        description=(
            "NinjaTrader synchronized native account and Trade Performance evidence "
            "acquired through the existing authenticated ProviderConnection."
        ),
    )

    _COMMON_ALIASES = {
        "account": "account_id",
        "accountid": "account_id",
        "account_id": "account_id",
        "accountname": "account_name",
        "account_name": "account_name",
        "display_name": "display_name",
        "id": "native_id",
        "accountstatus": "account_status",
        "account_status": "account_status",
        "connectionstatus": "connection_status",
        "connection_status": "connection_status",
        "primaryuser": "user_id",
        "primary_user": "user_id",
        "user": "user_id",
        "provider": "broker",
        "broker": "broker",
        "broker_company": "broker_company",
        "server": "server_name",
        "servername": "server_name",
        "server_name": "server_name",
        "connection": "connection_name",
        "instrument": "instrument",
        "instrumentname": "instrument",
        "symbol": "instrument",
        "strategy": "strategy",
        "marketposition": "market_position",
        "market_position": "market_position",
        "direction": "market_position",
        "side": "side",
        "action": "side",
        "orderaction": "side",
        "order_action": "side",
        "type": "order_type",
        "order_type": "order_type",
        "state": "order_state",
        "entry": "entry",
        "orderentry": "entry",
        "order_entry": "entry",
        "quantity": "quantity",
        "filled": "filled_quantity",
        "filledquantity": "filled_quantity",
        "filled_quantity": "filled_quantity",
        "remaining": "remaining_quantity",
        "remainingquantity": "remaining_quantity",
        "remaining_quantity": "remaining_quantity",
        "qty": "quantity",
        "tradequantity": "quantity",
        "entryprice": "entry_price",
        "entry_price": "entry_price",
        "exitprice": "exit_price",
        "exit_price": "exit_price",
        "entrytime": "entry_time",
        "entry_time": "entry_time",
        "exittime": "exit_time",
        "exit_time": "exit_time",
        "entryname": "entry_name",
        "entry_name": "entry_name",
        "exitname": "exit_name",
        "exit_name": "exit_name",
        "profit": "profit",
        "profitcurrency": "profit_currency",
        "profit_currency": "profit_currency",
        "profitpercent": "profit_percent",
        "profit_percent": "profit_percent",
        "commission": "commission",
        "cumprofit": "cumulative_net_profit",
        "cumulativeprofit": "cumulative_net_profit",
        "cumulativenetprofit": "cumulative_net_profit",
        "cumulative_net_profit": "cumulative_net_profit",
        "netprofit": "net_profit",
        "net_profit": "net_profit",
        "mae": "mae",
        "mfe": "mfe",
        "etd": "etd",
        "bars": "bars",
        "tradenumber": "trade_number",
        "trade_number": "trade_number",
        "trade": "trade_number",
        "orderid": "order_id",
        "order_id": "order_id",
        "executionid": "execution_id",
        "execution_id": "execution_id",
        "price": "price",
        "averagefillprice": "average_fill_price",
        "average_fill_price": "average_fill_price",
        "limitprice": "limit_price",
        "limit_price": "limit_price",
        "stopprice": "stop_price",
        "stop_price": "stop_price",
        "time": "timestamp",
        "timestamp": "timestamp",
        "orderstate": "order_state",
        "order_state": "order_state",
        "state": "order_state",
        "ordertype": "order_type",
        "order_type": "order_type",
        "timeinforce": "time_in_force",
        "time_in_force": "time_in_force",
        "oco": "oco",
        "name": "order_name",
        "order_name": "order_name",
        "ninjasciptorigin": "ninjascipt_origin",
        "ninjascipt_origin": "ninjascipt_origin",
        "text": "text",
        "comment": "text",
        "statementdate": "statement_date",
        "statement_date": "statement_date",
        "datetime": "timestamp",
        "date": "date",
        "timestamputc": "timestamp",
        "timestamp_utc": "timestamp",
        "balance": "balance",
        "cashvalue": "balance",
        "cash": "cash",
        "availablecash": "available_cash",
        "equity": "equity",
        "netliquidation": "equity",
        "netliquidation": "equity",
        "cashvalue": "balance",
        "buyingpower": "buying_power",
        "availablefunds": "available_funds",
        "totalcashbalance": "cash",
        "realizedprofitloss": "realized_pnl",
        "grossrealizedprofitloss": "gross_realized_pnl",
        "unrealizedprofitloss": "unrealized_pnl",
        "initialmargin": "initial_margin",
        "intradaymargin": "intraday_margin",
        "maintenancemargin": "maintenance_margin",
        "positionmargin": "position_margin",
        "excessinitialmargin": "excess_initial_margin",
        "excessmaintenancemargin": "excess_maintenance_margin",
        "marginused": "used_margin",
        "margin_level": "margin_level",
        "marginlevel": "margin_level",
        "drawdown": "drawdown",
        "maxdrawdown": "max_drawdown",
        "maximumdrawdown": "max_drawdown",
        "profitfactor": "profit_factor",
        "sharperatio": "sharpe_ratio",
        "sortinoratio": "sortino_ratio",
        "ulcerindex": "ulcer_index",
        "grossprofit": "gross_profit",
        "grossloss": "gross_loss",
        "totalnetprofit": "total_net_profit",
        "totalnumberoftrades": "total_trades",
        "totaltrades": "total_trades",
        "averageprofittrade": "average_profit_trade",
        "averagelossingtrade": "average_loss_trade",
        "averagelosingtrade": "average_loss_trade",
        "averageetd": "average_etd",
        "averagemae": "average_mae",
        "averagemfe": "average_mfe",
    }

    _SUMMARY_STAT_ALIASES = {
        "total net profit": "total_net_profit",
        "gross profit": "gross_profit",
        "gross loss": "gross_loss",
        "commission": "commission",
        "profit factor": "profit_factor",
        "max. drawdown": "max_drawdown",
        "max drawdown": "max_drawdown",
        "sharpe ratio": "sharpe_ratio",
        "sortino ratio": "sortino_ratio",
        "ulcer index": "ulcer_index",
        "start date": "start_date",
        "end date": "end_date",
        "total # of trades": "total_trades",
        "total number of trades": "total_trades",
        "average mae": "average_mae",
        "average mfe": "average_mfe",
        "average etd": "average_etd",
    }

    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]:
        maps = {
            "ninjatrader_account_summary": {
                "account": ("ACCOUNT",),
                "account_summary": ("ACCOUNT",),
                "balance": ("BALANCE",),
                "equity": ("EQUITY",),
                "margin": ("MARGIN",),
                "financial_snapshot": ("ACCOUNT",),
            },
            "ninjatrader_executions": {
                "execution": ("EXECUTION",),
                "executions": ("EXECUTION",),
            },
            "ninjatrader_orders": {
                "order": ("ORDER",),
                "orders": ("ORDER",),
                "historical_order": ("ORDER",),
            },
            "ninjatrader_trades": {
                "trade": ("TRADE",),
                "trades": ("TRADE",),
            },
            "ninjatrader_analysis": {
                "provider_statistic": ("CUSTOM",),
                "performance": ("CUSTOM",),
                "statistics": ("CUSTOM",),
                "analysis": ("CUSTOM",),
            },
            "ninjatrader_graph": {
                "graph": ("CUSTOM",),
                "performance_graph": ("CUSTOM",),
            },
        }
        return maps.get(report_id, {})

    def acquire_direct(self, *, request, connection, report):
        """Acquire the supported NinjaTrader runtime reporting surfaces.

        The Provider Reporting engine routes AUTHENTICATED_ACCOUNT_RUNTIME
        through this method.  Keep the acquisition implementation in the
        provider-specific report source so the canonical NinjaTrader desktop
        bridge remains the single authenticated connection path.
        """
        from .ninjatrader_report_source import acquire_ninjatrader_provider_report

        return acquire_ninjatrader_provider_report(
            request=request,
            connection=connection,
            report=report,
        )

    def prepare_parsed_report(
        self,
        parsed: ParsedReport,
        *,
        artifact=None,
        definition=None,
    ) -> ParsedReport:
        if parsed.mime_type == ArtifactFormat.JSON.value:
            return self._prepare_runtime(parsed, artifact=artifact, definition=definition)

        if parsed.mime_type in {
            ArtifactFormat.CSV.value,
            ArtifactFormat.XLSX.value,
            ArtifactFormat.HTML.value,
        }:
            return self._prepare_tabular_export(parsed, definition=definition)

        if parsed.mime_type == ArtifactFormat.PDF.value:
            return self._prepare_pdf_export(parsed, definition=definition)

        return parsed

    def _prepare_runtime(
        self,
        parsed: ParsedReport,
        *,
        artifact: Any | None,
        definition: ReportDefinition | None,
    ) -> ParsedReport:
        out: list[dict[str, Any]] = []
        report_id = definition.report_id if definition else parsed.report_id

        for raw in parsed.rows:
            row = dict(raw or {})
            self._inject_runtime_context(
                row,
                artifact=artifact,
                parsed_metadata=parsed.metadata,
            )
            # Runtime JSON rows are provider-native objects, not export tables.
            # Canonicalize them here so aliases such as action/type/state/filled/
            # availableFunds are promoted into the exact Evidence Explorer field
            # contract before mapping.
            row = self._canonicalize_row(row)
            record_type = str(row.get("record_type") or "").strip().upper()
            source_collection = str(row.get("source_collection") or "").strip().lower()

            if record_type == "ACCOUNT":
                row["evidence_type"] = "ACCOUNT"
                out.append(row)
                continue

            if record_type == "FINANCIAL_SNAPSHOT":
                self._append_financial_rows(out, row, report_id)
                continue

            if record_type == "ORDER":
                row["record_type"] = (
                    "HISTORICAL_ORDER" if source_collection == "history" else "ORDER"
                )
                row["evidence_type"] = "ORDER"

                # The native Order object supplies a last-change timestamp, not a
                # generic creation timestamp. Preserve that distinction. Terminal
                # orders may safely use the last-change time as closed_at.
                order_timestamp = self._first_non_empty(
                    row.get("timestamp"),
                    row.get("time"),
                )
                if order_timestamp not in (None, ""):
                    row.setdefault("updated_at", order_timestamp)
                state = self._first_non_empty(
                    row.get("order_state"),
                    row.get("state"),
                )
                if state not in (None, ""):
                    row["status"] = state
                    terminal_states = {
                        "FILLED", "CANCELLED", "REJECTED",
                        "CANCELED", "REJECT",
                    }
                    if str(state).upper() in terminal_states:
                        row.setdefault("closed_at", order_timestamp)
                # Remaining quantity is deterministic from provider Quantity/Filled.
                if row.get("remaining_quantity") in (None, ""):
                    quantity = self._to_number(row.get("quantity"))
                    filled = self._to_number(row.get("filled_quantity"))
                    if quantity is not None and filled is not None:
                        row["remaining_quantity"] = quantity - filled
                out.append(row)
                continue

            if record_type == "EXECUTION":
                row["evidence_type"] = "EXECUTION"
                out.append(row)
                continue

            if record_type == "TRADE":
                # UEA canonical semantic validation requires a provider/native
                # identifier for every TRADE. Preserve the already validated
                # deterministic trade key so deduplication remains stable across
                # this upgrade.
                trade_reference = self._first_non_empty(
                    row.get("trade_id"),
                    row.get("provider_trade_id"),
                    row.get("trade_key"),
                )
                if trade_reference in (None, ""):
                    trade_number = self._first_non_empty(row.get("trade_number"), row.get("trade"))
                    entry_time = row.get("entry_time")
                    exit_time = row.get("exit_time")
                    account_key = self._first_non_empty(
                        row.get("provider_account_id"),
                        row.get("account_id"),
                    )
                    if trade_number not in (None, ""):
                        trade_reference = "|".join(
                            str(value)
                            for value in (
                                account_key or "unknown",
                                trade_number,
                                entry_time or "",
                                exit_time or "",
                            )
                        )

                if trade_reference not in (None, ""):
                    row["trade_id"] = str(trade_reference)
                    row["broker_trade_id"] = str(trade_reference)
                    row["provider_trade_id"] = str(trade_reference)
                    row["provider_reference"] = str(trade_reference)
                    row["native_identifier"] = str(trade_reference)
                    row["trade_reference"] = str(trade_reference)
                    row["provider_reference_type"] = "NINJATRADER_TRADE_KEY"

                # Promote the provider-native Trade/Execution fields into the exact
                # Evidence Explorer contract. Some are direct provider facts; the
                # explicitly marked fields are deterministic projections.
                if row.get("symbol") in (None, ""):
                    row["symbol"] = row.get("instrument")
                if row.get("side") in (None, ""):
                    position = str(row.get("market_position") or "").upper()
                    if position == "LONG":
                        row["side"] = "BUY"
                    elif position == "SHORT":
                        row["side"] = "SELL"
                if row.get("trade_status") in (None, ""):
                    row["trade_status"] = "COMPLETED"
                if row.get("average_entry_price") in (None, "") and row.get("entry_price") not in (None, ""):
                    row["average_entry_price"] = row.get("entry_price")
                    row["average_entry_price_source"] = "ENTRY_EXECUTION_PRICE"
                if row.get("average_exit_price") in (None, "") and row.get("exit_price") not in (None, ""):
                    row["average_exit_price"] = row.get("exit_price")
                    row["average_exit_price_source"] = "EXIT_EXECUTION_PRICE"
                if row.get("entry_execution") in (None, ""):
                    row["entry_execution"] = row.get("entry_execution_id")
                if row.get("exit_execution") in (None, ""):
                    row["exit_execution"] = row.get("exit_execution_id")
                if row.get("order_id") in (None, ""):
                    entry_order = row.get("entry_order_id")
                    exit_order = row.get("exit_order_id")
                    if entry_order not in (None, "") or exit_order not in (None, ""):
                        if entry_order == exit_order or exit_order in (None, ""):
                            row["order_id"] = entry_order
                        elif entry_order in (None, ""):
                            row["order_id"] = exit_order
                        else:
                            row["order_id"] = f"entry:{entry_order};exit:{exit_order}"
                if row.get("realized_pnl") in (None, "") and row.get("profit_currency") not in (None, ""):
                    row["realized_pnl"] = row.get("profit_currency")
                if row.get("net_pnl") in (None, "") and row.get("profit_currency") not in (None, ""):
                    row["net_pnl"] = row.get("profit_currency")
                # Gross P&L, fees and swap remain Not captured unless NinjaTrader
                # provides those as native Trade properties.
                if row.get("slippage") in (None, ""):
                    entry_slip = self._to_number(row.get("entry_slippage"))
                    exit_slip = self._to_number(row.get("exit_slippage"))
                    if entry_slip is not None or exit_slip is not None:
                        row["slippage"] = (entry_slip or 0.0) + (exit_slip or 0.0)
                        row["slippage_source"] = "ENTRY_EXIT_EXECUTION_SLIPPAGE_SUM"

                opened_at = self._first_non_empty(row.get("entry_time"), row.get("opened_at"))
                closed_at = self._first_non_empty(row.get("exit_time"), row.get("closed_at"))
                if opened_at not in (None, ""):
                    row["opened_at"] = opened_at
                if closed_at not in (None, ""):
                    row["closed_at"] = closed_at
                if opened_at and closed_at:
                    try:
                        start = datetime.fromisoformat(str(opened_at).replace("Z", "+00:00"))
                        end = datetime.fromisoformat(str(closed_at).replace("Z", "+00:00"))
                        row["duration"] = max(0.0, (end - start).total_seconds())
                    except (TypeError, ValueError):
                        pass

                # Avoid reintroducing the statement-date midnight value as trade
                # timing. Exit time is the provider-native close/event time.
                if row.get("timestamp") in (None, "") or row.get("timestamp") == row.get("statement_date"):
                    row["timestamp"] = self._first_non_empty(
                        row.get("exit_time"),
                        row.get("entry_time"),
                    )

                row["evidence_type"] = "TRADE"
                out.append(row)
                continue

            if record_type == "POSITION":
                # Position is useful account context, but none of the current core
                # NinjaTrader reporting definitions treats it as the requested
                # primary evidence type. Preserve it as context without relabeling.
                row["evidence_type"] = "ACCOUNT"
                out.append(row)
                continue

            if record_type == "ACTIVITY":
                row["evidence_type"] = "CUSTOM"
                out.append(row)
                continue

            if row.get("evidence_type"):
                out.append(row)

        # Trade Performance Analysis and Graph are report-level provider-derived
        # surfaces. The shared JSON parser expands only the common account/trade
        # collections, so the nested analysis/graph dictionaries must be lifted
        # explicitly at this provider adapter boundary rather than silently dropped.
        if report_id in {"ninjatrader_analysis", "ninjatrader_graph"}:
            report_row = self._build_trade_performance_surface_row(
                artifact=artifact,
                parsed=parsed,
                report_id=report_id,
            )
            if report_row is not None:
                out.append(report_row)

        parsed.rows = self._filter_for_report(out, report_id)
        parsed.columns = tuple(sorted({key for row in parsed.rows for key in row.keys()}))
        parsed.metadata.update(
            {
                "report_source": "NINJATRADER_NATIVE_SYNCHRONIZED_REPORTING",
                "provider_generated_artifact": False,
                "direct_from_authenticated_account": True,
                "account_id": self._first_account_id(parsed.rows),
                "provider_account_key": self._first_non_empty(
                    *(row.get("provider_account_key") for row in parsed.rows)
                ),
                "environment": self._first_non_empty(
                    parsed.metadata.get("environment"),
                    parsed.metadata.get("account_environment"),
                    *(row.get("environment") for row in parsed.rows),
                ),
                "account_environment": self._first_non_empty(
                    parsed.metadata.get("account_environment"),
                    parsed.metadata.get("environment"),
                    *(row.get("account_environment") for row in parsed.rows),
                ),
                "account_state": self._first_non_empty(
                    parsed.metadata.get("account_state"),
                    parsed.metadata.get("environment"),
                    *(row.get("account_state") for row in parsed.rows),
                ),
                "source": "NINJATRADER_NATIVE_SYNCHRONIZED_REPORTING",
                "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                "machine_readable": True,
            }
        )
        return parsed

    @staticmethod
    def _build_trade_performance_surface_row(
        *,
        artifact: Any | None,
        parsed: ParsedReport,
        report_id: str,
    ) -> dict[str, Any] | None:
        """Promote the nested native Trade Performance surface to one CUSTOM row.

        The native bridge returns report-level dictionaries under ``analysis`` or
        ``graph``. The shared JSON parser intentionally expands provider-neutral
        account/trade collections, so those provider-specific nested surfaces do
        not become ParsedReport rows automatically. This method preserves them as
        one provider-derived evidence envelope without reconstructing or modifying
        the underlying native values.
        """
        content = getattr(artifact, "content", None)
        if content in (None, b"", ""):
            return None

        try:
            if isinstance(content, bytes):
                payload_root = json.loads(content.decode("utf-8"))
            elif isinstance(content, str):
                payload_root = json.loads(content)
            else:
                payload_root = content
        except (TypeError, ValueError, UnicodeDecodeError):
            return None

        if not isinstance(payload_root, dict):
            return None

        payload = payload_root.get("payload")
        if not isinstance(payload, dict):
            payload = payload_root

        surface_key = "analysis" if report_id == "ninjatrader_analysis" else "graph"
        surface = payload.get(surface_key)
        if not isinstance(surface, dict):
            return None

        trade_performance = payload.get("trade_performance")
        if not isinstance(trade_performance, dict):
            trade_performance = {}

        account_id = (
            trade_performance.get("account_id")
            or payload.get("account_id")
            or parsed.metadata.get("account_id")
        )
        account_name = trade_performance.get("account_name") or payload.get("account_name")
        report_start = trade_performance.get("report_start")
        report_end = trade_performance.get("report_end")
        calculation_mode = trade_performance.get("calculation_mode")
        performance_scope = trade_performance.get("performance_scope")
        time_base = trade_performance.get("time_base")

        # Account scope is the provider-native identifier for a report-level
        # performance surface; the scoped report reference makes the evidence
        # instance deterministic without inventing a provider trade ID.
        scoped_reference = ":".join(
            str(value or "")
            for value in (
                "NINJATRADER_TRADE_PERFORMANCE",
                account_id or "unknown",
                report_start or "",
                report_end or "",
                calculation_mode or "",
                performance_scope or "",
                time_base or "",
                report_id,
            )
        )

        row: dict[str, Any] = {
            "record_type": "PROVIDER_ANALYSIS" if report_id == "ninjatrader_analysis" else "PROVIDER_GRAPH",
            "evidence_type": "CUSTOM",
            "report_surface": report_id,
            "provider_report_type": "NINJATRADER_TRADE_PERFORMANCE",
            "provider_reference": scoped_reference,
            "native_identifier": scoped_reference,
            "external_id": scoped_reference,
            "trade_reference": scoped_reference,
            "provider_reference_type": "NINJATRADER_TRADE_PERFORMANCE_ACCOUNT_SCOPE",
            "account_id": account_id,
            "account_name": account_name,
            "report_start": report_start,
            "report_end": report_end,
            "calculation_mode": calculation_mode,
            "performance_scope": performance_scope,
            "time_base": time_base,
            "surface": surface,
            "native_performance": trade_performance.get("native_performance"),
            "trade_count": trade_performance.get("trade_count"),
            # These are TTL semantic labels for a report-level CUSTOM record, not
            # fabricated provider transaction attributes.
            "section": "Trade Performance Analysis" if report_id == "ninjatrader_analysis" else "Trade Performance Graph",
            "evidence_role": "PROVIDER_DERIVED_TRADE_PERFORMANCE",
            "description": (
                "NinjaTrader provider-derived Trade Performance analysis"
                if report_id == "ninjatrader_analysis"
                else "NinjaTrader provider-derived Trade Performance graph"
            ),
            "source": "NINJATRADER_TRADE_PERFORMANCE_REPORT",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "evidence_class": "PROVIDER_DERIVED",
            "historical": bool(trade_performance.get("historical_trade_performance_available")),
        }

        # Report-level performance has no transaction amount, symbol, or deal id.
        # Do not fabricate those fields. Promote canonical connection context so
        # Evidence Explorer reports the true DEMO/LIVE state and account currency.
        self_row = row
        # Static method: reproduce the minimal context promotion directly from
        # parsed metadata/artifact metadata.
        artifact_metadata = getattr(artifact, "metadata", {}) or {}
        contexts = (artifact_metadata, parsed.metadata, row)
        def first_context(*keys: str) -> Any:
            for ctx in contexts:
                if not isinstance(ctx, dict):
                    continue
                for key in keys:
                    value = ctx.get(key)
                    if value not in (None, ""):
                        return value
            return None
        environment = first_context("environment", "account_environment")
        currency = first_context("account_currency", "currency")
        row["environment"] = str(environment).strip().lower() if environment not in (None, "") else None
        row["account_environment"] = row.get("environment")
        row["account_state"] = row.get("environment")
        if currency not in (None, ""):
            row["currency"] = currency
            row["account_currency"] = currency
        row["provider"] = first_context("provider_name", "provider") or "NinjaTrader"
        row["provider_name"] = row["provider"]
        row["platform"] = first_context("provider_platform", "platform") or "ninjatrader"

        # Use provider report end as the observation/event timestamp when present.
        if report_end not in (None, ""):
            row["timestamp"] = report_end
            row["observed_at"] = report_end

        return row

    def _prepare_tabular_export(
        self,
        parsed: ParsedReport,
        *,
        definition: ReportDefinition | None,
    ) -> ParsedReport:
        report_id = definition.report_id if definition else parsed.report_id
        out: list[dict[str, Any]] = []

        for raw in parsed.rows:
            row = dict(raw or {})
            canonical = self._canonicalize_row(row)
            evidence_type = self._infer_export_evidence_type(
                canonical,
                report_id=report_id,
            )
            if evidence_type:
                canonical["evidence_type"] = evidence_type
                canonical["record_type"] = self._record_type_for_evidence(evidence_type)
            out.append(canonical)

        # Some Summary/Analysis exports are label/value grids rather than a
        # conventional record table. Extract the statistic rows explicitly.
        if report_id in {"ninjatrader_account_summary", "ninjatrader_analysis"}:
            out.extend(self._extract_statistic_rows(parsed.rows))

        parsed.rows = self._filter_for_report(out, report_id)
        parsed.columns = tuple(sorted({key for row in parsed.rows for key in row.keys()}))
        parsed.metadata.update(
            {
                "report_source": "NINJATRADER_TRADE_PERFORMANCE_EXPORT",
                "provider_generated_artifact": True,
                "user_mediated": True,
                "source": parsed.metadata.get("source") or "NINJATRADER_TRADE_PERFORMANCE_EXPORT",
                "provenance_level": parsed.metadata.get("provenance_level") or "PROVIDER_ISSUED_USER_MEDIATED",
                "machine_readable": parsed.mime_type in {
                    ArtifactFormat.CSV.value,
                    ArtifactFormat.XLSX.value,
                },
            }
        )
        parsed.metadata["account_id"] = self._first_account_id(parsed.rows)
        return parsed

    def _prepare_pdf_export(
        self,
        parsed: ParsedReport,
        *,
        definition: ReportDefinition | None,
    ) -> ParsedReport:
        report_id = definition.report_id if definition else parsed.report_id
        out: list[dict[str, Any]] = []

        # PDF parsing in the shared engine intentionally remains dependency-light:
        # each page is a text record. For summary/analysis pages we can safely
        # extract provider-calculated scalar statistics from known label patterns.
        for raw in parsed.rows:
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            page = raw.get("page")
            for label, canonical_label in self._SUMMARY_STAT_ALIASES.items():
                pattern = re.compile(
                    rf"{re.escape(label)}\s*[:=]?\s*(-?[($]?\s*[0-9][0-9, .%$()]*?)\b",
                    re.IGNORECASE,
                )
                match = pattern.search(text)
                if not match:
                    continue
                value = match.group(1).strip()
                out.append(
                    {
                        "record_type": "provider_statistic",
                        "evidence_type": "CUSTOM",
                        "section": report_id,
                        "statistic": canonical_label,
                        "value": value,
                        "value_number": self._to_number(value),
                        "page": page,
                    }
                )

        if report_id not in {"ninjatrader_account_summary", "ninjatrader_analysis", "ninjatrader_graph"}:
            # Do not misclassify arbitrary PDF page text as trade/order/execution
            # evidence. Those record types require a structured export.
            out = []

        parsed.rows = out
        parsed.columns = tuple(sorted({key for row in out for key in row.keys()}))
        parsed.metadata.update(
            {
                "report_source": "NINJATRADER_TRADE_PERFORMANCE_EXPORT",
                "provider_generated_artifact": True,
                "user_mediated": True,
                "machine_readable": False,
            }
        )
        return parsed

    def _inject_runtime_context(
        self,
        row: dict[str, Any],
        *,
        artifact: Any | None,
        parsed_metadata: dict[str, Any],
    ) -> None:
        """Promote canonical connection/provenance context into every runtime row.

        The NinjaTrader bridge already returns account, financial, order and
        execution facts.  The missing Explorer fields were primarily metadata
        propagation defects: the canonical ProviderConnection environment and
        reporting provenance were present at the artifact boundary but were not
        copied onto each evidence row.
        """
        artifact_metadata = getattr(artifact, "metadata", {}) or {}
        contexts = (artifact_metadata, parsed_metadata, row)

        def first(*keys: str) -> Any:
            for context in contexts:
                if not isinstance(context, dict):
                    continue
                for key in keys:
                    value = context.get(key)
                    if value not in (None, ""):
                        return value
            return None

        environment = first("environment", "account_environment")
        account_id = first("provider_account_id", "account_id", "account_number", "login")
        currency = first("account_currency", "currency")
        provider = first("provider_name", "provider")
        platform = first("provider_platform", "platform")
        source = first("source") or "NINJATRADER_NATIVE_DESKTOP_BRIDGE"
        provenance_level = first("provenance_level") or "PROVIDER_NATIVE_AUTHENTICATED"

        if account_id is not None:
            row.setdefault("provider_account_id", str(account_id))
            row.setdefault("provider_account_key", str(account_id))
            row.setdefault("account_number", str(account_id))
            row.setdefault("login", str(account_id))

        if currency is not None:
            row.setdefault("account_currency", currency)
            row.setdefault("currency", currency)

        if provider is not None:
            row.setdefault("provider_name", provider)
            row.setdefault("provider", provider)
        else:
            row.setdefault("provider_name", "NinjaTrader")
            row.setdefault("provider", "NinjaTrader")

        if platform is not None:
            row.setdefault("platform", platform)
        else:
            row.setdefault("platform", "ninjatrader")

        if environment is not None:
            normalized = str(environment).strip().lower()
            row.setdefault("environment", normalized)
            row.setdefault("account_environment", normalized)
            row.setdefault("account_state", normalized)

        row.setdefault("source", source)
        row.setdefault("provenance_level", provenance_level)

        # Native NinjaTrader account status is a different fact from TTL
        # LIVE/DEMO environment. Never overwrite the canonical environment with
        # values such as Connected, Active or Disabled.
        status = row.get("account_status")
        if status not in (None, ""):
            row.setdefault("provider_account_status", status)
        connection_status = row.get("connection_status")
        if connection_status not in (None, ""):
            row.setdefault("provider_connection_status", connection_status)

        # Deterministic remaining quantity when the provider exposes Quantity and Filled.
        if row.get("remaining_quantity") in (None, ""):
            quantity = self._to_number(row.get("quantity"))
            filled = self._to_number(row.get("filled_quantity"))
            if quantity is not None and filled is not None:
                row["remaining_quantity"] = quantity - filled

        # Preserve the provider's observation time. Do not substitute
        # synchronization time for it.
        if row.get("timestamp") in (None, ""):
            row["timestamp"] = self._first_non_empty(
                row.get("time"),
                row.get("statement_date"),
                row.get("observed_at"),
                artifact_metadata.get("observation_timestamp"),
            )

    def _append_financial_rows(
        self,
        out: list[dict[str, Any]],
        row: dict[str, Any],
        report_id: str,
    ) -> None:
        row = self._canonicalize_row(row)
        timestamp = self._first_non_empty(
            row.get("timestamp"),
            row.get("observed_at"),
            row.get("as_of"),
        )

        if row.get("balance") is not None:
            balance_row = {
                **row,
                "record_type": "BALANCE",
                "evidence_type": "BALANCE",
                "balance": self._to_number(row.get("balance")),
                "cash": self._to_number(self._first_non_empty(row.get("cash"), row.get("balance"))),
                "available_cash": self._to_number(row.get("available_cash")) if row.get("available_cash") not in (None, "") else None,
                "timestamp": timestamp,
            }
            if timestamp not in (None, ""):
                balance_row["observed_at"] = timestamp
            out.append(balance_row)

        if row.get("equity") is not None:
            equity_row = {
                **row,
                "record_type": "EQUITY",
                "evidence_type": "EQUITY",
                "equity": self._to_number(row.get("equity")),
                "timestamp": timestamp,
            }
            if timestamp not in (None, ""):
                equity_row["observed_at"] = timestamp
            out.append(equity_row)

        # Preserve each provider-native NinjaTrader margin AccountItem explicitly.
        # Do not invent free-margin or margin-level values when NinjaTrader does not
        # provide a semantically equivalent native value.
        margin_candidates = {
            "initial_margin": row.get("initial_margin"),
            "intraday_margin": row.get("intraday_margin"),
            "maintenance_margin": row.get("maintenance_margin"),
            "position_margin": row.get("position_margin"),
            "excess_initial_margin": row.get("excess_initial_margin"),
            "excess_maintenance_margin": row.get("excess_maintenance_margin"),
            "buying_power": row.get("buying_power"),
        }
        native_margin_values = {
            key: self._to_number(value)
            for key, value in margin_candidates.items()
            if value not in (None, "")
        }

        # Existing TTL 'used_margin' is represented only when the provider exposes
        # position margin. This is an explicit semantic projection, not a fabricated
        # value. Free margin and margin level remain unavailable unless the provider
        # supplies an authoritative equivalent.
        if "position_margin" in native_margin_values:
            native_margin_values.setdefault(
                "used_margin",
                native_margin_values["position_margin"],
            )
        native_margin_values.setdefault("free_margin", None)
        native_margin_values.setdefault("margin_level", None)

        if native_margin_values or row.get("margin") is not None:
            # A legacy generic ``margin`` field must not be synthesized from
            # initial/intraday/maintenance requirements.  For NinjaTrader,
            # ``used_margin`` is represented only by the provider-native
            # PositionMargin AccountItem.  Preserve an explicit provider
            # ``margin`` value when present; otherwise use PositionMargin only.
            legacy_margin = self._first_non_empty(
                row.get("margin"),
                row.get("position_margin"),
            )
            out.append(
                {
                    **row,
                    **native_margin_values,
                    "record_type": "MARGIN",
                    "evidence_type": "MARGIN",
                    "margin": self._to_number(legacy_margin) if legacy_margin is not None else None,
                    "timestamp": timestamp,
                    "observed_at": timestamp if timestamp not in (None, "") else row.get("observed_at"),
                    "margin_source": "NINJATRADER_ACCOUNTITEM_NATIVE",
                    "margin_semantics": "POSITION_MARGIN_USED; PROVIDER_NATIVE_MARGIN_ACCOUNT_ITEMS",
                }
            )

        if report_id == "ninjatrader_account_summary" and not any(
            item.get("evidence_type") in {"BALANCE", "EQUITY", "MARGIN"}
            for item in out
        ):
            # Preserve account state even when a bridge returns only account
            # metadata and no financial sub-records.
            out.append(
                {
                    **row,
                    "record_type": "ACCOUNT",
                    "evidence_type": "ACCOUNT",
                    "financial_snapshot_available": False,
                }
            )

    def _canonicalize_row(self, row: dict[str, Any]) -> dict[str, Any]:
        canonical = dict(row)
        for key, value in list(row.items()):
            normalized_key = self._normalize_key(key)
            target = self._COMMON_ALIASES.get(normalized_key)
            if target and target not in canonical and value not in (None, ""):
                canonical[target] = self._coerce_scalar(target, value)

        # NinjaTrader's CashValue is the native cash/account balance surface.
        # Preserve both semantics so the Account/Balance evidence detail can
        # display Balance and Cash without inventing a second financial value.
        for raw_key, raw_value in list(row.items()):
            if self._normalize_key(raw_key) == "cashvalue" and raw_value not in (None, ""):
                canonical.setdefault("cash", self._coerce_scalar("balance", raw_value))
                canonical.setdefault("balance", self._coerce_scalar("balance", raw_value))

        # Normalize obvious numeric canonical fields without destroying raw text.
        for key in (
            "quantity",
            "filled_quantity",
            "remaining_quantity",
            "entry_price",
            "average_fill_price",
            "limit_price",
            "stop_price",
            "exit_price",
            "price",
            "profit",
            "profit_currency",
            "commission",
            "cumulative_net_profit",
            "net_profit",
            "mae",
            "mfe",
            "etd",
            "balance",
            "equity",
            "buying_power",
            "available_funds",
            "available_cash",
            "realized_pnl",
            "gross_realized_pnl",
            "unrealized_pnl",
            "initial_margin",
            "intraday_margin",
            "maintenance_margin",
            "position_margin",
            "excess_initial_margin",
            "excess_maintenance_margin",
            "used_margin",
            "free_margin",
            "margin_level",
            "drawdown",
            "max_drawdown",
            "profit_factor",
            "sharpe_ratio",
            "sortino_ratio",
            "ulcer_index",
            "total_trades",
            "average_profit_trade",
            "average_loss_trade",
            "average_etd",
            "average_mae",
            "average_mfe",
        ):
            if key in canonical:
                number = self._to_number(canonical[key])
                if number is not None:
                    canonical[key] = number

        return canonical

    def _infer_export_evidence_type(
        self,
        row: dict[str, Any],
        *,
        report_id: str,
    ) -> str | None:
        if report_id == "ninjatrader_executions":
            return "EXECUTION"
        if report_id == "ninjatrader_orders":
            return "ORDER"
        if report_id == "ninjatrader_trades":
            return "TRADE"
        if report_id == "ninjatrader_analysis":
            return "CUSTOM"
        if report_id == "ninjatrader_graph":
            return "CUSTOM"

        # Account summary exports may contain several record types.
        if row.get("balance") is not None:
            return "BALANCE"
        if row.get("equity") is not None:
            return "EQUITY"
        if row.get("account_id") is not None:
            return "ACCOUNT"
        if row.get("margin") is not None:
            return "MARGIN"
        return None

    @staticmethod
    def _record_type_for_evidence(evidence_type: str) -> str:
        mapping = {
            "ACCOUNT": "ACCOUNT",
            "BALANCE": "BALANCE",
            "EQUITY": "EQUITY",
            "MARGIN": "MARGIN",
            "EXECUTION": "EXECUTION",
            "ORDER": "ORDER",
            "TRADE": "TRADE",
            "CUSTOM": "provider_statistic",
        }
        return mapping.get(evidence_type, evidence_type)

    def _extract_statistic_rows(
        self,
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        for row in rows:
            items = list(row.items())
            if not items:
                continue

            for key, value in items:
                label = str(value or "").strip().lower()
                canonical = self._SUMMARY_STAT_ALIASES.get(label)
                if not canonical:
                    continue

                numeric_candidates = [
                    item_value
                    for item_key, item_value in items
                    if item_key != key and item_value not in (None, "")
                ]
                first_value = numeric_candidates[0] if numeric_candidates else None
                output.append(
                    {
                        "record_type": "provider_statistic",
                        "evidence_type": "CUSTOM",
                        "statistic": canonical,
                        "value": first_value,
                        "value_number": self._to_number(first_value),
                    }
                )
        return output

    @staticmethod
    def _filter_for_report(rows: list[dict[str, Any]], report_id: str) -> list[dict[str, Any]]:
        allowed = {
            "ninjatrader_account_summary": {"ACCOUNT", "BALANCE", "EQUITY", "MARGIN"},
            "ninjatrader_executions": {"EXECUTION"},
            "ninjatrader_orders": {"ORDER"},
            "ninjatrader_trades": {"TRADE"},
            "ninjatrader_analysis": {"CUSTOM"},
            "ninjatrader_graph": {"CUSTOM"},
        }.get(report_id)
        if not allowed:
            return rows
        return [
            row for row in rows
            if str(row.get("evidence_type") or "").upper() in allowed
        ]

    @staticmethod
    def _first_account_id(rows: list[dict[str, Any]]) -> str | None:
        for row in rows:
            for key in ("provider_account_id", "account_id", "account_number", "login"):
                value = row.get(key)
                if value not in (None, ""):
                    return str(value)
        return None

    @staticmethod
    def _normalize_key(value: Any) -> str:
        return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")

    @staticmethod
    def _to_number(value: Any) -> float | None:
        if value is None or isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            return float(value)

        text = str(value).strip()
        if not text:
            return None
        negative = text.startswith("(") and text.endswith(")")
        text = text.strip("()")
        text = text.replace(",", "").replace("$", "").replace("%", "").strip()
        try:
            number = float(text)
        except ValueError:
            return None
        return -number if negative else number

    @classmethod
    def _coerce_scalar(cls, key: str, value: Any) -> Any:
        if key in {
            "quantity",
            "filled_quantity",
            "remaining_quantity",
            "entry_price",
            "average_fill_price",
            "limit_price",
            "stop_price",
            "exit_price",
            "price",
            "profit",
            "profit_currency",
            "commission",
            "cumulative_net_profit",
            "net_profit",
            "mae",
            "mfe",
            "etd",
            "balance",
            "equity",
            "buying_power",
            "available_funds",
            "available_cash",
            "realized_pnl",
            "gross_realized_pnl",
            "unrealized_pnl",
            "initial_margin",
            "intraday_margin",
            "maintenance_margin",
            "position_margin",
            "excess_initial_margin",
            "excess_maintenance_margin",
            "used_margin",
            "free_margin",
            "margin_level",
            "drawdown",
            "max_drawdown",
            "profit_factor",
            "sharpe_ratio",
            "sortino_ratio",
            "ulcer_index",
            "total_trades",
            "average_profit_trade",
            "average_loss_trade",
            "average_etd",
            "average_mae",
            "average_mfe",
        }:
            numeric = cls._to_number(value)
            if numeric is not None:
                return numeric
        return value

    @staticmethod
    def _first_non_empty(*values: Any) -> Any:
        for value in values:
            if value is not None and str(value).strip():
                return value
        return None


# Backward-compatible alias used by registry/imports.
NinjaTraderAdapter = NinjaTraderReportAdapter
