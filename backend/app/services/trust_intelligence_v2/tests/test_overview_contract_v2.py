from app.services.trust_intelligence_v2.domain_contract import _overview_contract
from app.services.trust_intelligence_v2.read_models import TIProvenance


def _provenance() -> TIProvenance:
    return TIProvenance(
        source_system="CANONICAL_UCS_V2_CLAIM_READ_MODEL",
        owner="TRUST_INTELLIGENCE",
        verification_owner="TVS",
        analytics_owner="DAS",
        performance_owner="TPS",
        temporal_owner="TEMPORAL_TRUST",
        methodology_version="TI-STATE-1.0",
        snapshot_contract_version="TI-SNAPSHOT-1.0",
        snapshot_id="snapshot-123",
        workspace_id=1,
        claim_id=61,
        version_number=1,
        generated_at="2026-11-03T22:34:00Z",
        basis="CANONICAL_CROSS_PILLAR_PROJECTION",
    )


def test_overview_contract_separates_canonical_and_workspace_populations():
    contract = _overview_contract(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        provenance=_provenance(),
        metadata={"projection_version": "12"},
        workspace_claim_monitoring={
            "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
            "resolution_mode": "LIVE_WORKSPACE_PROJECTION",
            "total_workspace_claims": 61,
            "claim_series_count": 57,
            "materialized_claim_versions": 52,
        },
        temporal_context={"evaluation_status": "NOT_ESTABLISHED"},
        materialized=True,
    )

    assert contract["canonical_institutional"]["population_scope"] == "CANONICAL_TI_CLAIM_VERSION"
    assert contract["canonical_institutional"]["snapshot_id"] == "snapshot-123"
    assert contract["canonical_institutional"]["projection_version"] == "12"
    assert contract["workspace_monitoring"]["population_scope"] == "WORKSPACE_CANONICAL_CLAIM_POPULATION"
    assert contract["workspace_monitoring"]["claim_count"] == 61
    assert contract["analytical_intelligence"]["institutional_trust_recalculates"] is False
    assert contract["verification_intelligence"]["observed_is_assessed"] is False


def test_revalidation_is_not_established_when_source_did_not_supply_a_decision():
    contract = _overview_contract(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        provenance=_provenance(),
        metadata={},
        workspace_claim_monitoring={},
        temporal_context={"evaluation_status": "NOT_ESTABLISHED"},
        materialized=True,
    )
    temporal = contract["temporal_context"]
    assert temporal["revalidation_required_supplied"] is False
    assert temporal["revalidation_required"] is None
    assert temporal["revalidation_state"] == "NOT_ESTABLISHED"


def test_explicit_false_revalidation_decision_is_not_required():
    contract = _overview_contract(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        provenance=_provenance(),
        metadata={},
        workspace_claim_monitoring={},
        temporal_context={
            "evaluation_status": "ESTABLISHED",
            "revalidation_required_supplied": True,
            "revalidation_required": False,
        },
        materialized=True,
    )
    assert contract["temporal_context"]["revalidation_state"] == "NOT_REQUIRED"


def test_explicit_temporal_status_is_preserved_without_boolean_revalidation_field():
    contract = _overview_contract(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        provenance=_provenance(),
        metadata={},
        workspace_claim_monitoring={},
        temporal_context={
            "evaluation_status": "ESTABLISHED",
            "revalidation_status_supplied": True,
            "revalidation_status": "NO_MATERIAL_TRIGGER_OBSERVED",
        },
        materialized=True,
    )
    temporal = contract["temporal_context"]
    assert temporal["revalidation_required_supplied"] is False
    assert temporal["revalidation_status_supplied"] is True
    assert temporal["revalidation_state"] == "NO_MATERIAL_TRIGGER_OBSERVED"


def test_review_recommended_remains_distinct_from_not_required():
    contract = _overview_contract(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        provenance=_provenance(),
        metadata={},
        workspace_claim_monitoring={},
        temporal_context={
            "evaluation_status": "ESTABLISHED",
            "revalidation_status_supplied": True,
            "revalidation_status": "REVIEW_RECOMMENDED",
        },
        materialized=True,
    )
    assert contract["temporal_context"]["revalidation_state"] == "REVIEW_RECOMMENDED"
