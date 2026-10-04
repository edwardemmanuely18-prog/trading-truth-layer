"""Canonical CNS V2 application service."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .models import CurrencyNormalizationContext, CurrencyNormalizationMode, NormalizedEvidence
from .normalization_engine import CurrencyNormalizationEngine
from .rate_cache import CurrencyRateCache
from .rate_resolver import CurrencyRateResolver
from .registry_adapter import CurrencyEvidenceRegistryAdapter


class CurrencyNormalizationService:
    """Single entry point for bounded Registry → CNS normalization."""

    def __init__(
        self,
        *,
        resolver: CurrencyRateResolver,
        registry_adapter: CurrencyEvidenceRegistryAdapter | None = None,
        cache: CurrencyRateCache | None = None,
    ) -> None:
        self.registry_adapter = registry_adapter or CurrencyEvidenceRegistryAdapter()
        self.engine = CurrencyNormalizationEngine(
            resolver=resolver,
            cache=cache,
        )

    def normalize_claim_evidence(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        reporting_currency: str,
        mode: CurrencyNormalizationMode,
        evidence: Iterable[Any],
        scope: Mapping[str, Any] | None = None,
        rate_policy: Mapping[str, Any] | None = None,
    ) -> tuple[CurrencyNormalizationContext, list[NormalizedEvidence]]:
        """Normalize monetary observations from bounded Registry evidence."""

        observations = self.registry_adapter.extract_observations(evidence)
        return self.engine.normalize_observations(
            workspace_id=workspace_id,
            claim_id=claim_id,
            reporting_currency=reporting_currency,
            mode=mode,
            observations=observations,
            scope=scope,
            rate_policy=rate_policy,
        )


# Provider configuration is injected by application/bootstrap code.
# No external FX provider or credential is hard-coded here.
currency_normalization_service: CurrencyNormalizationService | None = None
