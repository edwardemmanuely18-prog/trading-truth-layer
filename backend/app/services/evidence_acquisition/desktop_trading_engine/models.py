"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

Desktop Trading Synchronization Engine

Canonical Evidence Models

This module defines the institutional evidence contracts used by every
desktop trading provider supported by TTL.

Providers include (but are not limited to):

- MetaTrader 4
- MetaTrader 5
- cTrader
- NinjaTrader
- TradeStation
- Sierra Chart
- CQG
- MultiCharts
- Quantower
- DXtrade
- MatchTrader

No provider-specific objects should exist inside this file.

Every connector must translate native provider objects into these
canonical evidence models before evidence is consumed elsewhere inside TTL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4


# ============================================================================
# Evidence Version
# ============================================================================

EVIDENCE_SCHEMA_VERSION = "1.0"


# ============================================================================
# Enumerations
# ============================================================================

class ProviderType(str, Enum):
    """Evidence provider category."""

    DESKTOP_TRADING = "desktop_trading"


class AccountState(str, Enum):
    """Trading account state."""

    LIVE = "live"

    DEMO = "demo"

    READ_ONLY = "read_only"

    SUSPENDED = "suspended"

    ARCHIVED = "archived"

    UNKNOWN = "unknown"


class ConnectionStatus(str, Enum):
    """Connection status."""

    CONNECTED = "connected"

    CONNECTING = "connecting"

    DISCONNECTED = "disconnected"

    FAILED = "failed"

    UNKNOWN = "unknown"


class SynchronizationStatus(str, Enum):
    """Synchronization lifecycle."""

    PENDING = "pending"

    RUNNING = "running"

    COMPLETED = "completed"

    FAILED = "failed"

    PARTIAL = "partial"


class EvidenceSource(str, Enum):
    """How evidence was obtained."""

    API = "api"

    SDK = "sdk"

    TERMINAL = "terminal"

    FILE = "file"

    IMPORT = "import"

    MANUAL = "manual"

    UNKNOWN = "unknown"


class ProvenanceLevel(str, Enum):
    """
    Institutional evidence provenance.
    """

    VERIFIED = "verified"

    DIRECT = "direct"

    DERIVED = "derived"

    IMPORTED = "imported"

    MANUAL = "manual"

    UNKNOWN = "unknown"


class PlatformType(str, Enum):
    """Desktop trading platforms."""

    MT4 = "mt4"

    MT5 = "mt5"

    CTRADER = "ctrader"

    NINJATRADER = "ninjatrader"

    TRADESTATION = "tradestation"

    SIERRA_CHART = "sierra_chart"

    MULTICHARTS = "multicharts"

    CQG = "cqg"

    QUANTOWER = "quantower"

    DXTRADE = "dxtrade"

    MATCHTRADER = "matchtrader"

    MOTIVEWAVE = "motivewave"

    UNKNOWN = "unknown"


# ============================================================================
# Identity
# ============================================================================

@dataclass(slots=True)
class EvidenceIdentity:
    """
    Canonical identity shared by every evidence object.

    This identity uniquely identifies a piece of evidence regardless
    of broker or trading platform.
    """

    evidence_id: str = field(default_factory=lambda: str(uuid4()))

    workspace_id: Optional[int] = None

    provider_name: str = ""

    provider_type: ProviderType = ProviderType.DESKTOP_TRADING

    platform_name: PlatformType = PlatformType.UNKNOWN

    platform_version: Optional[str] = None

    account_id: Optional[str] = None

    account_number: Optional[str] = None

    account_state: AccountState = AccountState.UNKNOWN

    server_name: Optional[str] = None

    server_region: Optional[str] = None

    provider_account_key: Optional[str] = None

    workspace_slug: Optional[str] = None

    organization_id: Optional[str] = None


# ============================================================================
# Metadata
# ============================================================================

@dataclass(slots=True)
class EvidenceMetadata:
    """
    Operational metadata describing synchronization.
    """

    synchronization_id: Optional[str] = None

    synchronization_status: SynchronizationStatus = (
        SynchronizationStatus.PENDING
    )

    synchronized_at: Optional[datetime] = None

    captured_at: datetime = field(default_factory=datetime.utcnow)

    evidence_version: str = EVIDENCE_SCHEMA_VERSION

    source: EvidenceSource = EvidenceSource.UNKNOWN

    metadata: Dict[str, Any] = field(default_factory=dict)


# ============================================================================
# Provenance
# ============================================================================

@dataclass(slots=True)
class EvidenceProvenance:
    """
    Institutional provenance describing the origin and trustworthiness
    of evidence.
    """

    provenance_level: ProvenanceLevel = ProvenanceLevel.UNKNOWN

    connector_name: Optional[str] = None

    connector_version: Optional[str] = None

    translator_name: Optional[str] = None

    translator_version: Optional[str] = None

    native_identifier: Optional[str] = None

    native_object_type: Optional[str] = None

    raw_identifier: Optional[str] = None

    checksum: Optional[str] = None

    confidence: float = 1.0

    notes: Optional[str] = None


# ============================================================================
# Base Evidence
# ============================================================================

@dataclass(slots=True)
class Evidence:
    """
    Root institutional evidence object.

    Every canonical evidence model inside the Desktop Trading Engine
    inherits from this class.
    """

    identity: EvidenceIdentity = field(
        default_factory=EvidenceIdentity
    )

    metadata: EvidenceMetadata = field(
        default_factory=EvidenceMetadata
    )

    provenance: EvidenceProvenance = field(
        default_factory=EvidenceProvenance
    )


# ============================================================================
# Infrastructure Evidence
# ============================================================================

@dataclass(slots=True)
class InfrastructureEvidence(Evidence):
    """
    Base class for infrastructure evidence.

    Represents entities describing the trading environment rather than
    financial state.
    """

    active: bool = True


# ============================================================================
# Financial Evidence
# ============================================================================

@dataclass(slots=True)
class FinancialEvidence(Evidence):
    """
    Base class for all financial snapshot evidence.

    Every financial state synchronized from a desktop trading
    platform inherits these common fields.
    """

    account_id: Optional[str] = None

    currency: Optional[str] = None

    snapshot_time: Optional[datetime] = None


# ============================================================================
# Market Evidence
# ============================================================================

@dataclass(slots=True)
class MarketEvidence(Evidence):
    """
    Base class for all market-related evidence.
    """

    account_id: Optional[str] = None

    symbol: Optional[str] = None

    asset_class: Optional[str] = None

    exchange: Optional[str] = None

    market: Optional[str] = None


# ============================================================================
# Timestamped Evidence
# ============================================================================

@dataclass(slots=True)
class TimeStampedEvidence(MarketEvidence):
    """
    Base class for market evidence with lifecycle timestamps.
    """

    created_at: Optional[datetime] = None

    updated_at: Optional[datetime] = None

    closed_at: Optional[datetime] = None


# ============================================================================
# Priced Evidence
# ============================================================================

@dataclass(slots=True)
class PricedEvidence(TimeStampedEvidence):
    """
    Base class for evidence containing quantity and price information.
    """

    quantity: float = 0.0

    price: float = 0.0

    value: float = 0.0


# ============================================================================
# Terminal Evidence
# ============================================================================

@dataclass(slots=True)
class TerminalEvidence(InfrastructureEvidence):
    """
    Canonical desktop terminal information.

    Represents the desktop trading application currently connected to TTL.
    """

    terminal_id: Optional[str] = None

    terminal_name: str = ""

    platform_build: Optional[str] = None

    executable_path: Optional[str] = None

    installation_directory: Optional[str] = None

    operating_system: Optional[str] = None

    architecture: Optional[str] = None

    language: Optional[str] = None

    timezone: Optional[str] = None

    connection_status: ConnectionStatus = ConnectionStatus.UNKNOWN

    connected_at: Optional[datetime] = None

    disconnected_at: Optional[datetime] = None

    last_heartbeat: Optional[datetime] = None

    last_synchronization: Optional[datetime] = None

    session_id: Optional[str] = None

    session_active: bool = False


# ============================================================================
# User Evidence
# ============================================================================

@dataclass(slots=True)
class UserEvidence(InfrastructureEvidence):
    """
    Canonical authenticated trading user.

    Represents the operator currently authenticated
    within the desktop trading platform.
    """

    user_id: Optional[str] = None

    login: Optional[str] = None

    display_name: Optional[str] = None

    first_name: Optional[str] = None

    last_name: Optional[str] = None

    email: Optional[str] = None

    company: Optional[str] = None

    permissions: List[str] = field(default_factory=list)

    authentication_method: Optional[str] = None

    authenticated: bool = False

    login_time: Optional[datetime] = None

    last_activity: Optional[datetime] = None

    observed_at: Optional[datetime] = None

    source_observation_basis: Optional[str] = None

    locale: Optional[str] = None


