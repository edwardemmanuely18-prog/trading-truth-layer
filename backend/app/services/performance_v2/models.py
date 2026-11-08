
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping


TPS_SCHEMA_VERSION = "2.9"




# Flat quantitative outputs exposed by TPS to downstream Claim Operations/UCS
# consumers.  These names intentionally include both the long-standing TPS
# analytics and the canonical aliases used by claim-specific read models.
# Institutional scores/verdicts (for example risk_score, compliance_score,
# trust_score) are NOT owned by TPS and therefore are deliberately absent.
DERIVED_OUTPUT_KEYS: tuple[str, ...] = (
    "average_execution_price",
    "average_loss",
    "average_win",
    "benchmark_context",
    "bid_ask_quality",
    "cancellation_rate",
    "max_drawdown",
    "execution_consistency",
    "execution_context",
    "execution_cost",
    "execution_count",
    "execution_latency",
    "execution_price_comparison",
    "execution_price_context",
    "expectancy",
    "exposure_utilization",
    "fill_distribution",
    "fill_quality",
    "fill_rate",
    "gross_exposure",
    "gross_loss",
    "gross_profit",
    "holding_duration",
    "loss_rate",
    "mark_to_market",
    "market_regime",
    "market_timing_context",
    "market_volatility",
    "net_exposure",
    "net_profit",
    "open_position_count",
    "order_count",
    "order_lifecycle_duration",
    "order_to_trade_conversion",
    "partial_fill_rate",
    "payoff_ratio",
    "position_concentration",
    "position_turnover",
    "price_validation",
    "profit_factor",
    "quote_freshness",
    "recovery_factor",
    "rejection_rate",
    "relative_performance",
    "sharpe",
    "slippage",
    "sortino",
    "spread",
    "spread_at_execution",
    "strategy_performance",
    "trade_count",
    "trade_duration",
    "trade_frequency",
    "unfilled_rate",
    "unrealized_pnl",
    "valuation_reference",
    "volatility",
    "win_rate",
    # Institutional analytical expansion
    "pnl_distribution",
    "symbol_performance",
    "trade_lifecycle_completeness",
    "order_execution_conversion",
    "execution_trade_conversion",
    "deal_trade_conversion",
    "lifecycle_completeness",
    "equity_return_series",
    "latest_balance",
    "latest_equity",
    "latest_buying_power",
    "latest_margin",
    "latest_cash_balance",
    "total_commission",
    "total_fees",
    "deal_count",
    "data_sufficiency",
    # Canonical aliases aligned with the Evidence Capability vocabulary.
    "drawdown",
    "p_and_l_distribution",
    "symbol_attribution",
    "strategy_attribution",
    "analytical_sufficiency",
    "equity_curve",
    "periodic_returns",
    "equity_growth",
    "return_stability",
    "equity_series_max_drawdown",
    "equity_series_max_drawdown_ratio",
    "return_series_max_drawdown_ratio",
    "price_series_volatility",
)


class PerformanceCalculationMode(str, Enum):
    CLAIM = "claim"
    WORKSPACE = "workspace"



class PerformanceOutputState(str, Enum):
    """Canonical state of one TPS-derived analytical output."""

    COMPUTED = "COMPUTED"
    INSUFFICIENT = "INSUFFICIENT"
    UNAVAILABLE = "UNAVAILABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNKNOWN = "UNKNOWN"


