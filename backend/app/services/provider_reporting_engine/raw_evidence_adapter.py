from __future__ import annotations

import hashlib
import re
import json
from datetime import date, datetime, timezone
from dataclasses import fields, is_dataclass
from typing import Any

from .models import CanonicalEvidencePackage


class ReportingRawEvidenceAdapter:
    """
    Reporting -> UEA transport boundary.

    No registry persistence is performed here.

    The adapter preserves the distinction between:
      - immutable provider/report artifact hash
      - per-evidence semantic fingerprint used by the Evidence Registry

    It also promotes provider-native identifiers and semantic event timing into
    the typed RawEvidence contract so the existing UEA validation gate can
    enforce its normal requirements without special-casing Provider Reporting.
    """

    def build(self, package: CanonicalEvidencePackage):
        from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
            EvidenceStatus,
            EvidenceType,
            InstrumentInformation,
            ProviderIdentifiers,
            RawEvidence,
            TradingInformation,
            EvidenceTiming,
        )
        from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
            raw_metadata_builder,
        )

        account_id = (
            package.evidence[0].provider_account_id
            if package.evidence and package.evidence[0].provider_account_id
            else package.metadata.get("account_id")
            or package.metadata.get("provider_account_id")
            or "unknown"
        )

        context_row: dict[str, Any] = {}
        if package.evidence:
            # Merge report-level context from every row that explicitly exposes it.
            # Sparse Sierra rows must not erase or prevent propagation of server
            # and account context merely because that row has no currency field.
            context_keys = {
                "currency", "account_currency", "broker", "broker_company",
                "broker_server", "server_name", "leverage", "max_leverage",
                "account_type", "margin_mode", "margin_calculation_type",
                "account_state", "environment", "source", "provenance_level",
                "account_name", "account_number", "trader_login",
            }
            for candidate in package.evidence:
                candidate_row = dict(candidate.normalized or {})
                for key in context_keys:
                    value = candidate_row.get(key)
                    if value not in (None, "") and context_row.get(key) in (None, ""):
                        context_row[key] = value

        effective_provider_id = str(
            package.metadata.get("adapter_provider")
            or package.provider_id
            or package.metadata.get("provider_platform")
            or ""
        ).strip()
        if not effective_provider_id:
            effective_provider_id = str(package.provider_id or "").strip()

        if str(effective_provider_id).lower() == "binance":
            report_level_account_currency = (
                package.metadata.get("account_currency")
                or context_row.get("account_currency")
            )
        else:
            report_level_account_currency = (
                package.metadata.get("account_currency")
                or package.metadata.get("currency")
                or context_row.get("account_currency")
                or context_row.get("currency")
            )

        base_metadata = raw_metadata_builder.build_defaults(
            provider_name=package.metadata.get(
                "provider_name",
                package.provider_id,
            ),
            provider_platform=package.metadata.get(
                "provider_platform",
                package.provider_id,
            ),
            provider_version=package.metadata.get(
                "provider_version",
                "1.0.0",
            ),
            broker_company=package.metadata.get("broker_company") or context_row.get("broker_company") or context_row.get("broker"),
            broker_server=package.metadata.get("broker_server") or context_row.get("broker_server") or context_row.get("server_name"),
            broker_account_id=account_id or context_row.get("account_number") or context_row.get("trader_login") or "unknown",
            broker_account_name=package.metadata.get("broker_account_name") or context_row.get("account_name"),
            broker_account_type=package.metadata.get("broker_account_type") or context_row.get("account_type"),
            account_state=package.metadata.get("account_state") or context_row.get("account_state") or context_row.get("environment") or "UNKNOWN",
            account_currency=report_level_account_currency,
            leverage=package.metadata.get("leverage") or context_row.get("leverage"),
            desktop_engine_version=None,
            payload={
                "workspace_id": package.workspace_id,
                "connection_id": package.connection_id,
                "artifact_id": package.artifact_id,
                "report_id": package.report_id,
                "evidence_count": len(package.evidence),
            },
            workspace_id=package.workspace_id,
            provider_id=effective_provider_id,
            synchronization_method=(
                f"provider_reporting:{package.acquisition_method.value}"
            ),
            additional_metadata={
                "source_engine": "PROVIDER_REPORTING_ENGINE",
                "reporting_connection_id": package.metadata.get("reporting_connection_id"),
                "provider_connection_id": package.connection_id,
                "reporting_artifact_id": package.artifact_id,
                "reporting_report_id": package.report_id,
                "adapter_provider": effective_provider_id,
                "evidence_class": package.metadata.get(
                    "evidence_class",
                    "PROVIDER_SOURCE",
                ),
                "source_authority": package.metadata.get(
                    "source_authority",
                ),
                "source": package.metadata.get("source") or context_row.get("source"),
                "provenance_level": package.metadata.get("provenance_level") or context_row.get("provenance_level"),
                "currency": package.metadata.get("currency") or context_row.get("currency"),
                "account_currency": package.metadata.get("account_currency") or context_row.get("account_currency") or context_row.get("currency"),
                "environment": package.metadata.get("environment") or package.metadata.get("account_environment") or context_row.get("environment"),
                "account_environment": package.metadata.get("account_environment") or package.metadata.get("environment") or context_row.get("account_environment"),
                "account_state": package.metadata.get("account_state") or context_row.get("account_state") or package.metadata.get("environment") or context_row.get("environment"),
                "margin_mode": package.metadata.get("margin_mode") or context_row.get("margin_mode") or context_row.get("margin_calculation_type"),
                "max_leverage": package.metadata.get("max_leverage") or context_row.get("max_leverage"),
                "source_artifact_hash": package.metadata.get(
                    "source_artifact_hash",
                ),
                "provider_reporting_artifact_lineage": package.metadata.get(
                    "provider_reporting_artifact_lineage",
                ),
            },
        )

        type_map = {
            "TRADE": EvidenceType.TRADE,
            "ORDER": EvidenceType.ORDER,
            "POSITION": EvidenceType.POSITION,
            "EXECUTION": EvidenceType.EXECUTION,
            "DEAL": EvidenceType.DEAL,
            "ACCOUNT": EvidenceType.ACCOUNT,
            "BALANCE": EvidenceType.BALANCE,
            "EQUITY": EvidenceType.EQUITY,
            "MARGIN": EvidenceType.MARGIN,
            "DEPOSIT": EvidenceType.DEPOSIT,
            "WITHDRAWAL": EvidenceType.WITHDRAWAL,
            "BUYING_POWER": EvidenceType.BUYING_POWER,
            "COLLATERAL": EvidenceType.COLLATERAL,
            "SYMBOL": EvidenceType.SYMBOL,
            "INSTRUMENT": EvidenceType.INSTRUMENT,
            "PRICE": EvidenceType.PRICE,
            "QUOTE": EvidenceType.QUOTE,
            "MARKET_DATA": EvidenceType.MARKET_DATA,
            "HISTORY": EvidenceType.HISTORY,
            "ACTIVITY": EvidenceType.ACTIVITY,
            "CASH_FUNDING_TRANSACTION": EvidenceType.CASH_FUNDING_TRANSACTION,
            "FEE_COMMISSION": EvidenceType.FEE_COMMISSION,
            "DIVIDEND_INCOME": EvidenceType.DIVIDEND_INCOME,
            "CORPORATE_ACTION": EvidenceType.CORPORATE_ACTION,
            "ADJUSTMENT": EvidenceType.ADJUSTMENT,
            "PROVIDER_SOURCE_RECORD": EvidenceType.PROVIDER_SOURCE_RECORD,
            "GATEWAY": EvidenceType.GATEWAY,
            "SESSION": EvidenceType.SESSION,
            "AUTHENTICATION": EvidenceType.AUTHENTICATION,
            "ENDPOINT": EvidenceType.ENDPOINT,
            "CONNECTION": EvidenceType.CONNECTION,
            "CUSTOM": EvidenceType.CUSTOM,
        }

        raw: list[RawEvidence] = []
        provider_source_context_id = (
            package.metadata.get("provider_source_context_id")
            if isinstance(package.metadata, dict)
            else None
        )

        for item in package.evidence:
            # Provider-specific source fields are retained as the authoritative
            # fallback when normalization omitted a provider-native field.
            source_record = dict(getattr(item, "source_record", {}) or {})
            normalized_row = dict(item.normalized or {})
            row = {**source_record, **normalized_row}
            evidence_type_name = str(item.evidence_type).upper()

            # IBKR Activity Flex Trade records do not contain canonical lifecycle
            # entry/exit execution prices or a status field. Prevent upstream
            # generic inference from turning tradePrice/closePrice/account_state
            # into those unrelated semantics. The provider-native values remain
            # preserved below (trade_price, close_price, open_close_indicator).
            if (
                evidence_type_name == "TRADE"
                and str(row.get("provider_xml_tag") or "").strip().lower() == "trade"
                and str(item.provider_id).strip().lower() == "interactive_brokers"
            ):
                for unsafe_key in (
                    "entry_price",
                    "exit_price",
                    "average_entry_price",
                    "average_exit_price",
                    "status",
                    "account_state",
                ):
                    row.pop(unsafe_key, None)
            # Normalize provider/reporting UI semantics before constructing
            # provider identifiers, timestamps, fingerprints, metadata,
            # custom_fields, and raw_payload. Otherwise derived Sierra POSITION
            # fields can exist only in the late raw payload projection while the
            # canonical metadata/hash still represent the pre-normalized row.
            if evidence_type_name == "EXECUTION":
                if row.get("market_position") is None and row.get("position_quantity") is not None:
                    row["market_position"] = row.get("position_quantity")
                if row.get("entry_exit_classification") is None and row.get("open_close") not in (None, ""):
                    row["entry_exit_classification"] = row.get("open_close")
                if row.get("execution_price") is None and row.get("fill_price") is not None:
                    row["execution_price"] = row.get("fill_price")
            elif evidence_type_name == "POSITION":
                signed = _number(
                    row.get("position_quantity")
                    if row.get("position_quantity") not in (None, "")
                    else row.get("source_position_quantity")
                )
                if signed is not None:
                    row["position_quantity"] = signed
                    row["position_quantity_signed"] = signed
                    row["market_position"] = signed
                    row["quantity"] = abs(signed)
                    row["side"] = "Buy" if signed > 0 else ("Sell" if signed < 0 else "Flat")
                    row["direction"] = "Long" if signed > 0 else ("Short" if signed < 0 else "Flat")
                    row["position_status"] = "Open" if signed != 0 else "Flat"
                    row["status"] = row["position_status"]
            elif evidence_type_name == "TRADE":
                row.setdefault("quantity", row.get("trade_quantity"))
                row.setdefault("volume", row.get("trade_quantity"))
                row.setdefault("side", row.get("trade_type"))
                if row.get("status") is None and row.get("trade_status") is not None:
                    row["status"] = row.get("trade_status")

            # Sierra Chart Trade Activity POSITION rows are provider state/event
            # observations. The selected Sierra POSITION report surface does not
            # provide a true position lifecycle open/close timestamp. Any
            # opened_at/open_time/closed_at/close_time values reaching this shared
            # transport boundary are therefore unsafe for Sierra POSITION evidence
            # and must not be promoted into canonical lifecycle timing.
            #
            # Keep the provider-native observation timestamp via modified_at below.
            # This is intentionally scoped to Sierra Chart so other providers that
            # legitimately expose POSITION lifecycle timestamps are unaffected.
            provider_platform = str(
                package.metadata.get("provider_platform")
                or package.provider_id
                or ""
            ).strip().lower()
            if evidence_type_name == "POSITION" and provider_platform == "sierra_chart":
                for timing_key in (
                    "opened_at",
                    "open_time",
                    "open_date",
                    "closed_at",
                    "close_time",
                    "close_date",
                ):
                    row.pop(timing_key, None)

            evidence_type = type_map.get(
                evidence_type_name,
                EvidenceType.CUSTOM,
            )

            provider_ids = _build_provider_identifiers(
                row=row,
                evidence_type=evidence_type_name,
                account_id=account_id,
            )
            semantic_timestamp = _extract_timestamp(
                row,
                preferred_keys=_preferred_timestamp_keys(evidence_type_name),
            )
            artifact_timestamp = getattr(item, "source_timestamp", None)
            if artifact_timestamp is not None:
                artifact_timestamp = _as_datetime(artifact_timestamp)

            report_timestamp = _as_datetime(
                row.get("report_generated_at")
                or row.get("report_when_generated")
                or row.get("when_generated")
                or package.metadata.get("report_generated_at")
                or package.metadata.get("report_when_generated")
            )

            # Provider-derived report surfaces are point-in-time observations when
            # Sierra supplies an explicit report-generation/observation timestamp.
            # Promote that provider timestamp into the row so CUSTOM evidence can
            # retain it through the typed transport boundary and Explorer.
            if evidence_type_name == "CUSTOM" and report_timestamp is not None:
                report_timestamp_value = report_timestamp.isoformat()
                row.setdefault("report_generated_at", report_timestamp_value)
                row.setdefault("timestamp", report_timestamp_value)

            # IBKR Activity Flex performance/equity rows are report-level snapshots.
            # The report's FlexStatement ``whenGenerated`` is the authoritative
            # observation timestamp. A generic normalized/artifact timestamp may
            # represent acquisition or synchronization time and must not override
            # the provider observation time.
            if evidence_type_name == "EQUITY" and report_timestamp is not None:
                observed_at = report_timestamp
            else:
                observed_at = semantic_timestamp or artifact_timestamp or report_timestamp

            # They do not carry a dedicated per-row event timestamp, so the
            # provider-generated FlexStatement ``whenGenerated`` value is the
            # authoritative observation time for the Equity snapshot. Preserve it
            # explicitly in the row as well as the typed timing surface so the
            # Evidence Explorer can render the same provider timestamp even when
            # the canonical timing projection is flattened.
            if evidence_type_name == "EQUITY" and report_timestamp is not None:
                report_timestamp_value = report_timestamp.isoformat()
                row.setdefault("timestamp", report_timestamp_value)
                row.setdefault("performance_timestamp", report_timestamp_value)
                row.setdefault("equity_snapshot_timestamp", report_timestamp_value)

            timing = _build_timing(
                evidence_type=evidence_type_name,
                timestamp=observed_at,
                row=row,
                provider_platform=provider_platform,
            )

            provider_reference = _provider_reference_for(
                evidence_type=evidence_type_name,
                row=row,
                identifiers=provider_ids,
                account_id=account_id,
            )

            # The artifact hash identifies the immutable provider/report source.
            # The evidence hash is a separate per-record semantic fingerprint.
            evidence_hash = _evidence_fingerprint(
                workspace_id=package.workspace_id,
                provider_id=effective_provider_id or item.provider_id,
                provider_account_id=item.provider_account_id or account_id,
                report_id=item.report_id,
                evidence_type=evidence_type_name,
                source_record=getattr(item, "source_record", {}) or {},
                normalized=row,
                provider_identifiers=provider_ids,
                semantic_timestamp=observed_at,
            )

            metadata = _clone_metadata(base_metadata)

            # Sparse provider-report rows may omit the server. The resolved
            # report-level provider server remains authoritative and is copied
            # onto the row before custom_fields/raw_payload are constructed.
            base_broker_server = getattr(metadata, "broker_server", None)
            if base_broker_server not in (None, ""):
                if row.get("broker_server") in (None, ""):
                    row["broker_server"] = base_broker_server
                if row.get("server_name") in (None, ""):
                    row["server_name"] = base_broker_server

            _set_if_present(
                metadata,
                "provider_reference",
                provider_reference,
            )
            _set_if_present(
                metadata,
                "native_identifier",
                provider_reference,
            )

            row_source = row.get("source") or package.metadata.get("source") or context_row.get("source")
            row_provenance = row.get("provenance_level") or package.metadata.get("provenance_level") or context_row.get("provenance_level")
            if str(effective_provider_id).lower() == "binance":
                if evidence_type_name == "ACCOUNT":
                    # Binance Spot is a multi-asset account. An ACCOUNT row has
                    # no authoritative single currency; never inherit one from
                    # a BALANCE/TRADE/ORDER row in the same package.
                    row_currency = (
                        row.get("account_currency")
                        or package.metadata.get("account_currency")
                    )
                else:
                    # Transaction/state rows must use their own provider-native
                    # currency. Do not leak the first balance asset into ORDER,
                    # TRADE, EXECUTION or capability evidence.
                    row_currency = (
                        row.get("currency")
                        or row.get("account_currency")
                    )
            else:
                row_currency = (
                    row.get("currency")
                    or row.get("account_currency")
                    or package.metadata.get("account_currency")
                    or package.metadata.get("currency")
                    or context_row.get("account_currency")
                    or context_row.get("currency")
                )
            if evidence_type_name == "POSITION":
                row_status = (
                    row.get("position_status")
                    or row.get("status")
                    or row.get("order_status")
                )
            elif evidence_type_name == "ORDER":
                row_status = (
                    row.get("order_status")
                    or row.get("status")
                )
            elif evidence_type_name in {"EXECUTION", "DEAL"}:
                row_status = (
                    row.get("deal_status")
                    or row.get("status")
                    or row.get("order_status")
                )
            else:
                row_status = (
                    row.get("status")
                    or row.get("order_status")
                    or row.get("deal_status")
                    or row.get("position_status")
                )
            _set_if_present(metadata, "source", row_source)
            _set_if_present(metadata, "provenance_level", row_provenance)
            _set_if_present(metadata, "status", row_status)
            _set_metadata_value(metadata, "source", row_source) if row_source else None
            _set_metadata_value(metadata, "provenance_level", row_provenance) if row_provenance else None
            _set_metadata_value(metadata, "status", row_status) if row_status else None

            if row_currency not in (None, ""):
                _set_metadata_value(metadata, "currency", row_currency)
                _set_metadata_value(metadata, "account_currency", row_currency)
                account_obj = getattr(metadata, "account", None)
                if account_obj is not None:
                    for attr in ("account_currency", "currency"):
                        if hasattr(account_obj, attr):
                            try:
                                setattr(account_obj, attr, str(row_currency))
                            except (AttributeError, TypeError):
                                pass

            deal_type_value = row.get("deal_type")
            if deal_type_value not in (None, ""):
                _set_metadata_value(metadata, "deal_type", deal_type_value)

            provider_obj = getattr(metadata, "provider", None)
            broker_server = row.get("broker_server") or row.get("server_name")
            if provider_obj is not None and broker_server not in (None, "") and hasattr(provider_obj, "broker_server"):
                try:
                    setattr(provider_obj, "broker_server", str(broker_server))
                except (AttributeError, TypeError):
                    pass

            # Expose the typed provider identifiers under the generic metadata
            # names already accepted by the UEA canonical semantic gate. This is
            # intentionally provider-neutral: adapters populate ProviderIdentifiers,
            # while this shared transport boundary publishes them consistently.
            for identifier_name in (
                "order_id",
                "deal_id",
                "position_id",
                "execution_id",
                "trade_id",
                "ticket_id",
                "external_id",
            ):
                identifier_value = getattr(
                    provider_ids,
                    identifier_name,
                    None,
                )
                _set_if_present(
                    metadata,
                    identifier_name,
                    identifier_value,
                )

            # UEA's relationship validator also recognizes these legacy/generic
            # aliases. Keeping them populated avoids provenance loss when an
            # evidence type is promoted (for example DEAL -> TRADE/EXECUTION).
            _set_if_present(metadata, "broker_ticket", provider_ids.ticket_id)
            _set_if_present(metadata, "broker_position_id", provider_ids.position_id)
            _set_if_present(metadata, "broker_trade_id", provider_ids.trade_id)
            _set_if_present(metadata, "provider_trade_id", provider_ids.trade_id)
            _set_if_present(metadata, "trade_id", provider_ids.trade_id)
            _set_if_present(metadata, "trade_reference", row.get("trade_reference"))
            if evidence_type_name == "TRADE" and row.get("trade_id") not in (None, ""):
                _set_if_present(metadata, "provider_trade_id", row.get("trade_id"))

            # Provider Reporting rows can legitimately carry canonical financial
            # semantics that do not exist as dedicated fields on the compact
            # RawEvidence dataclass (for example deposits/withdrawals and the
            # report-level realized P&L). Preserve those semantics in
            # custom_fields so the shared UEA canonicalizer can surface them on
            # CanonicalEvidence.metadata without introducing provider-specific
            # logic into the transport model.
            reporting_surface_fields = (
                "account_number",
                "account_name",
                "account_id",
                "provider_account_id",
                "provider_account_key",
                "environment",
                "account_state",
                "margin_mode",
                "hedging_enabled",
                "netting_enabled",
                "currency",
                "account_currency",
                "leverage",
                "broker_company",
                "broker_server",
                "server_name",
                "cash",
                "available_cash",
                "balance",
                "cash",
                "cash_balance",
                "starting_cash",
                "ending_cash",
                "ending_settled_cash",
                "cash_long",
                "cash_short",
                "balance_source_field",
                "balance_period_start",
                "equity",
                "unrealized_pnl",
                "realized_pnl",
                "realized_profit",
                "profit",
                "net_pnl",
                "deposits",
                "withdrawals",
                "deposit_count",
                "withdrawal_count",
                "used_margin",
                "free_margin",
                "margin_level",
                "initial_margin",
                "intraday_margin",
                "position_margin",
                "excess_initial_margin",
                "excess_maintenance_margin",
                "margin_initial",
                "maintenance_margin",
                "maintenance_margin",
                "margin_maintenance",
                "buying_power",
                "available_margin",
                "available_equity",
                "amount",
                "activity_kind",
                "transaction_time",
                "source_deal_id",
                "provider_reference",
                "native_identifier",
                "source_record_type",
                "source_collection",
                "reported_aggregate",
                "amount_source_field",
                # Sierra-specific reporting fields preserved verbatim so the
                # canonicalizer and Evidence Explorer can surface them.
                "closed_trade_profit_loss",
                "trade_fee",
                "trade_fee_currency",
                "fee_amount",
                "balance_delta",
                "balance_delta_source",
                "adjustment_amount",
                "server_name",
                "broker_server",
                "username",
                "source_username",
                "dtc_client_id",
                "symbol",
                "market_position",
                "direction",
                "position_status",
                "position_id",
                "position_source_internal_order_id",
                "order_id",
                "execution_id",
                "deal_id",
                "trade_id",
                "provider_trade_id",
                "ticket_id",
                "external_id",
                "average_entry_price",
                "average_exit_price",
                "average_entry_price_source",
                "average_exit_price_source",
                "remaining_quantity_source",
                "source_position_quantity",
                "bid_price",
                "ask_price",
                "last_market_price",
                "requested_price",
                # IBKR Activity/Flex native trade and report fields
                "trade_id",
                "broker_trade_id",
                "provider_trade_id",
                "trade_reference",
                "trade_price",
                "trade_money",
                "proceeds",
                "net_cash",
                "fifo_pnl_realized",
                "mtm_pnl",
                "total_realized_pnl",
                "unrealized_profit",
                "unrealized_loss",
                "close_price",
                "open_close_indicator",
                "commission_currency",
                "taxes",
                "cost",
                "conid",
                "security_id",
                "security_id_type",
                "isin",
                "figi",
                "exchange",
                "listing_exchange",
                "exchange_order_id",
                "transaction_type",
                "report_date",
                "trade_date",
                "trade_time",
                "order_time",
                "account_type",
                "date_opened",
                "date_funded",
                "asset_class",
                "market",
                "net_liquidation_value",
                "equity_with_loan_value",
                "total_equity",
                "performance_timestamp",
                # Order semantics
                "client_order_id",
                "parent_order_id",
                "order_type",
                "order_type_code",
                "order_status",
                "order_status_code",
                "time_in_force",
                "time_in_force_code",
                "quantity",
                "filled_quantity",
                "remaining_quantity",
                "average_fill_price",
                "execution_price",
                "limit_price",
                "stop_price",
                "stop_loss",
                "take_profit",
                "relative_stop_loss",
                "relative_take_profit",
                "base_slippage_price",
                "slippage_in_points",
                "closing_order",
                "is_stop_out",
                "trailing_stop_loss",
                "stop_trigger_method",
                "expiration_timestamp",
                "created_at",
                "updated_at",
                "label",
                "comment",
                "measurement_units",
                # Deal / execution semantics
                "deal_type",
                "deal_type_code",
                "deal_status",
                "deal_status_code",
                "price",
                "deal_time",
                "execution_time",
                "entry_execution_id",
                "exit_execution_id",
                "entry_deal_id",
                "exit_deal_id",
                "entry_order_id",
                "exit_order_id",
                "entry_exit_classification",
                "market_position",
                "position_quantity",
                "position_quantity_signed",
                "trade_duration",
                "open_avg_price",
                "last_price_used",
                "runup_daily",
                "drawdown_daily",
                "daily_net_pnl",
                "first_fill",
                "last_fill",
                "trade_status",
                "trade_identifier_source",
                "trade_identifier_native",
                "account_currency",
                "asset",
                "balance_asset",
                "free",
                "locked",
                "funds_in_order",
                "available_balance",
                "free_balance",
                "wallet_balance",
                "symbol",
                "chart",
                "period",
                "metric_name",
                "all_trades",
                "long_trades",
                "short_trades",
                "daily_trades",
                "stat_all_trades_value",
                "stat_long_trades_value",
                "stat_short_trades_value",
                "stat_daily_trades_value",
                "quantity",
                "trade_quantity",
                "maximum_open_quantity",
                "maximum_closed_quantity",
                "flat_to_flat_profit_loss",
                "flat_to_flat_max_open_profit",
                "flat_to_flat_max_open_loss",
                "maximum_open_profit",
                "maximum_open_loss",
                "entry_efficiency",
                "exit_efficiency",
                "total_efficiency",
                "expectancy",
                "number_of_open_trades",
                "open_trades_open_quantity",
                "largest_trade_quantity",
                "largest_flat_to_flat_trade_quantity",
                "maximum_open_position_quantity",
                "avg_quantity_flat_to_flat_losing_trade",
                "daily_pnl",
                "open_pnl",
                "closed_pnl",
                "total_profit",
                "total_loss",
                "num_trades",
                "percent_profitable",
                "flat_to_flat_percent_profitable",
                "total_quantity_filled",
                "total_flat_to_flat_trades",
                "order_fills_start_datetime",
                "current_price",
                "open_price",
                "average_price",
                "position_status",
                "trade_date",
                "trade_time",
                "trade_datetime",
                "create_time",
                "close_position_detail",
                "margin_rate",
                "base_to_usd_conversion_rate",
                "pnl_conversion_fee",
                # Position semantics
                "position_status",
                "open_price",
                "average_price",
                "current_price",
                "market_value",
                "exposure",
                "signed_exposure",
                "current_price_source",
                "market_value_source",
                "exposure_source",
                "gross_pnl",
                "margin_used",
                "swap",
                "close_time",
                "opened_at",
                "modified_at",
                # Account / infrastructure semantics
                "trading_enabled",
                "read_only",
                "investor_mode",
                "user_id",
                "broker",
                "broker_id",
                "leverage",
                "max_leverage",
                "hedging_enabled",
                "netting_enabled",
                "account_type",
                "account_type_code",
                "access_rights",
                "access_rights_code",
                "can_trade",
                "can_withdraw",
                "can_deposit",
                "permissions",
                "brokered",
                "require_self_trade_prevention",
                "prevent_sor",
                "maker_commission",
                "taker_commission",
                "buyer_commission",
                "seller_commission",
                "commission_rates",
                "deposit_asset_id",
                "currency_display_name",
                "is_live",
                "is_limited_risk",
                "limited_risk_margin_calculation_strategy",
                "is_swap_free",
                "french_risk",
                "manager_bonus",
                "ib_bonus",
                "non_withdrawable_bonus",
                "registration_timestamp",
                "fair_stop_out",
                "stop_out_strategy",
                # Funding transaction semantics
                "operation_type",
                "balance_history_id",
                "delta",
                "balance_after",
                "equity_after",
                "external_note",
                "cash_effect",
                "transaction_id",
                "occurred_at",
                "report_generated_at",
                "when_generated",
                "record_type",
                "section",
                "provider_xml_tag",
                "description",
                "transaction_id",
                "provider_trade_id",
                "broker_trade_id",
                "trade_reference",
                "quote_quantity",
                "trade_quantity",
                "trade_time",
                "execution_time",
                "executed_at",
                "role",
                "commission_asset",
                "is_buyer",
                "is_maker",
                "fees",
                "provider_report_surface",
                "provider_execution_source",
                "report_generated_at",
                "report_when_generated",
                "timestamp",
                "daily_date",
                "symbol_scope",
                "account_scope",
                "currency_display",
                "statistics_groups",
                "row_role",
                "trade_price",
                "trade_money",
                "close_price",
                "open_close_indicator",
                "listing_exchange",
                "exchange_order_id",
                "asset_class",
                "market",
                "security_id",
                "security_id_type",
                "conid",
                "timestamp",
            )
            reporting_custom_fields: dict[str, Any] = {}
            for field_name in reporting_surface_fields:
                value = row.get(field_name)
                if value not in (None, ""):
                    reporting_custom_fields[field_name] = _json_safe(value)

            # CUSTOM/provider-derived report rows are schema-bearing evidence.
            # Preserve the complete normalized provider row in custom_fields so
            # provider metrics are not silently discarded merely because a new
            # report column was not added to this shared allowlist.
            #
            # The explicit allowlist above remains the compatibility projection
            # used by other evidence types. CUSTOM rows are intentionally
            # lossless because their provider-specific fields are the evidence.
            if evidence_type_name == "CUSTOM":
                for field_name, value in row.items():
                    if value in (None, ""):
                        continue
                    reporting_custom_fields.setdefault(
                        field_name,
                        _json_safe(value),
                    )

            # Make the provider/reference envelope explicit for account-activity
            # evidence. This is important for durable DEPOSIT/WITHDRAWAL registry
            # registration and remains provider-neutral.
            if provider_reference not in (None, ""):
                reporting_custom_fields.setdefault(
                    "provider_reference",
                    provider_reference,
                )
                reporting_custom_fields.setdefault(
                    "native_identifier",
                    provider_reference,
                )

            _set_if_present(metadata, "account_id", account_id)
            _set_if_present(
                metadata,
                "provider_id",
                effective_provider_id,
            )
            _set_if_present(
                metadata,
                "provider_account_id",
                account_id,
            )
            _set_if_present(
                metadata,
                "report_id",
                item.report_id,
            )
            _set_if_present(
                metadata,
                "artifact_id",
                item.artifact_id,
            )
            _set_if_present(
                metadata,
                "artifact_hash",
                item.artifact_hash,
            )
            _set_if_present(
                metadata,
                "evidence_hash",
                evidence_hash,
            )

            # Preserve a flat, explicit timing surface in metadata for the
            # Evidence Registry and claim materialization consumers.
            # RawMetadata is a typed dataclass, not a mapping. Any reporting-
            # specific fields that do not belong to the canonical RawMetadata
            # schema are retained in its additional_metadata envelope.
            if timing.created_at is not None:
                _set_metadata_value(metadata, "created_at", timing.created_at)
            if timing.opened_at is not None:
                _set_metadata_value(metadata, "opened_at", timing.opened_at)
            if timing.executed_at is not None:
                _set_metadata_value(metadata, "executed_at", timing.executed_at)
            if timing.modified_at is not None:
                _set_metadata_value(metadata, "modified_at", timing.modified_at)
            if timing.closed_at is not None:
                _set_metadata_value(metadata, "closed_at", timing.closed_at)
            if timing.observed_at is not None:
                _set_metadata_value(metadata, "observed_at", timing.observed_at)
                _set_metadata_value(metadata, "timestamp", timing.observed_at)

            # The builder owns the transport object shape; mutate only the
            # generated per-record fingerprint rather than replacing the
            # builder or inventing another metadata contract.
            transport = getattr(metadata, "transport", None)
            if transport is not None:
                if hasattr(transport, "evidence_hash"):
                    transport.evidence_hash = evidence_hash
                if hasattr(transport, "payload_hash"):
                    transport.payload_hash = evidence_hash
                if hasattr(transport, "payload_size"):
                    transport.payload_size = len(
                        json.dumps(
                            _json_safe(row),
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode("utf-8")
                    )

            # NinjaTrader does not expose a provider-equivalent FreeMargin or
            # MarginLevel in the current bridge contract.  Do not allow the
            # generic transport aliases to turn BuyingPower=0 into free_margin=0.
            # Only an explicit provider free_margin value is allowed here.
            is_ninjatrader_margin = (
                evidence_type_name == "MARGIN"
                and str(
                    row.get("provider_platform")
                    or package.metadata.get("provider_platform")
                    or package.provider_id
                    or ""
                ).strip().lower() == "ninjatrader"
            )

            if is_ninjatrader_margin:
                margin_value = _number(row, "position_margin", "used_margin")
                free_margin_value = _number(row, "free_margin")
            else:
                margin_value = _number(
                    row,
                    "margin",
                    "used_margin",
                    "margin_used",
                )
                free_margin_value = _number(
                    row,
                    "free_margin",
                    "available_margin",
                    "buying_power",
                )

            raw.append(
                RawEvidence(
                    evidence_type=evidence_type,
                    status=EvidenceStatus.NEW,
                    metadata=metadata,
                    provider_ids=provider_ids,
                    instrument=InstrumentInformation(
                        symbol=_first(
                            row,
                            "symbol",
                            "instrument",
                            "pair",
                        ),
                        asset_class=_first(row, "asset_class"),
                        exchange=_first(row, "exchange"),
                        market=_first(row, "market"),
                        contract_size=_number(row, "contract_size"),
                        point_size=_number(row, "point_size"),
                    ),
                    trading=TradingInformation(
                        side=_first(
                            row,
                            "side",
                            "buy_sell",
                            "direction",
                            "trade_type",
                        ),
                        volume=_number(
                            row,
                            "volume",
                            "quantity",
                            "trade_quantity",
                            "position_quantity",
                            "amount",
                        ),
                        # Provider report rows may expose an entry/exit pair or a
                        # single execution price. Preserve only provider-supplied
                        # lifecycle prices; never infer one from a different field.
                        entry_price=_number(row, "entry_price"),
                        exit_price=_number(row, "exit_price"),
                        position_status=_first(row, "position_status"),
                        stop_loss=_number(row, "stop_loss", "sl"),
                        take_profit=_number(
                            row,
                            "take_profit",
                            "tp",
                        ),
                        commission=_number(
                            row,
                            "commission",
                            "commissions",
                            "broker_commission",
                        ),
                        swap=_number(row, "swap"),
                        fees=_number(
                            row,
                            "fee",
                            "fees",
                            "conversion_fee",
                        ),
                        profit=_number(
                            row,
                            "profit",
                            "pnl",
                            "net_pnl",
                        ),
                        balance=_number(
                            row,
                            "balance",
                            "current_balance",
                            "cash_balance",
                            "cash",
                            "starting_cash",
                        ),
                        equity=_number(
                            row,
                            "equity",
                            "current_equity",
                        ),
                        margin=margin_value,
                        free_margin=free_margin_value,
                        available_margin=_number(row, "available_margin"),
                        initial_margin=_number(row, "initial_margin"),
                        intraday_margin=_number(row, "intraday_margin"),
                        maintenance_margin=_number(row, "maintenance_margin"),
                        position_margin=_number(row, "position_margin"),
                        excess_initial_margin=_number(row, "excess_initial_margin"),
                        excess_maintenance_margin=_number(row, "excess_maintenance_margin"),
                        margin_level=_number(row, "margin_level"),
                        buying_power=_number(
                            row,
                            "buying_power",
                            "available_buying_power",
                        ),
                        collateral=_number(
                            row,
                            "collateral",
                            "excess_liquidity",
                        ),
                    ),
                    timing=timing,
                    raw_payload={
                        **row,
                        "_reporting": {
                            "workspace_id": package.workspace_id,
                            "connection_id": package.connection_id,
                            "provider_id": effective_provider_id or item.provider_id,
                            "provider_account_id": (
                                item.provider_account_id or account_id
                            ),
                            "report_id": item.report_id,
                            "artifact_id": item.artifact_id,
                            "artifact_hash": item.artifact_hash,
                            "evidence_hash": evidence_hash,
                            "source_authority": item.source_authority,
                            "evidence_class": _enum_value(
                                item.evidence_class
                            ),
                            "source_timestamp": (
                                observed_at.isoformat()
                                if observed_at
                                else None
                            ),
                            "provider_reference": provider_reference,
                            **(
                                {"provider_reporting_artifact_lineage": package.metadata["provider_reporting_artifact_lineage"]}
                                if package.metadata.get("provider_reporting_artifact_lineage") is not None
                                else {}
                            ),
                        },
                    },
                    custom_fields={
                        **reporting_custom_fields,
                        "source_engine": "PROVIDER_REPORTING_ENGINE",
                        "provider_source_context_id": provider_source_context_id,
                        "workspace_id": package.workspace_id,
                        "connection_id": package.connection_id,
                        "provider_connection_id": package.connection_id,
                        "reporting_connection_id": package.metadata.get("reporting_connection_id"),
                        **(
                            {"provider_reporting_artifact_lineage": package.metadata["provider_reporting_artifact_lineage"]}
                            if package.metadata.get("provider_reporting_artifact_lineage") is not None
                            else {}
                        ),
                        "account_id": (
                            account_id
                            if evidence_type_name == "ACCOUNT"
                            else (
                                row.get("account_id")
                                or row.get("provider_account_id")
                                or account_id
                            )
                        ),
                        "provider_reference": provider_reference,
                        "native_identifier": provider_reference,
                        "evidence_hash": evidence_hash,
                        "artifact_hash": item.artifact_hash,
                        "evidence_class": _enum_value(
                            item.evidence_class
                        ),
                        "source_authority": item.source_authority,
                        "source": row.get("source") or context_row.get("source"),
                        "provenance_level": row.get("provenance_level") or context_row.get("provenance_level"),
                        "status": row_status,
                    },
                    tags=[
                        "provider_reporting",
                        item.provider_id,
                        item.report_id,
                        evidence_type_name.lower(),
                    ],
                )
            )

        return raw


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _clone_metadata(metadata: Any) -> Any:
    # RawMetadata and its nested dataclasses are mutable. A shallow copy is
    # insufficient because transport/account/provider structures are shared.
    from copy import deepcopy
    return deepcopy(metadata)


def _set_metadata_value(metadata: Any, key: str, value: Any) -> None:
    """Set a canonical RawMetadata field or preserve an extension safely.

    RawMetadata is a slots dataclass, so arbitrary mapping-style assignment
    is invalid. Canonical attributes are written directly; reporting-specific
    metadata is retained under ``additional_metadata`` rather than dropped.
    """
    if value is None:
        return

    # Canonical typed field.
    try:
        setattr(metadata, key, value)
        return
    except (AttributeError, TypeError):
        pass

    # Extension field. This is the supported escape hatch on RawMetadata.
    additional = getattr(metadata, "additional_metadata", None)
    if isinstance(additional, dict):
        additional[key] = value
        return

    raise TypeError(
        f"RawMetadata cannot store metadata field '{key}': "
        "missing additional_metadata mapping."
    )


# Backwards-compatible local alias for existing call sites.
def _set_if_present(metadata: Any, key: str, value: Any) -> None:
    _set_metadata_value(metadata, key, value)


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "value"):
        return value.value
    return str(value)