# ============================================================================
# Broker Evidence
# ============================================================================

@dataclass(slots=True)
class BrokerEvidence(InfrastructureEvidence):
    """
    Canonical broker identity.

    Describes the financial institution providing
    execution services.
    """

    broker_id: Optional[str] = None

    broker_name: str = ""

    legal_name: Optional[str] = None

    brand_name: Optional[str] = None

    broker_type: Optional[str] = None

    regulator: Optional[str] = None

    regulation_number: Optional[str] = None

    country: Optional[str] = None

    headquarters: Optional[str] = None

    website: Optional[str] = None

    support_email: Optional[str] = None

    support_phone: Optional[str] = None

    execution_model: Optional[str] = None

    liquidity_model: Optional[str] = None

    hedging_supported: Optional[bool] = None

    netting_supported: Optional[bool] = None


# ============================================================================
# Server Evidence
# ============================================================================

@dataclass(slots=True)
class ServerEvidence(InfrastructureEvidence):
    """
    Canonical trading server information.

    Represents the execution server connected by
    the desktop platform.
    """

    server_id: Optional[str] = None

    server_name: str = ""

    server_address: Optional[str] = None

    server_region: Optional[str] = None

    server_timezone: Optional[str] = None

    server_version: Optional[str] = None

    environment: Optional[str] = None

    connection_status: ConnectionStatus = ConnectionStatus.UNKNOWN

    ping_ms: Optional[float] = None

    latency_ms: Optional[float] = None

    heartbeat_interval_ms: Optional[int] = None

    last_heartbeat: Optional[datetime] = None

    connected_at: Optional[datetime] = None

    disconnected_at: Optional[datetime] = None

    maintenance_mode: bool = False


# ============================================================================
# Account Evidence
# ============================================================================

@dataclass(slots=True)
class AccountEvidence(InfrastructureEvidence):
    """
    Canonical trading account.

    Every supported desktop platform maps its native
    account representation into this institutional model.
    """

    broker_account_id: Optional[str] = None

    account_name: Optional[str] = None

    account_alias: Optional[str] = None

    account_type: Optional[str] = None

    currency: Optional[str] = None

    leverage: Optional[float] = None

    owner_name: Optional[str] = None

    owner_company: Optional[str] = None

    investor_mode: bool = False

    trading_enabled: bool = True

    read_only: bool = False

    hedging_enabled: Optional[bool] = None

    netting_enabled: Optional[bool] = None

    margin_mode: Optional[str] = None

    stop_out_mode: Optional[str] = None

    account_state: AccountState = AccountState.UNKNOWN

    created_at: Optional[datetime] = None

    last_login: Optional[datetime] = None

    observed_at: Optional[datetime] = None

    source_observation_basis: Optional[str] = None

    broker_id: Optional[str] = None

    server_id: Optional[str] = None

    user_id: Optional[str] = None


# ============================================================================
# Balance Evidence
# ============================================================================

@dataclass(slots=True)
class BalanceEvidence(FinancialEvidence):
    """
    Canonical financial balance information.

    Represents the financial state of a trading account at the
    moment evidence was synchronized.
    """

    balance_id: Optional[str] = None

    balance: float = 0.0

    equity: float = 0.0

    credit: float = 0.0

    floating_profit: float = 0.0

    realized_profit: float = 0.0

    unrealized_profit: float = 0.0

    cash: float = 0.0

    available_funds: float = 0.0

    withdrawable_funds: Optional[float] = None

    buying_power: float = 0.0

    reserved_funds: float = 0.0

    bonus: float = 0.0

    account_value: Optional[float] = None


# ============================================================================
# Margin Evidence
# ============================================================================

@dataclass(slots=True)
class MarginEvidence(FinancialEvidence):
    """
    Canonical margin information.

    Represents the current margin state of the account.
    """

    margin_id: Optional[str] = None

    margin_used: float = 0.0

    free_margin: float = 0.0

    margin_level: float = 0.0

    initial_margin: float = 0.0

    maintenance_margin: float = 0.0

    required_margin: float = 0.0

    available_margin: float = 0.0

    stop_out_level: Optional[float] = None

    margin_call_level: Optional[float] = None

    leverage: Optional[float] = None

    risk_exposure: float = 0.0

    margin_utilization: Optional[float] = None


# ============================================================================
# Equity Evidence
# ============================================================================

@dataclass(slots=True)
class EquityEvidence(FinancialEvidence):
    """
    Canonical account equity information.

    Represents the mark-to-market valuation of the account.
    """

    equity_id: Optional[str] = None

    opening_balance: float = 0.0

    current_balance: float = 0.0

    current_equity: float = 0.0

    peak_equity: Optional[float] = None

    minimum_equity: Optional[float] = None

    floating_profit: float = 0.0

    realized_profit: float = 0.0

    unrealized_profit: float = 0.0

    daily_profit: float = 0.0

    weekly_profit: float = 0.0

    monthly_profit: float = 0.0

    account_return_pct: Optional[float] = None


# ============================================================================
# Buying Power Evidence
# ============================================================================

@dataclass(slots=True)
class BuyingPowerEvidence(FinancialEvidence):
    """
    Canonical buying power information.

    Represents the capital currently available
    for opening additional positions.
    """

    buying_power_id: Optional[str] = None

    buying_power: float = 0.0

    available_margin: float = 0.0

    available_equity: float = 0.0

    maximum_position_value: Optional[float] = None

    leverage: Optional[float] = None

    available_risk: Optional[float] = None


# ============================================================================
# Symbol Evidence
# ============================================================================

@dataclass(slots=True)
class SymbolEvidence(MarketEvidence):
    """
    Canonical financial instrument.

    Represents a tradable instrument independently of the trading
    platform or broker.
    """

    symbol_id: Optional[str] = None

    display_name: Optional[str] = None

    description: Optional[str] = None

    base_currency: Optional[str] = None

    quote_currency: Optional[str] = None

    contract_size: Optional[float] = None

    point_size: Optional[float] = None

    tick_size: Optional[float] = None

    tick_value: Optional[float] = None

    lot_size: Optional[float] = None

    minimum_volume: Optional[float] = None

    maximum_volume: Optional[float] = None

    volume_step: Optional[float] = None

    leverage: Optional[float] = None

    margin_currency: Optional[str] = None

    trading_enabled: bool = True

    short_selling_allowed: Optional[bool] = None

    expiration_date: Optional[datetime] = None


# ============================================================================
# Price Evidence
# ============================================================================

@dataclass(slots=True)
class PriceEvidence(MarketEvidence):
    """
    Canonical market price snapshot.
    """

    price_id: Optional[str] = None

    bid: Optional[float] = None

    ask: Optional[float] = None

    last: Optional[float] = None

    open: Optional[float] = None

    high: Optional[float] = None

    low: Optional[float] = None

    close: Optional[float] = None

    settlement: Optional[float] = None

    midpoint: Optional[float] = None

    spread: Optional[float] = None

    volume: Optional[float] = None

    open_interest: Optional[float] = None

    timestamp: Optional[datetime] = None

    market_status: Optional[str] = None

    trading_session: Optional[str] = None

    quote_source: Optional[str] = None


# ============================================================================
# Order Evidence
# ============================================================================

@dataclass(slots=True)
class OrderEvidence(PricedEvidence):
    """
    Canonical order submitted to a trading venue.
    """

    order_id: Optional[str] = None

    client_order_id: Optional[str] = None

    parent_order_id: Optional[str] = None

    order_type: Optional[str] = None

    side: Optional[str] = None

    status: Optional[str] = None

    time_in_force: Optional[str] = None

    stop_price: Optional[float] = None

    limit_price: Optional[float] = None

    filled_quantity: float = 0.0

    remaining_quantity: float = 0.0

    average_fill_price: Optional[float] = None

    commission: float = 0.0

    swap: float = 0.0

    comment: Optional[str] = None

    strategy_id: Optional[str] = None


# ============================================================================
# Execution Evidence
# ============================================================================

@dataclass(slots=True)
class ExecutionEvidence(PricedEvidence):
    """
    Canonical execution event generated by an order.
    """

    execution_id: Optional[str] = None

    order_id: Optional[str] = None

    side: Optional[str] = None

    execution_type: Optional[str] = None

    execution_price: float = 0.0

    execution_quantity: float = 0.0

    execution_value: float = 0.0

    execution_time: Optional[datetime] = None

    liquidity: Optional[str] = None

    venue: Optional[str] = None

    execution_reference: Optional[str] = None

    commission: float = 0.0

    fees: float = 0.0

    taxes: float = 0.0

    slippage: Optional[float] = None


