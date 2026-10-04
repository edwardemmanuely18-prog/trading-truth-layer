from __future__ import annotations

"""
Trading Truth Layer (TTL) — Binance Provider Reporting Adapter.

Provider-specific responsibilities:
- report catalog/capabilities
- provider row classification
- provider-native field normalization
- delegation to BinanceReportSource for authenticated acquisition

The adapter does not write to UEA/Evidence Registry and does not contain
Binance HTTP/signing transport logic.
"""

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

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


_PROVIDER_RUNTIME_SUPPORT = AcquisitionSupport(
    method=AcquisitionMethod.API_REPORTING,
    status=AcquisitionImplementationStatus.OPERATIONAL,
    source_kind="AUTHENTICATED_PROVIDER_REPORTING_API",
    source_authority="PROVIDER_API_SOURCE",
    provider_generated_artifact=False,
    required_connection_fields=("api_key", "api_secret"),
    description=(
        "Acquire Binance provider-native account, order, trade and supported "
        "transaction reporting surfaces through the existing server-side "
        "read-only API credentials."
    ),
)


def _manual_support() -> AcquisitionSupport:
    return AcquisitionSupport(
        method=AcquisitionMethod.MANUAL_UPLOAD,
        status=AcquisitionImplementationStatus.PORTAL_ONLY,
        source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
        source_authority="PROVIDER_REPORT",
        provider_generated_artifact=True,
        required_connection_fields=(),
        description=(
            "Accept a Binance-generated report artifact supplied by the user."
        ),
    )


