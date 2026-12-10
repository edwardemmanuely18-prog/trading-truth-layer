from __future__ import annotations

from types import SimpleNamespace

from app.services.evidence_contract_v2.registry import claim_analytical_contract
from app.services.verification_v2.scoring.claim_evidence_scoring import score_claim_evidence


def _identity_context(*, include_institutional_contract: bool = True, include_eligible_iec: bool = True):
    contract = dict(claim_analytical_contract("IDENTITY"))
    if not include_institutional_contract:
        contract.pop("institutional_supporting", None)

    native_record_types = ("ACCOUNT_IDENTITY", "LEGAL_ENTITY", "OWNERSHIP_RECORD")
    raw_records = tuple(
        SimpleNamespace(
            evidence_id=f"iec-{native_type.lower()}",
            # Real IEC records retain one canonical transport type. Their exact
            # source-native record type is carried in eligibility metadata.
            evidence_type="INSTITUTIONAL_SOURCE_RECORD",
            source="INSTITUTIONAL_SOURCE_ADAPTER",
            eligible=True,
            metadata={
                "source_system_id": "meridian-crown-test-source",
                "institutional_source_record_type": native_type,
                "semantic_types": (native_type.lower(),),
                "source_native_descriptor": {
                    "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
                    "native_key": native_type,
                    "mapping_status": "APPROVED",
                    "mapping_version": "TEST_MAPPING_V1",
                    "mapping_fingerprint": f"test-{native_type.lower()}-fingerprint",
                    "target_semantic_type": native_type,
                    "claim_types": ["IDENTITY"],
                },
            },
        )
        for native_type in native_record_types
    )
    metric = SimpleNamespace(
        evidence_id="iec-source-metric-account-count",
        evidence_type="SOURCE_METRIC",
        source="INSTITUTIONAL_SOURCE_ADAPTER",
        eligible=False,
        metadata={
            "source_metric_scope_eligible": True,
            "source_metric_scoring_channel": "OPTIONAL_SUPPORTING_METRIC",
            "source_metric_key": "account_count",
            "source_native_metric_descriptor": {
                "object_kind": "SOURCE_METRIC",
                "evidence_id": "iec-source-metric-account-count",
                "native_key": "account_count",
                "source_reported_value": 7,
                "quantity_dimension": "COUNT",
                "mapping_status": "APPROVED",
                "mapping_version": "TEST_MAPPING_V1",
                "mapping_fingerprint": "test-mapping-fingerprint",
                "target_semantic_type": "SOURCE_METRIC",
                "claim_types": ["IDENTITY"],
            },
        },
    )
    profile = SimpleNamespace(
        # Registry counts use the transport class; the native inventory preserves
        # the allow-listed source-native class for observed-vs-eligible reporting.
        evidence_type_counts={
            "INSTITUTIONAL_SOURCE_RECORD": 18,
            "SOURCE_METRIC": 44,
        },
        metadata={
            "v2_claim_analytical_contract": contract,
            "v2_source_native_record_inventory": {
                "source_records": [
                    {"object_kind": "INSTITUTIONAL_SOURCE_RECORD", "native_key": native_type}
                    for native_type in native_record_types
                ]
            },
        },
    )
    return SimpleNamespace(
        scope=SimpleNamespace(metadata={"claim_type": "IDENTITY"}),
        evidence_profile=profile,
        eligible_evidence_records=raw_records if include_eligible_iec else (),
        source_metric_support_records=(metric,),
    )


def test_identity_tvs_semantic_coverage_includes_iec_support_without_replacing_primary_requirements() -> None:
    baseline = score_claim_evidence(_identity_context(include_institutional_contract=False))
    revised = score_claim_evidence(_identity_context())

    assert revised["required_evidence_types"] == ["account", "authentication"]
    assert {"account_identity", "legal_entity", "ownership_record"}.issubset(
        set(revised["institutional_supporting_evidence_types"])
    )
    assert set(revised["observed_institutional_supporting_evidence_types"]) == {
        "account_identity", "legal_entity", "ownership_record"
    }
    assert revised["institutional_supporting_coverage_ratio"] == 1.0
    assert revised["eligible_institutional_supporting_evidence_types"] == [
        "account_identity", "legal_entity", "ownership_record"
    ]
    assert revised["dimensions"]["required_evidence_coverage"] == 0.0
    assert revised["dimensions"]["semantic_evidence_coverage"] == 0.3
    assert 0.0 < revised["source_metric_contribution"]["bonus_points"] <= 4.0
    assert revised["source_metric_contribution"]["required_evidence_substitution"] is False
    assert revised["earned_points"] > baseline["earned_points"]
    assert revised["legacy_requirement_role_weights_used"] is False
    # Supporting IEC records add to the common evidence contribution model but
    # do not become lifecycle substitutes for primary requirements.
    assert revised["required_evidence_types"] == ["account", "authentication"]
    assert "source_metric" not in revised["supporting_evidence_types"]


def test_mapped_but_ineligible_iec_types_do_not_increase_tvs_semantic_coverage() -> None:
    baseline = score_claim_evidence(
        _identity_context(include_institutional_contract=False, include_eligible_iec=False)
    )
    revised = score_claim_evidence(
        _identity_context(include_institutional_contract=True, include_eligible_iec=False)
    )

    # The profile inventory can describe source-native candidates, but without
    # eligible record objects TVS does not infer any score contribution from it.
    assert revised["observed_institutional_supporting_evidence_types"] == []
    assert revised["eligible_institutional_supporting_evidence_types"] == []
    assert revised["institutional_supporting_coverage_ratio"] == 0.0
    assert revised["dimensions"]["semantic_evidence_coverage"] == 0.0
    assert revised["earned_points"] == baseline["earned_points"]

def test_unmapped_iec_native_class_does_not_receive_institutional_semantic_credit() -> None:
    context = _identity_context()
    context.eligible_evidence_records = (
        SimpleNamespace(
            evidence_id="iec-unmapped",
            evidence_type="INSTITUTIONAL_SOURCE_RECORD",
            source="INSTITUTIONAL_SOURCE_ADAPTER",
            eligible=True,
            metadata={
                "institutional_source_record_type": "UNREVIEWED_AUTHORITY_LABEL",
                "source_native_descriptor": {
                    "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
                    "native_key": "UNREVIEWED_AUTHORITY_LABEL",
                },
            },
        ),
    )
    result = score_claim_evidence(context)
    assert result["eligible_institutional_supporting_evidence_types"] == []
    assert result["institutional_supporting_coverage_ratio"] == 0.0