# ============================================================================
# Deal Evidence
# ============================================================================

@dataclass(slots=True)
class DealEvidence(PricedEvidence):
    """
    Canonical broker fill.

    Some platforms expose fills separately from executions.
    """

    deal_id: Optional[str] = None

    execution_id: Optional[str] = None

    order_id: Optional[str] = None

    position_id: Optional[str] = None

    deal_type: Optional[str] = None

    side: Optional[str] = None

    realized_pnl: float = 0.0

    commission: float = 0.0

    swap: float = 0.0

    fee: float = 0.0

    deal_time: Optional[datetime] = None

    external_reference: Optional[str] = None


# ============================================================================
# Trade Evidence
# ============================================================================

@dataclass(slots=True)
class TradeEvidence(PricedEvidence):
    """
    Canonical completed trade.

    Represents the institutional trading record after one or more
    executions have been combined into a single trade.
    """

    trade_id: Optional[str] = None

    broker_trade_id: Optional[str] = None

    # Legacy primary relationship fields retained for compatibility.
    order_id: Optional[str] = None

    execution_id: Optional[str] = None

    deal_id: Optional[str] = None

    position_id: Optional[str] = None

    # Explicit trade-lifecycle relationship fields.
    #
    # These preserve the entry/exit sides independently so a derived trade
    # cannot collapse two provider transactions into one ambiguous identifier.
    entry_order_id: Optional[str] = None
    exit_order_id: Optional[str] = None

    entry_execution_id: Optional[str] = None
    exit_execution_id: Optional[str] = None

    entry_deal_id: Optional[str] = None
    exit_deal_id: Optional[str] = None

    parent_trade_id: Optional[str] = None

    side: Optional[str] = None

    trade_status: Optional[str] = None

    opened_at: Optional[datetime] = None

    contract_size: Optional[float] = None

    point_size: Optional[float] = None

    volume: float = 0.0

    entry_price: Optional[float] = None

    exit_price: Optional[float] = None

    average_entry_price: Optional[float] = None

    average_exit_price: Optional[float] = None

    stop_loss: Optional[float] = None

    take_profit: Optional[float] = None

    realized_pnl: float = 0.0

    unrealized_pnl: float = 0.0

    gross_pnl: float = 0.0

    net_pnl: float = 0.0

    net_profit: float = 0.0

    commission: float = 0.0

    swap: float = 0.0

    fees: float = 0.0

    slippage: float = 0.0

    strategy_id: Optional[str] = None

    strategy_name: Optional[str] = None

    broker_ticket: Optional[str] = None

    trade_reference: Optional[str] = None


# ============================================================================
# Position Evidence
# ============================================================================

@dataclass(slots=True)
class PositionEvidence(PricedEvidence):
    """
    Canonical open trading position.

    Represents the current market exposure of an account.
    """

    position_id: Optional[str] = None

    broker_position_id: Optional[str] = None

    trade_id: Optional[str] = None

    side: Optional[str] = None

    position_status: Optional[str] = None

    open_price: float = 0.0

    current_price: float = 0.0

    average_price: Optional[float] = None

    stop_loss: Optional[float] = None

    take_profit: Optional[float] = None

    unrealized_pnl: float = 0.0

    realized_pnl: float = 0.0

    gross_pnl: float = 0.0

    net_pnl: float = 0.0

    margin_used: float = 0.0

    exposure: float = 0.0

    overnight_swap: float = 0.0

    liquidation_price: Optional[float] = None

    risk_percentage: Optional[float] = None

    account_exposure_pct: Optional[float] = None

    floating_drawdown: Optional[float] = None

    highest_profit: Optional[float] = None

    maximum_drawdown: Optional[float] = None

    hedge_group: Optional[str] = None


# ============================================================================
# History Evidence
# ============================================================================

@dataclass(slots=True)
class HistoryEvidence(MarketEvidence):
    """
    Canonical historical trading archive.

    Represents a synchronized snapshot of historical trading
    activity for an account.
    """

    history_id: Optional[str] = None

    from_time: Optional[datetime] = None

    to_time: Optional[datetime] = None

    period_basis: Optional[str] = None

    # Provider query bounds are diagnostics, not evidence coverage. A query
    # window must never be treated as proof the returned history is complete.
    query_start: Optional[datetime] = None

    query_end: Optional[datetime] = None

    query_interval_basis: Optional[str] = None

    synchronized_at: Optional[datetime] = None

    history_source: Optional[str] = None

    history_status: Optional[str] = None

    orders: List[str] = field(default_factory=list)

    executions: List[str] = field(default_factory=list)

    deals: List[str] = field(default_factory=list)

    trades: List[str] = field(default_factory=list)

    positions: List[str] = field(default_factory=list)

    total_orders: int = 0

    total_executions: int = 0

    total_deals: int = 0

    total_trades: int = 0

    total_positions: int = 0

    summary: Dict[str, Any] = field(default_factory=dict)


# ============================================================================
# Activity Evidence
# ============================================================================

@dataclass(slots=True)
class ActivityEvidence(MarketEvidence):
    """
    Canonical activity event.

    Represents operational activity occurring inside a
    desktop trading platform.
    """

    activity_id: Optional[str] = None

    activity_type: Optional[str] = None

    category: Optional[str] = None

    severity: Optional[str] = None

    message: Optional[str] = None

    source: Optional[str] = None

    reference_id: Optional[str] = None

    user_id: Optional[str] = None

    terminal_id: Optional[str] = None

    broker_id: Optional[str] = None

    server_id: Optional[str] = None

    occurred_at: Optional[datetime] = None

    acknowledged: bool = False

    details: Dict[str, Any] = field(default_factory=dict)


# ============================================================================
# Canonical Evidence Contract Registry
# ============================================================================

class EvidenceRequirement(str, Enum):
    """How a canonical evidence field participates in completeness."""

    REQUIRED = "required"
    CONDITIONAL = "conditional"
    OPTIONAL = "optional"
    DERIVED = "derived"


@dataclass(frozen=True, slots=True)
class EvidenceFieldContract:
    """
    Canonical field-level presentation/completeness contract.

    ``field`` refers to a top-level attribute on the evidence model.
    Nested identity/metadata/provenance are handled by the common evidence
    contract below and remain immutable source-lineage concerns.
    """

    field: str
    requirement: EvidenceRequirement
    section: str
    description: str
    weight: float = 1.0


@dataclass(frozen=True, slots=True)
class EvidenceTypeContract:
    """
    Institutional contract for one canonical evidence type.

    This is deliberately kept inside the existing desktop evidence model
    layer so Evidence Registry, translators, and presentation surfaces can
    consume one canonical vocabulary without introducing another engine.
    """

    evidence_type: str
    model_name: str
    title: str
    description: str
    primary_layer: str
    pillars: tuple[str, ...]
    fields: tuple[EvidenceFieldContract, ...]
    display_sections: tuple[tuple[str, tuple[str, ...]], ...]
    version: str = EVIDENCE_SCHEMA_VERSION

    @property
    def required_fields(self) -> tuple[str, ...]:
        return tuple(
            field.field
            for field in self.fields
            if field.requirement == EvidenceRequirement.REQUIRED
        )

    @property
    def conditional_fields(self) -> tuple[str, ...]:
        return tuple(
            field.field
            for field in self.fields
            if field.requirement == EvidenceRequirement.CONDITIONAL
        )

    @property
    def optional_fields(self) -> tuple[str, ...]:
        return tuple(
            field.field
            for field in self.fields
            if field.requirement == EvidenceRequirement.OPTIONAL
        )

    @property
    def derived_fields(self) -> tuple[str, ...]:
        return tuple(
            field.field
            for field in self.fields
            if field.requirement == EvidenceRequirement.DERIVED
        )


def _field(
    name: str,
    requirement: EvidenceRequirement,
    section: str,
    description: str,
    weight: float = 1.0,
) -> EvidenceFieldContract:
    return EvidenceFieldContract(
        field=name,
        requirement=requirement,
        section=section,
        description=description,
        weight=weight,
    )


