"""Local plugin metadata registry that delegates identity ownership to TTL."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ttl_local_provider_connector.contracts.provider_manifest import ProviderManifest


class ManifestRegistryError(RuntimeError):
    """A local manifest cannot be registered under the canonical TTL contract."""


CanonicalEngineResolver = Callable[[str], str | None]


@dataclass(frozen=True, slots=True)
class RegisteredManifest:
    manifest: ProviderManifest
    execution_enabled: bool = False


class ProviderManifestRegistry:
    """Index local plugin metadata without becoming a provider identity authority.

    The caller must provide a resolver backed by TTL's canonical identity
    contract. No local fallback catalogue or provider-to-engine inference is
    permitted. Registration is metadata-only; execution remains disabled until
    package signature verification and the worker host are implemented.
    """

    def __init__(self, canonical_engine_resolver: CanonicalEngineResolver) -> None:
        if not callable(canonical_engine_resolver):
            raise ManifestRegistryError("A canonical TTL provider identity resolver is required.")
        self._resolve_engine = canonical_engine_resolver
        self._entries: dict[str, RegisteredManifest] = {}

    def register(self, manifest: ProviderManifest) -> RegisteredManifest:
        if not isinstance(manifest, ProviderManifest):
            raise ManifestRegistryError("Only validated ProviderManifest objects can be registered.")
        canonical_engine = self._resolve_engine(manifest.provider_id)
        if canonical_engine is None:
            raise ManifestRegistryError("Provider identity is not present in the canonical TTL catalogue.")
        if canonical_engine != manifest.engine_id:
            raise ManifestRegistryError("Provider manifest engine does not match canonical TTL ownership.")
        if manifest.provider_id in self._entries:
            raise ManifestRegistryError("A provider manifest is already registered for this canonical provider.")
        entry = RegisteredManifest(manifest=manifest, execution_enabled=False)
        self._entries[manifest.provider_id] = entry
        return entry

    def get(self, provider_id: str) -> RegisteredManifest | None:
        return self._entries.get(str(provider_id or "").strip())

    def list_manifests(self) -> tuple[RegisteredManifest, ...]:
        return tuple(self._entries[key] for key in sorted(self._entries))

    def __len__(self) -> int:
        return len(self._entries)
