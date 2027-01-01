"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

Registry Framework
"""

from __future__ import annotations

from typing import Dict
from typing import List
from typing import Optional

from .exceptions import RegistryError
from .translators import BaseTranslator
from .translators import DesktopTranslator
from ..desktop_provider_catalogue import DESKTOP_PROVIDER_NAMES
from ..provider_identity import normalize_identity_key, resolve_provider_identity


# ============================================================================
# Provider Registration
# ============================================================================


class ProviderDescriptor:
    """
    Describes a registered provider.
    """

    def __init__(
        self,
        *,
        name: str,
        version: str,
        translator: BaseTranslator,
        description: Optional[str] = None,
    ) -> None:
        self.name = name.lower()

        self.version = version

        self.description = description

        self.translator = translator

        identity = resolve_provider_identity(name, engine_hint="desktop_trading")
        self.provider_id = (
            identity.provider_id if identity and identity.kind == "provider" else None
        )
        self.engine_id = identity.engine_id if identity else "desktop_trading"
        self.identity_kind = identity.kind if identity else "provider"
        self.maturity = getattr(identity, "maturity", "legacy_unclassified")
        self.target = getattr(identity, "target", False)
        self.pack = getattr(identity, "pack", None)

    def __repr__(self) -> str:
        return (
            f"ProviderDescriptor("
            f"name={self.name!r}, "
            f"version={self.version!r})"
        )


# ============================================================================
# Registry
# ============================================================================


class ProviderRegistry:
    """
    Canonical registry for Desktop Trading Engine providers.
    """

    def __init__(self) -> None:
        self._providers: Dict[str, ProviderDescriptor] = {}

    def _resolve_key(self, provider: str) -> str | None:
        key = str(provider or "").strip().lower()
        if key in self._providers:
            return key
        identity = resolve_provider_identity(provider, engine_hint="desktop_trading")
        if identity is None:
            return None
        for registered_key, descriptor in self._providers.items():
            if descriptor.identity_kind != identity.kind:
                continue
            if identity.kind == "transport":
                if getattr(descriptor, "transport_id", None) == identity.transport_id:
                    return registered_key
            elif descriptor.provider_id == identity.provider_id:
                return registered_key
        return None

    # ---------------------------------------------------------------------
    # Registration
    # ---------------------------------------------------------------------

    def register(
        self,
        descriptor: ProviderDescriptor,
    ) -> None:
        """
        Register a provider.
        """

        provider = descriptor.name
        existing = self._resolve_key(provider)
        if existing is not None:
            raise RegistryError(
                f"Provider identity '{provider}' is already registered as '{existing}'."
            )
        self._providers[provider] = descriptor

    def unregister(
        self,
        provider: str,
    ) -> None:
        """
        Remove a provider.
        """

        key = self._resolve_key(provider)
        if key is None:
            raise RegistryError(
                f"Provider '{provider}' is not registered."
            )
        del self._providers[key]

    # ---------------------------------------------------------------------
    # Lookup
    # ---------------------------------------------------------------------

    def get(
        self,
        provider: str,
    ) -> ProviderDescriptor:
        """
        Retrieve a provider descriptor.
        """

        key = self._resolve_key(provider)
        if key is None:
            raise RegistryError(
                f"Unknown provider '{provider}'."
            )
        return self._providers[key]

    def translator(
        self,
        provider: str,
    ) -> BaseTranslator:
        """
        Retrieve a provider translator.
        """

        return self.get(provider).translator

    # ---------------------------------------------------------------------
    # Discovery
    # ---------------------------------------------------------------------

    def exists(
        self,
        provider: str,
    ) -> bool:
        """
        Determine whether a provider exists.
        """

        return self._resolve_key(provider) is not None

    def providers(
        self,
    ) -> List[str]:
        """
        Return registered provider names.
        """

        return sorted(self._providers.keys())

    def descriptors(
        self,
    ) -> List[ProviderDescriptor]:
        """
        Return provider descriptors.
        """

        return list(self._providers.values())

    def clear(
        self,
    ) -> None:
        """
        Remove all providers.
        """

        self._providers.clear()

    def __len__(
        self,
    ) -> int:
        return len(self._providers)

    def __contains__(
        self,
        provider: str,
    ) -> bool:
        return provider.lower() in self._providers


# ============================================================================
# Global Registry
# ============================================================================

provider_registry = ProviderRegistry()


# ============================================================================
# Canonical Desktop Provider Catalogue
# ============================================================================

def register_default_providers(
    registry: ProviderRegistry | None = None,
) -> ProviderRegistry:
    """
    Register every provider supported by the Desktop Trading Engine.

    This catalogue contains provider descriptors only.

    Provider-specific adapters remain outside the registry and are
    resolved by the Desktop Provider Connection composition layer.

    Provider runtime versions are intentionally not resolved here because
    those values belong to the live provider adapter/connection boundary.
    """

    target = registry or provider_registry

    translator = DesktopTranslator()

    providers = DESKTOP_PROVIDER_NAMES

    for provider_name in providers:
        if target.exists(provider_name):
            continue

        target.register(
            ProviderDescriptor(
                name=provider_name,
                version="integration",
                translator=translator,
                description=(
                    "Supported provider integration for the "
                    "Desktop Trading Engine."
                ),
            )
        )

    return target


# Populate the canonical Desktop provider catalogue at module load.
register_default_providers()


# ============================================================================
# Public Exports
# ============================================================================

__all__ = [
    "ProviderDescriptor",
    "ProviderRegistry",
    "provider_registry",
    "register_default_providers",
]