def _contract(
    *,
    evidence_type: str,
    model_name: str,
    title: str,
    description: str,
    primary_layer: str,
    pillars: tuple[str, ...],
    fields: tuple[EvidenceFieldContract, ...],
    display_sections: tuple[tuple[str, tuple[str, ...]], ...],
) -> EvidenceTypeContract:
    return EvidenceTypeContract(
        evidence_type=evidence_type,
        model_name=model_name,
        title=title,
        description=description,
        primary_layer=primary_layer,
        pillars=pillars,
        fields=fields,
        display_sections=display_sections,
    )


# The V2 trust model contains four layers and twelve pillars. Continuous
# monitoring is a temporal dimension over those layers/pillars rather than an
# additional layer.
#
# Layer I  = Foundational Trust
# Layer II = Operational Trust
# Layer III = Verification Trust
# Layer IV = Market Trust

EVIDENCE_CONTRACTS: Dict[str, EvidenceTypeContract] = {
    "TERMINAL": _contract(
        evidence_type="TERMINAL",
        model_name="TerminalEvidence",
        title="Trading Terminal",
        description="Connected desktop terminal and synchronization environment.",
        primary_layer="I — Foundational Trust",
        pillars=("Infrastructure", "Identity"),
        fields=(
            _field("terminal_id", EvidenceRequirement.REQUIRED, "Identity", "Stable terminal identifier.", 1.0),
            _field("terminal_name", EvidenceRequirement.REQUIRED, "Identity", "Canonical terminal/platform name.", 1.0),
            _field("connection_status", EvidenceRequirement.REQUIRED, "Connectivity", "Current terminal connection state.", 1.0),
            _field("session_active", EvidenceRequirement.CONDITIONAL, "Connectivity", "Whether the evidence session is active.", 0.75),
            _field("platform_build", EvidenceRequirement.OPTIONAL, "Platform", "Platform build/version.", 0.5),
            _field("operating_system", EvidenceRequirement.OPTIONAL, "Platform", "Operating system.", 0.25),
            _field("timezone", EvidenceRequirement.OPTIONAL, "Platform", "Terminal timezone.", 0.25),
            _field("last_heartbeat", EvidenceRequirement.OPTIONAL, "Connectivity", "Latest terminal heartbeat.", 0.5),
        ),
        display_sections=(
            ("Identity", ("terminal_id", "terminal_name", "platform_build")),
            ("Connectivity", ("connection_status", "session_active", "last_heartbeat")),
            ("Environment", ("operating_system", "timezone", "executable_path", "installation_directory")),
        ),
    ),
    "USER": _contract(
        evidence_type="USER",
        model_name="UserEvidence",
        title="Trading User",
        description="Authenticated operator identity associated with the terminal.",
        primary_layer="I — Foundational Trust",
        pillars=("Identity", "Infrastructure"),
        fields=(
            _field("user_id", EvidenceRequirement.REQUIRED, "Identity", "Stable provider user identifier.", 1.0),
            _field("login", EvidenceRequirement.CONDITIONAL, "Identity", "Provider login/account user name.", 0.75),
            _field("display_name", EvidenceRequirement.OPTIONAL, "Identity", "Human-readable operator name.", 0.5),
            _field("permissions", EvidenceRequirement.CONDITIONAL, "Authorization", "Provider permissions granted to the user.", 0.75),
            _field("authentication_method", EvidenceRequirement.OPTIONAL, "Authentication", "Provider authentication mechanism.", 0.5),
            _field("authenticated", EvidenceRequirement.REQUIRED, "Authentication", "Whether the user is authenticated.", 1.0),
            _field("login_time", EvidenceRequirement.OPTIONAL, "Authentication", "Authentication/login timestamp.", 0.5),
        ),
        display_sections=(
            ("Identity", ("user_id", "login", "display_name", "email", "company")),
            ("Authentication", ("authenticated", "authentication_method", "login_time")),
            ("Authorization", ("permissions",)),
        ),
    ),
    "BROKER": _contract(
        evidence_type="BROKER",
        model_name="BrokerEvidence",
        title="Broker",
        description="Canonical financial institution providing trading services.",
        primary_layer="I — Foundational Trust",
        pillars=("Identity", "Infrastructure", "Compliance"),
        fields=(
            _field("broker_id", EvidenceRequirement.REQUIRED, "Identity", "Stable broker identifier.", 1.0),
            _field("broker_name", EvidenceRequirement.REQUIRED, "Identity", "Broker legal/operating name.", 1.0),
            _field("broker_type", EvidenceRequirement.OPTIONAL, "Institution", "Broker operating model/type.", 0.5),
            _field("regulator", EvidenceRequirement.CONDITIONAL, "Regulation", "Regulatory authority where available.", 0.75),
            _field("regulation_number", EvidenceRequirement.CONDITIONAL, "Regulation", "Regulatory registration number.", 0.75),
            _field("country", EvidenceRequirement.OPTIONAL, "Jurisdiction", "Broker jurisdiction.", 0.5),
            _field("execution_model", EvidenceRequirement.OPTIONAL, "Execution", "Execution model exposed by the source.", 0.5),
            _field("liquidity_model", EvidenceRequirement.OPTIONAL, "Execution", "Liquidity model exposed by the source.", 0.5),
        ),
        display_sections=(
            ("Identity", ("broker_id", "broker_name", "legal_name", "brand_name")),
            ("Regulation", ("regulator", "regulation_number", "country")),
            ("Execution", ("execution_model", "liquidity_model", "hedging_supported", "netting_supported")),
        ),
    ),
    "SERVER": _contract(
        evidence_type="SERVER",
        model_name="ServerEvidence",
        title="Trading Server",
        description="Execution/server environment used by the trading platform.",
        primary_layer="I — Foundational Trust",
        pillars=("Infrastructure", "Integrity"),
        fields=(
            _field("server_id", EvidenceRequirement.CONDITIONAL, "Identity", "Provider server identifier.", 0.75),
            _field("server_name", EvidenceRequirement.REQUIRED, "Identity", "Trading server name.", 1.0),
            _field("environment", EvidenceRequirement.REQUIRED, "Environment", "Live/demo/sandbox environment.", 1.0),
            _field("connection_status", EvidenceRequirement.REQUIRED, "Connectivity", "Server connection state.", 1.0),
            _field("server_timezone", EvidenceRequirement.OPTIONAL, "Environment", "Server timezone.", 0.5),
            _field("server_region", EvidenceRequirement.OPTIONAL, "Environment", "Server region.", 0.5),
            _field("last_heartbeat", EvidenceRequirement.OPTIONAL, "Connectivity", "Latest heartbeat.", 0.5),
        ),
        display_sections=(
            ("Identity", ("server_id", "server_name")),
            ("Environment", ("environment", "server_region", "server_timezone", "server_version")),
            ("Connectivity", ("connection_status", "ping_ms", "latency_ms", "last_heartbeat")),
        ),
    ),
    "ACCOUNT": _contract(
        evidence_type="ACCOUNT",
        model_name="AccountEvidence",
        title="Trading Account",
        description="Canonical trading account and operating state.",
        primary_layer="I — Foundational Trust",
        pillars=("Identity", "Financial", "Infrastructure"),
        fields=(
            _field("broker_account_id", EvidenceRequirement.REQUIRED, "Identity", "Provider/broker account identifier.", 1.0),
            _field("account_name", EvidenceRequirement.REQUIRED, "Identity", "Human-readable account name.", 1.0),
            _field("account_state", EvidenceRequirement.REQUIRED, "State", "Live/demo/read-only/etc. state.", 1.0),
            _field("currency", EvidenceRequirement.REQUIRED, "Financial", "Account base currency.", 1.0),
            _field("trading_enabled", EvidenceRequirement.REQUIRED, "Controls", "Whether trading is enabled.", 1.0),
            _field("read_only", EvidenceRequirement.CONDITIONAL, "Controls", "Whether the account is read-only.", 0.75),
            _field("leverage", EvidenceRequirement.CONDITIONAL, "Risk", "Account leverage when exposed.", 0.75),
            _field("margin_mode", EvidenceRequirement.OPTIONAL, "Risk", "Margin mode.", 0.5),
            _field("hedging_enabled", EvidenceRequirement.OPTIONAL, "Risk", "Hedging support/state.", 0.5),
            _field("netting_enabled", EvidenceRequirement.OPTIONAL, "Risk", "Netting support/state.", 0.5),
        ),
        display_sections=(
            ("Identity", ("broker_account_id", "account_name", "account_alias", "account_type")),
            ("State", ("account_state", "trading_enabled", "read_only", "investor_mode")),
            ("Financial", ("currency", "leverage", "margin_mode", "stop_out_mode")),
            ("Ownership", ("owner_name", "owner_company", "broker_id", "server_id", "user_id")),
        ),
    ),
    "BALANCE": _contract(
        evidence_type="BALANCE",
        model_name="BalanceEvidence",
        title="Account Balance",
        description="Synchronized financial balance snapshot.",
        primary_layer="I — Foundational Trust",
        pillars=("Financial", "Risk"),
        fields=(
            _field("account_id", EvidenceRequirement.REQUIRED, "Identity", "Account being measured.", 1.0),
            _field("currency", EvidenceRequirement.REQUIRED, "Identity", "Balance currency.", 1.0),
            _field("snapshot_time", EvidenceRequirement.REQUIRED, "Timing", "Time of balance observation.", 1.0),
            _field("balance", EvidenceRequirement.REQUIRED, "Financial", "Account balance.", 1.0),
            _field("equity", EvidenceRequirement.CONDITIONAL, "Financial", "Equity at snapshot.", 0.75),
            _field("available_funds", EvidenceRequirement.CONDITIONAL, "Financial", "Available funds.", 0.75),
            _field("buying_power", EvidenceRequirement.OPTIONAL, "Risk", "Buying power.", 0.5),
            _field("realized_profit", EvidenceRequirement.OPTIONAL, "Performance", "Realized account profit.", 0.5),
            _field("floating_profit", EvidenceRequirement.OPTIONAL, "Performance", "Floating profit.", 0.5),
        ),
        display_sections=(
            ("Snapshot", ("balance_id", "snapshot_time", "account_id", "currency")),
            ("Financial", ("balance", "equity", "cash", "available_funds", "withdrawable_funds")),
            ("Trading Capacity", ("buying_power", "reserved_funds")),
            ("Performance", ("realized_profit", "floating_profit", "unrealized_profit")),
        ),
    ),
    "MARGIN": _contract(
        evidence_type="MARGIN",
        model_name="MarginEvidence",
        title="Margin State",
        description="Account margin and risk-capacity snapshot.",
        primary_layer="I — Foundational Trust",
        pillars=("Financial", "Risk"),
        fields=(
            _field("account_id", EvidenceRequirement.REQUIRED, "Identity", "Account being measured.", 1.0),
            _field("currency", EvidenceRequirement.REQUIRED, "Identity", "Margin currency.", 1.0),
            _field("snapshot_time", EvidenceRequirement.REQUIRED, "Timing", "Time of margin observation.", 1.0),
            _field("margin_used", EvidenceRequirement.REQUIRED, "Margin", "Margin currently used.", 1.0),
            _field("free_margin", EvidenceRequirement.REQUIRED, "Margin", "Free margin.", 1.0),
            _field("margin_level", EvidenceRequirement.CONDITIONAL, "Margin", "Margin level when exposed.", 0.75),
            _field("initial_margin", EvidenceRequirement.OPTIONAL, "Margin", "Initial margin requirement.", 0.5),
            _field("maintenance_margin", EvidenceRequirement.OPTIONAL, "Margin", "Maintenance margin requirement.", 0.5),
            _field("leverage", EvidenceRequirement.OPTIONAL, "Risk", "Applicable leverage.", 0.5),
        ),
        display_sections=(
            ("Snapshot", ("margin_id", "snapshot_time", "account_id", "currency")),
            ("Margin", ("margin_used", "free_margin", "margin_level", "initial_margin", "maintenance_margin")),
            ("Risk", ("required_margin", "available_margin", "stop_out_level", "margin_call_level", "leverage", "margin_utilization")),
        ),
    ),
    "EQUITY": _contract(
        evidence_type="EQUITY",
        model_name="EquityEvidence",
        title="Account Equity",
        description="Mark-to-market account valuation snapshot.",
        primary_layer="I — Foundational Trust",
        pillars=("Financial", "Risk", "Trading"),
        fields=(
            _field("account_id", EvidenceRequirement.REQUIRED, "Identity", "Account being measured.", 1.0),
            _field("currency", EvidenceRequirement.REQUIRED, "Identity", "Equity currency.", 1.0),
            _field("snapshot_time", EvidenceRequirement.REQUIRED, "Timing", "Time of equity observation.", 1.0),
            _field("current_equity", EvidenceRequirement.REQUIRED, "Financial", "Current account equity.", 1.0),
            _field("current_balance", EvidenceRequirement.CONDITIONAL, "Financial", "Current balance.", 0.75),
            _field("floating_profit", EvidenceRequirement.CONDITIONAL, "Performance", "Floating P&L.", 0.75),
            _field("realized_profit", EvidenceRequirement.OPTIONAL, "Performance", "Realized P&L.", 0.5),
            _field("peak_equity", EvidenceRequirement.OPTIONAL, "Risk", "Peak observed equity.", 0.5),
            _field("account_return_pct", EvidenceRequirement.OPTIONAL, "Performance", "Account return percentage.", 0.5),
        ),
        display_sections=(
            ("Snapshot", ("equity_id", "snapshot_time", "account_id", "currency")),
            ("Equity", ("opening_balance", "current_balance", "current_equity", "peak_equity", "minimum_equity")),
            ("Performance", ("floating_profit", "realized_profit", "unrealized_profit", "daily_profit", "weekly_profit", "monthly_profit", "account_return_pct")),
        ),
    ),
    "BUYING_POWER": _contract(
        evidence_type="BUYING_POWER",
        model_name="BuyingPowerEvidence",
        title="Buying Power",
        description="Capital currently available for additional positions.",
        primary_layer="I — Foundational Trust",
        pillars=("Financial", "Risk"),
        fields=(
            _field("account_id", EvidenceRequirement.REQUIRED, "Identity", "Account being measured.", 1.0),
            _field("currency", EvidenceRequirement.REQUIRED, "Identity", "Buying power currency.", 1.0),
            _field("snapshot_time", EvidenceRequirement.REQUIRED, "Timing", "Observation time.", 1.0),
            _field("buying_power", EvidenceRequirement.REQUIRED, "Capacity", "Current buying power.", 1.0),
            _field("available_margin", EvidenceRequirement.CONDITIONAL, "Capacity", "Available margin.", 0.75),
            _field("available_equity", EvidenceRequirement.CONDITIONAL, "Capacity", "Available equity.", 0.75),
            _field("leverage", EvidenceRequirement.OPTIONAL, "Risk", "Applicable leverage.", 0.5),
        ),
        display_sections=(
            ("Snapshot", ("buying_power_id", "snapshot_time", "account_id", "currency")),
            ("Capacity", ("buying_power", "available_margin", "available_equity", "maximum_position_value")),
            ("Risk", ("leverage", "available_risk")),
        ),
    ),
    "SYMBOL": _contract(
        evidence_type="SYMBOL",
        model_name="SymbolEvidence",
        title="Trading Instrument",
        description="Canonical tradable instrument definition.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Risk", "Financial"),
        fields=(
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Canonical tradable symbol.", 1.0),
            _field("symbol_id", EvidenceRequirement.CONDITIONAL, "Identity", "Provider instrument identifier.", 0.75),
            _field("display_name", EvidenceRequirement.CONDITIONAL, "Identity", "Human-readable symbol name.", 0.75),
            _field("asset_class", EvidenceRequirement.CONDITIONAL, "Classification", "Instrument asset class.", 1.0),
            _field("exchange", EvidenceRequirement.OPTIONAL, "Market", "Execution exchange.", 0.5),
            _field("contract_size", EvidenceRequirement.CONDITIONAL, "Contract", "Contract multiplier/size.", 1.0),
            _field("point_size", EvidenceRequirement.CONDITIONAL, "Contract", "Point/tick pricing unit.", 1.0),
            _field("tick_size", EvidenceRequirement.CONDITIONAL, "Contract", "Minimum price increment.", 1.0),
            _field("tick_value", EvidenceRequirement.CONDITIONAL, "Contract", "Monetary value per tick.", 1.0),
            _field("trading_enabled", EvidenceRequirement.OPTIONAL, "State", "Whether the instrument is tradable.", 0.5),
        ),
        display_sections=(
            ("Identity", ("symbol_id", "symbol", "display_name", "description")),
            ("Classification", ("asset_class", "base_currency", "quote_currency", "margin_currency")),
            ("Contract", ("contract_size", "point_size", "tick_size", "tick_value", "lot_size", "minimum_volume", "maximum_volume", "volume_step")),
            ("Trading State", ("trading_enabled", "short_selling_allowed", "expiration_date", "leverage")),
        ),
    ),
    "PRICE": _contract(
        evidence_type="PRICE",
        model_name="PriceEvidence",
        title="Market Price",
        description="Timestamped market price/quote snapshot.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Risk", "Transparency"),
        fields=(
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Instrument whose price is observed.", 1.0),
            _field("timestamp", EvidenceRequirement.REQUIRED, "Timing", "Price observation time.", 1.0),
            _field("bid", EvidenceRequirement.CONDITIONAL, "Quote", "Bid price when exposed.", 0.75),
            _field("ask", EvidenceRequirement.CONDITIONAL, "Quote", "Ask price when exposed.", 0.75),
            _field("last", EvidenceRequirement.CONDITIONAL, "Price", "Last traded price when exposed.", 0.75),
            _field("spread", EvidenceRequirement.OPTIONAL, "Quote", "Bid/ask spread.", 0.5),
            _field("volume", EvidenceRequirement.OPTIONAL, "Market", "Observed volume.", 0.5),
            _field("market_status", EvidenceRequirement.OPTIONAL, "State", "Market state.", 0.5),
        ),
        display_sections=(
            ("Snapshot", ("price_id", "symbol", "timestamp")),
            ("Quote", ("bid", "ask", "midpoint", "spread")),
            ("Market", ("last", "open", "high", "low", "close", "settlement", "volume", "open_interest")),
            ("Session", ("market_status", "trading_session", "quote_source")),
        ),
    ),
    "ORDER": _contract(
        evidence_type="ORDER",
        model_name="OrderEvidence",
        title="Order",
        description="Provider order instruction and its execution state.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Risk", "Integrity"),
        fields=(
            _field("order_id", EvidenceRequirement.REQUIRED, "Identity", "Stable provider order identifier.", 1.0),
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Instrument being ordered.", 1.0),
            _field("side", EvidenceRequirement.REQUIRED, "Instruction", "Buy/sell direction.", 1.0),
            _field("order_type", EvidenceRequirement.REQUIRED, "Instruction", "Market/limit/stop/etc.", 1.0),
            _field("quantity", EvidenceRequirement.REQUIRED, "Instruction", "Requested order quantity.", 1.0),
            _field("status", EvidenceRequirement.REQUIRED, "Lifecycle", "Current order status.", 1.0),
            _field("filled_quantity", EvidenceRequirement.CONDITIONAL, "Lifecycle", "Filled quantity.", 0.75),
            _field("average_fill_price", EvidenceRequirement.CONDITIONAL, "Execution", "Average fill price when filled.", 0.75),
            _field("remaining_quantity", EvidenceRequirement.CONDITIONAL, "Lifecycle", "Remaining quantity.", 0.5),
            _field("limit_price", EvidenceRequirement.CONDITIONAL, "Instruction", "Limit price for limit orders.", 0.75),
            _field("stop_price", EvidenceRequirement.CONDITIONAL, "Instruction", "Stop price for stop orders.", 0.75),
            _field("time_in_force", EvidenceRequirement.OPTIONAL, "Instruction", "Order time-in-force.", 0.5),
            _field("parent_order_id", EvidenceRequirement.OPTIONAL, "Relationships", "Parent/linked order.", 0.5),
            _field("strategy_id", EvidenceRequirement.OPTIONAL, "Strategy", "Strategy identifier.", 0.5),
        ),
        display_sections=(
            ("Identity", ("order_id", "client_order_id", "parent_order_id", "symbol")),
            ("Instruction", ("side", "order_type", "quantity", "time_in_force", "limit_price", "stop_price")),
            ("Lifecycle", ("status", "filled_quantity", "remaining_quantity", "average_fill_price")),
            ("Costs & Strategy", ("commission", "swap", "comment", "strategy_id")),
        ),
    ),
    "EXECUTION": _contract(
        evidence_type="EXECUTION",
        model_name="ExecutionEvidence",
        title="Execution",
        description="Actual execution/fill event produced by an order.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Integrity", "Transparency"),
        fields=(
            _field("execution_id", EvidenceRequirement.REQUIRED, "Identity", "Stable execution identifier.", 1.0),
            _field("order_id", EvidenceRequirement.REQUIRED, "Relationships", "Parent order identifier.", 1.0),
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Instrument executed.", 1.0),
            _field("side", EvidenceRequirement.REQUIRED, "Execution", "Actual execution direction.", 1.0),
            _field("execution_price", EvidenceRequirement.REQUIRED, "Execution", "Actual fill price.", 1.0),
            _field("execution_quantity", EvidenceRequirement.REQUIRED, "Execution", "Actual executed quantity.", 1.0),
            _field("execution_time", EvidenceRequirement.REQUIRED, "Timing", "Actual fill timestamp.", 1.0),
            _field("execution_type", EvidenceRequirement.CONDITIONAL, "Execution", "Execution event type.", 0.5),
            _field("venue", EvidenceRequirement.CONDITIONAL, "Venue", "Execution venue.", 0.5),
            _field("commission", EvidenceRequirement.CONDITIONAL, "Costs", "Execution commission.", 0.75),
            _field("fees", EvidenceRequirement.CONDITIONAL, "Costs", "Execution fees.", 0.75),
            _field("slippage", EvidenceRequirement.OPTIONAL, "Execution Quality", "Observed execution slippage.", 0.5),
        ),
        display_sections=(
            ("Identity", ("execution_id", "order_id", "execution_reference", "symbol")),
            ("Execution", ("side", "execution_type", "execution_price", "execution_quantity", "execution_time")),
            ("Venue", ("venue", "liquidity")),
            ("Costs & Quality", ("commission", "fees", "taxes", "slippage")),
        ),
    ),
    "DEAL": _contract(
        evidence_type="DEAL",
        model_name="DealEvidence",
        title="Deal / Broker Fill",
        description="Broker-level fill/settlement event where separately exposed.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Financial", "Integrity"),
        fields=(
            _field("deal_id", EvidenceRequirement.REQUIRED, "Identity", "Stable deal identifier.", 1.0),
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Instrument of the deal.", 1.0),
            _field("side", EvidenceRequirement.REQUIRED, "Execution", "Deal direction.", 1.0),
            _field("quantity", EvidenceRequirement.REQUIRED, "Execution", "Deal quantity.", 1.0),
            _field("price", EvidenceRequirement.REQUIRED, "Execution", "Deal price.", 1.0),
            _field("deal_time", EvidenceRequirement.REQUIRED, "Timing", "Deal timestamp.", 1.0),
            _field("execution_id", EvidenceRequirement.CONDITIONAL, "Relationships", "Related execution.", 0.75),
            _field("order_id", EvidenceRequirement.CONDITIONAL, "Relationships", "Related order.", 0.75),
            _field(
                "position_id",
                EvidenceRequirement.CONDITIONAL,
                "Relationships",
                "Related open-position identifier when exposed by the provider.",
                0.75,
            ),
            _field("realized_pnl", EvidenceRequirement.CONDITIONAL, "Financial", "Realized P&L supplied by broker.", 1.0),
            _field("commission", EvidenceRequirement.CONDITIONAL, "Costs", "Commission.", 0.75),
            _field("fee", EvidenceRequirement.CONDITIONAL, "Costs", "Fee.", 0.75),
            _field("swap", EvidenceRequirement.OPTIONAL, "Costs", "Swap/financing cost.", 0.5),
        ),
        display_sections=(
            ("Identity", ("deal_id", "execution_id", "order_id", "position_id", "external_reference", "symbol")),
            ("Execution", ("deal_type", "side", "quantity", "price", "deal_time")),
            ("Financial", ("realized_pnl", "commission", "fee", "swap")),
        ),
    ),
    "TRADE": _contract(
        evidence_type="TRADE",
        model_name="TradeEvidence",
        title="Completed Trade",
        description="Completed trading lifecycle reconstructed or supplied by the provider.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Risk", "Transparency", "Integrity"),
        fields=(
            _field("trade_id", EvidenceRequirement.REQUIRED, "Identity", "Stable canonical trade identifier.", 1.0),
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Instrument traded.", 1.0),
            _field("side", EvidenceRequirement.REQUIRED, "Lifecycle", "Opening trade direction.", 1.0),
            _field("trade_status", EvidenceRequirement.REQUIRED, "Lifecycle", "Completed/derived/native trade state.", 1.0),
            _field("opened_at", EvidenceRequirement.REQUIRED, "Lifecycle", "Trade opening timestamp.", 1.0),
            _field("closed_at", EvidenceRequirement.REQUIRED, "Lifecycle", "Trade closing timestamp.", 1.0),
            _field("volume", EvidenceRequirement.REQUIRED, "Execution", "Matched completed quantity.", 1.0),
            _field("entry_price", EvidenceRequirement.REQUIRED, "Execution", "Entry price.", 1.0),
            _field("exit_price", EvidenceRequirement.REQUIRED, "Execution", "Exit price.", 1.0),
            _field("order_id", EvidenceRequirement.CONDITIONAL, "Relationships", "Entry/primary order reference.", 0.75),
            _field("execution_id", EvidenceRequirement.CONDITIONAL, "Relationships", "Primary execution reference.", 0.75),
            _field("deal_id", EvidenceRequirement.CONDITIONAL, "Relationships", "Deal reference.", 0.5),
            _field("position_id", EvidenceRequirement.CONDITIONAL, "Relationships", "Position reference.", 0.5),
            _field("contract_size", EvidenceRequirement.CONDITIONAL, "Contract", "Contract multiplier.", 1.0),
            _field("point_size", EvidenceRequirement.CONDITIONAL, "Contract", "Point size.", 1.0),
            _field("realized_pnl", EvidenceRequirement.CONDITIONAL, "Financial", "Realized P&L supplied by source.", 1.0),
            _field("net_pnl", EvidenceRequirement.CONDITIONAL, "Financial", "Net P&L supplied by source.", 1.0),
            _field("commission", EvidenceRequirement.CONDITIONAL, "Costs", "Commission supplied by source.", 0.75),
            _field("fees", EvidenceRequirement.CONDITIONAL, "Costs", "Fees supplied by source.", 0.75),
            _field("swap", EvidenceRequirement.OPTIONAL, "Costs", "Swap/financing cost.", 0.5),
            _field("slippage", EvidenceRequirement.OPTIONAL, "Execution Quality", "Observed slippage.", 0.5),
            _field("strategy_id", EvidenceRequirement.OPTIONAL, "Strategy", "Strategy identifier.", 0.5),
            _field("strategy_name", EvidenceRequirement.OPTIONAL, "Strategy", "Strategy name.", 0.25),
        ),
        display_sections=(
            ("Identity", ("trade_id", "broker_trade_id", "trade_reference", "symbol")),
            ("Lifecycle", ("side", "trade_status", "opened_at", "closed_at")),
            ("Execution", ("volume", "entry_price", "exit_price", "average_entry_price", "average_exit_price")),
            ("Contract", ("contract_size", "point_size")),
            ("Financial", ("realized_pnl", "gross_pnl", "net_pnl", "net_profit")),
            ("Costs & Quality", ("commission", "fees", "swap", "slippage")),
            ("Relationships", ("order_id", "execution_id", "deal_id", "position_id", "parent_trade_id")),
            ("Strategy", ("strategy_id", "strategy_name")),
        ),
    ),
    "POSITION": _contract(
        evidence_type="POSITION",
        model_name="PositionEvidence",
        title="Trading Position",
        description="Current or explicitly statused market exposure.",
        primary_layer="II — Operational Trust",
        pillars=("Trading", "Risk", "Financial"),
        fields=(
            _field("position_id", EvidenceRequirement.REQUIRED, "Identity", "Stable position identifier.", 1.0),
            _field("symbol", EvidenceRequirement.REQUIRED, "Identity", "Instrument held.", 1.0),
            _field("side", EvidenceRequirement.REQUIRED, "Exposure", "Long/short exposure direction.", 1.0),
            _field("position_status", EvidenceRequirement.REQUIRED, "Lifecycle", "Open/closed/partial/unknown status.", 1.0),
            _field("quantity", EvidenceRequirement.REQUIRED, "Exposure", "Current position quantity.", 1.0),
            _field("open_price", EvidenceRequirement.REQUIRED, "Exposure", "Position opening/average opening price.", 1.0),
            _field("current_price", EvidenceRequirement.CONDITIONAL, "Marking", "Current marked price.", 0.75),
            _field("average_price", EvidenceRequirement.CONDITIONAL, "Exposure", "Average position price.", 0.75),
            _field("unrealized_pnl", EvidenceRequirement.CONDITIONAL, "Financial", "Current unrealized P&L.", 1.0),
            _field("realized_pnl", EvidenceRequirement.OPTIONAL, "Financial", "Realized P&L related to position.", 0.5),
            _field("margin_used", EvidenceRequirement.CONDITIONAL, "Risk", "Margin used.", 0.75),
            _field("exposure", EvidenceRequirement.CONDITIONAL, "Risk", "Current exposure value.", 0.75),
            _field("created_at", EvidenceRequirement.CONDITIONAL, "Timing", "Position creation/open timestamp.", 0.75),
            _field("updated_at", EvidenceRequirement.OPTIONAL, "Timing", "Latest position update.", 0.5),
            _field("closed_at", EvidenceRequirement.CONDITIONAL, "Timing", "Position close timestamp when status is closed.", 0.75),
        ),
        display_sections=(
            ("Identity", ("position_id", "broker_position_id", "trade_id", "symbol")),
            ("Lifecycle", ("side", "position_status", "created_at", "updated_at", "closed_at")),
            ("Exposure", ("quantity", "open_price", "current_price", "average_price", "exposure")),
            ("Financial", ("unrealized_pnl", "realized_pnl", "gross_pnl", "net_pnl", "overnight_swap")),
            ("Risk", ("margin_used", "risk_percentage", "account_exposure_pct", "floating_drawdown", "maximum_drawdown", "liquidation_price")),
            ("Relationships", ("trade_id", "hedge_group")),
        ),
    ),
    "HISTORY": _contract(
        evidence_type="HISTORY",
        model_name="HistoryEvidence",
        title="Trading History Coverage",
        description="Historical archive/coverage descriptor for synchronized trading activity.",
        primary_layer="III — Verification Trust",
        pillars=("Transparency", "Integrity", "Trading"),
        fields=(
            _field("history_status", EvidenceRequirement.REQUIRED, "Coverage", "History synchronization status.", 1.0),
            _field("from_time", EvidenceRequirement.CONDITIONAL, "Coverage", "Historical coverage start.", 0.75),
            _field("to_time", EvidenceRequirement.CONDITIONAL, "Coverage", "Historical coverage end.", 0.75),
            _field("synchronized_at", EvidenceRequirement.REQUIRED, "Coverage", "History synchronization timestamp.", 1.0),
            _field("total_orders", EvidenceRequirement.REQUIRED, "Counts", "Orders covered.", 1.0),
            _field("total_executions", EvidenceRequirement.REQUIRED, "Counts", "Executions covered.", 1.0),
            _field("total_deals", EvidenceRequirement.REQUIRED, "Counts", "Deals covered.", 1.0),
            _field("total_trades", EvidenceRequirement.REQUIRED, "Counts", "Trades covered.", 1.0),
            _field("total_positions", EvidenceRequirement.REQUIRED, "Counts", "Positions covered.", 1.0),
        ),
        display_sections=(
            ("Coverage", ("history_id", "from_time", "to_time", "synchronized_at", "history_source", "history_status")),
            ("Counts", ("total_orders", "total_executions", "total_deals", "total_trades", "total_positions")),
            ("References", ("orders", "executions", "deals", "trades", "positions")),
            ("Summary", ("summary",)),
        ),
    ),
    "ACTIVITY": _contract(
        evidence_type="ACTIVITY",
        model_name="ActivityEvidence",
        title="Platform Activity",
        description="Operational activity/event emitted by the trading environment.",
        primary_layer="I — Foundational Trust",
        pillars=("Infrastructure", "Governance", "Integrity", "Trust Intelligence"),
        fields=(
            _field("activity_id", EvidenceRequirement.CONDITIONAL, "Identity", "Stable activity identifier.", 0.75),
            _field("activity_type", EvidenceRequirement.REQUIRED, "Classification", "Activity/event type.", 1.0),
            _field("category", EvidenceRequirement.REQUIRED, "Classification", "Activity category.", 0.75),
            _field("severity", EvidenceRequirement.CONDITIONAL, "Severity", "Event severity.", 0.75),
            _field("message", EvidenceRequirement.REQUIRED, "Event", "Human-readable activity message.", 1.0),
            _field("occurred_at", EvidenceRequirement.CONDITIONAL, "Timing", "Activity occurrence time.", 1.0),
            _field("source", EvidenceRequirement.CONDITIONAL, "Source", "Originating subsystem.", 0.75),
            _field("reference_id", EvidenceRequirement.OPTIONAL, "Relationships", "Referenced object/event.", 0.5),
            _field("details", EvidenceRequirement.OPTIONAL, "Event", "Additional event details.", 0.5),
        ),
        display_sections=(
            ("Identity", ("activity_id", "activity_type", "category")),
            ("Event", ("severity", "message", "source", "occurred_at")),
            ("Relationships", ("reference_id", "user_id", "terminal_id", "broker_id", "server_id")),
            ("Details", ("acknowledged", "details")),
        ),
    ),
}


