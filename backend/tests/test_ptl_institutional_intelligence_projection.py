from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.models import ClaimType, PILLAR_DEFINITIONS
from app.services.public_trust_layer_v2.institutional_intelligence import (
    canonical_institutional_pillars,
    claim_matches_institutional_connections,
    evidence_matches_institution,
    safe_claim_projection,
)


def _boundary(boundary_type, values, mode="INCLUDE"):
    return SimpleNamespace(boundary_type=boundary_type, values=tuple(values), mode=mode)


def _claim(*boundaries, pillar=1):
    return SimpleNamespace(
        specification=SimpleNamespace(
            scope=SimpleNamespace(boundaries=tuple(boundaries)),
            identity=SimpleNamespace(claim_id=901, claim_number=12, version_number=3),
            name="Institution source claim",
            claim_type=ClaimType.IDENTITY,
            pillar_number=pillar,
        ),
        lifecycle=SimpleNamespace(lifecycle="VERIFIED", visibility="PRIVATE"),
        lineage=SimpleNamespace(claim_hash="a" * 64),
        verified_at="2026-12-01T00:00:00+00:00",
        published_at=None,
    )


def test_evidence_requires_at_least_one_exact_institutional_lineage_marker():
    match, _ = evidence_matches_institution(
        {"institutional_profile_id": "iec-100", "source_node_id": "node-1"},
        institutional_profile_id="iec-100",
        connection_ids={"conn-1"},
        source_node_ids={"node-1"},
        psc_ids={"psc-1"},
    )
    assert match is True

    no_markers, _ = evidence_matches_institution(
        {"some_other_reference": "iec-100"},
        institutional_profile_id="iec-100",
        connection_ids={"conn-1"},
        source_node_ids={"node-1"},
        psc_ids={"psc-1"},
    )
    assert no_markers is False


def test_evidence_rejects_conflicting_institutional_markers():
    match, _ = evidence_matches_institution(
        {
            "institutional_profile_id": "iec-100",
            "institutional_source_connection_id": "conn-from-another-institution",
        },
        institutional_profile_id="iec-100",
        connection_ids={"conn-1"},
        source_node_ids={"node-1"},
        psc_ids={"psc-1"},
    )
    assert match is False


def test_evidence_accepts_exact_connection_or_provider_source_context():
    by_connection, key = evidence_matches_institution(
        {"institutional_source_connection_id": "conn-1"},
        institutional_profile_id="iec-100",
        connection_ids={"conn-1"},
        source_node_ids=set(),
        psc_ids=set(),
    )
    assert by_connection is True and key == "connection:conn-1"

    by_psc, key = evidence_matches_institution(
        {"provider_source_context_id": "psc-1"},
        institutional_profile_id="iec-100",
        connection_ids=set(),
        source_node_ids=set(),
        psc_ids={"psc-1"},
    )
    assert by_psc is True and key == "psc:psc-1"


def test_claims_require_exact_included_institutional_source_connection_boundary():
    included = _claim(_boundary("INSTITUTIONAL_SOURCE_CONNECTION", ["conn-1", "conn-2"]))
    assert claim_matches_institutional_connections(included, connection_ids={"conn-1"}) == (True, 1)

    excluded = _claim(_boundary("INSTITUTIONAL_SOURCE_CONNECTION", ["conn-1"], mode="EXCLUDE"))
    assert claim_matches_institutional_connections(excluded, connection_ids={"conn-1"}) == (False, 0)

    fuzzy = _claim(_boundary("ENTITY", ["Institution name resembles entity"]))
    assert claim_matches_institutional_connections(fuzzy, connection_ids={"conn-1"}) == (False, 0)


def test_canonical_institutional_profile_always_contains_exactly_twelve_pillars():
    pillars = canonical_institutional_pillars({})
    assert len(pillars) == 12
    assert [item["pillar_number"] for item in pillars] == list(range(1, 13))
    assert pillars[11]["claim_type"] == "TRUST_INTELLIGENCE"
    assert pillars[11]["role"] == "CROSS_PILLAR_SYNTHESIS"
    assert pillars[11]["synthesis_of_pillars"] == list(range(1, 12))
    assert [item["title"] for item in pillars] == [
        PILLAR_DEFINITIONS[claim_type].title
        for claim_type in sorted(PILLAR_DEFINITIONS, key=lambda value: PILLAR_DEFINITIONS[value].number)
    ]


def test_claim_projection_does_not_expose_canonical_scope_or_raw_payload():
    claim = _claim(_boundary("INSTITUTIONAL_SOURCE_CONNECTION", ["conn-1"]))
    projection = safe_claim_projection(claim, matched_connection_count=1)
    assert projection["claim_id"] == 901
    assert projection["pillar_number"] == 1
    assert projection["mapped_connection_count"] == 1
    assert "scope" not in projection
    assert "canonical_json" not in projection
    assert "canonical_payload" not in projection
    assert "institutional_source_connection_ids" not in projection
