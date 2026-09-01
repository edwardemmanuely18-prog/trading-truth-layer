from __future__ import annotations

"""
TTL V2 — Real V1 ↔ V2 parity runner.

This module is a migration validation tool only.

Production V1 claim path:
    ClaimSchema
      -> resolve_schema_trades()
      -> TradeNormalizationService.normalize()
      -> compute_trade_metrics()

TPS V2 receives the exact normalized trade universe used by V1 for parity.
"""

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from .models import PerformancePeriodType, PerformanceScope
from .parity import (
    ParityReport,
    build_v2_claim_context_from_trade_objects,
    compare_v1_v2,
)


@dataclass(slots=True, frozen=True)
class RealClaimParityResult:
    claim_schema_id: int
    workspace_id: int
    raw_trade_count: int
    normalized_trade_count: int
    report: ParityReport


@dataclass(slots=True, frozen=True)
class RealWorkspaceParityResult:
    workspace_id: int
    claim_count: int
    trade_count: int
    report: ParityReport


def run_real_claim_parity(
    *,
    db: Any,
    claim: Any,
    resolve_schema_trades: Callable[[Any, Any], Sequence[Any]],
    normalize_trades: Callable[..., Sequence[Any]],
    compute_trade_metrics: Callable[[list[Any]], Mapping[str, Any]],
) -> RealClaimParityResult:
    raw_trades = tuple(
        resolve_schema_trades(claim, db)
    )

    normalized = tuple(
        normalize_trades(
            db=db,
            workspace_id=claim.workspace_id,
            trades=list(raw_trades),
        )
    )

    v1_metrics = compute_trade_metrics(list(normalized))

    scope = PerformanceScope(
        workspace_id=claim.workspace_id,
        claim_schema_id=claim.id,
        period_type=PerformancePeriodType.CLAIM,
        metadata={
            "parity_source": "production_v1_trade_path",
            "raw_trade_count": len(raw_trades),
            "normalized_trade_count": len(normalized),
        },
    )

    context = build_v2_claim_context_from_trade_objects(
        scope=scope,
        trades=normalized,
    )

    report = compare_v1_v2(
        v1_metrics=v1_metrics,
        v2_context=context,
    )

    return RealClaimParityResult(
        claim_schema_id=claim.id,
        workspace_id=claim.workspace_id,
        raw_trade_count=len(raw_trades),
        normalized_trade_count=len(normalized),
        report=report,
    )