def get_evidence_contract(evidence_or_type: Any) -> EvidenceTypeContract:
    """
    Return the immutable canonical contract for an evidence class/instance.

    ``evidence_or_type`` may be:
      - an Evidence instance,
      - an Evidence subclass,
      - or a string such as ``"TRADE"`` / ``"TradeEvidence"``.
    """
    if evidence_or_type is None:
        raise KeyError("Evidence contract requires an evidence type.")

    if isinstance(evidence_or_type, str):
        key = evidence_or_type.strip().upper()
        if key in EVIDENCE_CONTRACTS:
            return EVIDENCE_CONTRACTS[key]
        if key.endswith("EVIDENCE"):
            key = key[:-8]
        if key in EVIDENCE_CONTRACTS:
            return EVIDENCE_CONTRACTS[key]
        raise KeyError(f"No evidence contract registered for '{evidence_or_type}'.")

    class_name = (
        evidence_or_type.__name__
        if isinstance(evidence_or_type, type)
        else type(evidence_or_type).__name__
    )
    key = class_name.upper()
    if key.endswith("EVIDENCE"):
        key = key[:-8]

    try:
        return EVIDENCE_CONTRACTS[key]
    except KeyError as exc:
        raise KeyError(
            f"No evidence contract registered for '{class_name}'."
        ) from exc


