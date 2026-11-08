from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone
from math import sqrt
from typing import Any

from .models import (
    CapitalMetrics,
    ClaimPerformanceMetrics,
    ExecutionMetrics,
    ExposureMetrics,
    PerformanceAttribution,
    PerformanceCalculationMode,
    PerformanceContext,
    PerformanceEvidenceProfile,
    PerformanceLimitation,
    PerformanceMetadata,
    PerformanceOutputState,
    PerformanceResult,
    PerformanceWarning,
    ProfitabilityMetrics,
    RiskMetrics,
    WorkspacePerformanceMetrics,
)
from .performance_context import validate_performance_context
from .temporal_interpretation import analyze_temporal_evidence


# Python syntax workaround avoided below by defining the actual import cleanly.
from .models import WinLossMetrics, DERIVED_OUTPUT_KEYS


def _read_path(obj: Any, path: str) -> Any:
    """
    Read a flat/dotted field from the bounded canonical evidence envelope.

    TPS receives already-canonical Evidence Registry projections, but durable
    records can legitimately expose the same explicit field in one of several
    typed containers (for example ``trading``, ``trade``, ``custom_fields`` or
    ``canonical_payload``).  This helper follows those known containers only;
    it deliberately does not perform an unrestricted recursive search.
    """
    if obj is None:
        return None

    def step(current: Any, part: str) -> Any:
        if current is None:
            return None
        if isinstance(current, Mapping):
            return current.get(part)
        return getattr(current, part, None)

    def exact(container: Any, requested_path: str) -> Any:
        current = container
        for part in requested_path.split("."):
            current = step(current, part)
            if current is None:
                return None
        return current

    # First honour the exact requested path.
    value = exact(obj, path)
    if value is not None:
        return value

    if "." in path:
        return None

    # Known top-level canonical sections.  Keep this list bounded so TPS never
    # starts searching arbitrary provider payloads.
    sections = (
        "financial", "execution", "trade", "trading", "position",
        "timing", "instrument", "market", "pricing", "quote",
        "identity", "provenance", "metadata", "provider",
        "custom_fields", "source_record",
    )

    for section in sections:
        value = step(step(obj, section), path)
        if value is not None:
            return value

    # Some Registry projections retain the canonical payload as an envelope.
    # Search its bounded semantic sections, plus direct payload fields.
    for envelope_name in ("canonical_payload", "raw_payload"):
        envelope = step(obj, envelope_name)
        if envelope is None:
            continue

        value = step(envelope, path)
        if value is not None:
            return value

        for section in sections:
            value = step(step(envelope, section), path)
            if value is not None:
                return value

    return None


def _number(
    obj: Any,
    names: Sequence[str],
) -> float | None:
    for name in names:
        raw = _read_path(obj, name)
        if raw is None:
            continue

        try:
            return float(raw)
        except (TypeError, ValueError):
            continue

    return None


def _text(obj: Any, names: Sequence[str]) -> str | None:
    for name in names:
        raw = _read_path(obj, name)
        if raw is not None:
            text = str(raw).strip()
            if text:
                return text

    return None





def risk_drawdown_is_zero_or_unknown(context: PerformanceContext) -> bool:
    """Return true when trade/equity evidence exists but no valid drawdown is established."""
    return bool(context.trades or context.equities or context.time_series_observations)


