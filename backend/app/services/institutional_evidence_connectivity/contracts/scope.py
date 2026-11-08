"""Versioned scope vocabulary for institutional evidence and source lineage.

Scope is an authorization boundary, not a free-form metadata bag. New dimensions
must be introduced through an explicit vocabulary version and aligned tests rather
than silently accepted from an institutional source.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .common import ContractValidationError, assert_no_secret_material

SCOPE_DIMENSIONS_VERSION = "iec-scope-v1"

# The accepted v1 vocabulary intentionally mirrors the dimensions enforced by
# IEC's request/requirement scope intersection. Time boundaries belong to the
# separate TimeScope contract and must not be smuggled into this object.
SINGULAR_SCOPE_KEYS = frozenset({
    "entity_id",
    "account_id",
    "portfolio_id",
    "vehicle_id",
    "fund_id",
    "strategy_id",
    "instrument_id",
    "symbol",
    "jurisdiction",
    "currency",
})
PLURAL_SCOPE_KEYS = frozenset({
    "entity_ids",
    "account_ids",
    "portfolio_ids",
    "vehicle_ids",
    "fund_ids",
    "strategy_ids",
    "instrument_ids",
    "jurisdictions",
    "currencies",
})
ALLOWED_SCOPE_KEYS = SINGULAR_SCOPE_KEYS | PLURAL_SCOPE_KEYS
MAX_SCOPE_ID_LENGTH = 512
MAX_SCOPE_ITEMS_PER_DIMENSION = 1_000


def validate_source_scope(
    value: Any,
    *,
    field_name: str = "institutional_source.scope",
) -> dict[str, Any]:
    """Validate and return a JSON-like institutional scope object.

    Only known v1 keys are accepted. Singular dimensions require one non-empty
    string; plural dimensions require a bounded, non-empty list of unique strings.
    Empty scope objects remain valid for records whose source provides no scope,
    but request/requirement enforcement may subsequently reject them.
    """
    if not isinstance(value, Mapping):
        raise ContractValidationError(f"{field_name} must be an object")
    result = dict(value)
    unknown = sorted(str(key) for key in result if key not in ALLOWED_SCOPE_KEYS)
    if unknown:
        raise ContractValidationError(
            f"{field_name} contains keys outside {SCOPE_DIMENSIONS_VERSION}: {', '.join(unknown)}"
        )
    assert_no_secret_material(result, field_name=field_name)

    normalized: dict[str, Any] = {}
    for key, item in result.items():
        if key in SINGULAR_SCOPE_KEYS:
            if not isinstance(item, str) or not item.strip() or len(item.strip()) > MAX_SCOPE_ID_LENGTH:
                raise ContractValidationError(
                    f"{field_name}.{key} must be a non-empty string of at most {MAX_SCOPE_ID_LENGTH} characters"
                )
            normalized[key] = item.strip()
            continue
        if key in PLURAL_SCOPE_KEYS:
            if not isinstance(item, list) or not item or len(item) > MAX_SCOPE_ITEMS_PER_DIMENSION:
                raise ContractValidationError(
                    f"{field_name}.{key} must be a non-empty list with at most {MAX_SCOPE_ITEMS_PER_DIMENSION} values"
                )
            values: list[str] = []
            seen: set[str] = set()
            for entry in item:
                if not isinstance(entry, str) or not entry.strip() or len(entry.strip()) > MAX_SCOPE_ID_LENGTH:
                    raise ContractValidationError(
                        f"{field_name}.{key} values must be non-empty strings of at most {MAX_SCOPE_ID_LENGTH} characters"
                    )
                clean = entry.strip()
                if clean in seen:
                    raise ContractValidationError(f"{field_name}.{key} contains duplicate values")
                seen.add(clean)
                values.append(clean)
            normalized[key] = values
            continue
        # Defensive branch if the vocabulary constants are changed incorrectly.
        raise ContractValidationError(f"{field_name}.{key} is not supported by {SCOPE_DIMENSIONS_VERSION}")
    return normalized


__all__ = [
    "SCOPE_DIMENSIONS_VERSION",
    "SINGULAR_SCOPE_KEYS",
    "PLURAL_SCOPE_KEYS",
    "ALLOWED_SCOPE_KEYS",
    "validate_source_scope",
]