def list_evidence_contracts() -> tuple[EvidenceTypeContract, ...]:
    """Return contracts in canonical registry order."""
    return tuple(EVIDENCE_CONTRACTS.values())


# Validate that every contract's top-level display/completeness fields exist
# on its model class. This catches semantic drift during development.
def validate_evidence_contracts() -> None:
    model_by_type = {
        "TERMINAL": TerminalEvidence,
        "USER": UserEvidence,
        "BROKER": BrokerEvidence,
        "SERVER": ServerEvidence,
        "ACCOUNT": AccountEvidence,
        "BALANCE": BalanceEvidence,
        "MARGIN": MarginEvidence,
        "EQUITY": EquityEvidence,
        "BUYING_POWER": BuyingPowerEvidence,
        "SYMBOL": SymbolEvidence,
        "PRICE": PriceEvidence,
        "ORDER": OrderEvidence,
        "EXECUTION": ExecutionEvidence,
        "DEAL": DealEvidence,
        "TRADE": TradeEvidence,
        "POSITION": PositionEvidence,
        "HISTORY": HistoryEvidence,
        "ACTIVITY": ActivityEvidence,
    }

    for evidence_type, contract in EVIDENCE_CONTRACTS.items():
        model = model_by_type[evidence_type]
        model_fields = {item.name for item in __import__("dataclasses").fields(model)}
        for rule in contract.fields:
            if rule.field not in model_fields:
                raise TypeError(
                    f"{evidence_type} contract references unknown field "
                    f"'{rule.field}' on {model.__name__}."
                )


