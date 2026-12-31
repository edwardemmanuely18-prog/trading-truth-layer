"""Canonical provider and engine identity contract for TTL.

The shared JSON catalogue is the source of truth consumed by backend and
frontend. Provider identity resolution is intentionally separate from adapter
availability, entitlement, connection readiness and evidence verification.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping


class ProviderIdentityError(ValueError):
    """Base error for invalid provider identity resolution."""


class AmbiguousProviderIdentityError(ProviderIdentityError):
    """Raised when an alias maps to more than one canonical provider."""


@dataclass(frozen=True, slots=True)
class ProviderIdentity:
    provider_id: str
    display_name: str
    engine_id: str
    target: bool
    maturity: str
    pack: str
    kind: str = "provider"
    legacy_provider_code: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "engine_id": self.engine_id,
            "target": self.target,
            "maturity": self.maturity,
            "pack": self.pack,
            "kind": self.kind,
            "legacy_provider_code": self.legacy_provider_code,
        }


@dataclass(frozen=True, slots=True)
class TransportIdentity:
    transport_id: str
    display_name: str
    engine_id: str
    kind: str = "transport"

    def as_dict(self) -> dict[str, str]:
        return {
            "transport_id": self.transport_id,
            "display_name": self.display_name,
            "engine_id": self.engine_id,
            "kind": self.kind,
        }


def normalize_identity_key(value: Any) -> str:
    """Normalize display labels, aliases and persisted keys identically."""
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _contract_path() -> Path:
    # Works from the repository checkout in backend and worker deployments.
    repository_root = Path(__file__).resolve().parents[4]
    return repository_root / "shared" / "contracts" / "provider_identity_catalogue.json"


@lru_cache(maxsize=1)
def load_provider_identity_catalogue() -> dict[str, Any]:
    path = _contract_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"TTL canonical provider identity contract is unavailable: {path}"
        ) from exc

    if payload.get("schema_version") != 1:
        raise RuntimeError("Unsupported TTL provider identity contract schema_version.")
    if payload.get("contract_id") != "ttl.provider-identity":
        raise RuntimeError("Unexpected TTL provider identity contract_id.")

    engine_ids = set(payload.get("canonical_engine_ids") or [])
    engines = payload.get("engines") or []
    providers = payload.get("providers") or []
    transports = payload.get("transports") or []

    if not engine_ids:
        raise RuntimeError("TTL provider identity contract has no canonical engines.")

    seen_provider_ids: set[str] = set()
    for item in providers:
        provider_id = str(item.get("provider_id") or "").strip()
        engine_id = str(item.get("engine_id") or "").strip()
        if not provider_id or provider_id in seen_provider_ids:
            raise RuntimeError(f"Duplicate or empty canonical provider_id: {provider_id!r}")
        if engine_id not in engine_ids:
            raise RuntimeError(f"Unknown engine_id {engine_id!r} for provider {provider_id!r}")
        seen_provider_ids.add(provider_id)

    for item in transports:
        if str(item.get("engine_id") or "").strip() not in engine_ids:
            raise RuntimeError("Transport references an unknown canonical engine.")

    return payload


def _indexes() -> tuple[dict[str, str], dict[str, list[Mapping[str, Any]]], dict[str, list[Mapping[str, Any]]]]:
    catalogue = load_provider_identity_catalogue()
    engine_aliases: dict[str, str] = {}
    provider_aliases: dict[str, list[Mapping[str, Any]]] = {}
    transport_aliases: dict[str, list[Mapping[str, Any]]] = {}

    for engine in catalogue["engines"]:
        engine_id = str(engine["engine_id"])
        for alias in [engine_id, *engine.get("aliases", [])]:
            key = normalize_identity_key(alias)
            if not key:
                continue
            existing = engine_aliases.get(key)
            if existing and existing != engine_id:
                raise RuntimeError(f"Conflicting canonical engine alias: {alias!r}")
            engine_aliases[key] = engine_id

    for provider in catalogue["providers"]:
        for alias in [provider["provider_id"], provider["display_name"], *provider.get("aliases", [])]:
            key = normalize_identity_key(alias)
            if key:
                provider_aliases.setdefault(key, []).append(provider)

    for transport in catalogue["transports"]:
        for alias in [transport["transport_id"], transport["display_name"], *transport.get("aliases", [])]:
            key = normalize_identity_key(alias)
            if key:
                transport_aliases.setdefault(key, []).append(transport)

    return engine_aliases, provider_aliases, transport_aliases


def normalize_engine_id(value: Any) -> str | None:
    key = normalize_identity_key(value)
    if not key:
        return None
    engine_aliases, _, _ = _indexes()
    return engine_aliases.get(key)


def resolve_provider_identity(
    provider: Any,
    *,
    engine_hint: Any = None,
    include_transports: bool = True,
) -> ProviderIdentity | TransportIdentity | None:
    """Resolve a provider alias, optionally scoped to a canonical engine.

    A cross-engine alias is deliberately ambiguous without an engine hint.
    Unknown identities return None; callers that accept user/provider input
    must fail closed rather than defaulting to Desktop.
    """
    key = normalize_identity_key(provider)
    if not key:
        return None

    engine_aliases, provider_aliases, transport_aliases = _indexes()
    normalized_engine = None
    if engine_hint is not None:
        normalized_engine = engine_aliases.get(normalize_identity_key(engine_hint))
        if normalized_engine is None:
            raise ProviderIdentityError(f"Unknown canonical engine: {engine_hint!r}")

    candidates = list(provider_aliases.get(key, []))
    if normalized_engine is not None:
        candidates = [item for item in candidates if item["engine_id"] == normalized_engine]

    if candidates:
        unique = {str(item["provider_id"]): item for item in candidates}
        if len(unique) > 1:
            labels = ", ".join(sorted(unique))
            raise AmbiguousProviderIdentityError(
                f"Provider alias {provider!r} is ambiguous; supply an engine hint ({labels})."
            )
        item = next(iter(unique.values()))
        return ProviderIdentity(
            provider_id=str(item["provider_id"]),
            display_name=str(item["display_name"]),
            engine_id=str(item["engine_id"]),
            target=bool(item.get("target", False)),
            maturity=str(item.get("maturity", "planned")),
            pack=str(item.get("pack", "unspecified")),
            legacy_provider_code=(str(item["legacy_provider_code"]) if item.get("legacy_provider_code") else None),
        )

    if include_transports:
        transports = list(transport_aliases.get(key, []))
        if normalized_engine is not None:
            transports = [item for item in transports if item["engine_id"] == normalized_engine]
        unique_transports = {str(item["transport_id"]): item for item in transports}
        if len(unique_transports) > 1:
            raise AmbiguousProviderIdentityError(
                f"Transport alias {provider!r} is ambiguous; supply an engine hint."
            )
        if unique_transports:
            item = next(iter(unique_transports.values()))
            return TransportIdentity(
                transport_id=str(item["transport_id"]),
                display_name=str(item["display_name"]),
                engine_id=str(item["engine_id"]),
            )

    return None


def normalize_provider_id(value: Any, *, engine_hint: Any = None) -> str | None:
    """Return canonical provider/transport ID, or None for unknown aliases."""
    identity = resolve_provider_identity(value, engine_hint=engine_hint)
    if identity is None:
        return None
    if isinstance(identity, TransportIdentity):
        return None
    return identity.provider_id


def provider_identities_for_engine(
    engine: Any,
    *,
    target_only: bool = False,
) -> tuple[ProviderIdentity, ...]:
    engine_id = normalize_engine_id(engine)
    if engine_id is None:
        raise ProviderIdentityError(f"Unknown canonical engine: {engine!r}")
    catalogue = load_provider_identity_catalogue()
    result = []
    for item in catalogue["providers"]:
        if item["engine_id"] != engine_id:
            continue
        if target_only and not item.get("target", False):
            continue
        result.append(ProviderIdentity(
            provider_id=str(item["provider_id"]),
            display_name=str(item["display_name"]),
            engine_id=engine_id,
            target=bool(item.get("target", False)),
            maturity=str(item.get("maturity", "planned")),
            pack=str(item.get("pack", "unspecified")),
            legacy_provider_code=(str(item["legacy_provider_code"]) if item.get("legacy_provider_code") else None),
        ))
    return tuple(result)


__all__ = [
    "AmbiguousProviderIdentityError",
    "ProviderIdentity",
    "ProviderIdentityError",
    "TransportIdentity",
    "load_provider_identity_catalogue",
    "normalize_engine_id",
    "normalize_identity_key",
    "normalize_provider_id",
    "provider_identities_for_engine",
    "resolve_provider_identity",
]
