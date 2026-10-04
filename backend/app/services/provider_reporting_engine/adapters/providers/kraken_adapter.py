from __future__ import annotations

"""
Trading Truth Layer (TTL) — Kraken Provider Reporting Adapter.

Provider-specific responsibilities:
- report catalog and declared acquisition capabilities
- Kraken native row classification and normalization
- provider-native field aliases for API and export surfaces
- delegation to KrakenReportSource for authenticated API acquisition

The adapter does not write to UEA/Evidence Registry and does not implement
shared canonical validation.
"""

from datetime import UTC, datetime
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
        "Acquire Kraken provider-native account, balance, trade, order and "
        "ledger reporting surfaces through the existing server-side API "
        "credentials."
    ),
)


def _portal_support(description: str) -> AcquisitionSupport:
    return AcquisitionSupport(
        method=AcquisitionMethod.PORTAL_EXPORT,
        status=AcquisitionImplementationStatus.PORTAL_ONLY,
        source_kind="PROVIDER_PORTAL_EXPORT",
        source_authority="PROVIDER_REPORT",
        provider_generated_artifact=True,
        required_connection_fields=(),
        description=description,
    )


def _manual_support(description: str) -> AcquisitionSupport:
    return AcquisitionSupport(
        method=AcquisitionMethod.MANUAL_UPLOAD,
        status=AcquisitionImplementationStatus.PORTAL_ONLY,
        source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
        source_authority="PROVIDER_REPORT",
        provider_generated_artifact=True,
        required_connection_fields=(),
        description=description,
    )