def _first(row: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return str(value)
    return None


def _number(row: dict[str, Any], *keys: str) -> float | None:
    value = _first(row, *keys)
    if value is None:
        return None
    try:
        return float(value.replace(",", ""))
    except (AttributeError, TypeError, ValueError):
        return None


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value
        )
    text = str(value).strip()
    if not text:
        return None
    # Sierra Trades may append provider lifecycle annotations to timestamps.
    # They are semantic annotations, not part of the timestamp itself.
    text = re.sub(r"\s+(?:BP|EP)\s*$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+\[(?:BP|EP)\]\s*$", "", text, flags=re.IGNORECASE)
    # Provider APIs commonly encode event timestamps as Unix epoch seconds or
    # milliseconds. Parse these before attempting provider-specific string forms.
    # Values below 1e9 are intentionally rejected as epoch time to avoid treating
    # compact dates (for example 20260919) as real event timestamps.
    try:
        numeric = float(text)
    except ValueError:
        numeric = None

    if numeric is not None:
        if abs(numeric) >= 1_000_000_000_000:
            epoch_seconds = numeric / 1000.0
        elif abs(numeric) >= 1_000_000_000:
            epoch_seconds = numeric
        else:
            epoch_seconds = None

        if epoch_seconds is not None:
            try:
                return datetime.fromtimestamp(
                    epoch_seconds,
                    tz=timezone.utc,
                )
            except (OverflowError, OSError, ValueError):
                return None

    normalized = text.replace("Z", "+00:00")

    # IBKR Flex native timestamp forms. Flex uses YYYYMMDD;HHMMSS and
    # YYYYMMDD for report/snapshot dates. Treat timezone-naive provider values
    # as UTC at the transport boundary; the Explorer may render the user's
    # local timezone afterward.
    for fmt in (
        "%Y%m%d;%H%M%S",
        "%Y%m%d %H%M%S",
        "%Y%m%d;%H%M",
        "%Y%m%d %H%M",
        "%Y%m%d",
    ):
        try:
            parsed = datetime.strptime(normalized, fmt)
            return parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return (
        parsed.replace(tzinfo=timezone.utc)
        if parsed.tzinfo is None
        else parsed
    )