validate_evidence_contracts()


# ============================================================================
# Desktop Evidence Package
# ============================================================================

@dataclass(slots=True)
class DesktopEvidencePackage:
    """
    Canonical synchronization package produced by every desktop connector.

    Every synchronization cycle produces exactly one evidence package.
    """

    terminal: Optional[TerminalEvidence] = None

    user: Optional[UserEvidence] = None

    broker: Optional[BrokerEvidence] = None

    server: Optional[ServerEvidence] = None

    account: Optional[AccountEvidence] = None

    balance: Optional[BalanceEvidence] = None

    margin: Optional[MarginEvidence] = None

    equity: Optional[EquityEvidence] = None

    buying_power: Optional[BuyingPowerEvidence] = None

    symbols: List[SymbolEvidence] = field(default_factory=list)

    prices: List[PriceEvidence] = field(default_factory=list)

    orders: List[OrderEvidence] = field(default_factory=list)

    executions: List[ExecutionEvidence] = field(default_factory=list)

    deals: List[DealEvidence] = field(default_factory=list)

    trades: List[TradeEvidence] = field(default_factory=list)

    positions: List[PositionEvidence] = field(default_factory=list)

    history: Optional[HistoryEvidence] = None

    activities: List[ActivityEvidence] = field(default_factory=list)

    synchronized_at: datetime = field(default_factory=datetime.utcnow)

    synchronization_id: str = field(default_factory=lambda: str(uuid4()))

    connector_name: Optional[str] = None

    connector_version: Optional[str] = None

    schema_version: str = EVIDENCE_SCHEMA_VERSION

    # ------------------------------------------------------------------------
    # Synchronization Context
    # ------------------------------------------------------------------------

    def iter_evidence(self):
        """
        Iterate over every evidence object contained in this package.

        The package is the canonical synchronization boundary.
        """

        singleton_evidence = (
            self.terminal,
            self.user,
            self.broker,
            self.server,
            self.account,
            self.balance,
            self.margin,
            self.equity,
            self.buying_power,
            self.history,
        )

        for evidence in singleton_evidence:
            if evidence is not None:
                yield evidence

        collections = (
            self.symbols,
            self.prices,
            self.orders,
            self.executions,
            self.deals,
            self.trades,
            self.positions,
            self.activities,
        )

        for collection in collections:
            for evidence in collection:
                if evidence is not None:
                    yield evidence

    def apply_synchronization_context(
        self,
        *,
        status: SynchronizationStatus = SynchronizationStatus.RUNNING,
        synchronized_at: Optional[datetime] = None,
    ) -> None:
        """
        Propagate the package synchronization context to every
        contained evidence object.

        The DesktopEvidencePackage owns the canonical
        synchronization_id for the entire acquisition cycle.
        """

        timestamp = synchronized_at or self.synchronized_at

        for evidence in self.iter_evidence():

            evidence.metadata.synchronization_id = (
                self.synchronization_id
            )

            evidence.metadata.synchronization_status = status

            evidence.metadata.synchronized_at = timestamp


