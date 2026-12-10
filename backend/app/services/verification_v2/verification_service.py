from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .verification_context import build_verification_context
from .verification_engine import TradingVerificationEngine
from app.services.source_native_contract_v2 import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
)

from .verification_models import (
    VerificationCertificate,
    VerificationScope,
)
from app.services.currency_v2 import CurrencyNormalizationMode


class TVSService:
    """
    Canonical public TVS V2 service.

    Claim Operations/UCS supplies verification scope and the Registry supplies
    canonical evidence context. TVS returns the canonical verification
    certificate envelope.

    This service contains no provider acquisition or SQL logic.
    """

    VERSION = "2.0"

    def __init__(
        self,
        engine: TradingVerificationEngine | None = None,
        *,
        source_native_mapping_rules: tuple[MappingRule, ...] = (),
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
    ) -> None:
        self._engine = engine or TradingVerificationEngine()
        self.source_native_mapping_catalog = source_native_mapping_catalog or (
            SourceNativeMappingCatalog(rules=tuple(source_native_mapping_rules))
            if source_native_mapping_rules else DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
        )
        self._source_native_mapping_rules = self.source_native_mapping_catalog.rules

    def verify_claim(
        self,
        *,
        scope: VerificationScope,
        registry_context: Any,
        claim: Any = None,
        workspace: Any = None,
        tps_performance: Any = None,
        das_result: Any = None,
        normalized_calculation_context: Any | None = None,
        evidence_reasoning_context: Any | None = None,
        reporting_currency: str | None = None,
        currency_mode: CurrencyNormalizationMode = CurrencyNormalizationMode.HISTORICAL,
    ) -> VerificationCertificate:
        """Verify only from the governed CNS/TPS/DAS/reasoning inputs."""
        if normalized_calculation_context is None:
            raise RuntimeError(
                "TVS boundary violation: provide the shared NormalizedCalculationContext; "
                "TVS no longer performs currency normalization."
            )
        projected = getattr(normalized_calculation_context, "projected_registry_context", None)
        if not isinstance(projected, Mapping):
            raise ValueError("NormalizedCalculationContext must contain projected_registry_context.")
        context = build_verification_context(
            scope=scope,
            registry_context=projected,
            claim=claim,
            workspace=workspace,
            tps_performance=tps_performance,
            das_result=das_result,
            normalized_calculation_context=normalized_calculation_context,
            evidence_reasoning_context=evidence_reasoning_context,
            source_native_mapping_catalog=self.source_native_mapping_catalog,
        )
        return self._engine.compute_verification_certificate(context)