def _preferred_timestamp_keys(evidence_type: str) -> tuple[str, ...]:
    specific: dict[str, tuple[str, ...]] = {
        "ORDER": (
            "order_time",
            "created_at",
            "create_time",
            "open_time",
            "timestamp",
            "time",
            "date",
        ),
        "EXECUTION": (
            "execution_time",
            "executed_at",
            "execution_timestamp",
            "time",
            "timestamp",
            "date",
        ),
        "DEAL": (
            "deal_time",
            "deal_timestamp",
            "execution_time",
            "executed_at",
            "time",
            "timestamp",
            "date",
        ),
        "TRADE": (
            # Sierra Trades surface uses explicit lifecycle timestamps.
            "entry_datetime",
            "exit_datetime",
            "entry_date_time",
            "exit_date_time",
            "entry_time",
            "exit_time",
            "open_time",
            "close_time",
            "opened_at",
            "closed_at",
            "trade_time",
            "execution_time",
            "executed_at",
            "timestamp",
            "time",
            "date",
        ),
        "POSITION": (
            "open_time",
            "opened_at",
            "modified_at",
            "close_time",
            "closed_at",
            "report_generated_at",
            "when_generated",
            "observed_at",
            "timestamp",
            "date",
        ),
    }
    return specific.get(
        evidence_type,
        (
            "timestamp",
            "observed_at",
            "created_at",
            "time",
            "date",
            "datetime",
            "report_generated_at",
            "when_generated",
        ),
    )