class BinanceReportAdapter(BaseProviderReportAdapter):

    # Documented Binance Report Center surfaces. These are capability metadata;
    # availability still depends on account type, permissions, environment, and
    # whether the user is using the provider-generated Report Center.
    OFFICIAL_REPORT_CENTER_SURFACES = {
        "trading_report": {
            "business_types": (
                "SPOT", "CROSS_MARGIN", "ISOLATED_MARGIN",
                "USD_M_FUTURES", "COIN_M_FUTURES", "EARN",
            ),
            "formats": ("CSV",),
        },
        "transfer_report": {
            "business_types": (
                "ALL", "MASTER_SUBACCOUNT", "SPOT_FUTURES", "SPOT_MARGIN",
            ),
            "formats": ("CSV",),
        },
        "withdraw_report": {
            "business_types": ("CRYPTO", "FIAT"),
            "formats": ("CSV",),
        },
        "deposit_report": {
            "business_types": ("CRYPTO", "FIAT"),
            "formats": ("CSV",),
        },
        "account_statement": {
            "business_types": (
                "SPOT", "MARGIN", "FUNDING", "FUTURES", "EARN",
                "OPTIONS", "MASTER_SUBACCOUNT_AGGREGATE",
            ),
            "formats": ("CSV", "PDF"),
        },
        "account_ownership": {
            "business_types": ("ALL",),
            "formats": ("PDF",),
        },
        "profit_and_loss": {
            "business_types": (
                "ALL", "SPOT", "USD_M_FUTURES", "COIN_M_FUTURES",
                "EARN", "MARGIN",
            ),
            "formats": ("CSV", "PDF"),
        },
        "funding_fee": {
            "business_types": ("ALL", "USD_M_FUTURES", "COIN_M_FUTURES"),
            "formats": ("CSV",),
        },
        "borrow_and_repayment": {
            "business_types": (
                "LOAN_REPAYMENT", "LOAN_BORROW",
                "MARGIN_REPAYMENT", "MARGIN_BORROW",
            ),
            "formats": ("CSV",),
        },
        "interest": {
            "business_types": ("LOAN_INTEREST", "MARGIN_INTEREST"),
            "formats": ("CSV",),
        },
        "transaction_record": {
            "business_types": (
                "DISTRIBUTION_RECORD", "FIAT_CASH", "AUTO_CONVERT",
            ),
            "formats": ("CSV",),
        },
    }
    provider_id = "binance"
    provider_name = "Binance"
    provider_aliases = ("Binance", "binance")
    platform_kind = "EXCHANGE"

    reports = (
        ReportDefinition(
            report_id="binance_account_statement",
            display_name="Binance Account Statement Core",
            status="CORE",
            formats=(
                ArtifactFormat.JSON,
                ArtifactFormat.CSV,
                ArtifactFormat.XLSX,
                ArtifactFormat.PDF,
            ),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=(
                "ACCOUNT",
                "BALANCE",
                "EQUITY",
                "POSITION",
                "MARGIN",
                "CUSTOM",
            ),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Binance account-state reporting. Runtime acquisition preserves "
                "provider-native Spot account data and, where available, official "
                "account snapshots for Spot/Margin/Futures."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description=(
                        "Acquire Binance's provider-generated account statement "
                        "through the Binance Data Download/portal flow."
                    ),
                ),
                _manual_support(),
            ),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="binance_transaction_history",
            display_name="Binance Transaction History Statement Core",
            status="CORE",
            formats=(
                ArtifactFormat.JSON,
                ArtifactFormat.CSV,
                ArtifactFormat.XLSX,
            ),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("DEPOSIT", "WITHDRAWAL", "CUSTOM"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Binance transaction-history surface. The authenticated API "
                "source exposes capital deposit/withdrawal history; the Binance "
                "portal statement remains the complete provider-generated export "
                "for the broader transaction categories documented by Binance."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description=(
                        "Acquire Binance's full transaction-history statement "
                        "through the provider's Data Download/transaction export."
                    ),
                ),
                _manual_support(),
            ),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="binance_spot_order_trade_history",
            display_name="Binance Spot Order / Trade History Core",
            status="CORE",
            formats=(
                ArtifactFormat.JSON,
                ArtifactFormat.CSV,
                ArtifactFormat.XLSX,
            ),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("ORDER", "TRADE", "EXECUTION"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Authenticated Spot order and trade history. Provider-native "
                "order status, prices, quantities, execution amounts, fees and "
                "timestamps are preserved."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description=(
                        "Acquire Binance Spot Order History or Trade History "
                        "through Binance's export flow."
                    ),
                ),
                _manual_support(),
            ),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="binance_product_specific",
            display_name="Binance Product-Specific Historical Reports",
            status="CAPABILITY_DEPENDENT",
            formats=(
                ArtifactFormat.JSON,
                ArtifactFormat.CSV,
                ArtifactFormat.XLSX,
            ),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("ACCOUNT", "BALANCE", "EQUITY", "POSITION", "MARGIN", "CUSTOM"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Product-specific Binance reporting only where the connected "
                "account exposes the requested product through the provider API "
                "or provider-generated export."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                AcquisitionSupport(
                    method=AcquisitionMethod.PORTAL_EXPORT,
                    status=AcquisitionImplementationStatus.PORTAL_ONLY,
                    source_kind="PROVIDER_PORTAL_EXPORT",
                    source_authority="PROVIDER_REPORT",
                    provider_generated_artifact=True,
                    required_connection_fields=(),
                    description=(
                        "Acquire the relevant product-specific Binance report "
                        "through the provider's export surface."
                    ),
                ),
                _manual_support(),
            ),
            historical=True,
            machine_readable=True,
        ),
    )

    capability = ReportingCapability(
        provider_id="binance",
        provider_name="Binance",
        platform_kind="EXCHANGE",
        acquisition_methods=(
            AcquisitionMethod.API_REPORTING,
            AcquisitionMethod.PORTAL_EXPORT,
            AcquisitionMethod.MANUAL_UPLOAD,
        ),
        authentication_methods=(
            AuthenticationMethod.API_KEY,
            AuthenticationMethod.API_SECRET,
            AuthenticationMethod.NONE,
        ),
        report_ids=tuple(report.report_id for report in reports),
        provider_aliases=("Binance", "binance"),
        read_only=True,
        requires_existing_provider_connection=True,
        description=(
            "Authenticated Binance reporting/account-data sources with "
            "provider-generated export fallback."
        ),
    )

    def report_evidence_map(
        self,
        report_id: str,
    ) -> dict[str, tuple[str, ...]]:
        return {
            "account": ("ACCOUNT",),
            "balance": ("BALANCE",),
            "equity": ("EQUITY",),
            "margin": ("MARGIN",),
            "position": ("POSITION",),
            "positions": ("POSITION",),
            "order": ("ORDER",),
            "orders": ("ORDER",),
            "execution": ("EXECUTION",),
            "executions": ("EXECUTION",),
            "trade": ("TRADE",),
            "trades": ("TRADE",),
            "deal": ("DEAL",),
            "deposit": ("DEPOSIT",),
            "deposits": ("DEPOSIT",),
            "withdrawal": ("WITHDRAWAL",),
            "withdrawals": ("WITHDRAWAL",),
            "transfer": ("CASH_FUNDING_TRANSACTION",),
            "fee": ("FEE_COMMISSION",),
            "fees": ("FEE_COMMISSION",),
            "activity": ("ACTIVITY",),
            "transaction": ("ACTIVITY",),
            "statement": ("ACCOUNT", "BALANCE"),
            "performance": ("CUSTOM",),
            "statistics": ("CUSTOM",),
            "product_capability": ("CUSTOM",),
            "transaction_history_capability": ("CUSTOM",),
            "spot_trading_history_capability": ("CUSTOM",),
        }

    def acquire_direct(self, *, request, connection, report):
        from .binance_report_source import BinanceReportSource

        source = BinanceReportSource.from_connection(connection)
        return source.acquire(
            request=request,
            report=report,
        )

    def prepare_parsed_report(
        self,
        parsed: ParsedReport,
        *,
        artifact=None,
        definition=None,
    ) -> ParsedReport:
        """Normalize Binance API/report rows while preserving provider values."""
        rows: list[dict[str, Any]] = []

        report_id = str(
            getattr(artifact, "report_id", None)
            or parsed.report_id
            or ""
        ).strip().lower()

        for original in parsed.rows:
            row = dict(original or {})
            self._canonicalize_row(row)
            self._inject_reporting_context(
                row,
                artifact=artifact,
                parsed_metadata=parsed.metadata,
            )

            record_type = str(
                row.get("record_type")
                or row.get("evidence_type")
                or ""
            ).strip().upper()

            source_collection = str(
                row.get("source_collection") or ""
            ).strip().lower()

            inferred = self._infer_provider_row_type(
                row,
                report_id=report_id,
                source_collection=source_collection,
            )
            if inferred:
                record_type = inferred
                row["record_type"] = inferred
                row["evidence_type"] = inferred

            if record_type == "ACCOUNT":
                self._prepare_account_row(row)
                rows.append(row)
                rows.extend(self._account_balance_rows(row))
                continue

            if record_type == "BALANCE":
                self._prepare_balance_row(row)
                rows.append(row)
                continue

            if record_type == "ORDER":
                self._prepare_order_row(row)
                rows.append(row)
                continue

            if record_type == "TRADE":
                trade_row = self._prepare_trade_row(row)
                rows.append(trade_row)
                rows.append(self._trade_to_execution_row(trade_row))
                continue

            if record_type == "EXECUTION":
                self._prepare_execution_row(row)
                rows.append(row)
                continue

            if record_type in {"DEPOSIT", "WITHDRAWAL"}:
                self._prepare_capital_activity_row(row, record_type)
                rows.append(row)
                continue

            if record_type == "ACTIVITY":
                self._prepare_activity_row(row)
                rows.append(row)
                continue

            if record_type == "TRANSFER":
                self._prepare_activity_row(row)
                row["record_type"] = "CASH_FUNDING_TRANSACTION"
                row["evidence_type"] = "CASH_FUNDING_TRANSACTION"
                rows.append(row)
                continue

            if record_type in {
                "PRODUCT_CAPABILITY",
                "TRANSACTION_HISTORY_CAPABILITY",
                "SPOT_TRADING_HISTORY_CAPABILITY",
            }:
                row["evidence_type"] = "CUSTOM"
                # Report identity belongs to the reporting surface, not the
                # provider-specific capability payload. Preserve it explicitly
                # so Evidence Explorer never renders Report ID/Report as missing.
                row.setdefault("report_id", report_id)
                display_name = getattr(definition, "display_name", None)
                row.setdefault("report", display_name or report_id)
                rows.append(row)
                continue

            if record_type == "FINANCIAL_SNAPSHOT":
                rows.extend(self._snapshot_rows(row))
                continue

            if record_type in {"POSITION", "MARGIN", "EQUITY"}:
                self._prepare_typed_financial_row(row, record_type)
                rows.append(row)
                continue

            # Provider-generated CSV/XLSX rows have no runtime record_type.
            classified = self._infer_csv_report_row_type(
                row,
                report_id=report_id,
            )
            if classified:
                row["record_type"] = classified
                row["evidence_type"] = classified
                if classified == "BALANCE":
                    self._prepare_balance_row(row)
                elif classified == "ORDER":
                    self._prepare_order_row(row)
                elif classified == "TRADE":
                    trade_row = self._prepare_trade_row(row)
                    rows.append(trade_row)
                    rows.append(self._trade_to_execution_row(trade_row))
                    continue
                elif classified in {"DEPOSIT", "WITHDRAWAL"}:
                    self._prepare_capital_activity_row(row, classified)
                elif classified == "ACTIVITY":
                    self._prepare_activity_row(row)
                elif classified == "CASH_FUNDING_TRANSACTION":
                    self._prepare_activity_row(row)
                elif classified in {"POSITION", "MARGIN", "EQUITY"}:
                    self._prepare_typed_financial_row(row, classified)
                rows.append(row)
                continue

            rows.append(row)

        columns = tuple(
            sorted({key for row in rows for key in row.keys()})
        )
        return ParsedReport(
            artifact_id=parsed.artifact_id,
            provider_id=parsed.provider_id,
            report_id=parsed.report_id,
            mime_type=parsed.mime_type,
            columns=columns,
            rows=rows,
            metadata={
                **dict(parsed.metadata or {}),
                "binance_report_center_surfaces": dict(
                    self.OFFICIAL_REPORT_CENTER_SURFACES
                ),
            },
        )

    @staticmethod
    def _infer_provider_row_type(
        row: Mapping[str, Any],
        *,
        report_id: str,
        source_collection: str,
    ) -> str | None:
        explicit = str(
            row.get("record_type")
            or row.get("evidence_type")
            or ""
        ).strip().upper()
        allowed = {
            "ACCOUNT", "BALANCE", "ORDER", "TRADE", "EXECUTION",
            "DEPOSIT", "WITHDRAWAL", "POSITION", "MARGIN", "EQUITY",
            "FINANCIAL_SNAPSHOT", "ACTIVITY", "TRANSFER",
            "CASH_FUNDING_TRANSACTION", "PRODUCT_CAPABILITY",
            "TRANSACTION_HISTORY_CAPABILITY",
            "SPOT_TRADING_HISTORY_CAPABILITY",
        }
        if explicit in allowed:
            return explicit

        collection_map = {
            "account": "ACCOUNT",
            "balances": "BALANCE",
            "balance": "BALANCE",
            "orders": "ORDER",
            "trades": "TRADE",
            "executions": "EXECUTION",
            "positions": "POSITION",
        }
        if source_collection in collection_map:
            return collection_map[source_collection]

        if report_id == "binance_account_statement":
            # Runtime account object itself can arrive without record_type.
            if row.get("uid") is not None or row.get("user_id") is not None:
                return "ACCOUNT"
        if report_id == "binance_spot_order_trade_history":
            # Do not classify arbitrary CSV rows by text; use structural keys.
            return None
        return None

    @staticmethod
    def _infer_csv_report_row_type(
        row: dict[str, Any],
        *,
        report_id: str,
    ) -> str | None:
        keys = {
            re.sub(
                r"[^a-z0-9]+",
                "_",
                str(key).strip().lower(),
            ).strip("_")
            for key in row.keys()
        }
        values = {
            str(value).strip().lower()
            for value in row.values()
            if value not in (None, "")
        }

        def has(*names: str) -> bool:
            return any(name in keys for name in names)

        if report_id == "binance_spot_order_trade_history":
            if (
                has("trade_id", "tradeid")
                and has("symbol", "pair")
                and has("price")
                and has("commission", "fee")
            ):
                return "TRADE"
            if (
                has("order_id", "orderid", "order_no")
                and has("status", "order_status")
            ):
                return "ORDER"
            return None

        if report_id == "binance_transaction_history":
            if has("deposit_id", "depositid") or "deposit" in values:
                return "DEPOSIT"
            if has("withdrawal_id", "withdrawalid") or "withdrawal" in values:
                return "WITHDRAWAL"
            if has("transfer_id", "transferid", "from_account", "to_account"):
                return "CASH_FUNDING_TRANSACTION"
            if has("type", "transaction_type", "activity_type"):
                return "ACTIVITY"
            return "CUSTOM"

        if report_id in {
            "binance_account_statement",
            "binance_product_specific",
        }:
            if has("asset", "coin", "token") and has(
                "balance", "total_balance", "available_balance",
                "free", "free_balance",
            ):
                return "BALANCE"
            if has(
                "margin_level", "total_liabilities", "total_liability",
                "debt", "account_equity",
            ):
                return "MARGIN"
            if has(
                "position_amt", "position_qty", "position_quantity",
                "position_side", "unrealized_pnl", "unrealized_profit",
            ):
                return "POSITION"
            if has(
                "equity", "net_asset_value", "total_net_asset",
                "account_equity",
            ):
                return "EQUITY"

        return None

    @staticmethod
    def _prepare_balance_row(row: dict[str, Any]) -> None:
        asset = (
            row.get("currency")
            or row.get("asset")
            or row.get("coin")
            or row.get("token")
        )
        if asset not in (None, ""):
            row["currency"] = asset
            row.setdefault("balance_asset", asset)

        if row.get("balance") in (None, ""):
            for key in (
                "total_balance", "total", "wallet_balance",
            ):
                if row.get(key) not in (None, ""):
                    row["balance"] = row[key]
                    break

        if row.get("available_cash") in (None, ""):
            for key in (
                "available_balance", "free", "free_balance", "available",
            ):
                if row.get(key) not in (None, ""):
                    row["available_cash"] = row[key]
                    break

        if row.get("free") in (None, ""):
            row["free"] = row.get("available_cash")

        if row.get("locked") in (None, ""):
            for key in (
                "funds_in_order", "locked_balance",
            ):
                if row.get(key) not in (None, ""):
                    row["locked"] = row[key]
                    break

        row.setdefault("funds_in_order", row.get("locked"))
        row.setdefault("cash", row.get("free"))
        row.setdefault("provider_native_row", True)

    @staticmethod
    def _prepare_order_row(
        row: dict[str, Any],
    ) -> None:
        row.setdefault("order_id", row.get("orderId"))
        row.setdefault("client_order_id", row.get("clientOrderId"))
        row.setdefault("order_list_id", row.get("orderListId"))
        row.setdefault("symbol", row.get("pair"))
        row.setdefault("order_type", row.get("type"))
        row.setdefault("side", row.get("side"))
        row.setdefault("time_in_force", row.get("timeInForce"))
        row.setdefault(
            "quantity",
            row.get("origQty") or row.get("order_amount"),
        )
        row.setdefault(
            "executed_quantity",
            row.get("executedQty") or row.get("executed_amount"),
        )
        row.setdefault("filled_quantity", row.get("executed_quantity"))

        # Binance all-orders responses expose the original quantity and the
        # executed quantity, but not a dedicated remaining-quantity field.
        # Derive the residual only when both source values are present.
        if row.get("remaining_quantity") in (None, ""):
            try:
                original_quantity = Decimal(str(row.get("quantity")))
                filled_quantity = Decimal(str(row.get("filled_quantity")))
            except (InvalidOperation, TypeError, ValueError):
                original_quantity = None
                filled_quantity = None

            if original_quantity is not None and filled_quantity is not None:
                row["remaining_quantity"] = float(
                    original_quantity - filled_quantity
                )

        # Preserve Binance's cumulative quote amount so an average fill price
        # can be derived deterministically for filled orders.
        cumulative_quote_quantity = row.get("cummulativeQuoteQty")
        if cumulative_quote_quantity in (None, ""):
            cumulative_quote_quantity = row.get("cumulativeQuoteQty")
        row.setdefault(
            "cumulative_quote_quantity",
            cumulative_quote_quantity,
        )

        if row.get("average_fill_price") in (None, ""):
            try:
                cumulative_quote = Decimal(
                    str(row.get("cumulative_quote_quantity"))
                )
                filled_quantity = Decimal(str(row.get("filled_quantity")))
            except (InvalidOperation, TypeError, ValueError):
                cumulative_quote = None
                filled_quantity = None

            # Average fill price = cumulative quote quantity / executed
            # quantity. Do not fabricate it for orders with zero fills.
            if (
                cumulative_quote is not None
                and filled_quantity is not None
                and filled_quantity != 0
            ):
                row["average_fill_price"] = float(
                    cumulative_quote / filled_quantity
                )

        row.setdefault(
            "price",
            row.get("price") or row.get("order_price"),
        )
        row.setdefault(
            "average_price",
            row.get("averagePrice")
            or row.get("executed_average_price")
            or row.get("average_fill_price"),
        )
        row.setdefault("status", row.get("order_status"))

        # Preserve a true provider parent order ID when Binance/report data
        # explicitly supplies one. Do not reinterpret origClientOrderId as an
        # order ID; it is a client-order identifier, not the parent order key.
        row.setdefault(
            "parent_order_id",
            row.get("parentOrderId")
            or row.get("parent_order_id"),
        )

        order_type = str(row.get("order_type") or "").strip().upper()
        if row.get("limit_price") in (None, ""):
            if order_type in {
                "LIMIT",
                "LIMIT_MAKER",
                "STOP_LOSS_LIMIT",
                "TAKE_PROFIT_LIMIT",
            }:
                row["limit_price"] = row.get("price")

        # Preserve provider zeroes such as stopPrice=0.
        if row.get("stop_price") in (None, ""):
            if row.get("stopPrice") not in (None, ""):
                row["stop_price"] = row.get("stopPrice")

        created = BinanceReportAdapter._normalize_timestamp(
            row.get("time")
        )
        updated = BinanceReportAdapter._normalize_timestamp(
            row.get("updateTime") or row.get("updated_at")
        )

        if created is not None:
            row["timestamp"] = created
            row.setdefault("created_at", created)
        if updated is not None:
            row["updated_at"] = updated

        # The provider supplies placement/update times, not a canonical close
        # time. Do not manufacture closed_at.
        row.pop("closed_at", None)

        row.setdefault("asset_class", "CRYPTO")
        row.setdefault("exchange", "BINANCE")
        row.setdefault("market", "SPOT")
        quote_asset = row.get("quote_asset") or row.get("quoteAsset")
        if quote_asset not in (None, ""):
            row["quote_asset"] = str(quote_asset).strip().upper()
            row.setdefault("currency", row["quote_asset"])
        row.setdefault(
            "provider_report_surface",
            "BINANCE_SPOT_ORDER_TRADE_HISTORY",
        )
        row["provider_reference"] = (
            row.get("order_id")
            or row.get("client_order_id")
            or row.get("provider_reference")
        )
        row["provider_native_row"] = True

    @staticmethod
    def _prepare_trade_row(
        row: dict[str, Any],
    ) -> dict[str, Any]:
        row.setdefault(
            "trade_id",
            row.get("id") or row.get("tradeId"),
        )
        row.setdefault("provider_trade_id", row.get("trade_id"))
        # Provider Trade ID is the same native Binance trade ID already exposed
        # as trade_id. Preserve the explicit provider-facing alias as well.
        row.setdefault(
            "broker_trade_id",
            row.get("provider_trade_id") or row.get("trade_id"),
        )
        row.setdefault(
            "trade_reference",
            row.get("trade_id") or row.get("order_id"),
        )
        row.setdefault("order_id", row.get("orderId"))
        row.setdefault("symbol", row.get("pair"))
        row.setdefault("price", row.get("price"))
        row.setdefault(
            "quantity",
            row.get("qty") or row.get("filled"),
        )
        row.setdefault("trade_quantity", row.get("quantity"))
        row.setdefault(
            "quote_quantity",
            row.get("quoteQty") or row.get("total_amount"),
        )
        row.setdefault("commission", row.get("commission"))
        row.setdefault(
            "commission_asset",
            row.get("commissionAsset"),
        )
        row.setdefault("is_buyer", row.get("isBuyer"))
        row.setdefault("is_maker", row.get("isMaker"))
        row.setdefault(
            "side",
            (
                "BUY"
                if row.get("isBuyer") is True
                else "SELL"
                if row.get("isBuyer") is False
                else row.get("side")
            ),
        )
        row.setdefault(
            "role",
            (
                "MAKER"
                if row.get("isMaker") is True
                else "TAKER"
                if row.get("isMaker") is False
                else row.get("role")
            ),
        )

        # Binance Spot myTrades returns the execution/fill event time in `time`.
        # Keep a provider-neutral fallback chain so the semantic timestamp is not
        # lost if an export or normalized row uses one of the canonical aliases.
        trade_timestamp = BinanceReportAdapter._normalize_timestamp(
            row.get("time")
            or row.get("trade_time")
            or row.get("timestamp")
            or row.get("execution_time")
            or row.get("executed_at")
        )
        if trade_timestamp is not None:
            row["timestamp"] = trade_timestamp
            row.setdefault("trade_time", trade_timestamp)
            row.setdefault("execution_time", trade_timestamp)
            row.setdefault("executed_at", trade_timestamp)

        if (
            row.get("fees") in (None, "")
            and row.get("commission") not in (None, "")
        ):
            row["fees"] = row.get("commission")

        row.setdefault("asset_class", "CRYPTO")
        row.setdefault("exchange", "BINANCE")
        row.setdefault("market", "SPOT")
        quote_asset = row.get("quote_asset") or row.get("quoteAsset")
        if quote_asset not in (None, ""):
            row["quote_asset"] = str(quote_asset).strip().upper()
            row.setdefault("currency", row["quote_asset"])
        row.setdefault(
            "provider_report_surface",
            "BINANCE_SPOT_ORDER_TRADE_HISTORY",
        )

        # Trade History is executed-fill data, not position lifecycle data.
        row.pop("opened_at", None)
        row.pop("open_time", None)
        row.pop("closed_at", None)
        row.pop("close_time", None)

        row["provider_reference"] = (
            row.get("trade_id")
            or row.get("order_id")
            or row.get("provider_reference")
        )
        row["provider_native_row"] = True
        return row

    @staticmethod
    def _trade_to_execution_row(
        trade_row: dict[str, Any],
    ) -> dict[str, Any]:
        execution = dict(trade_row)
        execution["record_type"] = "EXECUTION"
        execution["evidence_type"] = "EXECUTION"
        execution["execution_id"] = (
            trade_row.get("trade_id") or trade_row.get("id")
        )
        execution["provider_execution_id"] = execution["execution_id"]
        execution["execution_quantity"] = (
            trade_row.get("quantity") or trade_row.get("qty")
        )
        execution["execution_price"] = trade_row.get("price")
        execution["execution_time"] = (
            trade_row.get("timestamp")
            or trade_row.get("execution_time")
        )
        execution["executed_at"] = execution["execution_time"]
        execution["provider_trade_id"] = trade_row.get("trade_id")
        execution["trade_reference"] = (
            trade_row.get("trade_reference")
            or trade_row.get("trade_id")
        )
        execution["source_collection"] = "trades"
        execution["provider_execution_source"] = "BINANCE_MY_TRADES"
        execution.setdefault("asset_class", "CRYPTO")
        execution.setdefault("exchange", "BINANCE")
        execution.setdefault("market", "SPOT")
        execution.setdefault(
            "provider_report_surface",
            "BINANCE_SPOT_ORDER_TRADE_HISTORY",
        )
        return execution

    @staticmethod
    def _prepare_execution_row(
        row: dict[str, Any],
    ) -> None:
        row.setdefault(
            "execution_id",
            row.get("id")
            or row.get("executionId")
            or row.get("trade_id"),
        )
        row.setdefault(
            "provider_execution_id",
            row.get("execution_id"),
        )
        row.setdefault("order_id", row.get("orderId"))
        row.setdefault("provider_trade_id", row.get("trade_id"))
        row.setdefault(
            "trade_reference",
            row.get("trade_id") or row.get("order_id"),
        )
        row.setdefault("symbol", row.get("pair"))
        row.setdefault(
            "execution_quantity",
            row.get("qty") or row.get("quantity"),
        )
        row.setdefault("quantity", row.get("execution_quantity"))
        row.setdefault(
            "execution_price",
            row.get("price") or row.get("execution_price"),
        )
        row.setdefault("commission", row.get("commission"))
        row.setdefault(
            "commission_asset",
            row.get("commissionAsset"),
        )
        row.setdefault("is_buyer", row.get("isBuyer"))
        row.setdefault("is_maker", row.get("isMaker"))
        row.setdefault(
            "role",
            (
                "MAKER"
                if row.get("isMaker") is True
                else "TAKER"
                if row.get("isMaker") is False
                else row.get("role")
            ),
        )

        # Preserve the provider execution/fill event time across API and export
        # field spellings. Never substitute synchronization/capture time.
        execution_timestamp = BinanceReportAdapter._normalize_timestamp(
            row.get("time")
            or row.get("execution_time")
            or row.get("executed_at")
            or row.get("timestamp")
            or row.get("trade_time")
        )
        if execution_timestamp is not None:
            row["timestamp"] = execution_timestamp
            row["execution_time"] = execution_timestamp
            row["executed_at"] = execution_timestamp

        if (
            row.get("fees") in (None, "")
            and row.get("commission") not in (None, "")
        ):
            row["fees"] = row.get("commission")

        row.setdefault("asset_class", "CRYPTO")
        row.setdefault("exchange", "BINANCE")
        row.setdefault("market", "SPOT")
        quote_asset = row.get("quote_asset") or row.get("quoteAsset")
        if quote_asset not in (None, ""):
            row["quote_asset"] = str(quote_asset).strip().upper()
            row.setdefault("currency", row["quote_asset"])
        row.setdefault(
            "provider_report_surface",
            "BINANCE_SPOT_ORDER_TRADE_HISTORY",
        )
        row["provider_reference"] = (
            row.get("execution_id")
            or row.get("order_id")
            or row.get("provider_reference")
        )
        row["provider_native_row"] = True

    @staticmethod
    def _prepare_capital_activity_row(
        row: dict[str, Any],
        evidence_type: str,
    ) -> None:
        row["record_type"] = evidence_type
        row["evidence_type"] = evidence_type
        row.setdefault(
            "transaction_id",
            row.get("id")
            or row.get("txId")
            or row.get("txid")
            or row.get("transactionId")
            or row.get("withdrawal_id")
            or row.get("deposit_id"),
        )
        row.setdefault(
            "currency",
            row.get("coin") or row.get("asset"),
        )
        row["timestamp"] = BinanceReportAdapter._normalize_timestamp(
            row.get("timestamp") or row.get("insertTime") or row.get("time")
        )
        row.setdefault("activity_kind", evidence_type)
        row["provider_reference"] = row.get("transaction_id") or row.get("provider_reference")
        row["provider_native_row"] = True

    @staticmethod
    def _prepare_activity_row(row: dict[str, Any]) -> None:
        row["record_type"] = row.get("record_type") or "ACTIVITY"
        row["evidence_type"] = row.get("evidence_type") or "ACTIVITY"
        row.setdefault(
            "activity_kind",
            row.get("activity_type")
            or row.get("transaction_type")
            or row.get("type"),
        )
        row.setdefault(
            "transaction_id",
            row.get("id")
            or row.get("transaction_id")
            or row.get("transactionId"),
        )
        row.setdefault(
            "currency",
            row.get("coin") or row.get("asset") or row.get("currency"),
        )
        row["timestamp"] = BinanceReportAdapter._normalize_timestamp(
            row.get("timestamp")
            or row.get("insertTime")
            or row.get("time")
            or row.get("date")
        )
        row["provider_reference"] = row.get("transaction_id") or row.get("provider_reference")
        row["provider_native_row"] = True

    @staticmethod
    def _prepare_typed_financial_row(
        row: dict[str, Any],
        evidence_type: str,
    ) -> None:
        row["record_type"] = evidence_type
        row["evidence_type"] = evidence_type
        timestamp = BinanceReportAdapter._normalize_timestamp(
            row.get("timestamp")
            or row.get("updateTime")
        )
        if timestamp is not None:
            row["timestamp"] = timestamp
            row.setdefault("observed_at", timestamp)
        row["provider_native_row"] = True

    @staticmethod
    def _inject_reporting_context(
        row: dict[str, Any],
        *,
        artifact=None,
        parsed_metadata: Mapping[str, Any] | None = None,
    ) -> None:
        artifact_metadata = dict(getattr(artifact, "metadata", {}) or {})
        metadata = dict(parsed_metadata or {})

        def first(*keys: str) -> Any:
            for key in keys:
                value = row.get(key)
                if value not in (None, ""):
                    return value
                value = artifact_metadata.get(key)
                if value not in (None, ""):
                    return value
                value = metadata.get(key)
                if value not in (None, ""):
                    return value
            return None

        # Provider identity is a semantic field and must never be replaced by
        # the provider account UID. Artifact.provider_id is authoritative.
        provider_id = (
            getattr(artifact, "provider_id", None)
            or first("provider_id", "provider_platform")
            or "binance"
        )
        provider_name = first("provider_name", "provider") or "Binance"
        environment = first(
            "environment", "account_environment", "account_state"
        )
        source = first("source")
        provenance_level = first("provenance_level")
        provider_report_surface = first("provider_report_surface")

        account_id = (
            getattr(artifact, "provider_account_id", None)
            or first(
                "provider_account_id",
                "account_id",
                "account_number",
                "uid",
                "user_id",
                "login",
            )
        )

        row["provider_id"] = str(provider_id)
        row.setdefault("provider_platform", str(provider_id))
        row.setdefault("provider_name", provider_name)
        row.setdefault("provider", provider_name)

        if account_id not in (None, ""):
            account_id = str(account_id)
            row.setdefault("provider_account_id", account_id)
            row.setdefault("provider_account_key", account_id)
            row.setdefault("account_id", account_id)
            row.setdefault("account_number", account_id)
            row.setdefault("user_id", account_id)

        if environment not in (None, ""):
            normalized_environment = str(environment).strip().lower()
            row.setdefault("environment", normalized_environment)
            row.setdefault("account_environment", normalized_environment)
            row.setdefault("account_state", normalized_environment)

        if source not in (None, ""):
            row.setdefault("source", source)
        if provenance_level not in (None, ""):
            row.setdefault("provenance_level", provenance_level)
        if provider_report_surface not in (None, ""):
            row.setdefault(
                "provider_report_surface",
                provider_report_surface,
            )

    @staticmethod
    def _prepare_account_row(
        row: dict[str, Any],
    ) -> None:
        aliases = {
            "accountType": "account_type",
            "account_type": "account_type",
            "canTrade": "trading_enabled",
            "can_trade": "trading_enabled",
            "canWithdraw": "can_withdraw",
            "can_withdraw": "can_withdraw",
            "canDeposit": "can_deposit",
            "can_deposit": "can_deposit",
            "permissions": "permissions",
            "updateTime": "timestamp",
            "update_time": "timestamp",
            "uid": "user_id",
            "brokered": "brokered",
            "requireSelfTradePrevention": "require_self_trade_prevention",
            "preventSor": "prevent_sor",
            "makerCommission": "maker_commission",
            "takerCommission": "taker_commission",
            "buyerCommission": "buyer_commission",
            "sellerCommission": "seller_commission",
            "commissionRates": "commission_rates",
        }

        for source_key, target_key in aliases.items():
            value = row.get(source_key)
            if value not in (None, ""):
                row.setdefault(target_key, value)

        uid = row.get("user_id") or row.get("uid")
        if uid not in (None, ""):
            uid = str(uid)
            row["user_id"] = uid
            row["provider_account_id"] = str(
                row.get("provider_account_id") or uid
            )
            row["provider_account_key"] = str(
                row.get("provider_account_key")
                or row["provider_account_id"]
            )
            row["account_id"] = str(
                row.get("account_id") or row["provider_account_id"]
            )
            row["account_number"] = str(
                row.get("account_number") or row["provider_account_id"]
            )

        account_type = row.get("account_type")
        if account_type not in (None, ""):
            row.setdefault(
                "trading_mode",
                str(account_type),
            )

        can_trade = row.get("trading_enabled")
        if isinstance(can_trade, bool):
            row.setdefault(
                "read_only",
                not can_trade,
            )
            row.setdefault(
                "can_trade",
                can_trade,
            )

        permissions = row.get("permissions")
        if isinstance(permissions, list):
            row.setdefault(
                "access_rights",
                list(permissions),
            )

        commission_rates = row.get("commission_rates")
        if isinstance(commission_rates, Mapping):
            row["commission_rates"] = dict(
                commission_rates
            )

        timestamp = BinanceReportAdapter._normalize_timestamp(
            row.get("timestamp")
            or row.get("updateTime")
        )
        if timestamp is not None:
            row["timestamp"] = timestamp
            row.setdefault(
                "observed_at",
                timestamp,
            )

        # Binance Spot is multi-asset; do not invent a single account currency.
        if row.get("account_currency") == "":
            row.pop("account_currency", None)

        if "currency" in row and row.get("account_currency") in (None, ""):
            row.pop("currency", None)

        row.setdefault(
            "provider_report_surface",
            "BINANCE_ACCOUNT_INFORMATION",
        )

        # Preserve provider-native account capability fields exactly as
        # supplied. These are useful in ACCOUNT evidence even though they do
        # not belong in the generic broker-name/server vocabulary.
        for field_name in (
            "can_trade",
            "can_withdraw",
            "can_deposit",
            "permissions",
            "access_rights",
            "brokered",
            "require_self_trade_prevention",
            "prevent_sor",
            "maker_commission",
            "taker_commission",
            "buyer_commission",
            "seller_commission",
            "commission_rates",
            "trading_mode",
        ):
            if row.get(field_name) not in (None, ""):
                row.setdefault(
                    "provider_account_fields",
                    {},
                )
                row["provider_account_fields"].setdefault(
                    field_name,
                    row[field_name],
                )

        row.setdefault(
            "account_balance_source",
            "BINANCE_ACCOUNT_INFORMATION",
        )

    @staticmethod
    def _normalize_timestamp(
        value: Any,
    ) -> str | None:
        if value in (None, ""):
            return None

        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None

            try:
                from datetime import datetime, UTC

                parsed = datetime.fromisoformat(
                    text.replace("Z", "+00:00")
                )
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=UTC)
                return parsed.isoformat()
            except ValueError:
                try:
                    value = float(text)
                except ValueError:
                    return text

        if isinstance(value, (int, float)):
            try:
                from datetime import datetime, UTC

                numeric = float(value)
                # Binance provider timestamps are normally epoch milliseconds.
                # Accept epoch seconds as a defensive compatibility path for
                # exported/normalized records. Values below 1e9 are not treated
                # as epoch seconds so compact date integers are not misclassified.
                if abs(numeric) >= 1_000_000_000_000:
                    seconds = numeric / 1000.0
                elif abs(numeric) >= 1_000_000_000:
                    seconds = numeric
                else:
                    return None
                return datetime.fromtimestamp(
                    seconds,
                    tz=UTC,
                ).isoformat()
            except (OverflowError, OSError, ValueError):
                return None

        return None

    @staticmethod
    def _canonicalize_row(row: dict[str, Any]) -> None:
        """Normalize Binance REST/API and provider-export field spellings."""
        aliases = {
            "accountid": "account_id",
            "accountname": "account_name",
            "accounttype": "account_type",
            "cantrade": "can_trade",
            "canwithdraw": "can_withdraw",
            "candeposit": "can_deposit",
            "orderid": "order_id",
            "clientorderid": "client_order_id",
            "orderlistid": "order_list_id",
            "executionid": "execution_id",
            "tradeid": "trade_id",
            "symbol": "symbol",
            "pair": "symbol",
            "price": "price",
            "avgprice": "average_price",
            "averageprice": "average_price",
            "executedaverageprice": "average_price",
            "origqty": "quantity",
            "orderamount": "quantity",
            "executedqty": "executed_quantity",
            "executedorderamount": "executed_quantity",
            "filled": "executed_quantity",
            "quoteqty": "quote_quantity",
            "totalamount": "total_amount",
            "commission": "commission",
            "commissionasset": "commission_asset",
            "side": "side",
            "type": "order_type",
            "ordertype": "order_type",
            "status": "status",
            "orderstatus": "status",
            "timeinforce": "time_in_force",
            "time": "timestamp",
            "datetime": "timestamp",
            "date": "timestamp",
            "updatetime": "updated_at",
            "workingtime": "working_time",
            "userid": "user_id",
            "uid": "user_id",
            "makercommission": "maker_commission",
            "takercommission": "taker_commission",
            "buyercommission": "buyer_commission",
            "sellercommission": "seller_commission",
            "commissionrates": "commission_rates",
            "brokered": "brokered",
            "requireselftradeprevention": "require_self_trade_prevention",
            "prevent_sor": "prevent_sor",
            "permissions": "permissions",
            "asset": "asset",
            "coin": "asset",
            "token": "asset",
            "free": "free",
            "available": "available_balance",
            "availablebalance": "available_balance",
            "freebalance": "free_balance",
            "locked": "locked",
            "lockedbalance": "locked_balance",
            "fundsinorder": "funds_in_order",
            "balance": "balance",
            "totalbalance": "total_balance",
            "walletbalance": "wallet_balance",
            "transactionid": "transaction_id",
            "txid": "transaction_id",
            "depositid": "deposit_id",
            "withdrawalid": "withdrawal_id",
            "inserttime": "insert_time",
            "isbuyer": "is_buyer",
            "ismaker": "is_maker",
            "isbestmatch": "is_best_match",
            "isallocator": "is_allocator",
            "marginlevel": "margin_level",
            "totalnetassetofbtc": "total_net_asset_of_btc",
            "totalassetofbtc": "total_asset_of_btc",
            "totalliabilityofbtc": "total_liability_of_btc",
            "unrealizedpnl": "unrealized_pnl",
            "unrealizedprofit": "unrealized_profit",
        }

        pairs: list[tuple[str, str]] = []
        for raw_key in tuple(row.keys()):
            normalized = re.sub(
                r"([a-z0-9])([A-Z])",
                r"\1_\2",
                str(raw_key).strip(),
            )
            normalized = re.sub(
                r"[^a-zA-Z0-9]+",
                "_",
                normalized,
            ).strip("_").lower()
            canonical = aliases.get(normalized, normalized)
            pairs.append((str(raw_key), canonical))

        for raw_key, canonical in pairs:
            if canonical and canonical not in row:
                row[canonical] = row[raw_key]

        row.setdefault("provider_native_row", True)

    @classmethod
    def _account_balance_rows(
        cls,
        account_row: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        Emit BALANCE evidence only for actual non-zero holdings.

        Binance's account response can contain a large `balances` array of
        zero-valued assets. The complete array stays inside ACCOUNT evidence;
        only actual holdings become separate BALANCE evidence rows.
        """
        balances = account_row.get("balances")

        if not isinstance(balances, list):
            return []

        rows: list[dict[str, Any]] = []
        timestamp = cls._normalize_timestamp(
            account_row.get("timestamp")
        )
        account_id = (
            account_row.get("provider_account_id")
            or account_row.get("account_id")
        )

        for balance in balances:
            if not isinstance(balance, Mapping):
                continue

            asset = balance.get("asset")
            free = balance.get("free")
            locked = balance.get("locked")
            total = cls._safe_balance_total(
                free,
                locked,
            )

            # Suppress only an explicitly numeric zero holding.
            if total is not None and total == 0.0:
                continue

            if (
                asset in (None, "")
                and free in (None, "")
                and locked in (None, "")
            ):
                continue

            row = {
                "record_type": "BALANCE",
                "evidence_type": "BALANCE",
                "asset": asset,
                # Binance Spot is denominated per asset.
                "currency": asset,
                "free": free,
                "locked": locked,
                "balance": total,
                "cash": free,
                "available_cash": free,
                "funds_in_order": locked,
                "balance_asset": asset,
                "account_id": account_id,
                "provider_account_id": account_id,
                "provider_account_key": account_id,
                "account_number": account_id,
                "user_id": account_row.get("user_id"),
                "provider_id": account_row.get(
                    "provider_id",
                    "binance",
                ),
                "provider_platform": account_row.get(
                    "provider_platform",
                    "binance",
                ),
                "provider_name": account_row.get(
                    "provider_name",
                    "Binance",
                ),
                "provider": account_row.get(
                    "provider",
                    "Binance",
                ),
                "environment": account_row.get(
                    "environment"
                ),
                "account_environment": account_row.get(
                    "account_environment"
                ),
                "account_state": account_row.get(
                    "account_state"
                ),
                "timestamp": timestamp,
                "observed_at": timestamp,
                "source": account_row.get(
                    "source",
                    "BINANCE_ACCOUNT_INFORMATION",
                ),
                "provenance_level": account_row.get(
                    "provenance_level",
                    "PROVIDER_NATIVE_AUTHENTICATED",
                ),
                "provider_native_row": True,
                "provider_snapshot": dict(balance),
                "balance_snapshot_scope": "ACCOUNT_ASSET",
            }

            rows.append(row)

        return rows

    @staticmethod
    def _snapshot_rows(
        snapshot_row: dict[str, Any],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        data = snapshot_row.get("data")

        if isinstance(data, Mapping):
            data_mapping = dict(data)
        else:
            data_mapping = snapshot_row

        balances = data_mapping.get("balances")
        if isinstance(balances, list):
            # A Daily Account Snapshot is one account-level snapshot. Do not
            # turn every asset entry into a separate canonical BALANCE
            # evidence object. Preserve the complete native asset array in the
            # provider snapshot instead.
            nonempty_balances = [
                dict(balance)
                for balance in balances
                if isinstance(balance, Mapping)
                and not (
                    BinanceReportAdapter._numeric_total(
                        balance.get("free"),
                        balance.get("locked"),
                    )
                    == 0.0
                )
            ]

            balance_row = {
                "record_type": "BALANCE",
                "evidence_type": "BALANCE",
                "provider_native_row": True,
                "provider_snapshot": dict(snapshot_row),
                "asset_balances": [dict(balance) for balance in balances if isinstance(balance, Mapping)],
                "nonzero_asset_balances": nonempty_balances,
                "balance_asset_count": len(balances),
                "nonzero_balance_asset_count": len(nonempty_balances),
                "snapshot_update_time": snapshot_row.get("updateTime"),
                "balance_currency": "BTC"
                if any(
                    data_mapping.get(name) not in (None, "")
                    for name in (
                        "totalAssetOfBtc",
                        "totalNetAssetOfBtc",
                    )
                )
                else None,
                "balance": data_mapping.get("totalNetAssetOfBtc"),
                "currency": "BTC",
                "timestamp": BinanceReportAdapter._normalize_timestamp(
                    snapshot_row.get("updateTime")
                ),
                "observed_at": BinanceReportAdapter._normalize_timestamp(
                    snapshot_row.get("updateTime")
                ),
            }

            # Only register the snapshot BALANCE if Binance actually supplied
            # a balance aggregate or at least one non-empty asset balance.
            if (
                balance_row["balance"] not in (None, "")
                or nonempty_balances
            ):
                rows.append(balance_row)

        positions = data_mapping.get("position")
        if isinstance(positions, list):
            for position in positions:
                if not isinstance(position, Mapping):
                    continue
                row = dict(position)
                row.update(
                    {
                        "record_type": "POSITION",
                        "evidence_type": "POSITION",
                        "provider_native_row": True,
                        "provider_snapshot": dict(snapshot_row),
                        "snapshot_update_time": snapshot_row.get("updateTime"),
                    }
                )
                rows.append(row)

        # Only expose provider-native aggregate fields whose semantics are
        # explicit in Binance's snapshot response.
        margin_level = data_mapping.get("marginLevel")
        total_net_asset = data_mapping.get("totalNetAssetOfBtc")
        total_asset = data_mapping.get("totalAssetOfBtc")
        liability = data_mapping.get("totalLiabilityOfBtc")

        if any(
            value not in (None, "")
            for value in (
                margin_level,
                total_net_asset,
                total_asset,
                liability,
            )
        ):
            margin = {
                "record_type": "MARGIN",
                "evidence_type": "MARGIN",
                "margin_level": margin_level,
                "total_net_asset_of_btc": total_net_asset,
                "total_asset_of_btc": total_asset,
                "total_liability_of_btc": liability,
                "provider_native_row": True,
                "provider_snapshot": dict(snapshot_row),
                "snapshot_update_time": snapshot_row.get("updateTime"),
            }
            rows.append(margin)

        return rows

    @staticmethod
    def _numeric_total(
        free: Any,
        locked: Any,
    ) -> float | None:
        if free in (None, "") or locked in (None, ""):
            return None
        try:
            return float(free) + float(locked)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _safe_balance_total(
        free: Any,
        locked: Any,
    ) -> Any:
        if free in (None, "") or locked in (None, ""):
            return None

        try:
            return float(free) + float(locked)
        except (TypeError, ValueError):
            return None
