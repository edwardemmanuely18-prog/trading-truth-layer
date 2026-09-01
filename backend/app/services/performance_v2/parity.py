from __future__ import annotations

"""
TTL V2 — TPS parity harness.

Purpose:
    Compare the production V1 TPS analytics contract against TPS V2 for the
    same trade universe.

This module is a migration/research harness, not a new production authority.
It must not be used by production consumers.

Important V1 semantics observed in the existing implementation:
    - V1 computes metrics from Trade.net_pnl values.
    - V1 expectancy is win_rate * average_win - loss_rate * average_loss.
    - V1 profit_factor uses gross_profit when gross_loss == 0.
    - V1 performance_band uses:
          Institutional: PF >= 2.0 and win_rate >= 60%
          Professional:  PF >= 1.50
          Developing:    PF >= 1.00
          Weak:          otherwise
    - V1 rounds several output values to 4 decimals.
    - V1 drawdown is delegated to its equity-curve/drawdown utilities.

The parity harness deliberately reports these as observed V1 behavior. It does
not silently rewrite V1 semantics into V2 semantics.
"""

from dataclasses import dataclass, field
from math import isclose
from typing import Any, Callable, Mapping, Sequence

from .models import PerformanceContext, PerformanceScope
from .performance_engine import TradingPerformanceEngine
from .performance_context import build_performance_context


@dataclass(slots=True, frozen=True)
class ParityFieldComparison:
    field: str
    v1_value: Any
    v2_value: Any
    equivalent: bool
    intentional_difference: bool = False
    reason: str | None = None


@dataclass(slots=True, frozen=True)
class ParityReport:
    mode: str
    fields: tuple[ParityFieldComparison, ...]
    exact_match: bool
    expected_differences: tuple[str, ...] = ()
    unexpected_differences: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.exact_match and not self.unexpected_differences


@dataclass(slots=True, frozen=True)
class V1MetricSnapshot:
    trade_count: int
    net_profit: float
    gross_profit: float
    gross_loss: float
    profit_factor: float
    expectancy: float
    average_win: float
    average_loss: float
    payoff_ratio: float
    winning_trades: int
    losing_trades: int
    win_rate: float
    loss_rate: float
    max_drawdown: float
    recovery_factor: float
    performance_band: str


def _metric(
    value: Any,
    *,
    precision: int = 4,
) -> Any:
    if isinstance(value, float):
        return round(value, precision)
    return value


def normalize_v1_metrics(raw: Mapping[str, Any]) -> V1MetricSnapshot:
    """
    Normalize the production V1 analytics dictionary into a stable parity
    snapshot.

    V1's win_rate/loss_rate are percentages in the canonical output.
    """

    return V1MetricSnapshot(
        trade_count=int(raw.get("trade_count", 0)),
        net_profit=_metric(float(raw.get("net_profit", raw.get("net_pnl", 0.0)))),
        gross_profit=_metric(float(raw.get("gross_profit", 0.0))),
        gross_loss=_metric(float(raw.get("gross_loss", 0.0))),
        profit_factor=_metric(float(raw.get("profit_factor", 0.0))),
        expectancy=_metric(float(raw.get("expectancy", 0.0))),
        average_win=_metric(float(raw.get("average_win", 0.0))),
        average_loss=_metric(float(raw.get("average_loss", 0.0))),
        payoff_ratio=_metric(float(raw.get("payoff_ratio", 0.0))),
        winning_trades=int(
            raw.get("winning_trades", raw.get("wins", 0))
        ),
        losing_trades=int(
            raw.get("losing_trades", raw.get("losses", 0))
        ),
        win_rate=_metric(float(raw.get("win_rate", 0.0))),
        loss_rate=_metric(float(raw.get("loss_rate", 0.0))),
        max_drawdown=_metric(float(raw.get("max_drawdown", 0.0))),
        recovery_factor=_metric(float(raw.get("recovery_factor", 0.0))),
        performance_band=str(
            raw.get("performance_band", "No Data")
        ),
    )


def v2_snapshot(context: PerformanceContext) -> dict[str, Any]:
    result = TradingPerformanceEngine().compute(context)

    if result.claim_metrics is None:
        raise ValueError(
            "Parity harness requires a claim-scoped PerformanceContext."
        )

    metrics = result.claim_metrics

    return {
        "trade_count": metrics.win_loss.trade_count,
        "net_profit": metrics.profitability.net_profit,
        "gross_profit": metrics.profitability.gross_profit,
        "gross_loss": metrics.profitability.gross_loss,
        "profit_factor": metrics.profitability.profit_factor,
        "expectancy": metrics.profitability.expectancy,
        "average_win": metrics.win_loss.average_win,
        "average_loss": metrics.win_loss.average_loss,
        "payoff_ratio": metrics.win_loss.payoff_ratio,
        "winning_trades": metrics.win_loss.winning_trades,
        "losing_trades": metrics.win_loss.losing_trades,
        "win_rate": metrics.win_loss.win_rate,
        "loss_rate": metrics.win_loss.loss_rate,
        "max_drawdown": metrics.risk.max_drawdown,
        "recovery_factor": metrics.risk.recovery_factor,
        "performance_band": metrics.performance_band,
    }


