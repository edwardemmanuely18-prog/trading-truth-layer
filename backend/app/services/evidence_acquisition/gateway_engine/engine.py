"""
Trading Truth Layer (TTL)

Gateway Engine

Institutional orchestration layer responsible for coordinating
Gateway providers and exposing a unified synchronization API.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from ..base_engine import AcquisitionEngine

from .models import (
    GatewayEvidencePackage,
    GatewayType,
)

from .provider import BaseGatewayProvider

from .registry import (
    GatewayProviderRegistry,
    ProviderDescriptor,
    create_provider_registry,
)

from .normalizer import (
    create_normalization_manager,
)

from .translators import (
    create_translation_manager,
)

from .synchronizer import (
    GatewaySynchronizer,
)

from .raw_evidence_adapter import (
    GatewayPackageRawEvidenceAdapter,
)

from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    UniversalEvidenceSynchronizer,
)


class EngineState(str, Enum):
    CREATED = "created"
    INITIALIZED = "initialized"
    RUNNING = "running"
    STOPPED = "stopped"
    FAILED = "failed"


class GatewayEngine(AcquisitionEngine):
    """
    Institutional Gateway orchestration engine.

    Canonical ownership:

        provider
            ↓
        GatewaySynchronizer
            ↓
        GatewayEvidencePackage
            ↓
        RawEvidence adapter
            ↓
        Universal Evidence Adapter
    """

    def __init__(
        self,
        registry: Optional[
            GatewayProviderRegistry
        ] = None,
    ) -> None:

        self.registry = (
            registry
            or create_provider_registry()
        )

        self.providers: Dict[
            str,
            Any,
        ] = {}

        self.normalization_manager = (
            create_normalization_manager()
        )

        self.translator_manager = (
            create_translation_manager()
        )

        self.synchronizer = (
            GatewaySynchronizer()
        )

        self.raw_evidence_adapter = (
            GatewayPackageRawEvidenceAdapter()
        )

        self.uea = (
            UniversalEvidenceSynchronizer()
        )

        self.state = EngineState.CREATED

        self.created_at = datetime.utcnow()

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register_provider(
        self,
        provider: Any,
    ) -> None:
        """
        Register a BaseGatewayProvider or compatible direct Gateway adapter.
        """

        provider_name = str(
            getattr(
                provider,
                "provider_name",
                "",
            )
        ).strip().lower()

        if not provider_name:
            raise ValueError(
                "Gateway provider must expose provider_name."
            )

        descriptor = getattr(
            provider,
            "descriptor",
            None,
        )

        if descriptor is None:
            descriptor = getattr(
                provider,
                "provider",
                None,
            )

        if not isinstance(
            descriptor,
            ProviderDescriptor,
        ):
            descriptor = ProviderDescriptor(
                provider_name=provider_name,
                gateway_type=getattr(
                    provider,
                    "gateway_type",
                    GatewayType.UNKNOWN,
                ),
                provider_version=str(
                    getattr(
                        provider,
                        "provider_version",
                        getattr(
                            provider,
                            "version",
                            "1.0",
                        ),
                    )
                ),
            )

        registered_key = self.registry.registered_key(provider_name)
        if registered_key is not None:
            if registered_key != provider_name:
                raise ValueError(
                    f"Gateway provider identity '{provider_name}' is already registered as '{registered_key}'."
                )
            self.registry.unregister(provider_name)
            self.providers.pop(provider_name, None)

        self.registry.register(
            descriptor,
            provider,
        )
        self.providers[provider_name] = provider

    def unregister_provider(
        self,
        provider_name: str,
    ) -> None:
        normalized_name = str(
            provider_name
        ).strip().lower()

        registered_key = self.registry.registered_key(normalized_name)
        if registered_key is not None:
            # The engine map is keyed by the adapter's provider_name, whereas
            # the descriptor registry may use a display label. Resolve every
            # map key before removing the canonical registry entry so alias
            # unregister cannot leave an orphaned provider in synchronize_all.
            provider_keys = [
                key
                for key in self.providers
                if self.registry.registered_key(key) == registered_key
            ]
            self.registry.unregister(normalized_name)
            for key in provider_keys:
                self.providers.pop(key, None)
        else:
            self.providers.pop(normalized_name, None)

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def provider(
        self,
        provider_name: str,
    ) -> Any:
        return self.registry.get(provider_name)

    def provider_names(
        self,
    ) -> List[str]:
        return sorted(
            self.providers.keys()
        )

    def provider_count(
        self,
    ) -> int:
        return len(
            self.providers
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        try:
            for provider in self.providers.values():
                provider.initialize()

            self.state = EngineState.INITIALIZED

        except Exception:
            self.state = EngineState.FAILED
            raise

    def start(self) -> None:
        try:
            if self.state == EngineState.CREATED:
                self.initialize()

            for provider in self.providers.values():
                provider.start()

            self.state = EngineState.RUNNING

        except Exception:
            self.state = EngineState.FAILED
            raise

    def stop(self) -> None:
        for provider in self.providers.values():
            provider.stop()

        self.state = EngineState.STOPPED

    def restart(self) -> None:
        self.stop()
        self.start()

    def close(self) -> None:
        for provider in self.providers.values():
            provider.close()

        self.state = EngineState.STOPPED

    # ------------------------------------------------------------------
    # Canonical synchronization
    # ------------------------------------------------------------------

    def synchronize_provider(
        self,
        provider_name: str,
    ) -> GatewayEvidencePackage:
        """
        Execute one provider through the canonical Gateway synchronizer.
        """

        provider = self.provider(
            provider_name
        )

        return self.synchronizer.synchronize(
            adapter=provider,
            normalization_manager=(
                self.normalization_manager
            ),
            translator_manager=(
                self.translator_manager
            ),
        )

    def acquire_raw_evidence(
        self,
        provider_name: str,
        *,
        workspace_id: int | None = None,
        provider_source_context_id: str | None = None,
    ) -> list[Any]:
        package = self.synchronize_provider(
            provider_name
        )

        return self.raw_evidence_adapter.adapt(
            package,
            workspace_id=workspace_id,
            provider_source_context_id=provider_source_context_id,
        )

    def synchronize_evidence(
        self,
        provider_name: str,
        *,
        workspace_id: int,
    ) -> Any:
        raw_evidence = self.acquire_raw_evidence(
            provider_name,
            workspace_id=workspace_id,
        )

        return self.uea.synchronize_batch(
            raw_evidence
        )

    def synchronize_all(
        self,
    ) -> Dict[str, GatewayEvidencePackage]:
        packages: Dict[
            str,
            GatewayEvidencePackage,
        ] = {}

        for provider_name in (
            self.providers.keys()
        ):
            packages[
                provider_name
            ] = self.synchronize_provider(
                provider_name
            )

        return packages

    # ------------------------------------------------------------------
    # Gateway discovery
    # ------------------------------------------------------------------

    def providers_by_gateway(
        self,
        gateway_type,
    ) -> List[Any]:
        return [
            provider
            for provider in self.providers.values()
            if provider.gateway_type
            == gateway_type
        ]

    # ------------------------------------------------------------------
    # Identity
    # ------------------------------------------------------------------

    def name(
        self,
    ) -> str:
        return "gateway_engine"

    def version(
        self,
    ) -> str:
        return "1.0"

    @property
    def is_running(self) -> bool:
        return self.state == EngineState.RUNNING

    @property
    def is_initialized(self) -> bool:
        return self.state == EngineState.INITIALIZED

    def acquire(
        self,
        provider_name: str,
    ) -> Any:
        return self.synchronize_provider(
            provider_name
        )

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    @property
    def uptime(self):
        return (
            datetime.utcnow()
            - self.created_at
        )

    def statistics(self) -> dict:
        return {
            "created_at": self.created_at,
            "uptime_seconds": (
                self.uptime.total_seconds()
            ),
            "state": self.state.value,
            "provider_count": self.provider_count(),
        }

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    def health(self) -> dict:
        return {
            "engine": {
                "state": self.state.value,
                "provider_count": self.provider_count(),
                "uptime_seconds": (
                    self.uptime.total_seconds()
                ),
            },
            "providers": {
                provider_name: provider.health()
                for provider_name, provider
                in self.providers.items()
            },
        }

    # ------------------------------------------------------------------
    # Capabilities
    # ------------------------------------------------------------------

    def capabilities(self) -> dict:
        return {
            provider_name: provider.capabilities()
            for provider_name, provider
            in self.providers.items()
        }

    # ------------------------------------------------------------------
    # Diagnostics
    # ------------------------------------------------------------------

    def diagnostics(self) -> dict:
        return {
            "engine": self.statistics(),
            "health": self.health(),
            "pipeline": {
                "normalizers":
                    self.normalization_manager.__class__.__name__,
                "translators":
                    self.translator_manager.__class__.__name__,
                "synchronizer":
                    self.synchronizer.__class__.__name__,
                "raw_evidence_adapter":
                    self.raw_evidence_adapter.__class__.__name__,
                "universal_evidence_adapter":
                    self.uea.__class__.__name__,
            },
            "providers": {
                provider_name:
                    provider.diagnostics()
                for provider_name, provider
                in self.providers.items()
            },
        }

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"providers={self.provider_count()}, "
            f"state={self.state.value!r})"
        )

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def shutdown(self) -> None:
        for provider in list(
            self.providers.values()
        ):
            try:
                provider.disconnect()
            except Exception:
                pass

            try:
                provider.close()
            except Exception:
                pass

        self.providers.clear()

        self.registry.clear()

        self.state = EngineState.STOPPED


__all__ = [
    "EngineState",
    "GatewayEngine",
]