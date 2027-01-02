from __future__ import annotations

import inspect

from app.services.claim_operations_v2.evidence_taxonomy import (
    EVIDENCE_TYPE_SEMANTIC_MAP,
    INSTITUTIONAL_RECORD_TYPE_SEMANTIC_MAP,
    raw_evidence_types_for_semantic_type,
)


def test_every_provider_native_semantic_round_trips_into_registry_query_types():
    """Every canonical provider-native row must be reachable by its semantics."""
    for raw_type, semantic_types in EVIDENCE_TYPE_SEMANTIC_MAP.items():
        for semantic_type in semantic_types:
            assert raw_type in raw_evidence_types_for_semantic_type(semantic_type), (
                raw_type,
                semantic_type,
            )


def test_every_institutional_semantic_keeps_its_wrapper_and_native_rows():
    """Institutional and provider-native representations are additive."""
    for semantic_types in INSTITUTIONAL_RECORD_TYPE_SEMANTIC_MAP.values():
        for semantic_type in semantic_types:
            query_types = set(raw_evidence_types_for_semantic_type(semantic_type))
            assert "INSTITUTIONAL_SOURCE_RECORD" in query_types, semantic_type

            provider_native_matches = {
                raw_type
                for raw_type, mapped_semantics in EVIDENCE_TYPE_SEMANTIC_MAP.items()
                if semantic_type in mapped_semantics
            }
            assert provider_native_matches.issubset(query_types), (
                semantic_type,
                provider_native_matches,
                query_types,
            )


def test_registry_semantic_expansion_is_provider_and_workspace_agnostic():
    """Expansion is keyed only by canonical semantic type, never a tenant/provider."""
    parameters = tuple(inspect.signature(raw_evidence_types_for_semantic_type).parameters)
    assert parameters == ("value",)


def test_source_metric_retains_its_dedicated_registry_storage_class():
    assert raw_evidence_types_for_semantic_type("source_metric") == ("SOURCE_METRIC",)