V1_TO_V2_FIELDS = (
    "trade_count",
    "net_profit",
    "gross_profit",
    "gross_loss",
    "profit_factor",
    "expectancy",
    "average_win",
    "average_loss",
    "payoff_ratio",
    "winning_trades",
    "losing_trades",
    "win_rate",
    "loss_rate",
    "max_drawdown",
    "recovery_factor",
    "performance_band",
)


def compare_v1_v2(
    *,
    v1_metrics: Mapping[str, Any],
    v2_context: PerformanceContext,
    tolerance: float = 1e-4,
) -> ParityReport:
    v1 = normalize_v1_metrics(v1_metrics)
    v2 = v2_snapshot(v2_context)

    fields: list[ParityFieldComparison] = []
    expected: list[str] = []
    unexpected: list[str] = []

    for field_name in V1_TO_V2_FIELDS:
        v1_value = getattr(v1, field_name)
        v2_value = v2[field_name]

        if field_name == "performance_band":
            equivalent = v1_value == _v2_compatible_band(
                v1_value=v1_value,
                v2_value=v2_value,
                profit_factor=v2["profit_factor"],
                win_rate=v2["win_rate"],
            )

            intentional = v1_value != v2_value
            reason = None

            if intentional:
                reason = (
                    "V1 uses a four-level institutional/professional/developing/"
                    "weak classification; Batch 1 V2 uses its own analytical "
                    "band until V1 parity is intentionally finalized."
                )
                expected.append(field_name)

            fields.append(
                ParityFieldComparison(
                    field=field_name,
                    v1_value=v1_value,
                    v2_value=v2_value,
                    equivalent=equivalent,
                    intentional_difference=intentional,
                    reason=reason,
                )
            )
            continue

        if isinstance(v1_value, (int, float)) and isinstance(
            v2_value,
            (int, float),
        ):
            equivalent = isclose(
                float(v1_value),
                float(v2_value),
                rel_tol=tolerance,
                abs_tol=tolerance,
            )
        else:
            equivalent = v1_value == v2_value

        intentional = False
        reason = None

        # Observed semantic differences currently present between production
        # V1 and Batch 1 V2.
        if field_name == "profit_factor" and v1_value != v2_value:
            # V1 returns gross_profit if there are no losses; V2 currently
            # returns 0 in that condition.
            if float(v1.gross_loss) == 0:
                intentional = True
                reason = (
                    "V1 uses gross_profit as profit_factor when gross_loss is "
                    "zero; V2 currently reports zero in this edge case."
                )

        if field_name == "max_drawdown" and not equivalent:
            intentional = True
            reason = (
                "V1 derives drawdown through its equity-curve/drawdown "
                "utilities; Batch 1 V2 currently uses available equity "
                "evidence plus cumulative trade outcomes."
            )

        if field_name == "recovery_factor" and not equivalent:
            intentional = True
            reason = (
                "Recovery factor follows the respective V1/V2 drawdown "
                "calculation semantics and is therefore expected to differ "
                "while drawdown parity is not yet locked."
            )

        fields.append(
            ParityFieldComparison(
                field=field_name,
                v1_value=v1_value,
                v2_value=v2_value,
                equivalent=equivalent,
                intentional_difference=intentional,
                reason=reason,
            )
        )

        if not equivalent:
            if intentional:
                expected.append(field_name)
            else:
                unexpected.append(field_name)

    exact = not unexpected and all(
        item.equivalent or item.intentional_difference
        for item in fields
    )

    return ParityReport(
        mode="claim",
        fields=tuple(fields),
        exact_match=exact,
        expected_differences=tuple(expected),
        unexpected_differences=tuple(unexpected),
    )


def build_v2_claim_context_from_trade_objects(
    *,
    scope: PerformanceScope,
    trades: Sequence[Any],
) -> PerformanceContext:
    """
    Convenience constructor for parity runs using the exact historical trade
    universe supplied to the V1 metric function.
    """

    return build_performance_context(
        scope=scope,
        evidence={"trades": tuple(trades)},
    )


def run_v1_function_parity(
    *,
    v1_compute: Callable[[list[Any]], Mapping[str, Any]],
    trades: Sequence[Any],
    scope: PerformanceScope,
) -> ParityReport:
    """
    Execute the production V1 metric function and compare it against TPS V2
    using the identical historical trade sequence.

    `v1_compute` should normally be:
        app.services.trade_metrics_service.compute_trade_metrics
    """

    v1_metrics = v1_compute(list(trades))

    context = build_v2_claim_context_from_trade_objects(
        scope=scope,
        trades=trades,
    )

    return compare_v1_v2(
        v1_metrics=v1_metrics,
        v2_context=context,
    )


def _v2_compatible_band(
    *,
    v1_value: str,
    v2_value: str,
    profit_factor: float,
    win_rate: float,
) -> bool:
    """
    Parity helper used only for reporting.

    We do not map V2's current band into a fake V1 verdict. This function only
    identifies whether the current V2 numeric state would qualify for the V1
    band threshold.
    """

    if v1_value == "Institutional":
        return profit_factor >= 2.0 and win_rate >= 60.0

    if v1_value == "Professional":
        return profit_factor >= 1.50

    if v1_value == "Developing":
        return profit_factor >= 1.00

    if v1_value == "Weak":
        return profit_factor < 1.00

    if v1_value == "No Data":
        return profit_factor == 0.0

    return v1_value == v2_value
