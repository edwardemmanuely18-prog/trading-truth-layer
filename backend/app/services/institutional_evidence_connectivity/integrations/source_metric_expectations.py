"""Shared dependency-aware completion rules for source-native metrics.

These helpers interpret only source declarations. They never infer input lineage
from metric names and never calculate or alter source-reported values.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def source_metric_input_contract(requirement: Any) -> dict[str, tuple[str, ...]] | None:
    """Return a complete selected-metric dependency map, or None for legacy contracts."""
    metadata = getattr(requirement, "metadata", None) or {}
    raw = metadata.get("source_metric_input_record_types_by_key") if isinstance(metadata, Mapping) else None
    selected = tuple(
        str(value).strip()
        for value in (getattr(requirement, "accepted_source_metric_keys", ()) or ())
        if isinstance(value, str) and value.strip()
    )
    if not isinstance(raw, Mapping) or not set(selected).issubset(set(str(key) for key in raw)):
        return None
    result: dict[str, tuple[str, ...]] = {}
    for key in selected:
        value = raw.get(key)
        if not isinstance(value, (list, tuple)):
            return None
        normalized: list[str] = []
        for token in value:
            if not isinstance(token, str) or not token.strip():
                return None
            item = token.strip().upper()
            if item not in normalized:
                normalized.append(item)
        result[key] = tuple(normalized)
    return result


def observed_record_types(payload: Any) -> set[str]:
    metadata = getattr(payload, "metadata", None) or {}
    raw = metadata.get("observed_record_types", ()) if isinstance(metadata, Mapping) else ()
    if not isinstance(raw, (list, tuple, set, frozenset)):
        return set()
    return {str(item).strip().upper() for item in raw if isinstance(item, str) and item.strip()}


def expected_source_metric_keys(
    requirement: Any,
    *,
    observed_types: set[str],
) -> set[str] | None:
    """Find selected source metrics that should be present for the observed input records.

    A metric with no declared raw dependency is expected in a complete source-native
    acquisition. A metric with declared dependencies is expected only when the
    acquisition has observed every one of its declared input record types.
    None means this is a legacy contract without a complete dependency map.
    """
    dependencies = source_metric_input_contract(requirement)
    if dependencies is None:
        return None
    observed = {str(item).strip().upper() for item in observed_types if str(item).strip()}
    return {
        key for key, inputs in dependencies.items()
        if not inputs or set(inputs).issubset(observed)
    }


def metric_input_contract_is_dynamic(requirement: Any) -> bool:
    return source_metric_input_contract(requirement) is not None