class PerformanceDataState(str, Enum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"


class PerformanceCoverageState(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


class PerformancePeriodType(str, Enum):
    CLAIM = "claim"
    WORKSPACE = "workspace"
    CUSTOM = "custom"


@dataclass(slots=True, frozen=True)
class PerformanceScope:
    """
    Analytical scope supplied by Claim Operations/UCS.

    TPS honors this scope; it does not redefine the claim's inclusion rules.
    """

    workspace_id: int
    claim_schema_id: int | None = None

    period_type: PerformancePeriodType = PerformancePeriodType.CLAIM
    period_start: datetime | None = None
    period_end: datetime | None = None

    member_ids: tuple[int, ...] = ()
    account_ids: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    strategy_tags: tuple[str, ...] = ()

    excluded_trade_ids: tuple[int, ...] = ()
    locked_trade_ids: tuple[int, ...] = ()

    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_claim_scope(self) -> bool:
        return self.claim_schema_id is not None

    @property
    def is_workspace_scope(self) -> bool:
        return self.period_type == PerformancePeriodType.WORKSPACE


@dataclass(slots=True, frozen=True)
class PerformanceMetadata:
    """
    Descriptive metadata for an analytical result.

    This is not a verification or trust score.
    """

    calculation_version: str = TPS_SCHEMA_VERSION
    generated_at: datetime = field(default_factory=datetime.utcnow)

    evidence_object_count: int = 0
    provider_names: tuple[str, ...] = ()
    evidence_types: tuple[str, ...] = ()

    registry_snapshot_id: str | None = None
    registry_version: str | None = None

    metadata: Mapping[str, Any] = field(default_factory=dict)

    # Measurement semantics for each canonical derived output. This is
    # descriptive metadata, not a verification/trust score. Monetary outputs
    # use an explicit ISO 4217 currency code when Currency V2 provides one;
    # no currency code is inferred merely from a price quote or mixed-symbol
    # population.
    derived_output_metadata: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    derived_output_states: Mapping[str, str] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class PerformanceWarning:
    code: str
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class PerformanceLimitation:
    code: str
    message: str
    details: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class PerformanceEvidenceProfile:
    """
    Describes the evidence supplied to TPS.

    TPS reports these facts; it does not determine institutional trust.
    """

    state: PerformanceDataState = PerformanceDataState.UNKNOWN

    total_objects: int = 0

    trading_objects: int = 0
    market_objects: int = 0
    account_financial_objects: int = 0
    financial_infrastructure_objects: int = 0

    providers: tuple[str, ...] = ()
    evidence_types: tuple[str, ...] = ()
    evidence_type_counts: Mapping[str, int] = field(default_factory=dict)
    observed_field_counts: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    semantic_catalog_version: str | None = None

    coverage_state: PerformanceCoverageState = PerformanceCoverageState.UNKNOWN
    coverage_start: datetime | None = None
    coverage_end: datetime | None = None

    reconciliation_state: str | None = None
    freshness_state: str | None = None

    registry_snapshot_id: str | None = None

    limitations: tuple[PerformanceLimitation, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PerformanceContext:
    """
    Canonical V2 input boundary to TPS.

    The evidence is already canonicalized upstream. TPS performs analytics;
    it does not acquire, register, reconcile, adjudicate, or verify evidence.
    """

    scope: PerformanceScope

    # Layer I / II trading-side evidence
    trades: tuple[Any, ...] = ()
    orders: tuple[Any, ...] = ()
    executions: tuple[Any, ...] = ()
    deals: tuple[Any, ...] = ()
    positions: tuple[Any, ...] = ()
    deposits: tuple[Any, ...] = ()
    withdrawals: tuple[Any, ...] = ()
    activities: tuple[Any, ...] = ()
    history: tuple[Any, ...] = ()
    dividend_income: tuple[Any, ...] = ()
    fee_commissions: tuple[Any, ...] = ()
    adjustments: tuple[Any, ...] = ()
    accounts: tuple[Any, ...] = ()
    instruments: tuple[Any, ...] = ()
    gateway: tuple[Any, ...] = ()
    sessions: tuple[Any, ...] = ()
    authentications: tuple[Any, ...] = ()
    endpoints: tuple[Any, ...] = ()
    connections: tuple[Any, ...] = ()

    # Market evidence
    symbols: tuple[Any, ...] = ()
    prices: tuple[Any, ...] = ()
    quotes: tuple[Any, ...] = ()
    market_data: tuple[Any, ...] = ()

    # Account financial evidence
    balances: tuple[Any, ...] = ()
    equities: tuple[Any, ...] = ()
    margins: tuple[Any, ...] = ()
    buying_power: tuple[Any, ...] = ()

    # Financial infrastructure evidence
    cash_balances: tuple[Any, ...] = ()
    cash_transfers: tuple[Any, ...] = ()
    funding_events: tuple[Any, ...] = ()
    settlement_instructions: tuple[Any, ...] = ()
    settlement_confirmations: tuple[Any, ...] = ()
    custody_holdings: tuple[Any, ...] = ()
    corporate_actions: tuple[Any, ...] = ()
    bank_statements: tuple[Any, ...] = ()
    letters_of_credit: tuple[Any, ...] = ()
    bank_guarantees: tuple[Any, ...] = ()
    collateral: tuple[Any, ...] = ()
    payments: tuple[Any, ...] = ()

    # Institutional/IEC source objects and producer-reported metrics are first-
    # class inventory items, never implicit trade lifecycle records or TPS outputs.
    institutional_source_records: tuple[Any, ...] = ()
    source_metrics: tuple[Any, ...] = ()
    unmapped_source_evidence: tuple[Any, ...] = ()

    # Upstream context state
    evidence_profile: PerformanceEvidenceProfile = field(
        default_factory=PerformanceEvidenceProfile
    )
    reconciliation_context: Mapping[str, Any] = field(default_factory=dict)
    coverage_context: Mapping[str, Any] = field(default_factory=dict)
    freshness_context: Mapping[str, Any] = field(default_factory=dict)

    warnings: tuple[PerformanceWarning, ...] = ()
    limitations: tuple[PerformanceLimitation, ...] = ()

    metadata: Mapping[str, Any] = field(default_factory=dict)

    # Shared CNS context supplied by Claim Operations. TPS does not create
    # or refresh currency normalization in the governed V2 path.
    normalized_calculation_context: Any | None = None

    # Canonical, approved point/period observations mapped for TPS series
    # interpretation. Appended to preserve the positional order of the
    # pre-existing public PerformanceContext constructor fields.
    time_series_observations: tuple[Any, ...] = ()

    @property
    def workspace_id(self) -> int:
        return self.scope.workspace_id

    @property
    def claim_schema_id(self) -> int | None:
        return self.scope.claim_schema_id

    def trading_objects(self) -> tuple[Any, ...]:
        return (
            *self.trades,
            *self.orders,
            *self.executions,
            *self.deals,
            *self.positions,
        )

    def supplementary_evidence_objects(self) -> tuple[Any, ...]:
        return (
            *self.deposits, *self.withdrawals, *self.activities, *self.history,
            *self.dividend_income, *self.fee_commissions, *self.adjustments,
            *self.accounts, *self.instruments, *self.gateway, *self.sessions,
            *self.authentications, *self.endpoints, *self.connections,
        )

    def market_objects(self) -> tuple[Any, ...]:
        return (
            *self.symbols,
            *self.prices,
            *self.quotes,
            *self.market_data,
        )

    def account_financial_objects(self) -> tuple[Any, ...]:
        return (
            *self.balances,
            *self.equities,
            *self.margins,
            *self.buying_power,
            *self.cash_balances,
        )

    def financial_infrastructure_objects(self) -> tuple[Any, ...]:
        return (
            *self.cash_transfers,
            *self.funding_events,
            *self.settlement_instructions,
            *self.settlement_confirmations,
            *self.custody_holdings,
            *self.corporate_actions,
            *self.bank_statements,
            *self.letters_of_credit,
            *self.bank_guarantees,
            *self.collateral,
            *self.payments,
        )

    def source_native_inventory(self) -> tuple[Any, ...]:
        """Return producer-owned / unmapped objects without reclassifying them."""
        return (*self.institutional_source_records, *self.source_metrics, *self.unmapped_source_evidence)

    def all_evidence_objects(self) -> tuple[Any, ...]:
        """Return unique evidence objects, not repeated semantic collection views.

        The same IEC evidence ID can be present in the source-native inventory
        and in one approved TPS projection collection. Preserve every anonymous
        object, but count identified evidence only once.
        """
        candidates = (
            *self.trading_objects(),
            *self.market_objects(),
            *self.account_financial_objects(),
            *self.financial_infrastructure_objects(),
            *self.supplementary_evidence_objects(),
            *self.time_series_observations,
            *self.source_native_inventory(),
        )
        seen_ids: set[str] = set()
        unique: list[Any] = []
        for item in candidates:
            def read_identifier(name: str) -> Any:
                if isinstance(item, Mapping):
                    return item.get(name)
                return getattr(item, name, None)

            evidence_id = (
                read_identifier("canonical_evidence_id")
                or read_identifier("source_evidence_id")
                or read_identifier("evidence_id")
                or read_identifier("id")
            )
            if evidence_id is not None:
                normalized_id = str(evidence_id)
                if normalized_id in seen_ids:
                    continue
                seen_ids.add(normalized_id)
            unique.append(item)
        return tuple(unique)


@dataclass(slots=True, frozen=True)
class ProfitabilityMetrics:
    net_profit: float = 0.0
    gross_profit: float = 0.0
    gross_loss: float = 0.0
    # None means the ratio is not mathematically computable (for example,
    # positive gross profit with no observed gross loss).
    profit_factor: float | None = None
    expectancy: float = 0.0


@dataclass(slots=True, frozen=True)
class WinLossMetrics:
    trade_count: int = 0
    winning_trades: int = 0
    losing_trades: int = 0

    win_rate: float = 0.0
    loss_rate: float = 0.0

    average_win: float | None = None
    average_loss: float | None = None
    payoff_ratio: float | None = None


@dataclass(slots=True, frozen=True)
class RiskMetrics:
    max_drawdown: float | None = None
    recovery_factor: float | None = None

    # Risk-adjusted return statistics.
    #
    # These remain None when the supplied evidence does not provide a
    # sufficiently valid return series. Zero is not used to represent
    # "not computable".
    volatility: float | None = None
    sharpe: float | None = None
    sortino: float | None = None

    latest_equity: float | None = None
    latest_margin: float | None = None
    latest_exposure: float | None = None


@dataclass(slots=True, frozen=True)
class ExecutionMetrics:
    execution_count: int = 0
    deal_count: int = 0

    average_slippage: float | None = None
    total_commission: float = 0.0
    total_fees: float = 0.0


@dataclass(slots=True, frozen=True)
class CapitalMetrics:
    latest_balance: float | None = None
    latest_equity: float | None = None
    latest_buying_power: float | None = None
    latest_margin: float | None = None
    latest_cash_balance: float | None = None

    capital_return: float | None = None


@dataclass(slots=True, frozen=True)
class ExposureMetrics:
    open_position_count: int = 0
    latest_exposure: float | None = None
    gross_exposure: float | None = None
    net_exposure: float | None = None


@dataclass(slots=True, frozen=True)
class PerformanceAttribution:
    by_symbol: Mapping[str, float] = field(default_factory=dict)
    by_strategy: Mapping[str, float] = field(default_factory=dict)
    by_provider: Mapping[str, float] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class ClaimPerformanceMetrics:
    """
    Canonical performance metrics for a single UCS-defined claim.
    """

    claim_schema_id: int
    workspace_id: int

    profitability: ProfitabilityMetrics
    win_loss: WinLossMetrics
    risk: RiskMetrics
    capital: CapitalMetrics
    execution: ExecutionMetrics
    exposure: ExposureMetrics
    attribution: PerformanceAttribution

    performance_band: str

    evidence_profile: PerformanceEvidenceProfile
    metadata: PerformanceMetadata

    warnings: tuple[PerformanceWarning, ...] = ()
    limitations: tuple[PerformanceLimitation, ...] = ()
    derived_outputs: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class WorkspacePerformanceMetrics:
    """
    Generalized performance state for all eligible claims in a workspace.

    Aggregation semantics are explicit and are not equivalent to averaging
    arbitrary claim-level ratios.
    """

    workspace_id: int
    claim_count: int

    profitability: ProfitabilityMetrics
    win_loss: WinLossMetrics
    risk: RiskMetrics
    capital: CapitalMetrics
    execution: ExecutionMetrics
    exposure: ExposureMetrics
    attribution: PerformanceAttribution

    performance_band: str

    evidence_profile: PerformanceEvidenceProfile
    metadata: PerformanceMetadata

    warnings: tuple[PerformanceWarning, ...] = ()
    limitations: tuple[PerformanceLimitation, ...] = ()
    derived_outputs: Mapping[str, Any] = field(default_factory=dict)


@dataclass(slots=True, frozen=True)
class PerformanceResult:
    """
    Internal canonical TPS result.

    Either claim_metrics or workspace_metrics is populated according to the
    requested calculation mode.
    """

    mode: PerformanceCalculationMode
    claim_metrics: ClaimPerformanceMetrics | None = None
    workspace_metrics: WorkspacePerformanceMetrics | None = None

    metadata: PerformanceMetadata = field(default_factory=PerformanceMetadata)
    warnings: tuple[PerformanceWarning, ...] = ()
    limitations: tuple[PerformanceLimitation, ...] = ()
