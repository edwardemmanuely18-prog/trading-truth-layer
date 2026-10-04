from __future__ import annotations

from collections.abc import Mapping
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
from app.services.currency_v2 import CurrencyNormalizationMode


class TPSService:
    """
    Canonical TPS V2 public service.

    UCS / Claim Operations defines scope.
    Evidence Registry supplies canonical evidence context.
    TPS computes claim- and workspace-level performance metrics.
    """

    VERSION = "2.8"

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

    @staticmethod
    def _preserve_reporting_currency(
        registry_context: Any,
        fallback_reporting_currency: str,
    ) -> dict[str, Any]:
        """
        Preserve CNS/Currency-V2 reporting currency explicitly at the
        Registry -> TPS boundary.

        Priority:
            1. normalized context metadata.reporting_currency
            2. normalized context metadata.currency_normalization.reporting_currency
            3. normalized context top-level reporting_currency
            4. method-level reporting_currency fallback

        The fallback is only used when CNS did not expose a reporting currency.
        No native broker currency is inferred here.
        """
        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", {}),
                "evidence_profile": getattr(
                    registry_context,
                    "evidence_profile",
                    None,
                ),
                "reconciliation_context": getattr(
                    registry_context,
                    "reconciliation_context",
                    None,
                ),
                "coverage_context": getattr(
                    registry_context,
                    "coverage_context",
                    None,
                ),
                "freshness_context": getattr(
                    registry_context,
                    "freshness_context",
                    None,
                ),
                "warnings": getattr(
                    registry_context,
                    "warnings",
                    (),
                ),
                "limitations": getattr(
                    registry_context,
                    "limitations",
                    (),
                ),
                "metadata": getattr(
                    registry_context,
                    "metadata",
                    {},
                ),
                "reporting_currency": getattr(
                    registry_context,
                    "reporting_currency",
                    None,
                ),
            }

        metadata = envelope.get("metadata")
        metadata = dict(metadata) if isinstance(metadata, Mapping) else {}

        currency_normalization = metadata.get("currency_normalization")
        currency_normalization = (
            dict(currency_normalization)
            if isinstance(currency_normalization, Mapping)
            else {}
        )

        candidates = (
            metadata.get("reporting_currency"),
            currency_normalization.get("reporting_currency"),
            envelope.get("reporting_currency"),
            fallback_reporting_currency,
        )

        reporting_currency: str | None = None

        for candidate in candidates:
            if isinstance(candidate, str) and candidate.strip():
                reporting_currency = candidate.strip().upper()
                break

        if reporting_currency is None:
            raise ValueError(
                "TPS requires a canonical reporting currency after CNS normalization."
            )

        # Preserve existing CNS metadata while making the canonical reporting
        # currency explicit at both metadata locations consumed downstream.
        metadata["reporting_currency"] = reporting_currency

        currency_normalization["reporting_currency"] = reporting_currency
        metadata["currency_normalization"] = currency_normalization

        envelope["metadata"] = metadata
        envelope["reporting_currency"] = reporting_currency

        return envelope

    def compute_claim_performance_from_calculation_context(
        self,
        *,
        scope: PerformanceScope,
        normalized_calculation_context: Any,
    ) -> ClaimPerformanceMetrics:
        """Compute TPS strictly from the one shared CNS context."""
        if normalized_calculation_context is None:
            raise ValueError("TPS V2 requires a NormalizedCalculationContext supplied by Claim Operations.")
        projected = getattr(normalized_calculation_context, "projected_registry_context", None)
        if not isinstance(projected, Mapping):
            raise ValueError("NormalizedCalculationContext must contain projected_registry_context.")
        preserved = self._preserve_reporting_currency(
            projected,
            getattr(normalized_calculation_context, "reporting_currency", ""),
        )
        context = self._registry_adapter.build_context(
            scope=scope,
            registry_context=preserved,
            normalized_calculation_context=normalized_calculation_context,
        )
        return self.compute_claim_performance(context)


    def compute_workspace_performance_from_calculation_context(
        self,
        *,
        workspace_scope: PerformanceScope,
        normalized_calculation_context: Any,
        claim_contexts: Sequence[PerformanceContext] | None = None,
    ) -> WorkspacePerformanceMetrics:
        """Compute workspace TPS from a pre-frozen CNS context."""
        if workspace_scope.claim_schema_id is not None:
            raise ValueError("workspace_scope must not contain claim_schema_id.")
        projected = getattr(normalized_calculation_context, "projected_registry_context", None)
        if not isinstance(projected, Mapping):
            raise ValueError("NormalizedCalculationContext must contain projected_registry_context.")
        preserved = self._preserve_reporting_currency(
            projected,
            getattr(normalized_calculation_context, "reporting_currency", ""),
        )
        context = self._registry_adapter.build_context(
            scope=workspace_scope,
            registry_context=preserved,
            normalized_calculation_context=normalized_calculation_context,
        )
        return self.compute_workspace_performance(
            context,
            claim_contexts=claim_contexts,
        )


    def compute_claim_performance_from_registry(
        self,
        *,
        scope: PerformanceScope,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
        **_: Any,
    ) -> ClaimPerformanceMetrics:
        """Compatibility entrypoint; governed callers must supply CNS context."""
        if normalized_calculation_context is None:
            raise RuntimeError(
                "TPS boundary violation: provide the shared NormalizedCalculationContext; "
                "TPS no longer performs currency normalization."
            )
        return self.compute_claim_performance_from_calculation_context(
            scope=scope,
            normalized_calculation_context=normalized_calculation_context,
        )

    def compute_workspace_performance_from_registry(
        self,
        *,
        workspace_scope: PerformanceScope,
        registry_context: Any | None = None,
        normalized_calculation_context: Any | None = None,
        claim_contexts: Sequence[PerformanceContext] | None = None,
        **_: Any,
    ) -> WorkspacePerformanceMetrics:
        if normalized_calculation_context is None:
            raise RuntimeError(
                "TPS boundary violation: provide the shared NormalizedCalculationContext; "
                "TPS no longer performs currency normalization."
            )
        return self.compute_workspace_performance_from_calculation_context(
            workspace_scope=workspace_scope,
            normalized_calculation_context=normalized_calculation_context,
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