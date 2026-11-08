from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .analytics_context import AnalyticsContext
from .analytics_engine import DomainAnalyticsEngine
from .models import AnalyticsScope, DomainAnalyticsResult
from .registry_adapter import DASRegistryAdapter
from app.services.currency_v2 import CurrencyNormalizationMode


class DASService:
    """Canonical DAS public service."""

    VERSION = "1.0"

    def __init__(
        self,
        engine: DomainAnalyticsEngine | None = None,
        registry_adapter: DASRegistryAdapter | None = None,
    ) -> None:
        self._engine = engine or DomainAnalyticsEngine()
        self._registry_adapter = registry_adapter or DASRegistryAdapter()

    def domains_for_claim(self, claim_type: str) -> tuple[str, ...]:
        """Expose the engine's canonical claim-to-domain applicability map."""
        return self._engine.domains_for_claim(claim_type)

    def compute(
        self,
        context: AnalyticsContext,
        *,
        domains: Sequence[str] | None = None,
    ) -> DomainAnalyticsResult:
        return self._engine.compute(context, domains=domains)

    @staticmethod
    def _preserve_reporting_currency(
        registry_context: Any,
        fallback_reporting_currency: Any,
    ) -> dict[str, Any]:
        """Carry CNS reporting currency into the DAS registry projection.

        TPS already performs this hand-off before constructing its calculation
        context. DAS must do the same because domain measurement contracts read
        ``context.metadata.reporting_currency``; the normalized calculation
        context remains the authority when the projected registry metadata omits
        that field. No currency is inferred from values or broker labels.
        """
        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", {}),
                "metadata": getattr(registry_context, "metadata", {}),
                "reporting_currency": getattr(registry_context, "reporting_currency", None),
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
        reporting_currency = next(
            (
                value.strip().upper()
                for value in candidates
                if isinstance(value, str) and value.strip()
            ),
            None,
        )
        if reporting_currency is None:
            # Preserve the existing non-monetary/unavailable analytics behavior
            # when CNS has no usable reporting denomination to expose.
            return envelope

        metadata["reporting_currency"] = reporting_currency
        currency_normalization["reporting_currency"] = reporting_currency
        metadata["currency_normalization"] = currency_normalization
        envelope["metadata"] = metadata
        envelope["reporting_currency"] = reporting_currency
        return envelope

    def compute_from_calculation_context(
        self,
        *,
        scope: AnalyticsScope,
        normalized_calculation_context: Any,
        domains: Sequence[str] | None = None,
        registry_context_override: Any | None = None,
    ) -> DomainAnalyticsResult:
        """Compute DAS strictly from the shared CNS calculation context."""
        if normalized_calculation_context is None:
            raise ValueError("DAS V2 requires a NormalizedCalculationContext supplied by Claim Operations.")
        projected = (
            registry_context_override
            if registry_context_override is not None
            else getattr(normalized_calculation_context, "projected_registry_context", None)
        )
        if not isinstance(projected, dict):
            try:
                projected = dict(projected or {})
            except Exception as exc:
                raise ValueError("NormalizedCalculationContext must contain projected_registry_context.") from exc
        projected = self._preserve_reporting_currency(
            projected,
            getattr(normalized_calculation_context, "reporting_currency", None),
        )
        context = self._registry_adapter.build_context(
            scope=scope,
            registry_context=projected,
            normalized_calculation_context=normalized_calculation_context,
        )
        return self.compute(context, domains=domains)


    def compute_from_registry(
        self,
        *,
        scope: AnalyticsScope,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
        domains: Sequence[str] | None = None,
        **_: Any,
    ) -> DomainAnalyticsResult:
        if normalized_calculation_context is None:
            raise RuntimeError(
                "DAS boundary violation: provide the shared NormalizedCalculationContext; "
                "DAS no longer performs currency normalization."
            )
        return self.compute_from_calculation_context(
            scope=scope,
            normalized_calculation_context=normalized_calculation_context,
            domains=domains,
        )

    def compute_claim_from_registry(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        registry_context: Any,
        normalized_calculation_context: Any | None = None,
        period_start=None,
        period_end=None,
        domains: Sequence[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **_: Any,
    ) -> DomainAnalyticsResult:
        if normalized_calculation_context is None:
            raise RuntimeError(
                "DAS boundary violation: provide the shared NormalizedCalculationContext; "
                "DAS no longer performs currency normalization."
            )
        scope = AnalyticsScope(
            workspace_id=workspace_id,
            claim_id=claim_id,
            period_start=period_start,
            period_end=period_end,
            metadata=metadata or {},
        )
        return self.compute_from_calculation_context(
            scope=scope,
            normalized_calculation_context=normalized_calculation_context,
            domains=domains,
        )
