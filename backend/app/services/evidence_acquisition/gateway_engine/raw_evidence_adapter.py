"""
Trading Truth Layer (TTL)

Gateway Engine

Gateway Evidence Package -> broker-neutral RawEvidence adapter.

Equivalent architectural boundary to the validated Desktop
DesktopPackageRawEvidenceAdapter.
"""

from __future__ import annotations

from dataclasses import asdict
from dataclasses import is_dataclass
from datetime import datetime
from typing import Any
from typing import List
from typing import Mapping
from uuid import uuid4

from app.services.universal_evidence_adapter.domain.transport.raw_metadata import (
    BrokerAccountInformation,
    ProviderInformation,
    RawMetadata,
    SynchronizationInformation,
    TransportInformation,
    WorkspaceInformation,
)

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceTiming,
    EvidenceType,
    InstrumentInformation,
    ProviderIdentifiers,
    RawEvidence,
    TradingInformation,
)

from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
    raw_metadata_builder,
)

from .models import GatewayEvidencePackage


class GatewayRawEvidenceError(ValueError):
    """Raised when Gateway evidence cannot cross the raw-evidence boundary."""


class GatewayPackageRawEvidenceAdapter:
    """
    Consume only canonical GatewayEvidencePackage objects and emit
    broker-neutral RawEvidence transport objects.

    No provider acquisition, canonicalization, deduplication, or publishing
    happens here.
    """

    SOURCE_ENGINE = "GATEWAY_ENGINE"

    CATEGORY_TO_EVIDENCE_TYPE = {
        # Gateway infrastructure is first-class transport evidence.
        "gateways": "GATEWAY",
        "sessions": "SESSION",
        "authentications": "AUTHENTICATION",
        "endpoints": "ENDPOINT",
        "connections": "CONNECTION",

        # Account state remains a universal evidence concept.
        "accounts": "ACCOUNT",

        # Financial snapshots are first-class Gateway transport evidence.
        # Provider capability determines which financial categories are present.
        "balances": "BALANCE",
        "equities": "EQUITY",
        "margins": "MARGIN",

        # Gateway instrument observations remain distinct from the legacy
        # desktop SYMBOL category so the Evidence Registry preserves the
        # provider-native taxonomy.
        "instruments": "INSTRUMENT",

        # Market observations are first-class transport evidence.
        "market_data": "MARKET_DATA",
        "quotes": "QUOTE",

        # Trading evidence remains universal across engines.
        "orders": "ORDER",
        "executions": "EXECUTION",
        "positions": "POSITION",
        "trades": "TRADE",
    }

    REQUIRED_GATEWAY_CATEGORIES = frozenset(
        {
            "gateways",
            "sessions",
            "authentications",
            "endpoints",
            "connections",
            "accounts",
            "balances",
            "equities",
            "margins",
            "instruments",
            "market_data",
            "quotes",
            "orders",
            "executions",
            "positions",
            "trades",
        }
    )

    def adapt(
        self,
        package: GatewayEvidencePackage,
        *,
        workspace_id: int | None = None,
        provider_source_context_id: str | None = None,
    ) -> List[RawEvidence]:

        if package is None:
            raise GatewayRawEvidenceError(
                "GatewayEvidencePackage cannot be None."
            )

        output: List[RawEvidence] = []

        missing_categories = (
            self.REQUIRED_GATEWAY_CATEGORIES
            - set(
                self.CATEGORY_TO_EVIDENCE_TYPE
            )
        )

        if missing_categories:
            raise GatewayRawEvidenceError(
                "Gateway RawEvidence category mapping is incomplete: "
                + ", ".join(
                    sorted(
                        missing_categories
                    )
                )
            )

        synchronization_id = (
            getattr(
                package.summary,
                "synchronization_id",
                None,
            )
            or str(uuid4())
        )

        synchronization_session = (
            self._first_attr(
                package.session,
                "session_id",
            )
            or str(uuid4())
        )

        synchronization_batch = str(
            uuid4()
        )

        sequence = 0

        for category, items in (
            package.evidence_by_type()
        ).items():

            evidence_type_name = (
                self.CATEGORY_TO_EVIDENCE_TYPE.get(
                    category
                )
            )

            if not evidence_type_name:
                continue

            evidence_type = (
                self._resolve_evidence_type(
                    evidence_type_name
                )
            )

            for item in items:

                sequence += 1

                item_workspace_id = (
                    workspace_id
                    or self._first_attr(
                        item,
                        "workspace_id",
                    )
                    or self._first_attr(
                        getattr(
                            item,
                            "identity",
                            None,
                        ),
                        "workspace_id",
                    )
                )

                item_account_id = (
                    self._first_attr(
                        item,
                        "account_id",
                        "gateway_account_id",
                    )
                    or self._first_attr(
                        getattr(
                            item,
                            "identity",
                            None,
                        ),
                        "account_id",
                    )
                )

                raw = self._build_item(
                    package=package,
                    category=category,
                    evidence_type=evidence_type,
                    item=item,
                    workspace_id=item_workspace_id,
                )

                sync = raw.metadata.synchronization

                sync.synchronization_id = (
                    synchronization_id
                )

                sync.synchronization_session = (
                    synchronization_session
                )

                sync.synchronization_batch = (
                    synchronization_batch
                )

                sync.synchronization_sequence = (
                    sequence
                )

                sync.synchronization_method = (
                    "gateway"
                )

                raw.custom_fields.update(
                    {
                        "source_engine":
                            self.SOURCE_ENGINE,
                        "acquisition_engine":
                            self.SOURCE_ENGINE,
                        "gateway_evidence_type":
                            category,
                    }
                )
                if provider_source_context_id:
                    raw.custom_fields["provider_source_context_id"] = provider_source_context_id

                if item_account_id is not None:
                    raw.custom_fields[
                        "provider_account_id"
                    ] = str(
                        item_account_id
                    )

                self._finalize(
                    raw
                )

                output.append(
                    raw
                )

        return output

    def _build_item(
        self,
        *,
        package: GatewayEvidencePackage,
        category: str,
        evidence_type: Any,
        item: Any,
        workspace_id: int | None,
    ) -> RawEvidence:

        raw = RawEvidence(
            evidence_type=evidence_type,

            metadata=self._build_metadata(
                package,
                workspace_id=workspace_id,
                account_id_override=(
                    self._first_attr(
                        item,
                        "account_id",
                        "gateway_account_id",
                    )
                    or self._first_attr(
                        getattr(
                            item,
                            "identity",
                            None,
                        ),
                        "account_id",
                    )
                ),
            ),

            provider_ids=ProviderIdentifiers(),

            instrument=InstrumentInformation(),

            trading=TradingInformation(),

            timing=EvidenceTiming(
                synchronized_at=datetime.utcnow()
            ),
        )

        payload = self._serialize(
            item
        )

        raw.raw_payload = payload

        raw.custom_fields[
            "gateway_transport_mapping"
        ] = "first_class"

        raw.custom_fields[
            "gateway_evidence_category"
        ] = category

        # Environment is an operational deployment dimension, not an account
        # lifecycle state. Preserve the provider-selected value independently
        # of ``active`` so demo/paper/live survives the transport boundary.
        item_environment = self._first_attr(
            item,
            "environment",
            "environment_name",
        )
        if item_environment is None:
            package_account = getattr(
                package,
                "account",
                None,
            )
            item_environment = self._first_attr(
                package_account,
                "environment",
                "account_type",
            )

        if item_environment is not None:
            normalized_environment = str(
                item_environment
            ).strip().lower()
            if normalized_environment:
                raw.custom_fields[
                    "environment"
                ] = normalized_environment
                # ProviderIdentity.account_state is the legacy registry field
                # consumed by existing UI contracts. Populate it with the
                # actual environment rather than the boolean active state.
                raw.metadata.account.account_state = (
                    normalized_environment
                )

        identity = getattr(
            item,
            "identity",
            None,
        )

        raw.provider_ids = ProviderIdentifiers(
            ticket_id=self._as_id(
                self._first_attr(
                    item,
                    "ticket_id",
                    "ticket",
                )
            ),

            order_id=self._as_id(
                self._first_attr(
                    item,
                    "order_id",
                    "broker_order_id",
                    "client_order_id",
                )
            ),

            execution_id=self._as_id(
                self._first_attr(
                    item,
                    "execution_id",
                    "broker_execution_id",
                )
            ),

            deal_id=self._as_id(
                self._first_attr(
                    item,
                    "deal_id",
                )
            ),

            position_id=self._as_id(
                self._first_attr(
                    item,
                    "position_id",
                )
            ),

            trade_id=self._as_id(
                self._first_attr(
                    item,
                    "trade_id",
                )
            ),

            external_id=self._as_id(
                self._first_attr(
                    item,
                    "gateway_id",
                    "session_id",
                    "authentication_id",
                    "endpoint_id",
                    "connection_id",
                    "account_id",
                    "instrument_id",
                    "market_data_id",
                    "quote_id",
                    self._first_attr(
                        identity,
                        "evidence_id",
                    ),
                )
            ),
        )

        # Preserve the provider-native reference explicitly so the V2 registry
        # and evidence-detail surfaces do not depend on a workspace provider id.
        native_reference = self._native_reference(
            category=category,
            item=item,
            provider_ids=raw.provider_ids,
        )
        if native_reference is not None:
            raw.custom_fields["provider_reference"] = native_reference
            raw.custom_fields["native_identifier"] = native_reference
            raw.custom_fields["provider_reference_type"] = category

        item_currency = self._first_attr(
            item,
            "currency",
        )
        if item_currency is None:
            account_summary = self._first_attr(
                item,
                "account_summary",
            ) or {}
            if isinstance(account_summary, Mapping):
                for summary_item in account_summary.values():
                    if not isinstance(summary_item, Mapping):
                        continue
                    item_currency = summary_item.get("currency")
                    if item_currency:
                        break

        if item_currency is not None:
            raw.custom_fields["currency"] = str(item_currency)
            if category in {"balances", "equities", "margins"}:
                raw.custom_fields["financial_currency"] = str(item_currency)
            # Only ACCOUNT evidence may assert the broker account currency.
            # For orders/positions/executions this field is the instrument or
            # transaction currency and must not be promoted to account currency.
            if category == "accounts":
                raw.custom_fields["account_currency"] = str(item_currency)

        snapshot_time = self._coerce_datetime(
            self._first_attr(
                item,
                "snapshot_time",
            )
        )
        if snapshot_time is not None:
            raw.custom_fields["snapshot_time"] = snapshot_time.isoformat()

        raw.instrument.symbol = (
            self._first_attr(
                item,
                "symbol",
            )
        )

        raw.instrument.asset_class = (
            self._first_attr(
                item,
                "asset_class",
                "security_type",
            )
        )

        raw.instrument.exchange = (
            self._first_attr(
                item,
                "exchange",
            )
        )

        raw.instrument.market = (
            self._first_attr(
                item,
                "market",
                "venue",
            )
        )

        raw.trading.side = (
            self._first_attr(
                item,
                "side",
                "direction",
            )
        )

        raw.trading.volume = (
            self._first_number(
                item,
                "quantity",
                "filled_quantity",
                "remaining_quantity",
            )
        )

        raw.trading.entry_price = (
            self._first_number(
                item,
                "entry_price",
                "average_entry_price",
                "average_price",
                "average_fill_price",
                "price",
                "bid_price",
                "ask_price",
            )
        )

        raw.trading.exit_price = (
            self._first_number(
                item,
                "exit_price",
            )
        )

        raw.trading.average_entry_price = (
            self._first_number(
                item,
                "average_entry_price",
                "entry_price",
                "average_price",
            )
        )

        raw.trading.average_exit_price = (
            self._first_number(
                item,
                "average_exit_price",
                "exit_price",
            )
        )

        raw.trading.profit = (
            self._first_number(
                item,
                "net_pnl",
                "gross_pnl",
                "realized_pnl",
                "unrealized_pnl",
            )
        )

        raw.trading.gross_pnl = (
            self._first_number(item, "gross_pnl")
        )
        raw.trading.net_pnl = (
            self._first_number(item, "net_pnl")
        )
        raw.trading.realized_pnl = (
            self._first_number(item, "realized_pnl")
        )
        raw.trading.unrealized_pnl = (
            self._first_number(item, "unrealized_pnl")
        )

        raw.trading.limit_price = (
            self._first_number(item, "limit_price")
        )
        raw.trading.stop_price = (
            self._first_number(item, "stop_price")
        )
        raw.trading.average_fill_price = (
            self._first_number(item, "average_fill_price")
        )
        raw.trading.status = (
            self._first_attr(item, "status")
        )
        raw.trading.position_status = (
            self._first_attr(item, "position_status")
        )
        raw.trading.trade_status = (
            self._first_attr(item, "trade_status")
        )

        raw.trading.commission = (
            self._first_number(
                item,
                "commission",
            )
        )

        raw.trading.fees = (
            self._first_number(
                item,
                "fees",
            )
        )

        raw.trading.swap = (
            self._first_number(
                item,
                "swap",
            )
        )

        # Financial/account snapshots can arrive on the item itself or under
        # a provider's nested financial object. Preserve both typed values and
        # the complete raw payload.
        financial = self._first_attr(
            item,
            "financial",
        ) or {}

        # Account/financial aliases
        raw.trading.balance = self._first_number(
            item,
            "balance",
            "current_balance",
        )
        if raw.trading.balance is None:
            raw.trading.balance = self._first_number(
                financial,
                "balance",
                "current_balance",
                "cash",
            )
        raw.trading.current_balance = raw.trading.balance

        raw.trading.equity = self._first_number(
            item,
            "equity",
            "current_equity",
            "account_value",
            "net_liquidation",
            "net_liquidation_value",
        )
        if raw.trading.equity is None:
            raw.trading.equity = self._first_number(
                financial,
                "equity",
                "current_equity",
                "account_value",
                "net_liquidation",
                "net_liquidation_value",
            )
        raw.trading.current_equity = raw.trading.equity

        raw.trading.cash = self._first_number(
            item,
            "cash",
            "cash_balance",
            "current_balance",
        )
        if raw.trading.cash is None:
            raw.trading.cash = self._first_number(
                financial,
                "cash",
                "cash_balance",
                "current_balance",
            )

        raw.trading.available_cash = self._first_number(
            item,
            "available_cash",
            "available_funds",
            "withdrawable_funds",
        )
        if raw.trading.available_cash is None:
            raw.trading.available_cash = self._first_number(
                financial,
                "available_cash",
                "available_funds",
                "withdrawable_funds",
                "free_margin",
            )

        raw.trading.margin = self._first_number(
            item,
            "margin",
            "margin_used",
            "used_margin",
        )
        if raw.trading.margin is None:
            raw.trading.margin = self._first_number(
                financial,
                "margin",
                "margin_used",
                "used_margin",
            )
        raw.trading.used_margin = raw.trading.margin

        raw.trading.free_margin = self._first_number(
            item,
            "free_margin",
            "margin_free",
            "available_margin",
        )
        if raw.trading.free_margin is None:
            raw.trading.free_margin = self._first_number(
                financial,
                "free_margin",
                "margin_free",
                "available_margin",
                "available_funds",
                "buying_power",
            )

        raw.trading.available_margin = self._first_number(
            item,
            "available_margin",
            "free_margin",
        )
        if raw.trading.available_margin is None:
            raw.trading.available_margin = self._first_number(
                financial,
                "available_margin",
                "free_margin",
                "available_funds",
            )

        raw.trading.initial_margin = self._first_number(
            item,
            "initial_margin",
            "required_margin",
        )
        raw.trading.maintenance_margin = self._first_number(
            item,
            "maintenance_margin",
        )

        raw.trading.buying_power = self._first_number(
            item,
            "buying_power",
            "available_funds",
        )
        if raw.trading.buying_power is None:
            raw.trading.buying_power = self._first_number(
                financial,
                "buying_power",
                "available_funds",
                "free_margin",
                "margin_free",
            )

        raw.trading.collateral = self._first_number(
            item,
            "collateral",
            "excess_liquidity",
        )
        if raw.trading.collateral is None:
            raw.trading.collateral = self._first_number(
                financial,
                "collateral",
                "excess_liquidity",
            )

        raw.trading.margin_level = self._first_number(
            item,
            "margin_level",
        )
        if raw.trading.margin_level is None:
            raw.trading.margin_level = self._first_number(
                financial,
                "margin_level",
            )

        raw.trading.available_equity = self._first_number(
            item,
            "available_equity",
        )
        if raw.trading.available_equity is None:
            raw.trading.available_equity = self._first_number(
                financial,
                "available_equity",
            )

        raw.trading.current_price = self._first_number(
            item,
            "current_price",
            "price_current",
        )
        raw.trading.market_value = self._first_number(
            item,
            "market_value",
            "value",
        )
        raw.trading.exposure = self._first_number(
            item,
            "exposure",
            "market_value",
            "value",
        )
        raw.trading.leverage = self._first_number(
            item,
            "leverage",
        )

        raw.custom_fields[
            "gateway_fields"
        ] = payload

        for key, value in payload.items():

            if key in {
                "identity",
                "metadata",
                "provenance",
            }:
                continue

            if value is not None:
                raw.custom_fields.setdefault(
                    key,
                    value,
                )

        timestamp_map = (
            (
                "market_timestamp",
                "observed_at",
            ),
            (
                "quote_timestamp",
                "observed_at",
            ),
            (
                "execution_time",
                "executed_at",
            ),
            (
                "trade_time",
                "executed_at",
            ),
            (
                "created_at",
                "created_at",
            ),
            (
                "updated_at",
                "modified_at",
            ),
            (
                "login_time",
                "observed_at",
            ),
            (
                "logout_time",
                "observed_at",
            ),
            (
                "connected_at",
                "observed_at",
            ),
            (
                "disconnected_at",
                "observed_at",
            ),
            (
                "established_at",
                "observed_at",
            ),
            (
                "closed_at",
                "closed_at",
            ),
            (
                "timestamp",
                "observed_at",
            ),
            (
                "snapshot_time",
                "observed_at",
            ),
            (
                "observed_at",
                "observed_at",
            ),
        )

        for source_name, target_name in (
            timestamp_map
        ):

            value = self._coerce_datetime(
                self._first_attr(
                    item,
                    source_name,
                )
            )

            if value is not None:
                setattr(
                    raw.timing,
                    target_name,
                    value,
                )

        opened_at = self._coerce_datetime(
            self._first_attr(
                item,
                "opened_at",
                "open_time",
            )
        )

        if opened_at is not None:
            raw.timing.opened_at = (
                opened_at
            )

        observed_at = self._coerce_datetime(
            self._first_attr(
                item,
                "observed_at",
                "timestamp",
            )
        )
        if observed_at is None:
            observed_at = self._coerce_datetime(
                getattr(
                    package.summary,
                    "completed_at",
                    None,
                )
            )
        if observed_at is None:
            observed_at = datetime.utcnow()

        raw.timing.observed_at = observed_at

        return raw

    def _build_metadata(
        self,
        package: GatewayEvidencePackage,
        *,
        workspace_id: int | None,
        account_id_override: str | None = None,
    ) -> RawMetadata:

        summary = package.summary

        account = package.account

        gateway_type = getattr(
            summary,
            "gateway_type",
            None,
        )

        synchronization = (
            SynchronizationInformation(
                synchronization_id=getattr(
                    summary,
                    "synchronization_id",
                    None,
                ),

                synchronization_session="pending",

                synchronization_batch="pending",

                synchronization_sequence=0,

                synchronization_method="gateway",
            )
        )

        provider = ProviderInformation(
            provider_name=str(
                getattr(
                    summary,
                    "provider_name",
                    None,
                )
                or ""
            ),

            provider_platform=str(
                getattr(
                    gateway_type,
                    "value",
                    gateway_type or "",
                )
            ),

            broker_company=self._first_attr(
                account,
                "broker_name",
                "broker",
            ),

            broker_server=None,

            provider_version=(
                str(
                    getattr(
                        summary,
                        "provider_version",
                        None,
                    )
                )
                if getattr(
                    summary,
                    "provider_version",
                    None,
                ) is not None
                else None
            ),
        )

        broker_account_id = (
            account_id_override
            or self._first_attr(
                account,
                "account_id",
                "gateway_account_id",
            )
        )

        account_info = (
            BrokerAccountInformation(
                broker_account_id=str(
                    broker_account_id
                    or ""
                ),

                broker_account_name=(
                    self._first_attr(
                        account,
                        "account_name",
                    )
                ),

                broker_account_type=(
                    self._first_attr(
                        account,
                        "environment",
                        "account_type",
                    )
                ),

                account_state=(
                    self._first_attr(
                        account,
                        "environment",
                        "account_type",
                    )
                    or (
                        "active"
                        if self._first_attr(
                            account,
                            "active",
                        )
                        else None
                    )
                ),

                account_currency=(
                    self._first_attr(
                        account,
                        "account_currency",
                        "currency",
                    )
                ),

                leverage=None,
            )
        )

        return RawMetadata(
            synchronization=synchronization,

            provider=provider,

            account=account_info,

            workspace=WorkspaceInformation(
                workspace_id=workspace_id,
            ),

            transport=TransportInformation(),
        )

    @staticmethod
    def _resolve_evidence_type(
        name: str,
    ) -> Any:

        try:
            return getattr(
                EvidenceType,
                name,
            )

        except AttributeError as exc:
            raise GatewayRawEvidenceError(
                "Universal Evidence Adapter does not expose "
                f"EvidenceType.{name}."
            ) from exc

    @classmethod
    def _serialize(
        cls,
        value: Any,
    ) -> dict[str, Any]:

        if value is None:
            return {}

        if is_dataclass(value):
            try:
                payload = asdict(
                    value
                )
            except Exception:
                payload = vars(
                    value
                )

        elif isinstance(
            value,
            Mapping,
        ):
            payload = dict(
                value
            )

        elif hasattr(
            value,
            "__dict__",
        ):
            payload = dict(
                vars(value)
            )

        else:
            payload = {
                "value": value
            }

        return {
            str(key):
                cls._json_safe(
                    item
                )
            for key, item in payload.items()
        }

    @classmethod
    def _json_safe(
        cls,
        value: Any,
    ) -> Any:

        if isinstance(
            value,
            datetime,
        ):
            return value.isoformat()

        if isinstance(
            value,
            Mapping,
        ):
            return {
                str(key):
                    cls._json_safe(
                        item
                    )
                for key, item
                in value.items()
            }

        if isinstance(
            value,
            (
                list,
                tuple,
                set,
            ),
        ):
            return [
                cls._json_safe(
                    item
                )
                for item in value
            ]

        enum_value = getattr(
            value,
            "value",
            None,
        )

        if (
            enum_value is not None
            and not isinstance(
                value,
                (
                    str,
                    bytes,
                    int,
                    float,
                    bool,
                ),
            )
        ):
            return enum_value

        return value

    @classmethod
    def _native_reference(
        cls,
        *,
        category: str,
        item: Any,
        provider_ids: ProviderIdentifiers,
    ) -> str | None:
        """Resolve a provider-native identifier without fabricating one."""
        if category == "orders":
            values = (
                provider_ids.order_id,
                provider_ids.ticket_id,
                cls._first_attr(item, "broker_order_id"),
            )
        elif category == "executions":
            values = (
                provider_ids.execution_id,
                provider_ids.order_id,
                provider_ids.deal_id,
            )
        elif category == "positions":
            values = (
                provider_ids.position_id,
                provider_ids.trade_id,
            )
        elif category == "trades":
            values = (
                provider_ids.trade_id,
                provider_ids.order_id,
                provider_ids.execution_id,
                provider_ids.deal_id,
            )
        elif category == "gateways":
            values = (
                cls._first_attr(item, "gateway_id"),
                provider_ids.external_id,
            )
        elif category == "sessions":
            values = (
                cls._first_attr(item, "session_id"),
                provider_ids.external_id,
            )
        elif category == "authentications":
            values = (
                cls._first_attr(item, "authentication_id"),
                provider_ids.external_id,
            )
        elif category == "endpoints":
            values = (
                cls._first_attr(item, "endpoint_id"),
                provider_ids.external_id,
            )
        elif category == "connections":
            values = (
                cls._first_attr(item, "provider_connection_id", "connection_id"),
                provider_ids.external_id,
            )
        elif category == "accounts":
            values = (
                cls._first_attr(item, "account_id", "gateway_account_id"),
                provider_ids.external_id,
            )
        elif category == "balances":
            values = (
                cls._first_attr(item, "balance_id", "provider_reference", "native_identifier"),
                provider_ids.external_id,
                cls._first_attr(item, "account_id"),
            )
        elif category == "equities":
            values = (
                cls._first_attr(item, "equity_id", "provider_reference", "native_identifier"),
                provider_ids.external_id,
                cls._first_attr(item, "account_id"),
            )
        elif category == "margins":
            values = (
                cls._first_attr(item, "margin_id", "provider_reference", "native_identifier"),
                provider_ids.external_id,
                cls._first_attr(item, "account_id"),
            )
        elif category == "instruments":
            values = (
                cls._first_attr(item, "instrument_id", "security_id"),
                provider_ids.external_id,
            )
        elif category == "market_data":
            values = (
                cls._first_attr(item, "market_data_id"),
                provider_ids.external_id,
            )
        elif category == "quotes":
            values = (
                cls._first_attr(item, "quote_id"),
                provider_ids.external_id,
            )
        else:
            values = (provider_ids.external_id,)

        # Prefer an explicit provider-native reference supplied by the
        # provider adapter itself. This is important for infrastructure
        # evidence such as AUTHENTICATION where the provider-native identity
        # may be represented as ``provider_reference``/``native_identifier``
        # rather than ProviderIdentifiers.external_id.
        explicit_reference = cls._first_attr(
            item,
            "provider_reference",
            "native_identifier",
        )

        if explicit_reference is None:
            provider_identity = cls._first_attr(
                item,
                "provider_ids",
                "provider_identifiers",
            )
            explicit_reference = cls._first_attr(
                provider_identity,
                "external_id",
            )

        # Canonical translators preserve provider_reference/native_identifier
        # in evidence.metadata.metadata. Read that as a final provider-supplied
        # identity source; never manufacture a new identifier here.
        if explicit_reference is None:
            evidence_metadata = cls._first_attr(
                item,
                "metadata",
            )
            metadata_map = cls._first_attr(
                evidence_metadata,
                "metadata",
            )
            explicit_reference = cls._first_attr(
                metadata_map,
                "provider_reference",
                "native_identifier",
            )

        for value in (*values, explicit_reference):
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return None

    @staticmethod
    def _first_attr(
        obj: Any,
        *names: str,
    ) -> Any:

        if obj is None:
            return None

        for name in names:

            if not isinstance(
                name,
                str,
            ):
                if name is not None:
                    return name
                continue

            if isinstance(
                obj,
                Mapping,
            ):
                value = obj.get(
                    name
                )

            else:
                value = getattr(
                    obj,
                    name,
                    None,
                )

            if value is not None:
                return value

        return None

    @classmethod
    def _first_number(
        cls,
        obj: Any,
        *names: str,
    ) -> float | None:

        value = cls._first_attr(
            obj,
            *names,
        )

        if value is None:
            return None

        try:
            return float(
                value
            )

        except (
            TypeError,
            ValueError,
        ):
            return None

    @staticmethod
    def _as_id(
        value: Any,
    ) -> str | None:

        if value is None:
            return None

        return str(
            value
        )

    @staticmethod
    def _coerce_datetime(
        value: Any,
    ) -> datetime | None:

        if value is None:
            return None

        if isinstance(
            value,
            datetime,
        ):
            return value

        if isinstance(
            value,
            str,
        ):
            try:
                return datetime.fromisoformat(
                    value.strip().replace(
                        "Z",
                        "+00:00",
                    )
                )

            except ValueError:
                return None

        return None

    @staticmethod
    def _finalize(
        evidence: RawEvidence,
    ) -> None:

        payload = (
            evidence.raw_payload
            or {}
        )

        payload_hash = (
            raw_metadata_builder.hash_payload(
                payload
            )
        )

        evidence.metadata.transport.payload_hash = (
            payload_hash
        )

        evidence.metadata.transport.evidence_hash = (
            payload_hash
        )

        evidence.metadata.transport.payload_size = (
            raw_metadata_builder.payload_size(
                payload
            )
        )


__all__ = [
    "GatewayRawEvidenceError",
    "GatewayPackageRawEvidenceAdapter",
]