def _extract_timestamp(
    row: dict[str, Any],
    *,
    preferred_keys: tuple[str, ...],
    allow_generic_fallback: bool = True,
) -> datetime | None:
    for key in preferred_keys:
        if key in row:
            parsed = _as_datetime(row.get(key))
            if parsed is not None:
                return parsed

    if not allow_generic_fallback:
        return None

    for key, value in row.items():
        if value is None:
            continue
        lowered = str(key).lower()
        if not any(
            token in lowered
            for token in ("time", "date", "timestamp", "datetime")
        ):
            continue
        parsed = _as_datetime(value)
        if parsed is not None:
            return parsed

    return None


def _build_timing(
    *,
    evidence_type: str,
    timestamp: datetime | None,
    row: dict[str, Any],
    provider_platform: str | None = None,
):
    from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
        EvidenceTiming,
    )

    normalized_provider_platform = str(provider_platform or "").strip().lower()
    is_sierra_position = (
        evidence_type == "POSITION"
        and normalized_provider_platform == "sierra_chart"
    )

    created_at = _extract_timestamp(
        row,
        preferred_keys=("created_at", "create_time", "order_time"),
    )
    opened_at = _extract_timestamp(
        row,
        preferred_keys=(
            "opened_at",
            "open_time",
            "open_date",
            "entry_datetime",
            "entry_date_time",
            "entry_time",
        ),
        allow_generic_fallback=(not is_sierra_position and normalized_provider_platform != "binance"),
    )
    executed_at = _extract_timestamp(
        row,
        preferred_keys=(
            "executed_at",
            "execution_time",
            "execution_timestamp",
            "deal_time",
        ),
    )
    modified_at = _extract_timestamp(
        row,
        preferred_keys=("modified_at", "updated_at", "modify_time", "update_time", "updateTime"),
    )
    closed_at = _extract_timestamp(
        row,
        preferred_keys=(
            "closed_at",
            "close_time",
            "close_date",
            "exit_datetime",
            "exit_date_time",
            "exit_time",
        ),
        allow_generic_fallback=(not is_sierra_position and normalized_provider_platform != "binance"),
    )

    if evidence_type == "ORDER" and created_at is None:
        created_at = timestamp
    elif evidence_type in {"EXECUTION", "DEAL"} and executed_at is None:
        executed_at = timestamp
    elif evidence_type == "TRADE":
        if normalized_provider_platform == "binance":
            explicit_execution = _extract_timestamp(
                row,
                preferred_keys=(
                    "executed_at",
                    "execution_time",
                    "execution_timestamp",
                    "trade_time",
                    "time",
                    "timestamp",
                ),
            )
            executed_at = executed_at or explicit_execution or timestamp
            opened_at = _extract_timestamp(
                row,
                preferred_keys=(
                    "opened_at",
                    "open_time",
                    "entry_datetime",
                    "entry_date_time",
                    "entry_time",
                ),
                allow_generic_fallback=False,
            )
            closed_at = _extract_timestamp(
                row,
                preferred_keys=(
                    "closed_at",
                    "close_time",
                    "exit_datetime",
                    "exit_date_time",
                    "exit_time",
                ),
                allow_generic_fallback=False,
            )
            timestamp = timestamp or executed_at or opened_at or closed_at
        else:
            # Sierra exposes semantic lifecycle timestamps directly on its Trades
            # surface. Prefer those values; only use the generic timestamp when the
            # provider did not supply an explicit entry/exit timestamp.
            entry_timestamp = _extract_timestamp(
                row,
                preferred_keys=(
                    "entry_datetime",
                    "entry_date_time",
                    "entry_time",
                    "open_time",
                    "opened_at",
                ),
            )
            exit_timestamp = _extract_timestamp(
                row,
                preferred_keys=(
                    "exit_datetime",
                    "exit_date_time",
                    "exit_time",
                    "close_time",
                    "closed_at",
                ),
            )
            opened_at = opened_at or entry_timestamp
            closed_at = closed_at or exit_timestamp
    
            indicator = str(row.get("open_close_indicator") or "").upper()
            # For providers that encode lifecycle classification instead of explicit
            # timestamps, preserve the existing generic-timestamp fallback.
            if entry_timestamp is None and exit_timestamp is None:
                if "O" in indicator:
                    opened_at = opened_at or timestamp
                if "C" in indicator:
                    closed_at = closed_at or timestamp
                if not indicator:
                    opened_at = opened_at or timestamp
    
            # A TRADE must expose at least one semantic lifecycle timestamp. Preserve
            # an explicit provider timestamp as the final fallback when no lifecycle
            # field exists; synchronization time is never injected here.
            timestamp = timestamp or opened_at or closed_at
    elif evidence_type == "POSITION":
        # Sierra Trade Activity Position rows expose the provider update
        # timestamp, not necessarily the position's actual opening timestamp.
        # Preserve an explicit opened_at/open_time when present; otherwise map
        # the observation to modified_at so the canonical lifecycle remains
        # semantically correct.
        explicit_opened_at = _extract_timestamp(
            row,
            preferred_keys=("opened_at", "open_time", "open_date"),
            allow_generic_fallback=not is_sierra_position,
        )
        if explicit_opened_at is not None:
            opened_at = explicit_opened_at
        elif modified_at is None:
            modified_at = timestamp

    snapshot_types = {
        "ACCOUNT",
        "BALANCE",
        "EQUITY",
        "MARGIN",
        "BUYING_POWER",
        "COLLATERAL",
        "SYMBOL",
        "INSTRUMENT",
        "PRICE",
        "QUOTE",
        "MARKET_DATA",
        "DEPOSIT",
        "WITHDRAWAL",
        "CASH_FUNDING_TRANSACTION",
        "FEE_COMMISSION",
        "DIVIDEND_INCOME",
        "CORPORATE_ACTION",
        "ADJUSTMENT",
        "CUSTOM",
    }

    return EvidenceTiming(
        created_at=created_at,
        opened_at=opened_at,
        executed_at=executed_at,
        modified_at=modified_at,
        closed_at=closed_at,
        observed_at=(
            timestamp
            if evidence_type in snapshot_types
            else None
        ),
    )


