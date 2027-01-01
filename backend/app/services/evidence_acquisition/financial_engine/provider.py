"""
Trading Truth Layer (TTL)

Financial Infrastructure Engine

Provider Contracts

Institutional provider abstractions for the Financial
Infrastructure Engine.

Providers are responsible only for acquiring native financial
objects from external infrastructure.

Providers do not perform translation, validation,
registration or synchronization.
"""

from __future__ import annotations

from abc import ABC
from abc import abstractmethod

from dataclasses import dataclass
from dataclasses import field

from typing import Dict
from typing import List
from typing import Optional

from .connectors import FinancialConnector
from ..provider_identity import resolve_provider_identity


# ============================================================================
# Provider Descriptor
# ============================================================================


@dataclass(slots=True)
class ProviderDescriptor:
    """
    Describes a Financial provider.
    """

    name: str

    display_name: str

    version: str

    description: str

    vendor: str

    provider_id: str | None = None
    engine_id: str | None = None
    identity_kind: str = "provider"
    target: bool | None = None
    maturity: str | None = None
    pack: str | None = None

    def __post_init__(self) -> None:
        identity = resolve_provider_identity(self.name, engine_hint="financial")
        if identity is not None:
            self.provider_id = (
                identity.provider_id if identity.kind == "provider" else None
            )
            self.engine_id = identity.engine_id
            self.identity_kind = identity.kind
            self.target = getattr(identity, "target", False)
            self.maturity = getattr(identity, "maturity", "transport_only")
            self.pack = getattr(identity, "pack", "transport")
        else:
            self.engine_id = "financial"
            self.maturity = "legacy_unclassified"


# ============================================================================
# Provider Capability
# ============================================================================


@dataclass(slots=True)
class ProviderCapability:
    """
    Supported provider capabilities.
    """

    streaming: bool = False

    historical_sync: bool = True

    incremental_sync: bool = True

    batch_sync: bool = True

    health_check: bool = True

    authentication: bool = True

    metadata: Dict[str, str] = field(
        default_factory=dict
    )


# ============================================================================
# Financial Provider
# ============================================================================


class FinancialProvider(ABC):
    """
    Base Financial provider.
    """

    def __init__(
        self,
        connector: FinancialConnector,
    ) -> None:

        self.connector = connector

    @abstractmethod
    def descriptor(
        self,
    ) -> ProviderDescriptor:
        """
        Provider metadata.
        """

    @abstractmethod
    def capability(
        self,
    ) -> ProviderCapability:
        """
        Supported provider capabilities.
        """

    @abstractmethod
    def acquire(
        self,
    ) -> List[object]:
        """
        Acquire native provider objects.
        """

    def name(self) -> str:

        return self.descriptor().name

    def provider(self) -> str:

        return self.descriptor().name

    def connected(self) -> bool:

        return self.connector.connected

    def authenticated(self) -> bool:

        return self.connector.authenticated

    def health(self) -> bool:

        return self.connector.health_check()


# ============================================================================
# Provider Registry
# ============================================================================


class FinancialProviderRegistry:
    """
    Registry of Financial providers.
    """

    def __init__(self) -> None:

        self._providers: Dict[
            str,
            FinancialProvider,
        ] = {}

    def _resolve_key(self, name: str) -> str | None:
        key = str(name or "").strip()
        if key in self._providers:
            return key
        normalized = key.casefold()
        identity = resolve_provider_identity(name, engine_hint="financial")
        for registered_name, existing in self._providers.items():
            existing_normalized = str(registered_name).strip().casefold()
            if normalized == existing_normalized:
                return registered_name
            if identity is None:
                continue
            existing_identity = resolve_provider_identity(
                existing.name(), engine_hint="financial"
            )
            if existing_identity is None or existing_identity.kind != identity.kind:
                continue
            if identity.kind == "provider":
                if existing_identity.provider_id == identity.provider_id:
                    return registered_name
            elif existing_identity.transport_id == identity.transport_id:
                return registered_name
        return None

    def register(
        self,
        provider: FinancialProvider,
    ) -> None:
        name = provider.name()
        existing = self._resolve_key(name)
        if existing is not None:
            raise ValueError(
                f"Financial provider identity '{name}' is already registered as '{existing}'."
            )
        self._providers[name] = provider

    def unregister(
        self,
        name: str,
    ) -> None:

        key = self._resolve_key(name)
        if key is not None:
            self._providers.pop(key, None)

    def provider(
        self,
        name: str,
    ) -> Optional[
        FinancialProvider
    ]:

        key = self._resolve_key(name)
        return self._providers.get(key) if key is not None else None

    def providers(
        self,
    ) -> List[
        FinancialProvider
    ]:

        return list(
            self._providers.values()
        )

    def names(
        self,
    ) -> List[str]:

        return sorted(
            self._providers.keys()
        )

    def count(self) -> int:

        return len(
            self._providers
        )

    def clear(self) -> None:

        self._providers.clear()


# ============================================================================
# Provider Service
# ============================================================================


class ProviderService:
    """
    Canonical entry point for provider operations.
    """

    def __init__(
        self,
        registry: Optional[
            FinancialProviderRegistry
        ] = None,
    ) -> None:

        self.registry = (
            registry
            or FinancialProviderRegistry()
        )

    def register(
        self,
        provider: FinancialProvider,
    ) -> None:

        self.registry.register(
            provider
        )

    def unregister(
        self,
        name: str,
    ) -> None:

        self.registry.unregister(
            name
        )

    def provider(
        self,
        name: str,
    ) -> Optional[
        FinancialProvider
    ]:

        return self.registry.provider(
            name
        )

    def providers(
        self,
    ) -> List[
        FinancialProvider
    ]:

        return self.registry.providers()

    def count(self) -> int:

        return self.registry.count()

    def clear(self) -> None:

        self.registry.clear()


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [
    "ProviderDescriptor",
    "ProviderCapability",
    "FinancialProvider",
    "FinancialProviderRegistry",
    "ProviderService",
]