"""
Trading Truth Layer (TTL)

Evidence Acquisition

Provider Bootstrap

Canonical provider discovery bridge for the
Evidence Acquisition Runtime.

Responsibilities
----------------
• Discover providers exposed by registered acquisition engines
• Register discovered providers into Runtime

This module intentionally DOES NOT:

• connect to providers
• authenticate providers
• synchronize providers
• acquire evidence
"""

from __future__ import annotations

from collections.abc import Mapping

from .runtime import EvidenceAcquisitionRuntime


# ============================================================================
# Provider Bootstrap
# ============================================================================

class ProviderBootstrap:
    """
    Canonical Provider Bootstrap.

    Provider discovery is delegated to the registered acquisition engines.
    This class does not instantiate provider registries directly and does
    not create provider connections.
    """

    def __init__(
        self,
        runtime: EvidenceAcquisitionRuntime,
    ) -> None:

        self.runtime = runtime

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def register_all(self) -> None:
        """
        Register providers exposed by every currently registered
        acquisition engine.

        The Runtime remains the canonical provider registry.
        """

        for engine in self.runtime.engines.values():

            providers = getattr(
                engine,
                "providers",
                (),
            )
            if callable(providers):
                providers = providers()

            engine_name = getattr(engine, "name", None)
            if callable(engine_name):
                engine_name = engine_name()
            if engine_name is None or not str(engine_name).strip():
                raise ValueError(
                    f"Acquisition engine '{engine.__class__.__name__}' has no name."
                )

            if isinstance(providers, Mapping):
                provider_items = list(providers.items())
            else:
                provider_items = [(None, item) for item in (providers or ())]

            for registered_name, provider in provider_items:
                provider_name = getattr(provider, "provider_name", None)
                if provider_name is None:
                    provider_name = getattr(provider, "name", None)
                if callable(provider_name):
                    provider_name = provider_name()
                if provider_name is None:
                    provider_name = registered_name if registered_name is not None else provider

                self.runtime.register_provider(
                    name=str(provider_name),
                    engine=str(engine_name),
                    provider=provider,
                )


# ============================================================================
# Public Exports
# ============================================================================

__all__ = [
    "ProviderBootstrap",
]