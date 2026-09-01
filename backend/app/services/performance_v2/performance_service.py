from __future__ import annotations

from typing import Any, Sequence

from .models import (
    ClaimPerformanceMetrics,
    PerformanceCalculationMode,
    PerformanceContext,
    PerformanceResult,
    PerformanceScope,
    WorkspacePerformanceMetrics,
)
from .performance_engine import TradingPerformanceEngine
from .registry_adapter import TPSRegistryAdapter


class TPSService:
    """
    Canonical TPS V2 public service.

    UCS / Claim Operations defines scope.
    Evidence Registry supplies canonical evidence context.
    TPS computes claim- and workspace-level performance metrics.
    """

    VERSION = "2.5"

    def __init__(
        self,
        engine: TradingPerformanceEngine | None = None,
        registry_adapter: TPSRegistryAdapter | None = None,
    ) -> None:
        self._engine = engine or TradingPerformanceEngine()
        self._registry_adapter = registry_adapter or TPSRegistryAdapter()

    def compute_claim_performance(
        self,
        context: PerformanceContext,
    ) -> ClaimPerformanceMetrics:
        result = self._engine.compute(
            context,
            mode=PerformanceCalculationMode.CLAIM,
        )
        if result.claim_metrics is None:
            raise RuntimeError(
                "TPS claim calculation did not produce claim metrics."
            )
        return result.claim_metrics

    def compute_workspace_performance(
        self,
        context: PerformanceContext,
        *,
        claim_contexts: Sequence[PerformanceContext] | None = None,
    ) -> WorkspacePerformanceMetrics:
        result = self._engine.compute(
            context,
            mode=PerformanceCalculationMode.WORKSPACE,
            claim_contexts=claim_contexts,
        )
        if result.workspace_metrics is None:
            raise RuntimeError(
                "TPS workspace calculation did not produce workspace metrics."
            )
        return result.workspace_metrics

    def compute(
        self,
        context: PerformanceContext,
        *,
        mode: PerformanceCalculationMode | None = None,
        claim_contexts: Sequence[PerformanceContext] | None = None,
    ) -> PerformanceResult:
        return self._engine.compute(
            context,
            mode=mode,
            claim_contexts=claim_contexts,
        )

    def compute_claim_performance_from_registry(
        self,
        *,
        scope: PerformanceScope,
        registry_context: Any,
    ) -> ClaimPerformanceMetrics:
        context = self._registry_adapter.build_context(
            scope=scope,
            registry_context=registry_context,
        )
        return self.compute_claim_performance(context)

    def compute_workspace_performance_from_registry(
        self,
        *,
        workspace_scope: PerformanceScope,
        registry_context: Any | None = None,
        claim_registry_contexts: Sequence[Any] | None = None,
    ) -> WorkspacePerformanceMetrics:
        if workspace_scope.claim_schema_id is not None:
            raise ValueError(
                "workspace_scope must not contain claim_schema_id."
            )

        workspace_context = self._registry_adapter.build_context(
            scope=workspace_scope,
            registry_context=registry_context or {"evidence": {}},
        )

        claim_contexts = None
        if claim_registry_contexts is not None:
            claim_contexts = tuple(
                self._registry_adapter.build_context(
                    scope=self._require_claim_scope(item),
                    registry_context=self._unwrap_claim_registry_context(item),
                )
                for item in claim_registry_contexts
            )

        return self.compute_workspace_performance(
            workspace_context,
            claim_contexts=claim_contexts,
        )

    @staticmethod
    def _require_claim_scope(item: Any) -> PerformanceScope:
        scope = (
            item.get("scope")
            if isinstance(item, dict)
            else getattr(item, "scope", None)
        )

        if not isinstance(scope, PerformanceScope):
            raise ValueError(
                "Each claim registry context must expose a PerformanceScope."
            )

        if not scope.is_claim_scope:
            raise ValueError(
                "Each claim registry context must contain claim_schema_id."
            )

        return scope

    @staticmethod
    def _unwrap_claim_registry_context(item: Any) -> Any:
        if isinstance(item, dict) and "registry_context" in item:
            return item["registry_context"]

        value = getattr(item, "registry_context", None)
        return value if value is not None else item