# ============================================================================
# Validation Helpers
# ============================================================================

def validate_evidence(evidence: Evidence) -> bool:
    """
    Basic structural validation for canonical evidence.
    """

    if evidence is None:
        return False

    if evidence.identity is None:
        return False

    if evidence.metadata is None:
        return False

    if evidence.provenance is None:
        return False

    return True


def validate_package(package: DesktopEvidencePackage) -> bool:
    """
    Validate an evidence package before it enters TTL.
    """

    if package is None:
        return False

    for evidence in (
        package.terminal,
        package.user,
        package.broker,
        package.server,
        package.account,
        package.balance,
        package.margin,
        package.equity,
        package.buying_power,
        package.history,
    ):
        if evidence is not None and not validate_evidence(evidence):
            return False

    collections = (
        package.symbols,
        package.prices,
        package.orders,
        package.executions,
        package.deals,
        package.trades,
        package.positions,
        package.activities,
    )

    for collection in collections:
        for item in collection:
            if not validate_evidence(item):
                return False

    return True


# ============================================================================
# Factory Helpers
# ============================================================================

def create_empty_package() -> DesktopEvidencePackage:
    """
    Create an empty institutional evidence package.
    """

    return DesktopEvidencePackage()


# ============================================================================
# Public Exports
# ============================================================================

__all__ = [
    # Identity
    "EvidenceIdentity",
    "EvidenceMetadata",
    "EvidenceProvenance",

    # Base
    "Evidence",
    "InfrastructureEvidence",
    "FinancialEvidence",
    "MarketEvidence",
    "TimeStampedEvidence",
    "PricedEvidence",

    # Infrastructure
    "TerminalEvidence",
    "UserEvidence",
    "BrokerEvidence",
    "ServerEvidence",
    "AccountEvidence",

    # Financial
    "BalanceEvidence",
    "MarginEvidence",
    "EquityEvidence",
    "BuyingPowerEvidence",

    # Market
    "SymbolEvidence",
    "PriceEvidence",
    "OrderEvidence",
    "ExecutionEvidence",
    "DealEvidence",
    "TradeEvidence",
    "PositionEvidence",
    "HistoryEvidence",
    "ActivityEvidence",

    # Evidence Contract Registry
    "EvidenceRequirement",
    "EvidenceFieldContract",
    "EvidenceTypeContract",
    "EVIDENCE_CONTRACTS",
    "get_evidence_contract",
    "list_evidence_contracts",
    "validate_evidence_contracts",

    # Package
    "DesktopEvidencePackage",

    # Helpers
    "validate_evidence",
    "validate_package",
    "create_empty_package",
]