def _build_provider_identifiers(
    *,
    row: dict[str, Any],
    evidence_type: str,
    account_id: str | None,
):
    from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
        ProviderIdentifiers,
    )

    order_id = _first(
        row,
        "order_id",
        "order",
        "broker_order_id",
        "ticket_id" if evidence_type == "ORDER" else "__none__",
    )
    ticket_id = _first(row, "ticket_id", "ticket")
    deal_id = _first(
        row,
        "deal_id",
        "deal",
        "source_deal_id",
        "provider_deal_id",
    )
    position_id = _first(row, "position_id", "broker_position_id")
    execution_id = _first(
        row,
        "execution_id",
        "execution",
        "fill_id",
        "fill",
    )
    trade_id = _first(
        row,
        "trade_id",
        "broker_trade_id",
        "trade",
    )
    external_id = _first(
        row,
        "external_id",
        "reference_id",
        "transaction_id",
        "provider_reference",
        "report_reference",
        "account_id"
        if evidence_type in {
            "ACCOUNT",
            "BALANCE",
            "EQUITY",
            "MARGIN",
            "BUYING_POWER",
            "COLLATERAL",
        }
        else "__none__",
    )

    # Provider-account identity is a legitimate provider reference for
    # account-scoped report snapshots. Transactional evidence still prefers
    # its own provider-native deal/order/ticket identifier below.
    if (
        not external_id
        and evidence_type in {
            "ACCOUNT",
            "BALANCE",
            "EQUITY",
            "MARGIN",
            "BUYING_POWER",
            "COLLATERAL",
        }
    ):
        external_id = account_id

    return ProviderIdentifiers(
        order_id=order_id,
        deal_id=deal_id,
        position_id=position_id,
        execution_id=execution_id,
        trade_id=trade_id,
        ticket_id=ticket_id,
        external_id=external_id,
    )


