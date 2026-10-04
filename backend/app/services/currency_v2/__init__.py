"""Trading Truth Layer — Currency Normalization System V2 (CNS V2)."""

from .currency_service import (
    CurrencyNormalizationService,
    currency_normalization_service,
)
from .downstream import (
    CNSDownstreamProjection,
    CurrencyNormalizationBoundaryError,
    CurrencyNormalizationIncompleteError,
    CurrencyNormalizationNotConfiguredError,
    normalize_registry_context_for_downstream,
)
from .models import (
    CurrencyNormalizationContext,
    CurrencyNormalizationContextStatus,
    CurrencyNormalizationMode,
    NormalizedCalculationContext,
    CurrencyNormalizationStatus,
    CurrencyRate,
    NormalizationEntry,
    NormalizedEvidence,
)
from .normalization_engine import CurrencyNormalizationEngine
from .rate_cache import CurrencyRateCache
from .rate_resolver import (
    CurrencyRateResolutionError,
    CurrencyRateResolver,
    RateConflictError,
    RateStaleError,
    RateUnavailableError,
    UnsupportedCurrencyError,
)

__all__ = [
    "CNSDownstreamProjection",
    "CurrencyNormalizationBoundaryError",
    "CurrencyNormalizationContext",
    "CurrencyNormalizationContextStatus",
    "CurrencyNormalizationEngine",
    "CurrencyNormalizationIncompleteError",
    "CurrencyNormalizationMode",
    "NormalizedCalculationContext",
    "CurrencyNormalizationNotConfiguredError",
    "CurrencyNormalizationService",
    "CurrencyNormalizationStatus",
    "CurrencyRate",
    "CurrencyRateCache",
    "CurrencyRateResolutionError",
    "CurrencyRateResolver",
    "NormalizationEntry",
    "NormalizedEvidence",
    "RateConflictError",
    "RateStaleError",
    "RateUnavailableError",
    "UnsupportedCurrencyError",
    "currency_normalization_service",
    "normalize_registry_context_for_downstream",
]