_OUTPUT_UNIT_SPECS: dict[str, dict[str, Any]] = {
    # Counts / frequencies
    "trade_count": {"unit": "COUNT", "evidence_basis": ("TRADE",)},
    "order_count": {"unit": "COUNT", "evidence_basis": ("ORDER",)},
    "execution_count": {"unit": "COUNT", "evidence_basis": ("EXECUTION",)},
    "deal_count": {"unit": "COUNT", "evidence_basis": ("DEAL",)},
    "open_position_count": {"unit": "COUNT", "evidence_basis": ("POSITION",)},
    "symbol_count": {"unit": "COUNT", "evidence_basis": ("TRADE", "ORDER", "EXECUTION", "POSITION")},
    "winning_trades": {"unit": "COUNT", "evidence_basis": ("TRADE",)},
    "losing_trades": {"unit": "COUNT", "evidence_basis": ("TRADE",)},
    "trade_frequency": {"unit": "COUNT_PER_DAY", "evidence_basis": ("TRADE",)},
    # Monetary amounts
    "net_profit": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "gross_profit": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "gross_loss": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "expectancy": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "average_win": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "average_loss": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "max_drawdown": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE", "EQUITY", "TIME_SERIES_OBSERVATION")},
    "equity_curve": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("EQUITY", "TIME_SERIES_OBSERVATION")},
    "periodic_returns": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("EQUITY", "TIME_SERIES_OBSERVATION")},
    "equity_growth": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("EQUITY", "TIME_SERIES_OBSERVATION")},
    "return_stability": {"unit": "RATIO", "evidence_basis": ("EQUITY", "TIME_SERIES_OBSERVATION")},
    "equity_series_max_drawdown": {"unit": "CURRENCY", "evidence_basis": ("TIME_SERIES_OBSERVATION",)},
    "equity_series_max_drawdown_ratio": {"unit": "RATIO", "evidence_basis": ("TIME_SERIES_OBSERVATION",)},
    "return_series_max_drawdown_ratio": {"unit": "RATIO", "evidence_basis": ("TIME_SERIES_OBSERVATION",)},
    "price_series_volatility": {"unit": "RETURN_STDDEV", "evidence_basis": ("TIME_SERIES_OBSERVATION",)},
    "drawdown": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE", "EQUITY")},
    "gross_exposure": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("POSITION",)},
    "net_exposure": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("POSITION",)},
    "unrealized_pnl": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("POSITION",)},
    "latest_balance": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("BALANCE",)},
    "latest_equity": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("EQUITY",)},
    "latest_buying_power": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("BALANCE", "EQUITY")},
    "latest_margin": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("MARGIN",)},
    "latest_cash_balance": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("BALANCE",)},
    "execution_cost": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("EXECUTION", "DEAL")},
    "total_commission": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("EXECUTION", "DEAL")},
    "total_fees": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("EXECUTION", "DEAL")},
    "mark_to_market": {"unit": "CURRENCY", "currency_source": "reporting_currency", "evidence_basis": ("POSITION", "PRICE")},
    # Ratios / rates
    "profit_factor": {"unit": "RATIO", "evidence_basis": ("TRADE",)},
    "payoff_ratio": {"unit": "RATIO", "evidence_basis": ("TRADE",)},
    "win_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("TRADE",)},
    "loss_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("TRADE",)},
    "fill_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER", "EXECUTION")},
    "unfilled_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER", "EXECUTION")},
    "partial_fill_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER", "EXECUTION")},
    "cancellation_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER",)},
    "rejection_rate": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER",)},
    "order_to_trade_conversion": {"unit": "RATIO", "evidence_basis": ("ORDER", "TRADE")},
    # Context/quality outputs with deterministic calculations defined below.
    "execution_context": {
        "unit": "PRICE_DELTA",
        "currency_source": "mixed_or_instrument_quote",
        "evidence_basis": ("EXECUTION", "QUOTE"),
    },
    "fill_distribution": {
        "unit": "FILL_DISTRIBUTION",
        "evidence_basis": ("ORDER", "EXECUTION"),
    },
    "fill_quality": {
        "unit": "RATE",
        "display_unit": "%",
        "evidence_basis": ("ORDER", "EXECUTION"),
    },
    "market_volatility": {
        "unit": "RETURN_STDDEV",
        "evidence_basis": ("PRICE", "MARKET_DATA"),
    },
    "market_regime": {
        "unit": "STATE",
        "evidence_basis": ("PRICE", "MARKET_DATA"),
    },
    "market_timing_context": {
        "unit": "SCORE",
        "evidence_basis": ("TRADE",),
    },
    "position_turnover": {
        "unit": "RATIO",
        "evidence_basis": ("TRADE", "POSITION"),
    },
    "price_validation": {
        "unit": "RATE",
        "display_unit": "%",
        "evidence_basis": ("PRICE",),
    },
    "benchmark_context": {
        "unit": "BENCHMARK_CONTEXT",
        "evidence_basis": ("PRICE", "MARKET_DATA"),
    },
    "order_execution_conversion": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER", "EXECUTION")},
    "execution_trade_conversion": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("EXECUTION", "TRADE")},
    "deal_trade_conversion": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("DEAL", "TRADE")},
    "lifecycle_completeness": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("ORDER", "EXECUTION", "TRADE", "DEAL")},
    "trade_lifecycle_completeness": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("TRADE",)},
    "position_concentration": {"unit": "RATIO", "evidence_basis": ("POSITION",)},
    "exposure_utilization": {"unit": "RATIO", "evidence_basis": ("POSITION", "BALANCE", "EQUITY")},
    "capital_return": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("BALANCE", "EQUITY")},
    "relative_performance": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("MARKET_DATA", "PRICE")},
    "bid_ask_quality": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("QUOTE",)},
    "execution_consistency": {"unit": "RATIO", "evidence_basis": ("EXECUTION", "DEAL")},
    # Durations / timing
    "trade_duration": {"unit": "SECONDS", "evidence_basis": ("TRADE",)},
    "holding_duration": {"unit": "SECONDS", "evidence_basis": ("POSITION",)},
    "order_lifecycle_duration": {"unit": "SECONDS", "evidence_basis": ("ORDER",)},
    "execution_latency": {"unit": "MILLISECONDS", "evidence_basis": ("ORDER", "EXECUTION", "DEAL")},
    "quote_freshness": {"unit": "SECONDS", "evidence_basis": ("QUOTE",)},
    # Price / instrument units (not forcibly converted into reporting currency)
    "average_execution_price": {"unit": "PRICE_QUOTE", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("EXECUTION", "DEAL")},
    "slippage": {"unit": "PRICE_DELTA", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("EXECUTION", "ORDER")},
    "execution_price_context": {"unit": "PRICE_DELTA", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("EXECUTION", "QUOTE")},
    "execution_price_comparison": {"unit": "PRICE_DELTA", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("EXECUTION", "PRICE")},
    "spread": {"unit": "PRICE_DELTA", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("QUOTE",)},
    "spread_at_execution": {"unit": "PRICE_DELTA", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("QUOTE", "EXECUTION")},
    "valuation_reference": {"unit": "PRICE_QUOTE", "currency_source": "mixed_or_instrument_quote", "evidence_basis": ("PRICE",)},
    # Risk-return
    "volatility": {"unit": "RETURN_STDDEV", "evidence_basis": ("TRADE", "EQUITY")},
    "sharpe": {"unit": "RATIO", "evidence_basis": ("TRADE", "EQUITY")},
    "sortino": {"unit": "RATIO", "evidence_basis": ("TRADE", "EQUITY")},
    "recovery_factor": {"unit": "RATIO", "evidence_basis": ("TRADE", "EQUITY")},
    # Structured analytical outputs
    "pnl_distribution": {"unit": "CURRENCY_SERIES_SUMMARY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "symbol_performance": {"unit": "CURRENCY_BY_SYMBOL", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "strategy_performance": {"unit": "CURRENCY_BY_STRATEGY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "equity_return_series": {"unit": "RETURN_SERIES_SUMMARY", "evidence_basis": ("EQUITY",)},
    "equity_curve": {"unit": "CURRENCY_SERIES", "currency_source": "reporting_currency", "evidence_basis": ("EQUITY",)},
    "periodic_returns": {"unit": "RATE_SERIES", "evidence_basis": ("EQUITY",)},
    "equity_growth": {"unit": "RATE", "display_unit": "%", "evidence_basis": ("EQUITY",)},
    "return_stability": {"unit": "RETURN_STDDEV", "evidence_basis": ("EQUITY",)},
    "data_sufficiency": {"unit": "DIAGNOSTIC_STATE", "evidence_basis": ("ALL_SUPPLIED_EVIDENCE",)},
    "analytical_sufficiency": {"unit": "DIAGNOSTIC_STATE", "evidence_basis": ("ALL_SUPPLIED_EVIDENCE",)},
    "p_and_l_distribution": {"unit": "CURRENCY_SERIES_SUMMARY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "symbol_attribution": {"unit": "CURRENCY_BY_SYMBOL", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
    "strategy_attribution": {"unit": "CURRENCY_BY_STRATEGY", "currency_source": "reporting_currency", "evidence_basis": ("TRADE",)},
}

class TradingPerformanceEngine:
    """
    Canonical V2 TPS engine.

    One engine handles both:
        - claim-scoped performance
        - workspace-generalized performance

    The engine consumes PerformanceContext only.
    """

    VERSION = "2.9"

    def compute(
        self,
        context: PerformanceContext,
        *,
        mode: PerformanceCalculationMode | None = None,
        claim_contexts: Sequence[PerformanceContext] | None = None,
    ) -> PerformanceResult:
        validate_performance_context(context)

        resolved_mode = mode or self._resolve_mode(context)

        if resolved_mode == PerformanceCalculationMode.CLAIM:
            return self._compute_claim(context)

        return self._compute_workspace(
            context,
            claim_contexts=claim_contexts,
        )

    def _resolve_mode(
        self,
        context: PerformanceContext,
    ) -> PerformanceCalculationMode:
        if context.scope.is_claim_scope:
            return PerformanceCalculationMode.CLAIM
        return PerformanceCalculationMode.WORKSPACE

    def _compute_claim(
        self,
        context: PerformanceContext,
    ) -> PerformanceResult:
        (
            profitability,
            win_loss,
            risk,
            capital,
            execution,
            exposure,
            attribution,
        ) = self._calculate_state(context)

        warnings, limitations = self._build_quality_messages(context)

        derived_outputs = self._calculate_derived_outputs(
            context,
            profitability=profitability,
            win_loss=win_loss,
            risk=risk,
            capital=capital,
            execution=execution,
            exposure=exposure,
        )
        # Source-state observations remain DAS-owned. TPS may use them as
        # calculation inputs but must not publish a competing raw-value owner.
        derived_outputs = {
            key: value
            for key, value in derived_outputs.items()
            if key not in {
                "latest_balance",
                "latest_equity",
                "latest_buying_power",
                "latest_margin",
                "latest_cash_balance",
                "exposure",
                "gross_exposure",
                "net_exposure",
                "leverage",
                "margin_utilization",
            }
        }
        risk_integrity = self._build_claim_risk_integrity_diagnostics(
            context,
            risk=risk,
        )

        metadata = self._metadata(
            context,
            derived_outputs=derived_outputs,
            metadata_overrides={
                "risk_integrity": risk_integrity,
            },
        )

        metrics = ClaimPerformanceMetrics(
            claim_schema_id=self._require_claim_id(context),
            workspace_id=context.workspace_id,
            profitability=profitability,
            win_loss=win_loss,
            risk=risk,
            capital=capital,
            execution=execution,
            exposure=exposure,
            attribution=attribution,
            performance_band=self._performance_band(
                profitability.profit_factor
            ),
            evidence_profile=context.evidence_profile,
            metadata=metadata,
            warnings=warnings,
            limitations=limitations,
            derived_outputs=derived_outputs,
        )

        return PerformanceResult(
            mode=PerformanceCalculationMode.CLAIM,
            claim_metrics=metrics,
            metadata=metadata,
            warnings=warnings,
            limitations=limitations,
        )

    def _compute_workspace(
        self,
        context: PerformanceContext,
        *,
        claim_contexts: Sequence[PerformanceContext] | None,
    ) -> PerformanceResult:
        contexts = tuple(claim_contexts or (context,))

        for item in contexts:
            validate_performance_context(item)

        (
            profitability,
            win_loss,
            risk,
            capital,
            execution,
            exposure,
            attribution,
        ) = self._aggregate_workspace_state(contexts)

        warnings, limitations = self._build_quality_messages(context)

        if not claim_contexts:
            limitations = tuple(
                list(limitations)
                + [
                    PerformanceLimitation(
                        code="WORKSPACE_SOURCE_SCOPE",
                        message=(
                            "Workspace calculation used the supplied workspace "
                            "context directly. Claim-level aggregation was "
                            "not requested."
                        ),
                    )
                ]
            )

        derived_outputs = self._calculate_derived_outputs_for_contexts(
            contexts,
            profitability=profitability,
            win_loss=win_loss,
            risk=risk,
            capital=capital,
            execution=execution,
            exposure=exposure,
        )
        metadata = self._metadata(
            context,
            evidence_object_count=sum(
                len(item.all_evidence_objects())
                for item in contexts
            ),
            derived_outputs=derived_outputs,
        )


        metrics = WorkspacePerformanceMetrics(
            workspace_id=context.workspace_id,
            claim_count=len(contexts),
            profitability=profitability,
            win_loss=win_loss,
            risk=risk,
            capital=capital,
            execution=execution,
            exposure=exposure,
            attribution=attribution,
            performance_band=self._performance_band(
                profitability.profit_factor
            ),
            evidence_profile=context.evidence_profile,
            metadata=metadata,
            warnings=warnings,
            limitations=tuple(limitations),
            derived_outputs=derived_outputs,
        )

        return PerformanceResult(
            mode=PerformanceCalculationMode.WORKSPACE,
            workspace_metrics=metrics,
            metadata=metadata,
            warnings=warnings,
            limitations=tuple(limitations),
        )

    def _calculate_state(self, context: PerformanceContext):
        profitability = self._calculate_profitability(context.trades)
        win_loss = self._calculate_win_loss(context.trades)
        risk = self._calculate_risk(context)
        capital = self._calculate_capital(context)
        execution = self._calculate_execution(context)
        exposure = self._calculate_exposure(context)
        attribution = self._calculate_attribution(context)

        return (
            profitability,
            win_loss,
            risk,
            capital,
            execution,
            exposure,
            attribution,
        )

    def _calculate_profitability(
        self,
        trades: Iterable[Any],
    ) -> ProfitabilityMetrics:
        pnl = self._pnl_values(trades)

        wins = [value for value in pnl if value > 0]
        losses = [value for value in pnl if value < 0]

        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        net_profit = sum(pnl)

        profit_factor = (
            gross_profit / gross_loss
            if gross_loss > 0
            else None
        )

        expectancy = (
            net_profit / len(pnl)
            if pnl
            else 0.0
        )

        return ProfitabilityMetrics(
            net_profit=net_profit,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            profit_factor=profit_factor,
            expectancy=expectancy,
        )

    def _calculate_win_loss(
        self,
        trades: Iterable[Any],
    ) -> WinLossMetrics:
        pnl = self._pnl_values(trades)
        wins = [value for value in pnl if value > 0]
        losses = [value for value in pnl if value < 0]

        count = len(pnl)
        winning_count = len(wins)
        losing_count = len(losses)

        average_win = (
            sum(wins) / winning_count
            if winning_count
            else None
        )
        average_loss = (
            abs(sum(losses)) / losing_count
            if losing_count
            else None
        )

        return WinLossMetrics(
            trade_count=count,
            winning_trades=winning_count,
            losing_trades=losing_count,
            win_rate=(
                winning_count / count
                if count
                else 0.0
            ),
            loss_rate=(
                losing_count / count
                if count
                else 0.0
            ),
            average_win=average_win,
            average_loss=average_loss,
            payoff_ratio=(
                average_win / average_loss
                if average_win is not None and average_loss is not None and average_loss > 0
                else None
            ),
        )

    @classmethod
    def _chronological_records(
        cls,
        records: Iterable[Any],
        timestamp_names: Sequence[str],
    ) -> list[Any]:
        """Order a record sequence chronologically when every record exposes a usable timestamp.

        Risk and return statistics are sequence-sensitive. Registry projections may retain
        source records inside ``source_record`` rather than at the top level, so timestamp
        discovery must traverse that bounded envelope. If chronology cannot be established
        for the complete sequence, the original evidence order is preserved rather than
        fabricating missing timestamps.
        """
        items = list(records)
        if len(items) < 2:
            return items

        stamped: list[tuple[int, Any, datetime | None]] = [
            (index, item, cls._timestamp(item, timestamp_names))
            for index, item in enumerate(items)
        ]
        if any(timestamp is None for _, _, timestamp in stamped):
            return items

        stamped.sort(key=lambda entry: (entry[2], entry[0]))
        return [item for _, item, _ in stamped]

    @classmethod
    def _ordered_records_with_status(
        cls,
        records: Iterable[Any],
        timestamp_names: Sequence[str],
    ) -> tuple[list[Any], str]:
        """Order path-sensitive evidence only when the sequence is established.

        Complete timestamps take precedence. A complete, unique explicit
        sequence number is an acceptable fallback. Incomplete evidence is
        returned in its received order for diagnostics only; callers must not
        calculate path-dependent metrics from that order.
        """
        items = list(records)
        if len(items) < 2:
            return items, "SINGLE_OR_EMPTY_SEQUENCE"

        stamped = [
            (index, item, cls._timestamp(item, timestamp_names))
            for index, item in enumerate(items)
        ]
        sequenced: list[tuple[int, Any, int]] = []
        for index, item in enumerate(items):
            raw = _read_path(item, "observation_sequence")
            if raw is None:
                raw = _read_path(item, "event_sequence")
            if raw is None:
                raw = _read_path(item, "sequence_number")
            if raw is None or isinstance(raw, bool):
                sequenced = []
                break
            try:
                sequence = int(raw)
            except (TypeError, ValueError, OverflowError):
                sequenced = []
                break
            sequenced.append((index, item, sequence))

        has_unique_sequence = (
            len(sequenced) == len(items)
            and len({entry[2] for entry in sequenced}) == len(items)
        )

        if all(timestamp is not None for _, _, timestamp in stamped):
            # A timestamp tie is not a fully ordered event sequence. Use an
            # explicit unique source sequence to resolve ties; never let
            # Registry retrieval order silently determine a path-dependent
            # result such as drawdown or latest state.
            timestamp_values = [timestamp for _, _, timestamp in stamped]
            if len(set(timestamp_values)) == len(timestamp_values):
                stamped.sort(key=lambda entry: (entry[2], entry[0]))
                return [item for _, item, _ in stamped], "TIMESTAMP_ORDERED"
            if has_unique_sequence:
                sequence_by_index = {index: sequence for index, _item, sequence in sequenced}
                stamped.sort(key=lambda entry: (entry[2], sequence_by_index[entry[0]], entry[0]))
                return [item for _, item, _ in stamped], "TIMESTAMP_AND_SEQUENCE_ORDERED"
            return items, "CHRONOLOGY_AMBIGUOUS_DUPLICATE_TIMESTAMP"

        if has_unique_sequence:
            sequenced.sort(key=lambda entry: (entry[2], entry[0]))
            return [item for _, item, _ in sequenced], "SEQUENCE_ORDERED"

        return items, "CHRONOLOGY_INCOMPLETE"

    def _calculate_risk(
        self,
        context: PerformanceContext,
    ) -> RiskMetrics:
        # Risk statistics are path-dependent. Source/Registry arrival order is
        # never an acceptable substitute for event chronology. Incomplete or
        # ambiguous sequences may support non-path-dependent counts, but not
        # drawdown, recovery or latest-state calculations.
        #
        # For claim-scoped performance, the trade population is the governed
        # performance population. Workspace-level equity snapshots can contain
        # broader account-state movements and must not contaminate a claim's
        # trading risk statistics.
        claim_trade_path = bool(getattr(context.scope, "is_claim_scope", False))

        ordered_trades, trade_order_state = self._ordered_records_with_status(
            context.trades,
            (
                "closed_at",
                "close_time",
                "exit_time",
                "event_time",
                "executed_at",
                "timestamp",
                "opened_at",
                "open_time",
                "entry_time",
                "created_at",
            ),
        )
        pnl = self._pnl_values(ordered_trades)

        running = 0.0
        peak = 0.0
        max_drawdown: float | None = 0.0 if pnl and not trade_order_state.startswith("CHRONOLOGY_") else None

        if max_drawdown is not None:
            for value in pnl:
                running += value
                peak = max(peak, running)
                max_drawdown = max(
                    max_drawdown,
                    peak - running,
                )

        ordered_equities, equity_order_state = self._ordered_records_with_status(
            context.equities,
            (
                "timestamp",
                "as_of",
                "observation_time",
                "observed_at",
                "snapshot_time",
                "event_time",
                "created_at",
                "updated_at",
            ),
        )
        if equity_order_state.startswith("CHRONOLOGY_"):
            ordered_equities = []
        equity_values = [
            value
            for item in ordered_equities
            if (
                value := _number(
                    item,
                    ("equity", "account_equity", "value", "market_value", "financial.equity", "financial.value", "financial.market_value"),
                )
            ) is not None
        ]

        latest_equity = equity_values[-1] if equity_values else None

        if equity_values and not claim_trade_path:
            equity_peak = equity_values[0]
            equity_drawdown = 0.0

            for value in equity_values:
                equity_peak = max(equity_peak, value)
                equity_drawdown = max(
                    equity_drawdown,
                    equity_peak - value,
                )

            max_drawdown = (
                equity_drawdown
                if max_drawdown is None
                else max(max_drawdown, equity_drawdown)
            )

        ordered_margins, margin_order_state = self._ordered_records_with_status(
            context.margins,
            (
                "timestamp",
                "as_of",
                "observation_time",
                "observed_at",
                "snapshot_time",
                "event_time",
                "created_at",
                "updated_at",
            ),
        )
        if margin_order_state.startswith("CHRONOLOGY_"):
            ordered_margins = []
        margin_values = [
            value
            for item in ordered_margins
            if (
                value := _number(
                    item,
                    ("margin_used", "posted_margin", "required_margin", "financial.margin_used", "financial.posted_margin", "financial.required_margin"),
                )
            ) is not None
        ]

        ordered_positions, position_order_state = self._ordered_records_with_status(
            context.positions,
            ("timestamp", "as_of", "observation_time", "observed_at", "snapshot_time", "event_time", "created_at", "updated_at"),
        )
        exposure = (
            self._latest_exposure(ordered_positions)
            if not position_order_state.startswith("CHRONOLOGY_")
            else None
        )

        return_series = self._build_return_series(
            context,
            pnl=pnl,
            equity_values=equity_values,
        )
        temporal_profile = analyze_temporal_evidence(context)

        eligible_raw_series = [
            item for item in temporal_profile.get("series", ())
            if item.get("origin") == "APPROVED_MAPPED_RAW_SERIES"
            and item.get("state") in {"READY_FOR_SERIES_ANALYSIS", "PARTIAL_SCOPE_COVERAGE"}
            and isinstance(item.get("calculated_outputs"), Mapping)
        ]
        # A single canonical return/equity series can support non-annualized
        # risk statistics. Multiple independent series are not silently pooled.
        if len(eligible_raw_series) == 1:
            series_item = eligible_raw_series[0]
            calculated = series_item.get("calculated_outputs") or {}
            if series_item.get("canonical_semantic") == "RETURN":
                observed_returns = calculated.get("observed_returns")
                if isinstance(observed_returns, list) and len(observed_returns) >= 2:
                    return_series = [float(value) for value in observed_returns]
            elif series_item.get("canonical_semantic") == "EQUITY":
                observed_returns = calculated.get("periodic_returns")
                if isinstance(observed_returns, list) and len(observed_returns) >= 2:
                    return_series = [float(value) for value in observed_returns]
                # Use the independently ordered, in-scope equity path when no
                # valid trade chronology exists. Preserve drawdown currency basis.
                if trade_order_state.startswith("CHRONOLOGY_") or not pnl:
                    series_drawdown = calculated.get("max_drawdown_amount")
                    if isinstance(series_drawdown, (int, float)):
                        max_drawdown = float(series_drawdown)
                if not equity_values:
                    observed_equity = calculated.get("observed_equity_values")
                    if isinstance(observed_equity, list) and observed_equity:
                        latest_equity = float(observed_equity[-1])

        volatility, sharpe, sortino = self._calculate_risk_adjusted_metrics(
            return_series
        )

        return RiskMetrics(
            max_drawdown=max_drawdown,
            recovery_factor=(
                sum(pnl) / max_drawdown
                if max_drawdown is not None and max_drawdown > 0
                else None
            ),
            volatility=volatility,
            sharpe=sharpe,
            sortino=sortino,
            latest_equity=latest_equity,
            latest_margin=(
                margin_values[-1]
                if margin_values
                else None
            ),
            latest_exposure=exposure,
        )


    @classmethod
    def _build_return_series(
        cls,
        context: PerformanceContext,
        *,
        pnl: Sequence[float],
        equity_values: Sequence[float],
    ) -> list[float]:
        """
        Build the strongest return series supported by the supplied evidence.

        Preference order:

        1. Observed equity-to-equity returns when an equity series exists.
        2. Trade P&L normalized by an observed starting capital anchor.
        3. Trade P&L normalized by each trade's observed notional when no
        portfolio capital anchor exists.

        The third mode produces a per-trade return series. It is deliberately
        non-annualized because the PerformanceContext does not guarantee a
        uniform observation frequency.
        """

        # --------------------------------------------------------------
        # 1. Claim-scoped preference: governed trade P&L returns
        # --------------------------------------------------------------
        if context.scope.is_claim_scope:
            starting_capital = cls._starting_capital(context)
            if (
                starting_capital is not None
                and starting_capital != 0
                and len(pnl) >= 2
            ):
                return [
                    value / abs(starting_capital)
                    for value in pnl
                ]

        # --------------------------------------------------------------
        # 2. Workspace preference: observed equity-to-equity returns
        # --------------------------------------------------------------
        if len(equity_values) >= 3:
            returns: list[float] = []

            for previous, current in zip(
                equity_values,
                equity_values[1:],
            ):
                if previous == 0:
                    continue

                returns.append(
                    (current - previous) / abs(previous)
                )

            if len(returns) >= 2:
                return returns

        # --------------------------------------------------------------
        # 3. Fallback: trade P&L / observed starting capital
        # --------------------------------------------------------------
        starting_capital = TradingPerformanceEngine._starting_capital(
            context
        )

        if (
            starting_capital is not None
            and starting_capital != 0
            and len(pnl) >= 2
        ):
            return [
                value / abs(starting_capital)
                for value in pnl
            ]

        # --------------------------------------------------------------
        # 4. Fallback: trade P&L / observed trade notional
        #
        # This does not invent a portfolio capital base. Each return is
        # supported by the trade's own observed economic scale.
        # --------------------------------------------------------------
        trade_returns: list[float] = []

        ordered_trades = cls._chronological_records(
            context.trades,
            (
                "closed_at", "close_time", "exit_time", "timestamp",
                "event_time", "opened_at", "open_time", "entry_time", "created_at",
            ),
        )

        for trade in ordered_trades:
            trade_pnl = _number(
                trade,
                (
                    "net_pnl",
                    "net_profit",
                    "realized_pnl",
                ),
            )

            trade_notional = TradingPerformanceEngine._notional(trade)

            if (
                trade_pnl is None
                or trade_notional is None
                or trade_notional == 0
            ):
                continue

            trade_returns.append(
                trade_pnl / abs(trade_notional)
            )

        if len(trade_returns) >= 2:
            return trade_returns

        return []   

    @classmethod
    def _starting_capital(
        cls,
        context: PerformanceContext,
    ) -> float | None:
        """Return the claim/workspace opening capital anchor supported by scope.

        For a bounded claim period, use the latest capital observation at or
        before the claim start when available; otherwise use the first usable
        observation inside the period. This prevents a stale pre-scope or tiny
        unrelated account state from becoming the denominator for claim returns.
        """

        # Normalize the claim boundary through the same canonical timestamp
        # parser used for Registry observations. PerformanceContext scope
        # boundaries may arrive as ISO strings while observed evidence
        # timestamps are already normalized datetimes; comparing the two
        # directly raises a TypeError and stops TPS materialization.
        scope_start = cls._timestamp(
            context.scope,
            ("period_start",),
        )

        def select_anchor(records: Sequence[Any], value_names: Sequence[str]) -> float | None:
            ordered, order_state = cls._ordered_records_with_status(
                records,
                (
                    "observation_time",
                    "observed_at",
                    "timestamp",
                    "as_of",
                    "event_time",
                    "created_at",
                    "updated_at",
                ),
            )
            if len(ordered) > 1 and order_state.startswith("CHRONOLOGY_"):
                return None
            candidates: list[tuple[datetime | None, float]] = []
            for item in ordered:
                value = _number(item, value_names)
                if value is None or value == 0:
                    continue
                timestamp = cls._timestamp(
                    item,
                    (
                        "timestamp",
                        "as_of",
                        "observed_at",
                        "event_time",
                        "created_at",
                        "updated_at",
                    ),
                )
                candidates.append((timestamp, value))

            if not candidates:
                return None

            if scope_start is not None:
                before = [item for item in candidates if item[0] is not None and item[0] <= scope_start]
                if before:
                    return before[-1][1]
                after = [item for item in candidates if item[0] is not None and item[0] > scope_start]
                if after:
                    return after[0][1]

            return candidates[0][1]

        balance = select_anchor(
            context.balances,
            ("balance", "ledger_balance", "available_balance"),
        )
        if balance is not None:
            return balance

        return select_anchor(
            context.equities,
            ("equity", "account_equity", "value", "market_value"),
        )

    @staticmethod
    def _calculate_risk_adjusted_metrics(
        returns: Sequence[float],
    ) -> tuple[
        float | None,
        float | None,
        float | None,
    ]:
        """
        Calculate volatility, Sharpe and Sortino from one return series.

        The statistics are non-annualized.

        Volatility:
            sample standard deviation of periodic returns.

        Sharpe:
            mean return / return volatility, using a zero excess-return
            benchmark because TPS currently has no claim-level risk-free-rate
            input.

        Sortino:
            mean return divided by downside deviation relative to zero.
        """
        if len(returns) < 2:
            return None, None, None

        mean_return = sum(returns) / len(returns)

        variance = sum(
            (value - mean_return) ** 2
            for value in returns
        ) / (len(returns) - 1)

        volatility = sqrt(
            max(variance, 0.0)
        )

        sharpe = (
            mean_return / volatility
            if volatility > 0
            else None
        )

        downside_squared = sum(
            min(value, 0.0) ** 2
            for value in returns
        )

        downside_deviation = sqrt(
            downside_squared / len(returns)
        )

        sortino = (
            mean_return / downside_deviation
            if downside_deviation > 0
            else None
        )

        return (
            volatility,
            sharpe,
            sortino,
        )

    def _calculate_capital(
        self,
        context: PerformanceContext,
    ) -> CapitalMetrics:
        balance = self._latest(
            context.balances,
            ("balance", "ledger_balance", "available_balance", "financial.balance", "financial.ledger_balance", "financial.available_balance"),
        )
        equity = self._latest(
            context.equities,
            ("equity", "value", "market_value", "financial.equity", "financial.value", "financial.market_value"),
        )
        equity_from_temporal_series = False
        if equity is None:
            temporal_series = [
                item for item in analyze_temporal_evidence(context).get("series", ())
                if item.get("origin") == "APPROVED_MAPPED_RAW_SERIES"
                and item.get("canonical_semantic") == "EQUITY"
                and item.get("state") in {"READY_FOR_SERIES_ANALYSIS", "PARTIAL_SCOPE_COVERAGE", "SINGLE_OBSERVATION"}
                and item.get("latest_observation_value") is not None
            ]
            # Do not pool separate accounts or portfolios into one capital value.
            if len(temporal_series) == 1:
                equity = float(temporal_series[0]["latest_observation_value"])
                equity_from_temporal_series = True
        buying_power = self._latest(
            context.buying_power,
            ("buying_power", "available", "available_balance", "financial.buying_power", "financial.available", "financial.available_balance"),
        )
        margin = self._latest(
            context.margins,
            ("margin_used", "posted_margin", "required_margin", "financial.margin_used", "financial.posted_margin", "financial.required_margin"),
        )
        cash = self._latest(
            context.cash_balances,
            ("available_balance", "ledger_balance", "booked_balance", "financial.available_balance", "financial.ledger_balance", "financial.booked_balance"),
        )

        capital_return = None
        if not equity_from_temporal_series and balance and balance != 0 and equity is not None:
            capital_return = (equity - balance) / abs(balance)

        return CapitalMetrics(
            latest_balance=balance,
            latest_equity=equity,
            latest_buying_power=buying_power,
            latest_margin=margin,
            latest_cash_balance=cash,
            capital_return=capital_return,
        )

    def _calculate_execution(
        self,
        context: PerformanceContext,
    ) -> ExecutionMetrics:
        source = (*context.executions, *context.deals)

        slippage = [
            value
            for item in source
            if (
                value := _number(item, ("slippage",))
            ) is not None
        ]

        commissions = [
            value
            for item in source
            if (
                value := _number(item, ("commission",))
            ) is not None
        ]

        fees = [
            value
            for item in source
            if (
                value := _number(item, ("fees", "fee"))
            ) is not None
        ]

        return ExecutionMetrics(
            execution_count=len(context.executions),
            deal_count=len(context.deals),
            average_slippage=(
                sum(slippage) / len(slippage)
                if slippage
                else None
            ),
            total_commission=sum(commissions),
            total_fees=sum(fees),
        )

    def _calculate_exposure(
        self,
        context: PerformanceContext,
    ) -> ExposureMetrics:
        values = [
            value
            for position in context.positions
            if (
                value := _number(
                    position,
                    (
                        "notional_value",
                        "market_value",
                        "exposure",
                    ),
                )
            ) is not None
        ]

        latest_exposure = values[-1] if values else None
        if latest_exposure is None:
            temporal_series = [
                item for item in analyze_temporal_evidence(context).get("series", ())
                if item.get("origin") == "APPROVED_MAPPED_RAW_SERIES"
                and item.get("canonical_semantic") == "EXPOSURE"
                and item.get("state") in {"READY_FOR_SERIES_ANALYSIS", "PARTIAL_SCOPE_COVERAGE", "SINGLE_OBSERVATION"}
                and item.get("latest_observation_value") is not None
            ]
            if len(temporal_series) == 1:
                latest_exposure = float(temporal_series[0]["latest_observation_value"])

        return ExposureMetrics(
            open_position_count=len(context.positions),
            latest_exposure=latest_exposure,
            gross_exposure=(sum(abs(value) for value in values) if values else None),
            net_exposure=(sum(values) if values else None),
        )

    @classmethod
    def _calculate_attribution(
        cls,
        context: PerformanceContext,
    ) -> PerformanceAttribution:
        by_symbol: dict[str, float] = defaultdict(float)
        by_strategy: dict[str, float] = defaultdict(float)
        by_provider: dict[str, float] = defaultdict(float)

        for trade in context.trades:
            pnl = _number(
                trade,
                ("net_pnl", "net_profit", "realized_pnl"),
            )
            if pnl is None:
                pnl = 0.0

            symbol = _text(trade, ("symbol", "instrument", "asset", "instrument.symbol"))
            strategy = _text(
                trade,
                ("strategy_tag", "strategy", "strategy_id", "trading.strategy_tag"),
            )
            provider = _text(
                trade,
                ("provider_name", "provider", "source_system", "metadata.provider.provider_name"),
            )

            if symbol:
                by_symbol[symbol] += pnl
            if strategy:
                by_strategy[strategy] += pnl
            if provider:
                by_provider[provider] += pnl

        return PerformanceAttribution(
            by_symbol=dict(by_symbol),
            by_strategy=dict(by_strategy),
            by_provider=dict(by_provider),
        )

    def _aggregate_workspace_state(
        self,
        contexts: Sequence[PerformanceContext],
    ):
        """
        Aggregate raw additive components across eligible claim contexts.

        Ratios are recomputed from aggregate numerator/denominator inputs
        rather than averaged from claim ratios.
        """

        profitability_values = [
            self._calculate_profitability(ctx.trades)
            for ctx in contexts
        ]
        win_loss_values = [
            self._calculate_win_loss(ctx.trades)
            for ctx in contexts
        ]

        net_profit = sum(item.net_profit for item in profitability_values)
        gross_profit = sum(item.gross_profit for item in profitability_values)
        gross_loss = sum(item.gross_loss for item in profitability_values)

        profit_factor = (
            gross_profit / gross_loss
            if gross_loss > 0
            else None
        )

        total_trades = sum(
            item.trade_count
            for item in win_loss_values
        )
        winning = sum(
            item.winning_trades
            for item in win_loss_values
        )
        losing = sum(
            item.losing_trades
            for item in win_loss_values
        )
        average_win_numerator = sum(
            (item.average_win or 0.0) * item.winning_trades
            for item in win_loss_values
        )
        average_loss_numerator = sum(
            (item.average_loss or 0.0) * item.losing_trades
            for item in win_loss_values
        )

        average_win = (
            average_win_numerator / winning
            if winning
            else None
        )
        average_loss = (
            average_loss_numerator / losing
            if losing
            else None
        )

        expectancy = (
            net_profit / total_trades
            if total_trades
            else 0.0
        )

        profitability = ProfitabilityMetrics(
            net_profit=net_profit,
            gross_profit=gross_profit,
            gross_loss=gross_loss,
            profit_factor=profit_factor,
            expectancy=expectancy,
        )

        win_loss = WinLossMetrics(
            trade_count=total_trades,
            winning_trades=winning,
            losing_trades=losing,
            win_rate=(
                winning / total_trades
                if total_trades
                else 0.0
            ),
            loss_rate=(
                losing / total_trades
                if total_trades
                else 0.0
            ),
            average_win=average_win,
            average_loss=average_loss,
            payoff_ratio=(
                average_win / average_loss
                if average_win is not None and average_loss is not None and average_loss > 0
                else None
            ),
        )

        risk_values = [
            self._calculate_risk(ctx)
            for ctx in contexts
        ]

        computable_drawdowns = [
            item.max_drawdown for item in risk_values
            if item.max_drawdown is not None
        ]
        max_drawdown = max(computable_drawdowns) if computable_drawdowns else None

        workspace_returns: list[float] = []

        for ctx in contexts:
            pnl = self._pnl_values(ctx.trades)

            equity_values = [
                value
                for item in ctx.equities
                if (
                    value := _number(
                        item,
                        (
                            "equity",
                            "value",
                            "market_value",
                        ),
                    )
                ) is not None
            ]

            workspace_returns.extend(
                self._build_return_series(
                    ctx,
                    pnl=pnl,
                    equity_values=equity_values,
                )
            )

        volatility, sharpe, sortino = (
            self._calculate_risk_adjusted_metrics(
                workspace_returns
            )
        )

        risk = RiskMetrics(
            max_drawdown=max_drawdown,
            recovery_factor=(
                net_profit / max_drawdown
                if max_drawdown is not None and max_drawdown > 0
                else None
            ),
            volatility=volatility,
            sharpe=sharpe,
            sortino=sortino,
            latest_equity=self._latest_workspace_value(
                [item.latest_equity for item in risk_values]
            ),
            latest_margin=self._latest_workspace_value(
                [item.latest_margin for item in risk_values]
            ),
            latest_exposure=self._latest_workspace_value(
                [item.latest_exposure for item in risk_values]
            ),
        )

        capital_values = [
            self._calculate_capital(ctx)
            for ctx in contexts
        ]

        capital = CapitalMetrics(
            latest_balance=self._latest_workspace_value(
                [item.latest_balance for item in capital_values]
            ),
            latest_equity=self._latest_workspace_value(
                [item.latest_equity for item in capital_values]
            ),
            latest_buying_power=self._latest_workspace_value(
                [item.latest_buying_power for item in capital_values]
            ),
            latest_margin=self._latest_workspace_value(
                [item.latest_margin for item in capital_values]
            ),
            latest_cash_balance=self._latest_workspace_value(
                [item.latest_cash_balance for item in capital_values]
            ),
            capital_return=self._weighted_capital_return(
                capital_values
            ),
        )

        execution_values = [
            self._calculate_execution(ctx)
            for ctx in contexts
        ]

        execution = ExecutionMetrics(
            execution_count=sum(
                item.execution_count for item in execution_values
            ),
            deal_count=sum(
                item.deal_count for item in execution_values
            ),
            average_slippage=self._weighted_average(
                [
                    (item.average_slippage, item.execution_count)
                    for item in execution_values
                ]
            ),
            total_commission=sum(
                item.total_commission
                for item in execution_values
            ),
            total_fees=sum(
                item.total_fees
                for item in execution_values
            ),
        )

        exposure_values = [
            self._calculate_exposure(ctx)
            for ctx in contexts
        ]

        exposure = ExposureMetrics(
            open_position_count=sum(
                item.open_position_count
                for item in exposure_values
            ),
            latest_exposure=self._latest_workspace_value(
                [item.latest_exposure for item in exposure_values]
            ),
            gross_exposure=(
                sum(
                    item.gross_exposure
                    for item in exposure_values
                    if item.gross_exposure is not None
                )
                if any(item.gross_exposure is not None for item in exposure_values)
                else None
            ),
            net_exposure=(
                sum(
                    item.net_exposure
                    for item in exposure_values
                    if item.net_exposure is not None
                )
                if any(item.net_exposure is not None for item in exposure_values)
                else None
            ),
        )

        attribution = self._aggregate_attribution(contexts)

        return (
            profitability,
            win_loss,
            risk,
            capital,
            execution,
            exposure,
            attribution,
        )

    def _aggregate_attribution(
        self,
        contexts: Sequence[PerformanceContext],
    ) -> PerformanceAttribution:
        symbols: dict[str, float] = defaultdict(float)
        strategies: dict[str, float] = defaultdict(float)
        providers: dict[str, float] = defaultdict(float)

        for context in contexts:
            attribution = self._calculate_attribution(context)

            for key, value in attribution.by_symbol.items():
                symbols[key] += value
            for key, value in attribution.by_strategy.items():
                strategies[key] += value
            for key, value in attribution.by_provider.items():
                providers[key] += value

        return PerformanceAttribution(
            by_symbol=dict(symbols),
            by_strategy=dict(strategies),
            by_provider=dict(providers),
        )

    # ------------------------------------------------------------------
    # Canonical derived-output layer
    # ------------------------------------------------------------------

    @staticmethod
    def _timestamp(obj: Any, names: Sequence[str]) -> datetime | None:
        for name in names:
            raw = _read_path(obj, name)
            if raw is None:
                continue
            if isinstance(raw, datetime):
                value = raw
            elif isinstance(raw, str):
                text = raw.strip()
                if not text:
                    continue
                try:
                    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
                except ValueError:
                    continue
            else:
                continue

            # Keep all analytic time arithmetic timezone-consistent.
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            else:
                value = value.astimezone(timezone.utc)
            return value
        return None

    @staticmethod
    def _status(obj: Any) -> str | None:
        value = _text(obj, ("status", "state", "order_state", "execution_state", "fill_state"))
        return value.upper() if value else None

    @staticmethod
    def _ordered_quantity(obj: Any) -> float | None:
        return _number(
            obj,
            (
                "quantity",
                "qty",
                "volume",
                "order_quantity",
                "volume_initial",
                "ordered_quantity",
                "quantity_ordered",
                "requested_quantity",
                "initial_quantity",
                "instruction.quantity",
                "order.quantity",
                "trading.quantity",
            ),
        )

    @staticmethod
    def _quantity(obj: Any) -> float | None:
        return _number(
            obj,
            (
                "quantity",
                "qty",
                "volume",
                "order_quantity",
                "filled_quantity",
                "fill_quantity",
            ),
        )

    @staticmethod
    def _filled_execution_quantity(obj: Any) -> float | None:
        return _number(
            obj,
            (
                "execution_quantity",
                "executed_quantity",
                "executed_qty",
                "fill_quantity",
                "filled_quantity",
                "filled_qty",
                "filled_volume",
                "quantity_filled",
                "execution.quantity",
                "fill.quantity",
                "fill.qty",
            ),
        )

    @staticmethod
    def _filled_quantity(obj: Any) -> float | None:
        return _number(
            obj,
            (
                "filled_quantity",
                "fill_quantity",
                "filled_qty",
                "executed_quantity",
                "executed_qty",
                "filled_volume",
                "volume_filled",
                "volume_executed",
                "quantity_filled",
                "fill.quantity",
                "fill.qty",
                "trading.filled_quantity",
            ),
        )

    @staticmethod
    def _price(obj: Any) -> float | None:
        return _number(
            obj,
            (
                "price",
                "point_in_time_price",
                "price_value",
                "last_price",
                "mark_price",
                "mid_price",
                "execution_price",
                "fill_price",
                "entry_price",
                "exit_price",
                "current_price",
                "market_price",
                "close_price",
                "close",
                "value",
                "trading.price",
                "pricing.price",
                "pricing.value",
                "market.price",
            ),
        )

    @staticmethod
    def _notional(obj: Any) -> float | None:
        value = _number(obj, ("notional_value", "notional", "market_value", "exposure", "trading.notional_value"))
        if value is not None:
            return value
        qty = TradingPerformanceEngine._quantity(obj)
        price = TradingPerformanceEngine._price(obj)
        if qty is not None and price is not None:
            return qty * price
        return None

    @staticmethod
    def _mean(values: Sequence[float]) -> float | None:
        return sum(values) / len(values) if values else None

    @staticmethod
    def _sample_std(values: Sequence[float]) -> float | None:
        if len(values) < 2:
            return None
        mean = sum(values) / len(values)
        return sqrt(max(sum((x - mean) ** 2 for x in values) / (len(values) - 1), 0.0))

    @classmethod
    def _average_duration_seconds(cls, objects: Sequence[Any], start_names: Sequence[str], end_names: Sequence[str]) -> float | None:
        durations: list[float] = []
        for obj in objects:
            start = cls._timestamp(obj, start_names)
            end = cls._timestamp(obj, end_names)
            if start is None or end is None:
                continue
            value = (end - start).total_seconds()
            if value >= 0:
                durations.append(value)
        return cls._mean(durations)

    @classmethod
    def _build_price_returns(cls, objects: Sequence[Any]) -> list[float]:
        points: list[tuple[datetime, float]] = []
        for obj in objects:
            price = cls._price(obj)
            ts = cls._timestamp(obj, ("timestamp", "price_timestamp", "time", "price_time", "observed_at", "created_at", "event_time", "timing.timestamp", "timing.observed_at"))
            if price is not None and price > 0 and ts is not None:
                points.append((ts, price))
        points.sort(key=lambda x: x[0])
        returns: list[float] = []
        for (_, previous), (_, current) in zip(points, points[1:]):
            if previous > 0:
                returns.append((current - previous) / previous)
        return returns


    @staticmethod
    def _identifier(obj: Any, names: Sequence[str]) -> str | None:
        value = _text(obj, names)
        return value if value else None

    @classmethod
    def _linked_ratio(
        cls,
        numerator_objects: Sequence[Any],
        denominator_objects: Sequence[Any],
        numerator_id_names: Sequence[str],
        denominator_id_names: Sequence[str],
    ) -> float | None:
        if not numerator_objects or not denominator_objects:
            return None

        denominator_ids = {
            identifier
            for obj in denominator_objects
            if (identifier := cls._identifier(obj, denominator_id_names)) is not None
        }
        if not denominator_ids:
            return None

        linked = 0
        seen = 0
        for obj in numerator_objects:
            identifier = cls._identifier(obj, numerator_id_names)
            if identifier is None:
                continue
            seen += 1
            if identifier in denominator_ids:
                linked += 1

        return linked / seen if seen else None

    @classmethod
    def _pnl_distribution(
        cls,
        pnl: Sequence[float],
    ) -> dict[str, Any] | None:
        if not pnl:
            return None

        ordered = sorted(pnl)

        def percentile(q: float) -> float:
            if len(ordered) == 1:
                return ordered[0]
            index = (len(ordered) - 1) * q
            lower = int(index)
            upper = min(lower + 1, len(ordered) - 1)
            fraction = index - lower
            return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction

        return {
            "observations": len(ordered),
            "minimum": ordered[0],
            "maximum": ordered[-1],
            "mean": sum(ordered) / len(ordered),
            "median": percentile(0.50),
            "p25": percentile(0.25),
            "p75": percentile(0.75),
            "p95": percentile(0.95),
            "positive_observations": sum(value > 0 for value in ordered),
            "negative_observations": sum(value < 0 for value in ordered),
            "zero_observations": sum(value == 0 for value in ordered),
        }

    @classmethod
    def _equity_return_summary(
        cls,
        context: PerformanceContext,
        pnl: Sequence[float],
        equity_values: Sequence[float],
    ) -> dict[str, Any] | None:
        del pnl
        if len(equity_values) < 3:
            return None

        returns: list[float] = []
        for previous, current in zip(equity_values, equity_values[1:]):
            if previous == 0:
                continue
            returns.append((current - previous) / abs(previous))

        if len(returns) < 2:
            return None

        cumulative = 1.0
        for value in returns:
            cumulative *= 1.0 + value

        return {
            "observation_count": len(returns),
            "minimum_return": min(returns),
            "maximum_return": max(returns),
            "mean_return": sum(returns) / len(returns),
            "cumulative_return": cumulative - 1.0,
            "method": (
                "OBSERVED_EQUITY_RETURNS",
            ),
        }

    @staticmethod
    def _serialize_scope_datetime(value: Any) -> str | None:
        if value is None:
            return None

        if isinstance(value, str):
            return value

        isoformat = getattr(value, "isoformat", None)
        if callable(isoformat):
            return isoformat()

        return str(value)

    @classmethod
    def _data_sufficiency(
        cls,
        context: PerformanceContext,
        *,
        outputs: Mapping[str, Any],
        equity_values: Sequence[float],
    ) -> dict[str, Any]:
        claim_type = str(
            context.scope.metadata.get("claim_type", "")
            if isinstance(context.scope.metadata, Mapping)
            else ""
        ).strip().upper()

        # Trading is an operational-performance claim. Its sufficiency diagnostic
        # should describe only evidence that belongs to the Trading analytical
        # contract. Balance/equity/margin/buying-power are owned by Financial/Risk
        # claim domains and must not appear as missing Trading inputs merely because
        # they are available elsewhere in the Registry.
        if claim_type == "TRADING":
            observations = {
                "trades": len(context.trades),
                "orders": len(context.orders),
                "executions": len(context.executions),
                "deals": len(context.deals),
                "positions": len(context.positions),
                "prices": len(context.prices),
                "quotes": len(context.quotes),
                "market_data": len(context.market_data),
                "time_series_observations": len(context.time_series_observations),
            }
        else:
            observations = {
                "trades": len(context.trades),
                "orders": len(context.orders),
                "executions": len(context.executions),
                "deals": len(context.deals),
                "positions": len(context.positions),
                "symbols": len(context.symbols),
                "prices": len(context.prices),
                "quotes": len(context.quotes),
                "market_data": len(context.market_data),
                "balances": len(context.balances),
                "equities": len(context.equities),
                "margins": len(context.margins),
                "buying_power": len(context.buying_power),
                "time_series_observations": len(context.time_series_observations),
            }

        unavailable = sorted(
            key
            for key, value in outputs.items()
            if value is None
            and key != "data_sufficiency"
        )

        missing_inputs: list[str] = []
        if not context.trades:
            missing_inputs.append("TRADE")
        if not context.orders:
            missing_inputs.append("ORDER")
        if not context.executions and not context.deals:
            missing_inputs.append("EXECUTION_OR_DEAL")
        if not context.positions:
            missing_inputs.append("POSITION")
        if not context.quotes:
            missing_inputs.append("QUOTE")
        if not context.prices and not context.market_data:
            missing_inputs.append("PRICE_OR_MARKET_DATA")

        # Only claim domains that actually use these capital observations should
        # report them as analytical inputs. Trading deliberately does not.
        if claim_type != "TRADING":
            if not equity_values:
                missing_inputs.append("EQUITY")
            if not context.balances:
                missing_inputs.append("BALANCE")

        scope = context.scope
        coverage_boundaries = {
            "workspace_id": scope.workspace_id,
            "claim_schema_id": scope.claim_schema_id,
            "period_type": getattr(scope.period_type, "value", scope.period_type),
            "period_start": cls._serialize_scope_datetime(scope.period_start),
            "period_end": cls._serialize_scope_datetime(scope.period_end),
        }

        temporal_summary = analyze_temporal_evidence(context).get("summary", {})

        return {
            "available_observations": observations,
            "temporal_series_support": {
                "interpreted_series_count": temporal_summary.get("interpreted_series_count", 0),
                "series_with_calculated_outputs": temporal_summary.get("series_with_calculated_outputs", 0),
                "mapped_raw_series_point_count": temporal_summary.get("mapped_raw_series_point_count", 0),
                "approved_source_metric_series_point_count": temporal_summary.get("approved_source_metric_series_point_count", 0),
                "temporal_coverage_start": temporal_summary.get("temporal_coverage_start"),
                "temporal_coverage_end": temporal_summary.get("temporal_coverage_end"),
            },
            "missing_analytical_inputs": sorted(set(missing_inputs)),
            "unsupported_outputs": [],
            "unavailable_outputs": unavailable,
            "coverage_boundaries": coverage_boundaries,
            "equity_return_observations": len(
                cls._build_return_series(
                    context,
                    pnl=cls._pnl_values(context.trades),
                    equity_values=equity_values,
                )
            ),
        }

    @classmethod
    def _calculate_derived_outputs(
        cls,
        context: PerformanceContext,
        *,
        profitability: ProfitabilityMetrics,
        win_loss: WinLossMetrics,
        risk: RiskMetrics,
        capital: CapitalMetrics,
        execution: ExecutionMetrics,
        exposure: ExposureMetrics,
    ) -> dict[str, Any]:
        """
        Calculate the institutional TPS output vocabulary from evidence actually
        supplied to the claim.

        The method is deterministic and claim-scoped. It never acquires evidence,
        queries providers, reconciles records, or makes verification/trust
        determinations.
        """
        trades = tuple(context.trades)
        orders = tuple(context.orders)
        executions = tuple(context.executions)
        deals = tuple(context.deals)
        positions = tuple(context.positions)
        symbols = tuple(context.symbols)
        prices = tuple(context.prices)
        quotes = tuple(context.quotes)
        market_data = tuple(context.market_data)
        equity_values = [
            value
            for item in context.equities
            if (value := _number(
                item,
                (
                    "equity",
                    "value",
                    "market_value",
                    "financial.equity",
                    "financial.value",
                    "financial.market_value",
                ),
            )) is not None
        ]

        outputs: dict[str, Any] = {key: None for key in DERIVED_OUTPUT_KEYS}
        temporal_profile = analyze_temporal_evidence(context)

        # ------------------------------------------------------------------
        # TRADE / PROFITABILITY
        # ------------------------------------------------------------------
        pnl = cls._pnl_values(trades)
        outputs.update(
            {
                "trade_count": win_loss.trade_count if trades else None,
                "gross_profit": profitability.gross_profit if trades else None,
                "gross_loss": profitability.gross_loss if trades else None,
                "net_profit": profitability.net_profit if trades else None,
                "profit_factor": profitability.profit_factor if trades else None,
                "expectancy": profitability.expectancy if trades else None,
                "win_rate": win_loss.win_rate if trades else None,
                "loss_rate": win_loss.loss_rate if trades else None,
                "average_win": win_loss.average_win if trades else None,
                "average_loss": win_loss.average_loss if trades else None,
                "payoff_ratio": win_loss.payoff_ratio if trades else None,
                "max_drawdown": risk.max_drawdown if (trades or context.equities or context.time_series_observations) else None,
                "recovery_factor": risk.recovery_factor if trades else None,
                "volatility": risk.volatility,
                "sharpe": risk.sharpe,
                "sortino": risk.sortino,
                "pnl_distribution": cls._pnl_distribution(pnl),
                "execution_count": execution.execution_count if executions else None,
                "deal_count": execution.deal_count if deals else None,
                "slippage": execution.average_slippage if (executions or deals) else None,
                "gross_exposure": exposure.gross_exposure if positions else None,
                "net_exposure": exposure.net_exposure if positions else None,
                "open_position_count": exposure.open_position_count if positions else None,
                "unrealized_pnl": cls._sum_field(
                    positions,
                    ("unrealized_pnl", "unrealized_profit", "floating_pnl"),
                ),
                "latest_balance": capital.latest_balance,
                "latest_equity": capital.latest_equity,
                "latest_buying_power": capital.latest_buying_power,
                "latest_margin": capital.latest_margin,
                "latest_cash_balance": capital.latest_cash_balance,
                "capital_return": capital.capital_return,
                "total_commission": execution.total_commission if (executions or deals) else None,
                "total_fees": execution.total_fees if (executions or deals) else None,
            }
        )

        trade_starts = [
            cls._timestamp(
                trade,
                (
                    "opened_at",
                    "open_time",
                    "entry_time",
                    "timing.opened_at",
                    "timing.entry_time",
                    "created_at",
                ),
            )
            for trade in trades
        ]
        trade_ends = [
            cls._timestamp(
                trade,
                (
                    "closed_at",
                    "close_time",
                    "exit_time",
                    "closed_time",
                    "timing.closed_at",
                    "timing.exit_time",
                ),
            )
            for trade in trades
        ]

        outputs["trade_duration"] = cls._average_duration_seconds(
            trades,
            (
                "opened_at",
                "open_time",
                "entry_time",
                "timing.opened_at",
                "timing.entry_time",
                "created_at",
            ),
            (
                "closed_at",
                "close_time",
                "exit_time",
                "closed_time",
                "timing.closed_at",
                "timing.exit_time",
            ),
        )

        observed_trade_starts = [value for value in trade_starts if value is not None]
        if len(observed_trade_starts) >= 2:
            span_seconds = (
                max(observed_trade_starts) - min(observed_trade_starts)
            ).total_seconds()
            if span_seconds > 0:
                outputs["trade_frequency"] = len(observed_trade_starts) / (
                    span_seconds / 86400.0
                )

        # Trade lifecycle completeness requires explicit identity, opening,
        # closing and P&L observations. No lifecycle state is inferred.
        lifecycle_complete = 0
        for trade, opened_at, closed_at in zip(trades, trade_starts, trade_ends):
            trade_id = cls._identifier(
                trade,
                ("trade_id", "id", "ticket", "deal_id"),
            )
            trade_pnl = _number(
                trade,
                ("net_pnl", "net_profit", "realized_pnl", "profit"),
            )
            if trade_id and opened_at is not None and closed_at is not None and trade_pnl is not None:
                lifecycle_complete += 1
        if trades:
            outputs["trade_lifecycle_completeness"] = lifecycle_complete / len(trades)

        # Attribution maps are canonical nested analytical results.
        attribution = cls._calculate_attribution(context)

        symbol_map = dict(
            sorted(
                attribution.by_symbol.items(),
                key=lambda item: item[0],
            )
        )

        strategy_map = dict(
            sorted(
                attribution.by_strategy.items(),
                key=lambda item: item[0],
            )
        )

        if symbol_map:
            outputs["symbol_performance"] = symbol_map

        if strategy_map:
            outputs["strategy_performance"] = strategy_map

        # ------------------------------------------------------------------
        # POSITION / CAPITAL
        # ------------------------------------------------------------------
        position_values = [
            value
            for position in positions
            if (value := cls._notional(position)) is not None
        ]
        if position_values:
            gross = sum(abs(value) for value in position_values)
            if gross > 0:
                outputs["position_concentration"] = max(
                    abs(value) for value in position_values
                ) / gross

            capital_base = (
                capital.latest_equity
                if capital.latest_equity is not None
                else capital.latest_balance
            )
            buying_power = capital.latest_buying_power
            denominator = (
                buying_power
                if buying_power is not None and buying_power > 0
                else capital_base
            )
            if denominator is not None and denominator != 0:
                outputs["exposure_utilization"] = gross / abs(denominator)

        closed_positions = [
            position
            for position in positions
            if cls._timestamp(
                position,
                (
                    "closed_at",
                    "close_time",
                    "exit_time",
                    "closed_time",
                    "timing.closed_at",
                    "timing.exit_time",
                ),
            )
            is not None
        ]
        outputs["holding_duration"] = cls._average_duration_seconds(
            closed_positions,
            (
                "opened_at",
                "open_time",
                "entry_time",
                "timing.opened_at",
                "timing.entry_time",
                "created_at",
            ),
            (
                "closed_at",
                "close_time",
                "exit_time",
                "closed_time",
                "timing.closed_at",
                "timing.exit_time",
            ),
        )

        traded_notional = sum(
            abs(value)
            for trade in trades
            if (value := cls._notional(trade)) is not None
        )
        if traded_notional and position_values:
            average_exposure = cls._mean([abs(value) for value in position_values])
            if average_exposure is not None and average_exposure > 0:
                outputs["position_turnover"] = traded_notional / average_exposure

        # ------------------------------------------------------------------
        # ORDER
        # ------------------------------------------------------------------
        order_quantities: list[float] = []
        filled_quantities: list[float] = []
        status_known = 0
        cancelled = 0
        rejected = 0
        partial = 0
        lifecycle: list[float] = []
        unresolved_fill_orders = 0

        order_id_keys = ("id", "order_id", "orderId")

        trade_order_ids = {
            str(order_id)
            for trade in trades
            if (
                order_id := cls._read_any(
                    trade,
                    ("order_id", "orderId", "order"),
                )
            ) is not None
        }

        # Build a claim-scoped execution-fill index:
        #
        #     order_id -> sum(execution quantities)
        #
        # This is used only when the order itself does not expose an
        # explicit filled quantity. Execution quantity is a legitimate
        # observation of executed volume when the execution is explicitly
        # linked to the order.
        execution_filled_by_order: dict[str, float] = defaultdict(float)

        for execution_item in executions:
            execution_order_id = cls._read_any(
                execution_item,
                ("order_id", "orderId", "parent_order_id"),
            )

            execution_quantity = _number(
                execution_item,
                (
                    "execution_quantity",
                    "executed_quantity",
                    "executed_qty",
                    "fill_quantity",
                    "filled_quantity",
                    "filled_qty",
                    "filled_volume",
                    "quantity_filled",
                    "quantity",
                    "qty",
                    "volume",
                    "execution.quantity",
                    "fill.quantity",
                    "fill.qty",
                ),
            )

            if (
                execution_order_id is not None
                and execution_quantity is not None
                and execution_quantity > 0
            ):
                execution_filled_by_order[str(execution_order_id)] += (
                    execution_quantity
                )

        for order in orders:
            quantity = cls._ordered_quantity(order)
            filled = cls._filled_quantity(order)
            status = cls._status(order)

            order_id = cls._read_any(order, order_id_keys)

            # First preference: explicit order-level filled quantity.
            #
            # Second preference: sum of explicitly linked execution
            # quantities. This is a real observation, not an inference.
            if (
                filled is None
                and quantity is not None
                and quantity > 0
                and order_id is not None
            ):
                linked_filled = execution_filled_by_order.get(str(order_id))
                if linked_filled is not None:
                    filled = linked_filled

            # Last deterministic fallback: explicit terminal order state.
            #
            # We only interpret terminal states whose semantics establish
            # the filled quantity. Arbitrary status strings are not used.
            if (
                filled is None
                and quantity is not None
                and quantity > 0
                and status is not None
            ):
                if status in {
                    "FILLED",
                    "EXECUTED",
                    "COMPLETED",
                    "COMPLETE",
                    "CLOSED",
                }:
                    filled = quantity
                elif status in {
                    "CANCELLED",
                    "CANCELED",
                    "REJECTED",
                    "REJECT",
                }:
                    filled = 0.0

            if quantity is not None and quantity > 0:
                order_quantities.append(quantity)

                if filled is None:
                    unresolved_fill_orders += 1
                else:
                    filled_value = min(
                        max(filled, 0.0),
                        quantity,
                    )
                    filled_quantities.append(filled_value)

                    if 0 < filled_value < quantity:
                        partial += 1

            if status is not None:
                status_known += 1

                if status in {"CANCELLED", "CANCELED"}:
                    cancelled += 1
                elif status in {"REJECTED", "REJECT"}:
                    rejected += 1

            start_time = cls._timestamp(
                order,
                (
                    "created_at",
                    "submitted_at",
                    "placed_at",
                    "order_time",
                    "requested_at",
                    "time",
                    "timestamp",
                ),
            )

            end_time = cls._timestamp(
                order,
                (
                    "completed_at",
                    "filled_at",
                    "executed_at",
                    "cancelled_at",
                    "rejected_at",
                    "time_done",
                    "closed_at",
                    "updated_at",
                ),
            )

            if (
                start_time is not None
                and end_time is not None
                and end_time >= start_time
            ):
                lifecycle.append(
                    (end_time - start_time).total_seconds()
                )

        outputs["order_count"] = len(orders) if orders else None

        # Fill-rate calculation is published only when every
        # quantity-bearing order has a resolved filled quantity.
        if (
            order_quantities
            and unresolved_fill_orders == 0
            and len(filled_quantities) == len(order_quantities)
        ):
            ordered_total = sum(order_quantities)
            filled_total = sum(filled_quantities)

            if ordered_total > 0:
                outputs["fill_rate"] = filled_total / ordered_total
                outputs["unfilled_rate"] = 1.0 - outputs["fill_rate"]

            outputs["partial_fill_rate"] = (
                partial / len(order_quantities)
            )

        if orders and status_known == len(orders):
            outputs["cancellation_rate"] = cancelled / len(orders)
            outputs["rejection_rate"] = rejected / len(orders)

        outputs["order_lifecycle_duration"] = cls._mean(lifecycle)

        if orders and trade_order_ids:
            matched = sum(
                1
                for order in orders
                if (
                    order_id := cls._read_any(
                        order,
                        order_id_keys,
                    )
                ) is not None
                and str(order_id) in trade_order_ids
            )
            outputs["order_to_trade_conversion"] = matched / len(orders)

        # ------------------------------------------------------------------
        # EXECUTION / DEAL
        # ------------------------------------------------------------------
        execution_objects = (*executions, *deals)
        exec_prices = [
            price
            for item in execution_objects
            if (price := cls._price(item)) is not None and price > 0
        ]
        exec_quantities = [
            quantity
            for item in execution_objects
            if (quantity := cls._filled_execution_quantity(item)) is not None and quantity > 0
        ]

        if exec_prices:
            if len(exec_quantities) == len(exec_prices) and sum(exec_quantities) > 0:
                outputs["average_execution_price"] = sum(
                    price * quantity
                    for price, quantity in zip(exec_prices, exec_quantities)
                ) / sum(exec_quantities)
            else:
                outputs["average_execution_price"] = cls._mean(exec_prices)

        outputs["execution_cost"] = (
            execution.total_commission + execution.total_fees
            if (executions or deals)
            and (execution.total_commission or execution.total_fees)
            else None
        )
        outputs["execution_latency"] = cls._mean(
            [
                value
                for item in execution_objects
                if (
                    value := cls._number_or_delta(
                        item,
                        ("execution_latency_ms", "latency_ms", "execution_latency"),
                        (
                            "submitted_at",
                            "created_at",
                            "order_time",
                            "requested_at",
                            "timing.submitted_at",
                            "timing.requested_at",
                        ),
                        (
                            "executed_at",
                            "fill_time",
                            "execution_time",
                            "timestamp",
                            "filled_at",
                            "timing.executed_at",
                            "timing.filled_at",
                        ),
                    )
                ) is not None
                and value >= 0
            ]
        )

        outputs["fill_quality"] = cls._mean(
            [
                min(
                    max(
                        cls._filled_execution_quantity(execution_item) / cls._ordered_quantity(order),
                        0.0,
                    ),
                    1.0,
                )
                for execution_item in executions
                for order in orders
                if (
                    cls._read_any(
                        execution_item,
                        ("order_id", "orderId", "parent_order_id"),
                    )
                    is not None
                    and str(
                        cls._read_any(
                            execution_item,
                            ("order_id", "orderId", "parent_order_id"),
                        )
                    )
                    == str(cls._read_any(order, order_id_keys))
                    and cls._ordered_quantity(order) not in (None, 0)
                    and cls._filled_execution_quantity(execution_item) is not None
                )
            ]
        )

        # Explicit slippage first; bounded order linkage is a legitimate fallback.
        slippage_values = [
            value
            for item in execution_objects
            if (value := _number(item, ("slippage",))) is not None
        ]
        if not slippage_values and executions and orders:
            order_by_id = {
                str(order_id): order
                for order in orders
                if (order_id := cls._read_any(order, order_id_keys)) is not None
            }
            for item in executions:
                order_id = cls._read_any(item, ("order_id", "orderId", "parent_order_id"))
                order = order_by_id.get(str(order_id)) if order_id is not None else None
                if order is None:
                    continue
                execution_price = cls._price(item)
                requested_price = _number(
                    order,
                    ("price_open", "price", "price_current", "expected_price"),
                )
                if execution_price is not None and requested_price is not None:
                    slippage_values.append(execution_price - requested_price)
        outputs["slippage"] = cls._mean(slippage_values)

        prices_by_symbol: dict[str, list[float]] = defaultdict(list)
        for item in execution_objects:
            price = cls._price(item)
            symbol = _text(item, ("symbol", "instrument", "asset", "instrument.symbol"))
            if price is not None and price > 0 and symbol:
                prices_by_symbol[symbol].append(price)
        consistency_values: list[float] = []
        for symbol_prices in prices_by_symbol.values():
            if len(symbol_prices) < 2:
                continue
            mean_price = cls._mean(symbol_prices)
            std_price = cls._sample_std(symbol_prices)
            if mean_price is not None and mean_price != 0 and std_price is not None:
                consistency_values.append(std_price / abs(mean_price))
        outputs["execution_consistency"] = cls._mean(consistency_values)

        if execution_objects:
            order_by_id = {
                str(order_id): order
                for order in orders
                if (order_id := cls._read_any(order, order_id_keys)) is not None
            }
            observable_pairs: list[tuple[float, float]] = []
            for item in execution_objects:
                executed = cls._filled_execution_quantity(item)
                if executed is None:
                    continue
                order_id = cls._read_any(
                    item,
                    ("order_id", "orderId", "parent_order_id"),
                )
                requested = None
                if order_id is not None:
                    order = order_by_id.get(str(order_id))
                    if order is not None:
                        requested = cls._ordered_quantity(order)
                if requested is None:
                    requested = cls._ordered_quantity(item)
                if requested is not None and requested > 0:
                    observable_pairs.append((requested, max(executed, 0.0)))
            if observable_pairs:
                full = sum(
                    1
                    for requested, executed in observable_pairs
                    if executed >= requested
                )
                outputs["fill_distribution"] = {
                    "records": len(observable_pairs),
                    "full_fill_records": full,
                    "full_fill_ratio": full / len(observable_pairs),
                }

        # Relationship/conformance ratios.
        outputs["order_execution_conversion"] = cls._linked_ratio(
            executions,
            orders,
            ("order_id", "orderId", "parent_order_id"),
            order_id_keys,
        )

        outputs["execution_trade_conversion"] = cls._linked_ratio(
            trades,
            executions,
            ("execution_id", "executionId", "parent_execution_id"),
            ("id", "execution_id", "executionId"),
        )

        outputs["deal_trade_conversion"] = cls._linked_ratio(
            trades,
            deals,
            ("deal_id", "dealId"),
            ("id", "deal_id", "dealId"),
        )

        available_reconciliation = [
            value
            for value in (
                outputs.get("order_execution_conversion"),
                outputs.get("execution_trade_conversion"),
                outputs.get("deal_trade_conversion"),
            )
            if value is not None
        ]
        if available_reconciliation:
            outputs["lifecycle_completeness"] = sum(
                available_reconciliation
            ) / len(available_reconciliation)

        # ------------------------------------------------------------------
        # QUOTE / PRICE / MARKET
        # ------------------------------------------------------------------
        spreads: list[float] = []
        valid_quote_count = 0
        quote_times: list[datetime] = []
        for quote in quotes:
            bid = _number(quote, ("bid", "bid_price"))
            ask = _number(quote, ("ask", "ask_price"))
            timestamp = cls._timestamp(
                quote,
                ("timestamp", "quote_timestamp", "quote_time", "observed_at", "created_at"),
            )
            if bid is not None and ask is not None and ask >= bid:
                valid_quote_count += 1
                spreads.append(ask - bid)
            if timestamp is not None:
                quote_times.append(timestamp)

        outputs["spread"] = cls._mean(spreads)
        outputs["bid_ask_quality"] = valid_quote_count / len(quotes) if quotes else None

        as_of_raw = (
            context.metadata.get("as_of")
            or context.metadata.get("captured_at")
            or context.metadata.get("generated_at")
        )
        as_of = cls._timestamp({"timestamp": as_of_raw}, ("timestamp",))
        if as_of is not None and quote_times:
            ages = [
                (as_of - timestamp).total_seconds()
                for timestamp in quote_times
                if as_of >= timestamp
            ]
            outputs["quote_freshness"] = cls._mean(ages)

        execution_spreads = [
            value
            for item in execution_objects
            if (
                value := _number(
                    item,
                    ("spread_at_execution", "execution_spread"),
                )
            ) is not None
        ]
        has_explicit_execution_spreads = bool(execution_spreads)

        quote_points: dict[str, list[tuple[datetime, float, float]]] = defaultdict(list)
        for quote in quotes:
            symbol = _text(quote, ("symbol", "instrument", "asset", "instrument.symbol"))
            bid = _number(quote, ("bid", "bid_price"))
            ask = _number(quote, ("ask", "ask_price"))
            timestamp = cls._timestamp(
                quote,
                ("timestamp", "quote_timestamp", "quote_time", "observed_at", "created_at"),
            )
            if symbol and bid is not None and ask is not None and timestamp is not None and ask >= bid:
                quote_points[symbol].append((timestamp, bid, ask))
        for points in quote_points.values():
            points.sort(key=lambda item: item[0])

        execution_context_deltas: list[float] = []
        benchmark_deltas: list[float] = []
        for execution_item in executions:
            symbol = _text(execution_item, ("symbol", "instrument", "asset", "instrument.symbol"))
            execution_price = cls._price(execution_item)
            execution_time = cls._timestamp(
                execution_item,
                ("timestamp", "execution_timestamp", "executed_at", "execution_time", "filled_at"),
            )
            if not symbol or execution_price is None or execution_time is None:
                continue
            points = quote_points.get(symbol, [])
            if points:
                _, bid, ask = min(
                    points,
                    key=lambda point: abs((point[0] - execution_time).total_seconds()),
                )
                midpoint = (bid + ask) / 2.0
                execution_context_deltas.append(execution_price - midpoint)
                if not has_explicit_execution_spreads:
                    execution_spreads.append(ask - bid)
            reference_price = _number(
                execution_item,
                ("benchmark_price", "reference_price", "expected_price"),
            )
            if reference_price is not None:
                benchmark_deltas.append(execution_price - reference_price)

        outputs["execution_price_context"] = cls._mean(execution_context_deltas)
        outputs["execution_context"] = outputs["execution_price_context"]
        outputs["execution_price_comparison"] = cls._mean(benchmark_deltas)
        outputs["spread_at_execution"] = cls._mean(execution_spreads)

        valid_prices = [
            value
            for price_object in prices
            if (value := cls._price(price_object)) is not None and value > 0
        ]
        outputs["valuation_reference"] = valid_prices[-1] if valid_prices else None
        if prices:
            valid_reference_count = sum(
                1
                for price_object in prices
                if cls._price(price_object) is not None
                and cls._timestamp(
                    price_object,
                    ("timestamp", "price_timestamp", "price_time", "observed_at", "created_at"),
                ) is not None
            )
            outputs["price_validation"] = valid_reference_count / len(prices)

        outputs["mark_to_market"] = cls._sum_field(
            positions,
            ("market_value", "notional_value", "exposure"),
        )

        market_points = (*market_data, *prices)
        market_returns = cls._build_price_returns(market_points)
        if len(market_returns) >= 2:
            outputs["market_volatility"] = cls._sample_std(market_returns)
            cumulative = 1.0
            for value in market_returns:
                cumulative *= 1.0 + value
            outputs["relative_performance"] = cumulative - 1.0

            positive_sum = sum(value for value in market_returns if value > 0)
            negative_sum = sum(value for value in market_returns if value < 0)
            if positive_sum > abs(negative_sum) and market_returns[-1] > 0:
                outputs["market_regime"] = "TRENDING_UP"
            elif abs(negative_sum) > positive_sum and market_returns[-1] < 0:
                outputs["market_regime"] = "TRENDING_DOWN"
            else:
                outputs["market_regime"] = "RANGE"

        benchmark_returns = [
            value
            for obj in market_points
            if (
                value := _number(
                    obj,
                    ("benchmark_return", "benchmark_period_return"),
                )
            ) is not None
        ]
        benchmark_symbol = next(
            (
                value
                for obj in market_points
                if (
                    value := _text(
                        obj,
                        ("benchmark_symbol", "benchmark", "reference_symbol"),
                    )
                ) is not None
            ),
            None,
        )
        if benchmark_returns or benchmark_symbol:
            outputs["benchmark_context"] = {
                "symbol": benchmark_symbol,
                "return": cls._mean(benchmark_returns),
            }

        timing_values = [
            value
            for trade in trades
            if (
                value := _number(
                    trade,
                    ("market_timing_context", "entry_timing_score", "timing_score"),
                )
            ) is not None
        ]
        outputs["market_timing_context"] = cls._mean(timing_values)

        # ------------------------------------------------------------------
        # CAPITAL / RETURN SERIES
        # ------------------------------------------------------------------
        outputs["equity_return_series"] = (
            cls._equity_return_summary(
                context,
                pnl,
                equity_values,
            )
            if len(equity_values) >= 3
            else None
        )

        # Data sufficiency is itself an analytical diagnostic. It is not a score.
        outputs["data_sufficiency"] = cls._data_sufficiency(
            context,
            outputs=outputs,
            equity_values=equity_values,
        )

        # Canonical aliases aligned with Evidence Capability vocabulary.
        outputs["drawdown"] = outputs.get("max_drawdown")
        outputs["p_and_l_distribution"] = outputs.get("pnl_distribution")
        outputs["symbol_attribution"] = outputs.get("symbol_performance")
        outputs["strategy_attribution"] = outputs.get("strategy_performance")
        outputs["analytical_sufficiency"] = outputs.get("data_sufficiency")

        if len(equity_values) >= 2:
            periodic_returns = []
            for previous, current in zip(equity_values, equity_values[1:]):
                if previous != 0:
                    periodic_returns.append((current - previous) / abs(previous))
            outputs["periodic_returns"] = periodic_returns or None
            if periodic_returns:
                cumulative = 1.0
                for value in periodic_returns:
                    cumulative *= 1.0 + value
                outputs["equity_growth"] = cumulative - 1.0
                outputs["return_stability"] = cls._sample_std(periodic_returns)
            outputs["equity_curve"] = list(equity_values)

        # A single approved canonical temporal series can independently support
        # TPS series outputs. Independent series are not pooled across accounts,
        # portfolios or scopes merely because they share a metric name.
        eligible_raw_series = [
            item for item in temporal_profile.get("series", ())
            if item.get("origin") == "APPROVED_MAPPED_RAW_SERIES"
            and item.get("state") in {"READY_FOR_SERIES_ANALYSIS", "PARTIAL_SCOPE_COVERAGE"}
            and isinstance(item.get("calculated_outputs"), Mapping)
        ]
        if len(eligible_raw_series) == 1:
            series_item = eligible_raw_series[0]
            calculated = series_item.get("calculated_outputs") or {}
            if series_item.get("canonical_semantic") == "EQUITY":
                observed_equity = calculated.get("observed_equity_values")
                observed_returns = calculated.get("periodic_returns")
                if isinstance(observed_equity, list) and len(observed_equity) >= 2:
                    outputs["equity_curve"] = observed_equity
                if isinstance(observed_returns, list) and observed_returns:
                    outputs["periodic_returns"] = observed_returns
                outputs["equity_growth"] = calculated.get("cumulative_return")
                outputs["return_stability"] = calculated.get("non_annualized_return_volatility")
                outputs["equity_series_max_drawdown"] = calculated.get("max_drawdown_amount")
                outputs["equity_series_max_drawdown_ratio"] = calculated.get("max_drawdown_ratio")
            elif series_item.get("canonical_semantic") == "RETURN":
                observed_returns = calculated.get("observed_returns")
                if isinstance(observed_returns, list) and len(observed_returns) >= 2:
                    outputs["periodic_returns"] = observed_returns
                    outputs["equity_growth"] = calculated.get("cumulative_return")
                    outputs["return_stability"] = calculated.get("non_annualized_return_volatility")
                    outputs["return_series_max_drawdown_ratio"] = calculated.get("max_drawdown_ratio")
            elif series_item.get("canonical_semantic") == "PRICE":
                outputs["price_series_volatility"] = calculated.get("non_annualized_price_return_volatility")

        return {key: outputs.get(key) for key in DERIVED_OUTPUT_KEYS}

    @classmethod
    def _calculate_derived_outputs_for_contexts(
        cls,
        contexts: Sequence[PerformanceContext],
        *,
        profitability: ProfitabilityMetrics,
        win_loss: WinLossMetrics,
        risk: RiskMetrics,
        capital: CapitalMetrics,
        execution: ExecutionMetrics,
        exposure: ExposureMetrics,
    ) -> dict[str, Any]:
        if len(contexts) == 1:
            return cls._calculate_derived_outputs(
                contexts[0],
                profitability=profitability,
                win_loss=win_loss,
                risk=risk,
                capital=capital,
                execution=execution,
                exposure=exposure,
            )
        # Workspace output cards represent the same semantic outputs over the aggregate evidence.
        combined = PerformanceContext(scope=contexts[0].scope)
        combined = PerformanceContext(
            scope=contexts[0].scope,
            trades=tuple(x for c in contexts for x in c.trades),
            orders=tuple(x for c in contexts for x in c.orders),
            executions=tuple(x for c in contexts for x in c.executions),
            deals=tuple(x for c in contexts for x in c.deals),
            positions=tuple(x for c in contexts for x in c.positions),
            symbols=tuple(x for c in contexts for x in c.symbols),
            prices=tuple(x for c in contexts for x in c.prices),
            quotes=tuple(x for c in contexts for x in c.quotes),
            market_data=tuple(x for c in contexts for x in c.market_data),
            balances=tuple(x for c in contexts for x in c.balances),
            equities=tuple(x for c in contexts for x in c.equities),
            time_series_observations=tuple(x for c in contexts for x in c.time_series_observations),
            margins=tuple(x for c in contexts for x in c.margins),
            buying_power=tuple(x for c in contexts for x in c.buying_power),
            cash_balances=tuple(x for c in contexts for x in c.cash_balances),
        )
        return cls._calculate_derived_outputs(
            combined,
            profitability=profitability,
            win_loss=win_loss,
            risk=risk,
            capital=capital,
            execution=execution,
            exposure=exposure,
        )

    @staticmethod
    def _read_any(obj: Any, names: Sequence[str]) -> Any:
        for name in names:
            raw = _read_path(obj, name)
            if raw is not None:
                return raw
        return None

    @staticmethod
    def _sum_field(objects: Sequence[Any], names: Sequence[str]) -> float | None:
        values = [
            value for obj in objects
            if (value := _number(obj, names)) is not None
        ]
        return sum(values) if values else None

    @classmethod
    def _number_or_delta(
        cls,
        obj: Any,
        direct_names: Sequence[str],
        start_names: Sequence[str],
        end_names: Sequence[str],
    ) -> float | None:
        direct = _number(obj, direct_names)
        if direct is not None:
            return direct
        start = cls._timestamp(obj, start_names)
        end = cls._timestamp(obj, end_names)
        if start is not None and end is not None and end >= start:
            return (end - start).total_seconds() * 1000.0
        return None

    def _build_quality_messages(
        self,
        context: PerformanceContext,
    ):
        warnings = list(context.warnings)
        limitations = list(context.limitations)

        if not context.trades:
            warnings.append(
                PerformanceWarning(
                    code="NO_TRADE_EVIDENCE",
                    message=(
                        "No trade evidence is available inside the supplied "
                        "performance scope."
                    ),
                )
            )

        if not context.equities:
            limitations.append(
                PerformanceLimitation(
                    code="NO_EQUITY_SERIES",
                    message=(
                        "No equity evidence was supplied; drawdown is derived from "
                        "available trading outcomes only. Volatility, Sharpe and "
                        "Sortino use the strongest return series supported by the "
                        "available evidence: observed equity returns, normalized "
                        "trade outcomes using a capital anchor, or trade P&L "
                        "normalized by observed trade notional. These statistics "
                        "remain non-annualized."
                    ),
                )
            )

        if not context.executions and not context.deals:
            limitations.append(
                PerformanceLimitation(
                    code="NO_EXECUTION_EVIDENCE",
                    message=(
                        "No execution/deal evidence was supplied; execution "
                        "quality metrics are unavailable."
                    ),
                )
            )

        if not (
            context.account_financial_objects()
            or context.financial_infrastructure_objects()
        ):
            limitations.append(
                PerformanceLimitation(
                    code="NO_FINANCIAL_EVIDENCE",
                    message=(
                        "No financial evidence was supplied; capital-state "
                        "metrics are unavailable."
                    ),
                )
            )

        # PerformanceLimitation contains a Mapping (`details`) and is therefore
        # not safely hashable. Deduplicate by stable semantic identity instead
        # of using dict.fromkeys() on the dataclass instances.
        unique_limitations: list[PerformanceLimitation] = []
        seen_limitations: set[tuple[str, str, str]] = set()

        for limitation in limitations:
            identity = (
                limitation.code,
                limitation.message,
                repr(dict(limitation.details)),
            )
            if identity in seen_limitations:
                continue

            seen_limitations.add(identity)
            unique_limitations.append(limitation)

        return (
            tuple(warnings),
            tuple(unique_limitations),
        )

    @staticmethod
    def _reporting_currency(context: PerformanceContext) -> str | None:
        candidates = (
            context.metadata.get("reporting_currency"),
            (
                context.metadata.get("currency_normalization") or {}
            ).get("reporting_currency")
            if isinstance(context.metadata.get("currency_normalization"), Mapping)
            else None,
        )
        for candidate in candidates:
            if candidate:
                return str(candidate).upper().strip()
        return None

    @classmethod
    def _output_measurement_metadata(
        cls,
        context: PerformanceContext,
        derived_outputs: Mapping[str, Any],
    ) -> dict[str, dict[str, Any]]:
        """
        Build measurement semantics and an explicit canonical state for each
        declared TPS output. State is derived only from the current TPS input
        boundary and the calculated output; it is not a trust or verification
        judgement.
        """
        reporting_currency = cls._reporting_currency(context)
        present = {
            "TRADE": bool(context.trades),
            "ORDER": bool(context.orders),
            "EXECUTION": bool(context.executions),
            "DEAL": bool(context.deals),
            "POSITION": bool(context.positions),
            "SYMBOL": bool(context.symbols),
            "PRICE": bool(context.prices),
            "QUOTE": bool(context.quotes),
            "MARKET_DATA": bool(context.market_data),
            "BALANCE": bool(context.balances),
            "EQUITY": bool(context.equities),
            "MARGIN": bool(context.margins),
            "BUYING_POWER": bool(context.buying_power),
            "CASH_BALANCE": bool(context.cash_balances),
            "TIME_SERIES_OBSERVATION": bool(context.time_series_observations),
        }
        present.update(
            {
                str(item).strip().upper(): True
                for item in context.evidence_profile.evidence_types
                if str(item).strip()
            }
        )

        metadata: dict[str, dict[str, Any]] = {}
        for key in DERIVED_OUTPUT_KEYS:
            spec = dict(
                _OUTPUT_UNIT_SPECS.get(
                    key,
                    {"unit": "UNSPECIFIED", "evidence_basis": ()},
                )
            )
            spec["key"] = key
            basis = tuple(
                str(item).strip().upper()
                for item in spec.get("evidence_basis", ())
                if str(item).strip()
            )
            spec["evidence_basis"] = basis
            spec["currency"] = (
                reporting_currency
                if spec.get("currency_source") == "reporting_currency"
                else None
            )

            value = derived_outputs.get(key)
            if value is not None and value != "":
                state = PerformanceOutputState.COMPUTED.value
                reason = None
            elif basis and any(
                item == "ALL_SUPPLIED_EVIDENCE" or item in present
                for item in basis
            ):
                state = PerformanceOutputState.INSUFFICIENT.value
                if key in {
                    "fill_rate",
                    "unfilled_rate",
                    "partial_fill_rate",
                }:
                    reason = (
                        "Order evidence is present, but a complete filled-quantity "
                        "observation is not available for the order population. "
                        "Partial order/execution linkage is not treated as a complete "
                        "fill-rate denominator."
                    )
                elif key == "profit_factor" and context.trades:
                    reason = (
                        "Profit Factor is not mathematically finite because the supplied "
                        "trade population contains no losing P&L observations."
                    )
                elif key == "payoff_ratio" and context.trades:
                    reason = (
                        "Payoff Ratio is not mathematically finite because the supplied "
                        "trade population contains no losing trade observations."
                    )
                elif key == "recovery_factor" and context.trades and risk_drawdown_is_zero_or_unknown(context):
                    reason = (
                        "Recovery Factor is not computable because maximum drawdown is "
                        "zero or its temporal ordering could not be established."
                    )
                elif key == "fill_quality":
                    reason = (
                        "Execution evidence is present, but order/execution linkage "
                        "and executed quantities are incomplete for a complete fill-quality "
                        "calculation."
                    )
                else:
                    reason = (
                        "Relevant claim-scoped evidence is present, but the "
                        "available observations do not satisfy the calculation "
                        "requirements for this output."
                    )
            elif basis:
                state = PerformanceOutputState.UNAVAILABLE.value
                reason = (
                    "The evidence classes required for this output are not "
                    "present in the claim-scoped TPS context."
                )
            else:
                state = PerformanceOutputState.UNKNOWN.value
                reason = "No deterministic evidence basis is declared for this output."

            spec["state"] = state
            spec["reason"] = reason
            metadata[key] = spec

        return metadata

    def _build_claim_risk_integrity_diagnostics(
        self,
        context: PerformanceContext,
        *,
        risk: RiskMetrics,
    ) -> dict[str, Any]:
        """Expose claim-risk population invariants without changing TPS math.

        The diagnostic is deliberately descriptive. It reports the exact trade
        population and P&L observations used by the claim-risk path, the
        reported claim max drawdown, and the mathematical bound that follows
        from that same P&L series. It never substitutes a corrected risk value.
        """
        claim_trade_path = bool(getattr(context.scope, "is_claim_scope", False))
        trades = self._chronological_records(
            context.trades,
            (
                "closed_at",
                "close_time",
                "exit_time",
                "timestamp",
                "event_time",
                "opened_at",
                "open_time",
                "entry_time",
                "created_at",
            ),
        )
        pnl = self._pnl_values(trades)
        gross_profit_from_pnl = sum(value for value in pnl if value > 0)
        gross_loss_from_pnl = abs(sum(value for value in pnl if value < 0))
        net_pnl_from_pnl = sum(pnl)

        raw_run_id = (
            context.metadata.get("calculation_run_id")
            or context.metadata.get("tps_calculation_run_id")
            or context.metadata.get("run_id")
            if isinstance(context.metadata, Mapping)
            else None
        )
        calculation_run_id = (
            str(raw_run_id)
            if raw_run_id is not None and str(raw_run_id).strip()
            else None
        )

        max_drawdown = float(risk.max_drawdown) if risk.max_drawdown is not None else None
        tolerance = max(abs(gross_loss_from_pnl) * 1e-9, 1e-9)
        ordered_trades, chronology_state = self._ordered_records_with_status(
            context.trades,
            ("closed_at", "close_time", "exit_time", "event_time", "executed_at", "timestamp", "opened_at", "open_time", "entry_time", "created_at"),
        )

        if not claim_trade_path:
            integrity_state = "NOT_APPLICABLE"
            bound_status = "NOT_APPLICABLE"
        elif not pnl or max_drawdown is None or chronology_state.startswith("CHRONOLOGY_"):
            integrity_state = "INSUFFICIENT"
            bound_status = "INSUFFICIENT"
        elif max_drawdown <= gross_loss_from_pnl + tolerance:
            integrity_state = "PASS"
            bound_status = "WITHIN_PNL_BOUND"
        else:
            integrity_state = "FAIL"
            bound_status = "EXCEEDS_PNL_BOUND"

        return {
            "state": integrity_state,
            "risk_population_basis": (
                "CLAIM_SCOPED_TRADE_PNL"
                if claim_trade_path
                else "WORKSPACE_RISK_PATH"
            ),
            "trade_count": len(trades),
            "pnl_observation_count": len(pnl),
            "pnl_population_complete": len(pnl) == len(trades),
            "gross_profit_from_pnl": gross_profit_from_pnl,
            "gross_loss_from_pnl": gross_loss_from_pnl,
            "net_pnl_from_pnl": net_pnl_from_pnl,
            "reported_max_drawdown": max_drawdown,
            "claim_max_drawdown_bound": gross_loss_from_pnl if claim_trade_path else None,
            "trade_chronology_state": chronology_state,
            "bound_status": bound_status,
            "bound_excess": max(0.0, max_drawdown - gross_loss_from_pnl) if claim_trade_path and max_drawdown is not None else None,
            "calculation_run_id": calculation_run_id,
            "registry_snapshot_id": context.evidence_profile.registry_snapshot_id,
            "equity_path_excluded": claim_trade_path,
        }

    def _metadata(
        self,
        context: PerformanceContext,
        *,
        evidence_object_count: int | None = None,
        derived_outputs: Mapping[str, Any] | None = None,
        metadata_overrides: Mapping[str, Any] | None = None,
    ) -> PerformanceMetadata:
        output_metadata = self._output_measurement_metadata(
            context,
            derived_outputs or {},
        )
        return PerformanceMetadata(
            calculation_version=self.VERSION,
            evidence_object_count=(
                len(context.all_evidence_objects())
                if evidence_object_count is None
                else evidence_object_count
            ),
            provider_names=context.evidence_profile.providers,
            evidence_types=context.evidence_profile.evidence_types,
            registry_snapshot_id=context.evidence_profile.registry_snapshot_id,
            metadata={
                **dict(context.metadata),
                "temporal_interpretation": analyze_temporal_evidence(context),
                **dict(metadata_overrides or {}),
            },
            derived_output_metadata=output_metadata,
            derived_output_states={
                key: str(
                    value.get(
                        "state",
                        PerformanceOutputState.UNKNOWN.value,
                    )
                )
                for key, value in output_metadata.items()
            },
        )

    @staticmethod
    def _require_claim_id(context: PerformanceContext) -> int:
        if context.claim_schema_id is None:
            raise ValueError(
                "Claim-scoped TPS requires PerformanceScope.claim_schema_id."
            )
        return context.claim_schema_id

    @staticmethod
    def _pnl_values(
        trades: Iterable[Any],
    ) -> list[float]:
        """
        Extract explicit trade-level P&L observations from canonical evidence.

        Precedence is deterministic and deliberately narrow:
        ``net_pnl`` → ``net_profit`` → ``realized_pnl`` → explicit ``profit``.
        The final alias is allowed because the canonical Trade normalizer stores
        the observed realized/net result in the typed trading ``profit`` field.
        No value is inferred from price × quantity or from unrelated fields.
        """
        values: list[float] = []

        for trade in trades:
            value = _number(
                trade,
                (
                    "net_pnl",
                    "net_profit",
                    "realized_pnl",
                    "profit",
                ),
            )
            if value is not None:
                values.append(value)

        return values

    @classmethod
    def _latest(
        cls,
        objects: Iterable[Any],
        names: Sequence[str],
    ) -> float | None:
        items = list(objects)
        if len(items) > 1:
            items, order_state = cls._ordered_records_with_status(
                items,
                ("observation_time", "observed_at", "snapshot_time", "as_of", "timestamp", "event_time", "created_at", "updated_at"),
            )
            if order_state.startswith("CHRONOLOGY_"):
                return None
        values = [
            value
            for item in items
            if (value := _number(item, names)) is not None
        ]
        return values[-1] if values else None

    @classmethod
    def _latest_exposure(
        cls,
        positions: Iterable[Any],
    ) -> float | None:
        items = list(positions)
        if len(items) > 1:
            items, order_state = cls._ordered_records_with_status(
                items,
                ("observation_time", "observed_at", "snapshot_time", "as_of", "timestamp", "event_time", "created_at", "updated_at"),
            )
            if order_state.startswith("CHRONOLOGY_"):
                return None
        values = [
            value
            for item in items
            if (
                value := _number(
                    item,
                    ("notional_value", "market_value", "exposure"),
                )
            ) is not None
        ]
        return values[-1] if values else None

    @staticmethod
    def _latest_workspace_value(
        values: Sequence[float | None],
    ) -> float | None:
        values = [value for value in values if value is not None]
        return values[-1] if values else None

    @staticmethod
    def _weighted_average(
        values: Sequence[tuple[float | None, int]],
    ) -> float | None:
        weighted_sum = 0.0
        denominator = 0

        for value, weight in values:
            if value is None or weight <= 0:
                continue
            weighted_sum += value * weight
            denominator += weight

        return weighted_sum / denominator if denominator else None

    @staticmethod
    def _weighted_capital_return(
        values: Sequence[CapitalMetrics],
    ) -> float | None:
        weighted_sum = 0.0
        denominator = 0.0

        for item in values:
            if item.capital_return is None:
                continue
            if item.latest_balance is None:
                continue

            weight = abs(item.latest_balance)
            weighted_sum += item.capital_return * weight
            denominator += weight

        return weighted_sum / denominator if denominator else None

    @staticmethod
    def _performance_band(
        profit_factor: float | None,
    ) -> str:
        if profit_factor is None:
            return "NOT_COMPUTABLE"
        if profit_factor <= 0:
            return "No Data"
        if profit_factor >= 2.0:
            return "STRONG"
        if profit_factor >= 1.2:
            return "MODERATE"
        return "WEAK"