class KrakenReportAdapter(BaseProviderReportAdapter):
    provider_id = "kraken"
    provider_name = "Kraken"
    provider_aliases = ("Kraken", "kraken")
    platform_kind = "EXCHANGE"

    reports = (
        ReportDefinition(
            report_id="kraken_account_statement",
            display_name="Kraken Account Statement Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.PDF),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("ACCOUNT", "BALANCE", "EQUITY", "MARGIN"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Kraken authenticated account/balance statement surface. The API "
                "path uses Account Balance, optional Trade Balance and API-key "
                "metadata; provider-generated statement exports remain supported."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                _portal_support(
                    "Accept the official Kraken account statement export supplied by the provider portal."
                ),
                _manual_support(
                    "Accept an official Kraken account statement artifact supplied by the user."
                ),
            ),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="kraken_trades",
            display_name="Kraken Trades Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("TRADE", "EXECUTION"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Kraken trade/fill history. Each provider trade is preserved as "
                "TRADE evidence and represented as an execution-level record where applicable."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                _portal_support(
                    "Acquire the official Kraken trades export through the provider reporting surface."
                ),
                _manual_support(
                    "Accept an official Kraken trades export supplied by the user."
                ),
            ),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="kraken_orders",
            display_name="Kraken Orders Core",
            status="CORE",
            formats=(ArtifactFormat.JSON,),
            acquisition_methods=(AcquisitionMethod.API_REPORTING,),
            evidence_types=("ORDER",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Kraken open and closed order history assembled from the authenticated "
                "OpenOrders and ClosedOrders account-data endpoints."
            ),
            acquisition_support=(_PROVIDER_RUNTIME_SUPPORT,),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="kraken_ledgers",
            display_name="Kraken Ledgers Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("BALANCE", "DEPOSIT", "WITHDRAWAL", "CUSTOM"),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Kraken ledger activity. Deposits and withdrawals are classified "
                "as funding evidence; other provider ledger activities are preserved "
                "as CUSTOM rather than being forced into an unsupported semantic type."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                _portal_support(
                    "Acquire the official Kraken ledger export through the provider reporting surface."
                ),
                _manual_support(
                    "Accept an official Kraken ledger export supplied by the user."
                ),
            ),
            historical=True,
            machine_readable=True,
        ),
        ReportDefinition(
            report_id="kraken_balances",
            display_name="Kraken Balances Core",
            status="CORE",
            formats=(ArtifactFormat.JSON, ArtifactFormat.CSV, ArtifactFormat.XLSX),
            acquisition_methods=(
                AcquisitionMethod.API_REPORTING,
                AcquisitionMethod.PORTAL_EXPORT,
                AcquisitionMethod.MANUAL_UPLOAD,
            ),
            evidence_types=("BALANCE",),
            evidence_classes=(EvidenceClass.PROVIDER_SOURCE,),
            source_authority="PROVIDER_REPORT",
            description=(
                "Kraken authenticated wallet balance snapshot by asset. "
                "The provider response is asset-level rather than a single account currency."
            ),
            acquisition_support=(
                _PROVIDER_RUNTIME_SUPPORT,
                _portal_support(
                    "Acquire an official Kraken balance/account artifact when available through the provider portal."
                ),
                _manual_support(
                    "Accept an official Kraken balance artifact supplied by the user."
                ),
            ),
            historical=False,
            machine_readable=True,
        ),
    )

    capability = ReportingCapability(
        provider_id="kraken",
        provider_name="Kraken",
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
        provider_aliases=("Kraken", "kraken"),
        read_only=True,
        requires_existing_provider_connection=True,
        description=(
            "Kraken authenticated account, balance, order, trade and ledger "
            "reporting with provider-export/manual fallback where applicable."
        ),
    )

    def report_evidence_map(
        self,
        report_id: str,
    ) -> dict[str, tuple[str, ...]]:
        return {
            report.report_id: {
                "account": ("ACCOUNT",),
                "balance": ("BALANCE",),
                "equity": ("EQUITY",),
                "margin": ("MARGIN",),
                "order": ("ORDER",),
                "execution": ("EXECUTION",),
                "deal": ("DEAL",),
                "trade": ("TRADE",),
                "position": ("POSITION",),
                "deposit": ("DEPOSIT",),
                "withdrawal": ("WITHDRAWAL",),
                "transaction": ("CUSTOM",),
                "ledger": ("CUSTOM",),
                "funding": ("CUSTOM",),
                "statement": ("ACCOUNT", "BALANCE", "EQUITY", "MARGIN"),
                "performance": ("CUSTOM",),
                "statistics": ("CUSTOM",),
                "analysis": ("CUSTOM",),
                "graph": ("CUSTOM",),
            }
            for report in self.reports
        }.get(report_id, {})

    def acquire_direct(self, *, request, connection, report):
        from .kraken_report_source import KrakenReportSource

        source = KrakenReportSource.from_connection(connection)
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
        """Normalize Kraken API and provider-export rows without inventing data."""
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
                row.get("evidence_type")
                or row.get("record_type")
                or ""
            ).strip().upper()

            if report_id == "kraken_trades" and record_type not in {
                "TRADE",
                "EXECUTION",
            }:
                record_type = "TRADE"
                row["record_type"] = record_type
                row["evidence_type"] = record_type

            if record_type == "TRADE":
                self._prepare_trade_row(row)
            elif record_type == "EXECUTION":
                self._prepare_execution_row(row)
            elif record_type == "ORDER":
                self._prepare_order_row(row)
            elif record_type == "BALANCE":
                self._prepare_balance_row(row)
            elif record_type in {"DEPOSIT", "WITHDRAWAL", "CUSTOM"}:
                self._prepare_ledger_row(row)
            elif record_type == "ACCOUNT":
                self._prepare_account_row(row)
            elif record_type == "EQUITY":
                self._prepare_equity_row(row)
            elif record_type == "MARGIN":
                self._prepare_margin_row(row)

            if row.get("evidence_type") or row.get("record_type"):
                rows.append(row)

        parsed.rows = rows
        parsed.columns = tuple(sorted({key for row in rows for key in row.keys()}))
        parsed.metadata.update(
            {
                "report_source": "KRAKEN_NATIVE_AUTHENTICATED_REPORTING",
                "provider_generated_artifact": bool(
                    (getattr(artifact, "metadata", {}) or {}).get(
                        "provider_generated_artifact",
                        False,
                    )
                )
                if artifact is not None
                else False,
                "direct_from_authenticated_account": True,
                "environment": self._first_non_empty(
                    parsed.metadata.get("environment"),
                    *(row.get("environment") for row in rows),
                ),
                "account_state": self._first_non_empty(
                    parsed.metadata.get("account_state"),
                    *(row.get("account_state") for row in rows),
                ),
                "source": "KRAKEN_NATIVE_AUTHENTICATED_REPORTING",
                "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                "machine_readable": True,
            }
        )
        return parsed

    @staticmethod
    def _canonicalize_row(row: dict[str, Any]) -> None:
        aliases = {
            "txid": "order_id",
            "ordertxid": "order_id",
            "order_tx_id": "order_id",
            "tradeid": "trade_id",
            "trade_id": "trade_id",
            "tradesid": "trade_id",
            "pair": "symbol",
            "symbol": "symbol",
            "type": "side",
            "ordertype": "order_type",
            "order_type": "order_type",
            "price": "execution_price",
            "vol": "quantity",
            "volume": "quantity",
            "cost": "quote_quantity",
            "fee": "commission",
            "maker": "maker",
            "time": "event_time",
            "opentm": "created_at",
            "closetm": "closed_at",
            "userref": "client_order_id",
            "refid": "parent_order_id",
            "vol_exec": "filled_quantity",
            "stopprice": "stop_price",
            "limitprice": "limit_price",
            "expiretm": "expire_at",
            "starttm": "start_at",
            "asset": "balance_asset",
            "balance": "balance",
            "amount": "amount",
            "subtype": "subtype",
        }
        for source, target in aliases.items():
            if source in row and row.get(source) not in (None, "") and row.get(target) in (None, ""):
                row[target] = row[source]

    def _prepare_trade_row(self, row: dict[str, Any]) -> None:
        row["record_type"] = "TRADE"
        row["evidence_type"] = "TRADE"
        row["side"] = self._normalize_side(row.get("side"))
        row["executed_at"] = self._first_non_empty(
            row.get("executed_at"),
            row.get("execution_time"),
            self._normalize_timestamp(row.get("event_time")),
        )
        row["execution_time"] = row.get("executed_at")
        row["broker_trade_id"] = self._first_non_empty(
            row.get("broker_trade_id"),
            row.get("provider_trade_id"),
            row.get("trade_id"),
        )
        row["provider_trade_id"] = row.get("broker_trade_id")
        row["trade_reference"] = self._first_non_empty(
            row.get("trade_reference"),
            row.get("broker_trade_id"),
        )
        if row.get("maker") is not None and row.get("role") in (None, ""):
            row["role"] = "MAKER" if bool(row.get("maker")) else "TAKER"
        row["fees"] = self._first_non_empty(row.get("fees"), row.get("commission"))
        row["quote_quantity"] = self._first_non_empty(
            row.get("quote_quantity"),
            row.get("cost"),
        )

    def _prepare_execution_row(self, row: dict[str, Any]) -> None:
        row["record_type"] = "EXECUTION"
        row["evidence_type"] = "EXECUTION"
        row["side"] = self._normalize_side(row.get("side"))
        row["execution_time"] = self._first_non_empty(
            row.get("execution_time"),
            row.get("executed_at"),
            self._normalize_timestamp(row.get("event_time")),
        )
        row["executed_at"] = row.get("execution_time")
        row["execution_id"] = self._first_non_empty(
            row.get("execution_id"),
            row.get("provider_execution_id"),
            row.get("broker_trade_id"),
            row.get("trade_id"),
        )
        row["fees"] = self._first_non_empty(row.get("fees"), row.get("commission"))

    def _prepare_order_row(self, row: dict[str, Any]) -> None:
        row["record_type"] = "ORDER"
        row["evidence_type"] = "ORDER"
        row["side"] = self._normalize_side(row.get("side"))
        row["created_at"] = self._first_non_empty(
            row.get("created_at"),
            self._normalize_timestamp(row.get("event_time")),
        )
        row["closed_at"] = self._first_non_empty(
            row.get("closed_at"),
            self._normalize_timestamp(row.get("closetm")),
        )
        row["updated_at"] = self._first_non_empty(
            row.get("updated_at"),
            row.get("closed_at"),
            row.get("created_at"),
        )
        filled = row.get("filled_quantity")
        quantity = row.get("quantity")
        if row.get("remaining_quantity") in (None, ""):
            row["remaining_quantity"] = self._subtract_decimal(quantity, filled)
        if row.get("average_fill_price") in (None, "") and self._positive(filled):
            row["average_fill_price"] = self._divide(row.get("quote_quantity") or row.get("cost"), filled)
        row["fees"] = self._first_non_empty(row.get("fees"), row.get("commission"))

    @staticmethod
    def _prepare_balance_row(row: dict[str, Any]) -> None:
        row["record_type"] = "BALANCE"
        row["evidence_type"] = "BALANCE"
        asset = row.get("balance_asset") or row.get("asset")
        if asset not in (None, ""):
            row["balance_asset"] = asset
            if row.get("currency") in (None, ""):
                row["currency"] = asset
        if row.get("free") in (None, "") and row.get("balance") not in (None, ""):
            row["free"] = row.get("balance")
        row["provider_reference"] = row.get("provider_reference") or asset

    @staticmethod
    def _prepare_ledger_row(row: dict[str, Any]) -> None:
        evidence_type = str(row.get("evidence_type") or row.get("record_type") or "CUSTOM").upper()
        if evidence_type not in {"DEPOSIT", "WITHDRAWAL"}:
            evidence_type = "CUSTOM"
        row["record_type"] = evidence_type
        row["evidence_type"] = evidence_type
        row["timestamp"] = row.get("timestamp") or row.get("event_time")
        if row.get("currency") in (None, "") and row.get("balance_asset") not in (None, ""):
            row["currency"] = row.get("balance_asset")
        if row.get("fee_amount") in (None, ""):
            row["fee_amount"] = row.get("fees")
        if row.get("amount") in (None, "") and row.get("balance_delta") not in (None, ""):
            row["amount"] = row.get("balance_delta")

    @staticmethod
    def _prepare_account_row(row: dict[str, Any]) -> None:
        row["record_type"] = "ACCOUNT"
        row["evidence_type"] = "ACCOUNT"
        row.setdefault("account_type", "SPOT")
        row["provider"] = row.get("provider") or "Kraken"
        row["platform"] = row.get("platform") or "kraken"

    @staticmethod
    def _prepare_equity_row(row: dict[str, Any]) -> None:
        row["record_type"] = "EQUITY"
        row["evidence_type"] = "EQUITY"

    @staticmethod
    def _prepare_margin_row(row: dict[str, Any]) -> None:
        row["record_type"] = "MARGIN"
        row["evidence_type"] = "MARGIN"

    def _inject_reporting_context(
        self,
        row: dict[str, Any],
        *,
        artifact: Any | None,
        parsed_metadata: Mapping[str, Any] | None,
    ) -> None:
        metadata = parsed_metadata or {}
        artifact_metadata = getattr(artifact, "metadata", {}) or {}
        for key, value in {
            "provider": "Kraken",
            "platform": "kraken",
            "environment": metadata.get("environment") or artifact_metadata.get("environment"),
            "account_state": metadata.get("account_state") or artifact_metadata.get("account_state"),
            "source": metadata.get("source") or artifact_metadata.get("source") or "KRAKEN_NATIVE_AUTHENTICATED_REPORTING",
            "provenance_level": metadata.get("provenance_level") or artifact_metadata.get("provenance_level") or "PROVIDER_NATIVE_AUTHENTICATED",
        }.items():
            if value not in (None, "") and row.get(key) in (None, ""):
                row[key] = value

        if row.get("provider_report_surface") in (None, ""):
            surface = metadata.get("provider_report_surface") or artifact_metadata.get("provider_report_surface")
            if surface not in (None, ""):
                row["provider_report_surface"] = surface

    @staticmethod
    def _normalize_side(value: Any) -> str | None:
        text = str(value or "").strip().lower()
        if text == "buy":
            return "BUY"
        if text == "sell":
            return "SELL"
        return str(value) if value not in (None, "") else None

    @staticmethod
    def _normalize_timestamp(value: Any) -> str | None:
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return value.astimezone(UTC).isoformat() if value.tzinfo else value.replace(tzinfo=UTC).isoformat()
        text = str(value).strip()
        try:
            numeric = float(text)
        except ValueError:
            numeric = None
        if numeric is not None:
            try:
                return datetime.fromtimestamp(numeric, tz=UTC).isoformat()
            except (OverflowError, OSError, ValueError):
                return None
        normalized = text.replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(normalized)
            return parsed.astimezone(UTC).isoformat() if parsed.tzinfo else parsed.replace(tzinfo=UTC).isoformat()
        except ValueError:
            return text

    @staticmethod
    def _safe_decimal(value: Any) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None

    @classmethod
    def _positive(cls, value: Any) -> bool:
        parsed = cls._safe_decimal(value)
        return parsed is not None and parsed > 0

    @classmethod
    def _subtract_decimal(cls, left: Any, right: Any) -> str | None:
        a = cls._safe_decimal(left)
        b = cls._safe_decimal(right)
        if a is None or b is None:
            return None
        return format(a - b, "f")

    @classmethod
    def _divide(cls, numerator: Any, denominator: Any) -> str | None:
        a = cls._safe_decimal(numerator)
        b = cls._safe_decimal(denominator)
        if a is None or b is None or b == 0:
            return None
        return format(a / b, "f")

    @staticmethod
    def _first_non_empty(*values: Any) -> Any:
        for value in values:
            if value not in (None, ""):
                return value
        return None
