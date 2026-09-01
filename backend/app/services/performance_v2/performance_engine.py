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
    PerformanceResult,
    PerformanceWarning,
    ProfitabilityMetrics,
    RiskMetrics,
    WorkspacePerformanceMetrics,
)
from .performance_context import validate_performance_context


# Python syntax workaround avoided below by defining the actual import cleanly.
from .models import WinLossMetrics, DERIVED_OUTPUT_KEYS


def _read_path(obj: Any, path: str) -> Any:
    """Read a flat/dotted field, including canonical nested evidence sections."""
    if obj is None:
        return None

    def step(current: Any, part: str) -> Any:
        if current is None:
            return None
        if isinstance(current, Mapping):
            return current.get(part)
        return getattr(current, part, None)

    # First honour the exact requested path.
    current = obj
    for part in path.split("."):
        current = step(current, part)
        if current is None:
            break
    if current is not None:
        return current

    # Canonical evidence is commonly partitioned into these sections.
    # Try the requested field against each section without changing its meaning.
    if "." not in path:
        for section in (
            "financial", "execution", "trading", "position", "timing",
            "instrument", "market", "pricing", "quote", "identity",
            "provenance", "metadata", "provider",
        ):
            nested = step(obj, section)
            value = step(nested, path)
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


class TradingPerformanceEngine:
    """
    Canonical V2 TPS engine.

    One engine handles both:
        - claim-scoped performance
        - workspace-generalized performance

    The engine consumes PerformanceContext only.
    """

    VERSION = "2.5"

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

        metadata = self._metadata(context)
        derived_outputs = self._calculate_derived_outputs(
            context,
            profitability=profitability,
            win_loss=win_loss,
            risk=risk,
            capital=capital,
            execution=execution,
            exposure=exposure,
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

        metadata = self._metadata(
            context,
            evidence_object_count=sum(
                len(item.all_evidence_objects())
                for item in contexts
            ),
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
            else 0.0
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
            else 0.0
        )
        average_loss = (
            abs(sum(losses)) / losing_count
            if losing_count
            else 0.0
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
                if average_loss > 0
                else 0.0
            ),
        )

    def _calculate_risk(
        self,
        context: PerformanceContext,
    ) -> RiskMetrics:
        pnl = self._pnl_values(context.trades)

        running = 0.0
        peak = 0.0
        max_drawdown = 0.0

        for value in pnl:
            running += value
            peak = max(peak, running)
            max_drawdown = max(
                max_drawdown,
                peak - running,
            )

        equity_values = [
            value
            for item in context.equities
            if (
                value := _number(
                    item,
                    ("equity", "value", "market_value", "financial.equity", "financial.value", "financial.market_value"),
                )
            ) is not None
        ]

        latest_equity = equity_values[-1] if equity_values else None

        if equity_values:
            equity_peak = equity_values[0]
            equity_drawdown = 0.0

            for value in equity_values:
                equity_peak = max(equity_peak, value)
                equity_drawdown = max(
                    equity_drawdown,
                    equity_peak - value,
                )

            max_drawdown = max(
                max_drawdown,
                equity_drawdown,
            )

        margin_values = [
            value
            for item in context.margins
            if (
                value := _number(
                    item,
                    ("margin_used", "posted_margin", "required_margin", "financial.margin_used", "financial.posted_margin", "financial.required_margin"),
                )
            ) is not None
        ]

        exposure = self._latest_exposure(context.positions)

        return_series = self._build_return_series(
            context,
            pnl=pnl,
            equity_values=equity_values,
        )

        volatility, sharpe, sortino = self._calculate_risk_adjusted_metrics(
            return_series
        )

        return RiskMetrics(
            max_drawdown=max_drawdown,
            recovery_factor=(
                sum(pnl) / max_drawdown
                if max_drawdown > 0
                else 0.0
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


    @staticmethod
    def _build_return_series(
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
        # 1. Preferred: observed equity-to-equity returns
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
        # 2. Fallback: trade P&L / observed starting capital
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
        # 3. Fallback: trade P&L / observed trade notional
        #
        # This does not invent a portfolio capital base. Each return is
        # supported by the trade's own observed economic scale.
        # --------------------------------------------------------------
        trade_returns: list[float] = []

        for trade in context.trades:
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

    @staticmethod
    def _starting_capital(
        context: PerformanceContext,
    ) -> float | None:
        """
        Return the earliest valid capital anchor available to TPS.

        Balance is preferred because it represents the ledger capital base.
        Equity is the fallback when no balance evidence is available.
        """
        for item in context.balances:
            value = _number(
                item,
                (
                    "balance",
                    "ledger_balance",
                    "available_balance",
                ),
            )
            if value is not None:
                return value

        for item in context.equities:
            value = _number(
                item,
                (
                    "equity",
                    "value",
                    "market_value",
                ),
            )
            if value is not None:
                return value

        return None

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
        if balance and balance != 0 and equity is not None:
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

        return ExposureMetrics(
            open_position_count=len(context.positions),
            latest_exposure=(values[-1] if values else None),
            gross_exposure=(sum(abs(value) for value in values) if values else None),
            net_exposure=(sum(values) if values else None),
        )

    def _calculate_attribution(
        self,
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
            else 0.0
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
            item.average_win * item.winning_trades
            for item in win_loss_values
        )
        average_loss_numerator = sum(
            item.average_loss * item.losing_trades
            for item in win_loss_values
        )

        average_win = (
            average_win_numerator / winning
            if winning
            else 0.0
        )
        average_loss = (
            average_loss_numerator / losing
            if losing
            else 0.0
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
                if average_loss > 0
                else 0.0
            ),
        )

        risk_values = [
            self._calculate_risk(ctx)
            for ctx in contexts
        ]

        max_drawdown = max(
            (item.max_drawdown for item in risk_values),
            default=0.0,
        )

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
                if max_drawdown > 0
                else 0.0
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
            ("quantity", "qty", "volume", "order_quantity", "volume_initial", "ordered_quantity", "trading.quantity"),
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
            ),
        )

    @staticmethod
    def _filled_quantity(obj: Any) -> float | None:
        return _number(obj, ("filled_quantity", "fill_quantity", "filled_qty", "executed_quantity", "executed_qty", "filled_volume", "volume_filled", "volume_executed", "trading.filled_quantity"))

    @staticmethod
    def _price(obj: Any) -> float | None:
        return _number(obj, ("price", "execution_price", "fill_price", "entry_price", "exit_price", "current_price", "market_price", "close", "trading.price", "pricing.price"))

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
            ts = cls._timestamp(obj, ("timestamp", "time", "price_time", "observed_at", "created_at", "event_time", "timing.timestamp", "timing.observed_at"))
            if price is not None and price > 0 and ts is not None:
                points.append((ts, price))
        points.sort(key=lambda x: x[0])
        returns: list[float] = []
        for (_, previous), (_, current) in zip(points, points[1:]):
            if previous > 0:
                returns.append((current - previous) / previous)
        return returns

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
        Calculate claim-derived analytical outputs from evidence actually
        supplied to TPS.

        Important semantic rule:
            None = the required evidence or denominator is not available.
            0   = the supplied evidence proves the measured quantity is zero.

        The method performs analytics only. It does not query providers,
        acquire evidence, reconcile evidence, or make trust determinations.
        """
        trades = tuple(context.trades)
        orders = tuple(context.orders)
        executions = tuple(context.executions)
        deals = tuple(context.deals)
        positions = tuple(context.positions)
        prices = tuple(context.prices)
        quotes = tuple(context.quotes)
        market_data = tuple(context.market_data)

        outputs: dict[str, Any] = {key: None for key in DERIVED_OUTPUT_KEYS}

        # ------------------------------------------------------------------
        # Trade / performance outputs
        # ------------------------------------------------------------------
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
                "max_drawdown": risk.max_drawdown if (trades or context.equities) else None,
                "recovery_factor": risk.recovery_factor if trades else None,
                "volatility": risk.volatility,
                "sharpe": risk.sharpe,
                "sortino": risk.sortino,
                "execution_count": execution.execution_count if executions else None,
                "slippage": execution.average_slippage if executions or deals else None,
                "gross_exposure": exposure.gross_exposure if positions else None,
                "net_exposure": exposure.net_exposure if positions else None,
                "open_position_count": exposure.open_position_count if positions else None,
                "unrealized_pnl": cls._sum_field(
                    positions,
                    ("unrealized_pnl", "unrealized_profit", "floating_pnl"),
                ),
            }
        )

        trade_starts = [
            cls._timestamp(
                trade,
                ("opened_at", "open_time", "entry_time", "timing.opened_at", "timing.entry_time", "created_at"),
            )
            for trade in trades
        ]

        outputs["trade_duration"] = cls._average_duration_seconds(
            trades,
            ("opened_at", "open_time", "entry_time", "timing.opened_at", "timing.entry_time", "created_at"),
            ("closed_at", "close_time", "exit_time", "closed_time", "timing.closed_at", "timing.exit_time"),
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

        # ------------------------------------------------------------------
        # Position / exposure outputs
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

        # Holding duration is a completed-position statistic. Open-position age
        # is deliberately not inferred from updated_at without an explicit
        # claim/as-of timestamp.
        closed_positions = [
            position
            for position in positions
            if cls._timestamp(
                position,
                ("closed_at", "close_time", "exit_time", "closed_time", "timing.closed_at", "timing.exit_time"),
            )
            is not None
        ]
        outputs["holding_duration"] = cls._average_duration_seconds(
            closed_positions,
            ("opened_at", "open_time", "entry_time", "timing.opened_at", "timing.entry_time", "created_at"),
            ("closed_at", "close_time", "exit_time", "closed_time", "timing.closed_at", "timing.exit_time"),
        )

        traded_notional = sum(
            abs(value)
            for trade in trades
            if (value := cls._notional(trade)) is not None
        )
        if traded_notional and position_values:
            average_exposure = cls._mean(
                [abs(value) for value in position_values]
            )
            if average_exposure is not None and average_exposure > 0:
                outputs["position_turnover"] = traded_notional / average_exposure

        # ------------------------------------------------------------------
        # Order analytics
        # ------------------------------------------------------------------
        order_quantities: list[float] = []
        filled_quantities: list[float] = []
        status_known = 0
        cancelled = 0
        rejected = 0
        partial = 0
        lifecycle: list[float] = []

        order_id_keys = ("id", "order_id", "orderId")
        trade_order_ids = {
            str(order_id)
            for trade in trades
            if (order_id := cls._read_any(trade, ("order_id", "orderId", "order")))
            is not None
        }

        for order in orders:
            quantity = cls._ordered_quantity(order)
            filled = cls._filled_quantity(order)

            if quantity is not None and quantity > 0:
                order_quantities.append(quantity)
                if filled is not None:
                    filled_value = min(max(filled, 0.0), quantity)
                    filled_quantities.append(filled_value)
                    if 0 < filled_value < quantity:
                        partial += 1

            status = cls._status(order)
            if status is not None:
                status_known += 1
                if status in {"CANCELLED", "CANCELED"}:
                    cancelled += 1
                elif status in {"REJECTED", "REJECT"}:
                    rejected += 1

            start_time = cls._timestamp(
                order,
                ("created_at", "submitted_at", "placed_at", "order_time", "requested_at", "time", "timestamp"),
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
            if start_time is not None and end_time is not None and end_time >= start_time:
                lifecycle.append((end_time - start_time).total_seconds())

        outputs["order_count"] = len(orders) if orders else None

        # Fill rates require filled quantities for every quantity-bearing order;
        # otherwise a zero would incorrectly mean "nothing was filled".
        if order_quantities and len(filled_quantities) == len(order_quantities):
            ordered_total = sum(order_quantities)
            filled_total = sum(filled_quantities)
            if ordered_total > 0:
                outputs["fill_rate"] = filled_total / ordered_total
                outputs["unfilled_rate"] = 1.0 - outputs["fill_rate"]
            outputs["partial_fill_rate"] = partial / len(order_quantities)

        # State-rate metrics require a known state for the complete order set.
        if orders and status_known == len(orders):
            outputs["cancellation_rate"] = cancelled / len(orders)
            outputs["rejection_rate"] = rejected / len(orders)

        outputs["order_lifecycle_duration"] = cls._mean(lifecycle)

        # Conversion is only published when actual order/trade linkage exists.
        if orders and trade_order_ids:
            matched = sum(
                1
                for order in orders
                if (
                    order_id := cls._read_any(order, order_id_keys)
                ) is not None
                and str(order_id) in trade_order_ids
            )
            outputs["order_to_trade_conversion"] = matched / len(orders)

        # ------------------------------------------------------------------
        # Execution analytics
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
            if (quantity := cls._filled_execution_quantity(item)) is not None
            and quantity > 0
        ]

        if exec_prices:
            if len(exec_quantities) == len(exec_prices) and sum(exec_quantities) > 0:
                outputs["average_execution_price"] = sum(
                    price * quantity
                    for price, quantity in zip(exec_prices, exec_quantities)
                ) / sum(exec_quantities)
            else:
                outputs["average_execution_price"] = cls._mean(exec_prices)

        commission_values = [
            value
            for item in execution_objects
            if (value := _number(item, ("commission",))) is not None
        ]
        fee_values = [
            value
            for item in execution_objects
            if (value := _number(item, ("fees", "fee"))) is not None
        ]
        if commission_values or fee_values:
            outputs["execution_cost"] = sum(commission_values) + sum(fee_values)

        latency_values = [
            value
            for item in execution_objects
            if (
                value := cls._number_or_delta(
                    item,
                    ("execution_latency_ms", "latency_ms", "execution_latency"),
                    ("submitted_at", "created_at", "order_time", "requested_at", "timing.submitted_at", "timing.requested_at"),
                    ("executed_at", "fill_time", "execution_time", "timestamp", "filled_at", "timing.executed_at", "timing.filled_at"),
                )
            ) is not None
            and value >= 0
        ]
        # When execution records do not carry a submitted timestamp, derive
        # latency from their linked order. This remains evidence-backed: no
        # synthetic timestamp is introduced.
        if not latency_values and execution_objects and orders:
            order_by_id = {
                str(order_id): order
                for order in orders
                if (order_id := cls._read_any(order, order_id_keys)) is not None
            }
            linked_latency: list[float] = []
            for item in execution_objects:
                order_id = cls._read_any(
                    item,
                    ("order_id", "orderId", "parent_order_id"),
                )
                if order_id is None:
                    continue
                order = order_by_id.get(str(order_id))
                if order is None:
                    continue
                start = cls._timestamp(
                    order,
                    ("created_at", "submitted_at", "placed_at", "order_time", "requested_at", "time", "timestamp"),
                )
                end = cls._timestamp(
                    item,
                    ("executed_at", "execution_time", "fill_time", "filled_at", "timestamp"),
                )
                if start is not None and end is not None and end >= start:
                    linked_latency.append((end - start).total_seconds() * 1000.0)
            latency_values = linked_latency

        outputs["execution_latency"] = cls._mean(latency_values)

        # Fill quality is only a true quality measure when executions can be
        # linked to requested order quantity.
        if executions and orders:
            order_by_id = {
                str(order_id): order
                for order in orders
                if (order_id := cls._read_any(order, order_id_keys)) is not None
            }
            quality_ratios: list[float] = []
            for item in executions:
                order_id = cls._read_any(
                    item,
                    ("order_id", "orderId", "parent_order_id"),
                )
                if order_id is None:
                    continue
                order = order_by_id.get(str(order_id))
                if order is None:
                    continue
                requested = cls._ordered_quantity(order)
                executed = cls._filled_execution_quantity(item)
                if requested is not None and requested > 0 and executed is not None:
                    quality_ratios.append(
                        min(max(executed / requested, 0.0), 1.0)
                    )
            outputs["fill_quality"] = cls._mean(quality_ratios)

        # Evidence-backed slippage fallback: compare the observed execution
        # price to the linked order's observed open/request price. Only publish
        # it when every included execution has both sides of the comparison.
        if outputs.get("slippage") is None and executions and orders:
            order_by_id = {
                str(order_id): order
                for order in orders
                if (order_id := cls._read_any(order, order_id_keys)) is not None
            }
            linked_slippage: list[float] = []
            for item in executions:
                explicit = _number(item, ("slippage",))
                if explicit is not None:
                    linked_slippage.append(explicit)
                    continue
                order_id = cls._read_any(item, ("order_id", "orderId", "parent_order_id"))
                if order_id is None:
                    continue
                order = order_by_id.get(str(order_id))
                if order is None:
                    continue
                execution_price = cls._price(item)
                requested_price = _number(order, ("price_open", "price", "price_current", "expected_price"))
                if execution_price is not None and requested_price is not None:
                    linked_slippage.append(execution_price - requested_price)
            if linked_slippage:
                outputs["slippage"] = cls._mean(linked_slippage)

        # Execution consistency is calculated within symbol groups so EURUSD,
        # GBPJPY, futures prices, etc. are never mixed into one price-scale CV.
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

        # Keep fill distribution structured. It is not a scalar quality score.
        # Prefer order-linked execution quantities so execution records do not
        # need to redundantly carry the requested order quantity.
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

        # ------------------------------------------------------------------
        # Quote analytics
        # ------------------------------------------------------------------
        spreads: list[float] = []
        valid_quote_count = 0
        quote_times: list[datetime] = []

        for quote in quotes:
            bid = _number(quote, ("bid", "bid_price"))
            ask = _number(quote, ("ask", "ask_price"))
            timestamp = cls._timestamp(
                quote,
                ("timestamp", "quote_time", "observed_at", "created_at"),
            )
            if bid is not None and ask is not None and ask >= bid:
                valid_quote_count += 1
                spreads.append(ask - bid)
            if timestamp is not None:
                quote_times.append(timestamp)

        outputs["spread"] = cls._mean(spreads)
        outputs["bid_ask_quality"] = (
            valid_quote_count / len(quotes) if quotes else None
        )

        # A freshness age needs an explicit as-of/capture time. Do not use the
        # latest quote in the dataset as a fake "now" value.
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
        outputs["spread_at_execution"] = cls._mean(execution_spreads)

        # Compare execution prices with the nearest quote for the same symbol
        # and closest observation time.
        quote_points: dict[str, list[tuple[datetime, float, float]]] = defaultdict(list)
        for quote in quotes:
            symbol = _text(quote, ("symbol", "instrument", "asset", "instrument.symbol"))
            bid = _number(quote, ("bid", "bid_price"))
            ask = _number(quote, ("ask", "ask_price"))
            timestamp = cls._timestamp(
                quote,
                ("timestamp", "quote_time", "observed_at", "created_at"),
            )
            if (
                symbol
                and bid is not None
                and ask is not None
                and timestamp is not None
                and ask >= bid
            ):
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
                ("timestamp", "executed_at", "execution_time", "filled_at"),
            )
            if not symbol or execution_price is None or execution_time is None:
                continue

            points = quote_points.get(symbol, [])
            if points:
                quote_timestamp, bid, ask = min(
                    points,
                    key=lambda point: abs(
                        (point[0] - execution_time).total_seconds()
                    ),
                )
                del quote_timestamp
                midpoint = (bid + ask) / 2.0
                execution_context_deltas.append(execution_price - midpoint)

            reference_price = _number(
                execution_item,
                ("benchmark_price", "reference_price", "expected_price"),
            )
            if reference_price is not None:
                benchmark_deltas.append(execution_price - reference_price)

        outputs["execution_price_context"] = cls._mean(execution_context_deltas)
        outputs["execution_price_comparison"] = cls._mean(benchmark_deltas)
        outputs["execution_context"] = outputs["execution_price_context"]

        # ------------------------------------------------------------------
        # Price / mark-to-market analytics
        # ------------------------------------------------------------------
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
                    ("timestamp", "price_time", "observed_at", "created_at"),
                ) is not None
            )
            outputs["price_validation"] = valid_reference_count / len(prices)

        outputs["mark_to_market"] = cls._sum_field(
            positions,
            ("market_value", "notional_value", "exposure"),
        )

        # ------------------------------------------------------------------
        # Market-data analytics
        # ------------------------------------------------------------------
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

        strategy_map: dict[str, float] = defaultdict(float)
        for trade in trades:
            pnl = _number(
                trade,
                ("net_pnl", "net_profit", "realized_pnl"),
            )
            strategy = _text(
                trade,
                ("strategy_tag", "strategy", "strategy_id", "trading.strategy_tag"),
            )
            if pnl is not None and strategy:
                strategy_map[strategy] += pnl
        outputs["strategy_performance"] = dict(strategy_map) or None

        # The audited TPS contract is exactly 58 derived outputs.
        # Keep internal helper values out of the public result.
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

    def _metadata(
        self,
        context: PerformanceContext,
        *,
        evidence_object_count: int | None = None,
    ) -> PerformanceMetadata:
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
            metadata=dict(context.metadata),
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
        values: list[float] = []

        for trade in trades:
            value = _number(
                trade,
                ("net_pnl", "net_profit", "realized_pnl"),
            )
            if value is not None:
                values.append(value)

        return values

    @staticmethod
    def _latest(
        objects: Iterable[Any],
        names: Sequence[str],
    ) -> float | None:
        values = [
            value
            for item in objects
            if (value := _number(item, names)) is not None
        ]
        return values[-1] if values else None

    @staticmethod
    def _latest_exposure(
        positions: Iterable[Any],
    ) -> float | None:
        values = [
            value
            for item in positions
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
        profit_factor: float,
    ) -> str:
        if profit_factor <= 0:
            return "No Data"
        if profit_factor >= 2.0:
            return "STRONG"
        if profit_factor >= 1.2:
            return "MODERATE"
        return "WEAK"
