"""
Evidence Acquisition Provider Registry.

Operational registry of providers available to the Evidence
Acquisition Runtime.

NOTE
----
This registry does NOT perform certification.

Certification is owned by:

    certification_engine.registry

This registry only manages providers that are available
for runtime operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List

from .provider_identity import (
    TransportIdentity,
    normalize_engine_id,
    normalize_identity_key,
    resolve_provider_identity,
)


# ============================================================
# Provider State
# ============================================================


class ProviderState(str, Enum):
    """
    Runtime provider state.
    """

    REGISTERED = "registered"

    CERTIFIED = "certified"

    ACTIVE = "active"

    SYNCHRONIZING = "synchronizing"

    STOPPED = "stopped"

    FAILED = "failed"


# ============================================================
# Provider Record
# ============================================================


@dataclass(slots=True)
class ProviderRecord:
    """
    Runtime provider record.
    """

    name: str

    engine: str

    provider: Any

    state: ProviderState = ProviderState.REGISTERED

    certified: bool = False

    active: bool = False

    connected: bool = False

    registered_at: datetime = field(default_factory=datetime.utcnow)

    metadata: Dict[str, Any] = field(default_factory=dict)

    # Descriptive canonical identity; not certification, adapter readiness,
    # entitlement or workspace connection state.
    provider_id: str | None = None
    engine_id: str | None = None
    identity_kind: str | None = None
    transport_id: str | None = None
    target: bool | None = None
    maturity: str | None = None
    pack: str | None = None


# ============================================================
# Statistics
# ============================================================


@dataclass(slots=True)
class ProviderStatistics:
    """
    Provider registry statistics.
    """

    total: int = 0

    certified: int = 0

    active: int = 0

    synchronizing: int = 0

    failed: int = 0


# ============================================================
# Registry
# ============================================================


class ProviderRegistry:
    """
    Runtime provider registry.
    """

    def __init__(self) -> None:
        # Keys are engine-qualified so equal labels in different engines never
        # overwrite one another. Public enumeration still returns records.
        self._providers: Dict[str, ProviderRecord] = {}

    @staticmethod
    def _record_key(record: ProviderRecord) -> str:
        engine_id = record.engine_id or normalize_engine_id(record.engine) or str(record.engine)
        identity_kind = record.identity_kind or "provider"
        identity_value = (
            record.transport_id if identity_kind == "transport"
            else record.provider_id
        ) or normalize_identity_key(record.name)
        return f"{engine_id}:{identity_kind}:{identity_value}"

    def _resolve_key(self, name: str, engine: str | None = None) -> str | None:
        exact_key = str(name or "").strip()
        if exact_key in self._providers:
            return exact_key

        engine_id = normalize_engine_id(engine) if engine is not None else None
        if engine is not None and engine_id is None:
            raise KeyError(f"Unknown engine '{engine}'.")

        query_key = normalize_identity_key(name)
        matches: list[str] = []
        for registry_key, record in self._providers.items():
            record_engine = record.engine_id or normalize_engine_id(record.engine) or str(record.engine)
            if engine_id is not None and record_engine != engine_id:
                continue

            if query_key == normalize_identity_key(record.name):
                matches.append(registry_key)
                continue

            identity = resolve_provider_identity(
                name,
                engine_hint=record_engine if normalize_engine_id(record_engine) else None,
            )
            if identity is None:
                continue
            if identity.kind == "transport":
                if record.identity_kind == "transport" and record.transport_id == identity.transport_id:
                    matches.append(registry_key)
            elif record.identity_kind != "transport" and record.provider_id == identity.provider_id:
                matches.append(registry_key)

        if len(matches) > 1:
            raise KeyError(
                f"Provider '{name}' is ambiguous across registered engines; supply engine."
            )
        return matches[0] if matches else None

    def register(self, record: ProviderRecord) -> None:
        key = self._record_key(record)
        if key in self._providers:
            raise ValueError(
                f"Provider '{record.name}' is already registered for engine '{record.engine}'."
            )
        self._providers[key] = record

    def unregister(self, name: str, engine: str | None = None) -> None:
        key = self._resolve_key(name, engine)
        if key is not None:
            self._providers.pop(key, None)

    def exists(self, name: str, engine: str | None = None) -> bool:
        return self._resolve_key(name, engine) is not None

    def get(self, name: str, engine: str | None = None) -> ProviderRecord:
        key = self._resolve_key(name, engine)
        if key is None:
            raise KeyError(f"Unknown provider '{name}'.")
        return self._providers[key]

    # --------------------------------------------------------

    def providers(self) -> List[ProviderRecord]:

        return list(self._providers.values())

    # --------------------------------------------------------

    def active(self) -> List[ProviderRecord]:

        return [
            provider
            for provider in self._providers.values()
            if provider.active
        ]

    # --------------------------------------------------------

    def inactive(self) -> List[ProviderRecord]:

        return [
            provider
            for provider in self._providers.values()
            if not provider.active
        ]

    # --------------------------------------------------------

    def certified(self) -> List[ProviderRecord]:

        return [
            provider
            for provider in self._providers.values()
            if provider.certified
        ]

    # --------------------------------------------------------

    def clear(self) -> None:

        self._providers.clear()

    # --------------------------------------------------------

    def statistics(self) -> ProviderStatistics:

        providers = list(self._providers.values())

        return ProviderStatistics(
            total=len(providers),
            certified=sum(
                provider.certified
                for provider in providers
            ),
            active=sum(
                provider.active
                for provider in providers
            ),
            synchronizing=sum(
                provider.state == ProviderState.SYNCHRONIZING
                for provider in providers
            ),
            failed=sum(
                provider.state == ProviderState.FAILED
                for provider in providers
            ),
        )


__all__ = [
    "ProviderState",
    "ProviderRecord",
    "ProviderStatistics",
    "ProviderRegistry",
]