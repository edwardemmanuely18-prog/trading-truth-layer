"""Canonical market-scope identity and series applicability policy.

A scoped state is only generated from series with an explicit scope profile.
GLOBAL remains the existing unqualified market-wide scope. Scope identity is a
stable hash of canonical Claim Operations scope fields, never a caller label.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

SCOPE_SCHEMA_VERSION = 1
SCOPE_FIELDS = ("jurisdictions", "asset_classes", "symbols", "currencies", "strategies")
SCOPE_LABELS = {
    "jurisdictions": "JURISDICTION",
    "asset_classes": "ASSET_CLASS",
    "symbols": "SYMBOL",
    "currencies": "CURRENCY",
    "strategies": "STRATEGY",
}
SCOPE_ALIASES = {
    "jurisdictions": ("jurisdictions", "jurisdiction", "regions", "region", "countries", "country"),
    "asset_classes": ("asset_classes", "asset_class", "assetClasses"),
    "symbols": ("symbols", "symbol", "instruments", "instrument"),
    "currencies": ("currencies", "currency", "currency_codes"),
    "strategies": ("strategies", "strategy"),
}


def _values(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    elif not isinstance(values, (list, tuple, set, frozenset)):
        values = [values]
    cleaned = {str(value).strip().upper() for value in values if str(value).strip()}
    return sorted(cleaned)


def canonical_scope_descriptor(claim_context: Any) -> dict[str, Any]:
    """Return a stable, normalized representation of canonical Claim Operations scope."""
    descriptor = {
        "schema_version": SCOPE_SCHEMA_VERSION,
        "jurisdictions": _values(getattr(claim_context, "jurisdictions", ())),
        "asset_classes": _values(getattr(claim_context, "asset_classes", ())),
        "symbols": _values(getattr(claim_context, "symbols", ())),
        "currencies": _values(getattr(claim_context, "currencies", ())),
        "strategies": _values(getattr(claim_context, "strategies", ())),
    }
    descriptor["scope_type"] = "SCOPED" if any(descriptor[key] for key in SCOPE_FIELDS) else "GLOBAL"
    return descriptor




def normalize_scope_descriptor(descriptor: dict[str, Any]) -> dict[str, Any]:
    """Normalize a stored/received descriptor and derive its type from its fields."""
    if not isinstance(descriptor, dict):
        raise ValueError("A canonical market-scope descriptor is required.")
    normalized = {"schema_version": SCOPE_SCHEMA_VERSION}
    for field in SCOPE_FIELDS:
        normalized[field] = _values(descriptor.get(field))
    normalized["scope_type"] = "SCOPED" if any(normalized[field] for field in SCOPE_FIELDS) else "GLOBAL"
    return normalized


def scope_code_for_descriptor(descriptor: dict[str, Any]) -> str:
    """Derive scope identity from normalized fields; never trust scope_type alone."""
    normalized = normalize_scope_descriptor(descriptor)
    canonical = {key: normalized[key] for key in SCOPE_FIELDS}
    if normalized["scope_type"] == "GLOBAL":
        return "GLOBAL"
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"SCOPE:{hashlib.sha256(encoded).hexdigest()[:24].upper()}"


def scope_identity(claim_context: Any) -> tuple[str, dict[str, Any]]:
    descriptor = canonical_scope_descriptor(claim_context)
    return scope_code_for_descriptor(descriptor), descriptor


def _profile_values(profile: dict[str, Any], field: str) -> list[str]:
    for key in SCOPE_ALIASES[field]:
        if key in profile:
            return _values(profile[key])
    return []


def _requested_scope_tokens(descriptor: dict[str, Any]) -> tuple[set[str], set[str]]:
    tags: set[str] = set()
    values: set[str] = set()
    for field in SCOPE_FIELDS:
        for value in _values(descriptor.get(field)):
            tags.add(f"{SCOPE_LABELS[field]}:{value}")
            values.add(value)
    return tags, values


def series_is_applicable_to_scope(series: Any, descriptor: dict[str, Any]) -> bool:
    """Return whether a series has an explicit, non-conflicting scope mapping.

    GLOBAL claims may use all enabled canonical series. Scoped claims require an
    explicit ``series_metadata.market_scope`` or ``scope_applicability`` profile.
    Every declared profile constraint must be represented and matched by the
    canonical claim; a missing claim field is not treated as a wildcard.
    """
    descriptor = normalize_scope_descriptor(descriptor)
    if descriptor["scope_type"] == "GLOBAL":
        return True

    metadata = getattr(series, "series_metadata", None) or {}
    if not isinstance(metadata, dict):
        return False

    profile = metadata.get("market_scope")
    if profile is None:
        profile = metadata.get("scope_applicability")
    if profile is None:
        # Support explicit direct scope metadata, but never infer from provider/name.
        direct_keys = {alias for aliases in SCOPE_ALIASES.values() for alias in aliases}
        profile = metadata if direct_keys.intersection(metadata) else None
    if profile is None:
        return False

    requested_tags, requested_values = _requested_scope_tokens(descriptor)
    requested_scope_code = scope_code_for_descriptor(descriptor)

    if isinstance(profile, str):
        token = profile.strip().upper()
        if token in {"GLOBAL", "ALL", "UNIVERSAL"}:
            return True
        return token in requested_tags or token in requested_values or token == requested_scope_code

    if isinstance(profile, (list, tuple, set, frozenset)):
        tokens = {str(item).strip().upper() for item in profile if str(item).strip()}
        if tokens.intersection({"GLOBAL", "ALL", "UNIVERSAL"}):
            return True
        return bool(tokens.intersection(requested_tags) or tokens.intersection(requested_values) or requested_scope_code in tokens)

    if not isinstance(profile, dict):
        return False
    if profile.get("global_applicable") is True or profile.get("global") is True:
        return True
    explicit_scope_code = profile.get("scope_code")
    if explicit_scope_code and str(explicit_scope_code).strip().upper() == requested_scope_code:
        return True

    matched_any = False
    for field in SCOPE_FIELDS:
        declared = set(_profile_values(profile, field))
        if not declared:
            continue
        requested = set(_values(descriptor.get(field)))
        if not requested or not requested.intersection(declared):
            return False
        matched_any = True
    return matched_any