def _provider_reference_for(
    *,
    evidence_type: str,
    row: dict[str, Any],
    identifiers: Any,
    account_id: str | None,
) -> str | None:
    candidates = {
        "ACCOUNT": (
            identifiers.external_id,
            _first(row, "account_id", "login", "account_number"),
            account_id,
        ),
        "ORDER": (
            identifiers.order_id,
            identifiers.ticket_id,
            identifiers.external_id,
        ),
        "EXECUTION": (
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.deal_id,
            identifiers.external_id,
        ),
        "DEAL": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "TRADE": (
            identifiers.trade_id,
            identifiers.order_id,
            identifiers.execution_id,
            identifiers.deal_id,
            identifiers.ticket_id,
            identifiers.external_id,
        ),
        "POSITION": (
            identifiers.position_id,
            identifiers.trade_id,
            _first(row, "security_id", "provider_security_id"),
            identifiers.external_id,
        ),
        "DEPOSIT": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "WITHDRAWAL": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "CASH_FUNDING_TRANSACTION": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "FEE_COMMISSION": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "DIVIDEND_INCOME": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "ADJUSTMENT": (
            identifiers.deal_id,
            identifiers.execution_id,
            identifiers.order_id,
            identifiers.external_id,
        ),
        "INSTRUMENT": (
            identifiers.external_id,
            _first(row, "symbol", "instrument", "security"),
        ),
    }.get(
        evidence_type,
        (
            identifiers.external_id,
            identifiers.ticket_id,
            identifiers.order_id,
            identifiers.deal_id,
            identifiers.position_id,
        ),
    )
    return next(
        (str(value) for value in candidates if value not in (None, "")),
        None,
    )


def _dataclass_values(value: Any) -> dict[str, Any]:
    """Serialize dataclass instances safely, including slots=True dataclasses."""
    if not is_dataclass(value) or isinstance(value, type):
        raise TypeError(
            f"Expected a dataclass instance, got {type(value).__name__}."
        )
    return {
        field.name: getattr(value, field.name)
        for field in fields(value)
        if getattr(value, field.name) not in (None, "")
    }


def _evidence_fingerprint(
    *,
    workspace_id: int,
    provider_id: str,
    provider_account_id: str | None,
    report_id: str,
    evidence_type: str,
    source_record: dict[str, Any],
    normalized: dict[str, Any],
    provider_identifiers: Any,
    semantic_timestamp: datetime | None,
) -> str:
    identity = {
        "workspace_id": workspace_id,
        "provider_id": provider_id,
        "provider_account_id": provider_account_id,
        "report_id": report_id,
        "evidence_type": evidence_type,
        "provider_identifiers": _dataclass_values(provider_identifiers),
        "semantic_timestamp": (
            semantic_timestamp.isoformat()
            if semantic_timestamp
            else None
        ),
        "source_record": _json_safe(source_record),
        "normalized": _json_safe(normalized),
    }
    canonical = json.dumps(
        identity,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()
