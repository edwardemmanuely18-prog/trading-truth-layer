"""Provider Source Context (PSC) domain for TTL V2."""

from .lifecycle import LifecycleDecision, LifecycleTransitionError, evaluate_transition, require_transition
from .models import *
from .schemas import *


def __getattr__(name):
    if name in {"ProviderSourceContextService", "provider_source_context_service"}:
        from .service import ProviderSourceContextService, provider_source_context_service
        return {
            "ProviderSourceContextService": ProviderSourceContextService,
            "provider_source_context_service": provider_source_context_service,
        }[name]
    raise AttributeError(name)


__all__ = [
    "LifecycleDecision",
    "LifecycleTransitionError",
    "evaluate_transition",
    "require_transition",
    "ProviderSourceContextService",
    "provider_source_context_service",
]
