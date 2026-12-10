from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.evidence_contract_v2.registry import claim_analytical_contract
from app.services.verification_v2.evidence.evidence_engine import EvidenceAssessmentEngine
from app.services.verification_v2.scoring.claim_evidence_scoring import score_claim_evidence
from app.services.verification_v2.verification_context import VerificationContext
from app.services.verification_v2.verification_models import EvidenceProfile, VerificationScope


CLAIM_TYPES = (
    "IDENTITY",
    "INFRASTRUCTURE",
    "FINANCIAL",
    "TRADING",
    "RISK",
    "DUE_DILIGENCE",
    "GOVERNANCE",
    "TRANSPARENCY",
    "INTEGRITY",
    "COMPLIANCE",
    "REPUTATION",
    "TRUST_INTELLIGENCE",
)


def _context(claim_type: str, records=(), metrics=(), contract=None):
    analytical_contract = dict(contract or claim_analytical_contract(claim_type))
    return SimpleNamespace(
        scope=SimpleNamespace(metadata={"claim_type": claim_type}),
        evidence_profile=SimpleNamespace(
            metadata={"v2_claim_analytical_contract": analytical_contract},
            total_objects=len(tuple(records)) + len(tuple(metrics)),
            providers=("reviewed-source",),
            evidence_types=(),
            limitations=(),
            registry_snapshot_id="snapshot-test",
            coverage_state="available",
            freshness_state="available",
            reconciliation_state="available",
        ),
        eligible_evidence_records=tuple(records),
        source_metric_support_records=tuple(metrics),
        reconciliation_context={},
        integrity_context={},
        sufficiency_context={},
        dependency_context={},
        coverage_context={"state": "AVAILABLE"},
        freshness_context={"state": "AVAILABLE"},
        authority_context={},
        independence_context={},
    )


def _raw_record(evidence_type: str, *, evidence_id="evidence-1", source="institution-a"):
    return SimpleNamespace(
        evidence_id=evidence_id,
        evidence_type=evidence_type,
        source=source,
        eligible=True,
        metadata={"semantic_types": (evidence_type.lower(),)},
    )


def _iec_record(native_key: str, *, target="ACCOUNT_IDENTITY", evidence_id="iec-1"):
    return SimpleNamespace(
        evidence_id=evidence_id,
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        source="institutional-api",
        eligible=True,
        metadata={
            "source_native_descriptor": {
                "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
                "native_key": native_key,
                "mapping_status": "APPROVED",
                "mapping_version": "MAPPING_V4",
                "mapping_fingerprint": "governed-fingerprint-123",
                "target_semantic_type": target,
                "claim_types": ["IDENTITY"],
            }
        },
    )


def _metric(
    native_key: str,
    *,
    claim_type="RISK",
    canonical_key="portfolio_concentration_ratio",
    evidence_id="metric-1",
    mapping_status="APPROVED",
    scope_eligible=True,
):
    return SimpleNamespace(
        evidence_id=evidence_id,
        evidence_type="SOURCE_METRIC",
        eligible=False,
        source="institutional-metrics-api",
        metadata={
            "source_metric_scope_eligible": scope_eligible,
            "source_native_metric_descriptor": {
                "object_kind": "SOURCE_METRIC",
                "evidence_id": evidence_id,
                "native_key": native_key,
                "source_system_id": "institutional-metrics-api",
                "source_reported_value": 0.42,
                "source_reported_unit": "ratio",
                "quantity_dimension": "RATIO",
                "period_start": "2026-10-01T00:00:00Z",
                "period_end": "2026-10-31T23:59:59Z",
                "reported_at": "2026-10-31T12:00:00Z",
                "metric_definition_id": "definition-v1",
                "methodology_name": "Portfolio analytics methodology",
                "methodology_version": "1.2",
                "input_basis": "positions and valuations",
                "input_references": ["position-1", "valuation-1"],
                "mapping_status": mapping_status,
                "mapping_version": "METRIC_MAPPING_V2" if mapping_status == "APPROVED" else None,
                "mapping_fingerprint": "approved-metric-fingerprint" if mapping_status == "APPROVED" else None,
                "target_semantic_type": "SOURCE_METRIC" if mapping_status == "APPROVED" else None,
                "canonical_metric_key": canonical_key if mapping_status == "APPROVED" else None,
                "claim_types": [claim_type] if mapping_status == "APPROVED" else [],
            },
        },
    )


@pytest.mark.parametrize("claim_type", CLAIM_TYPES)
def test_one_common_model_scores_eligible_evidence_for_all_twelve_claim_types(claim_type: str) -> None:
    contract = claim_analytical_contract(claim_type)
    primary = tuple(contract.get("primary", ()) or ())
    supporting = tuple(contract.get("supporting", ()) or ())
    corroborating = tuple(contract.get("corroborating", ()) or ())
    candidate = next(iter(primary or supporting or corroborating), None)
    assert candidate is not None, f"No analytical evidence purpose configured for {claim_type}"

    result = score_claim_evidence(_context(claim_type, (_raw_record(str(candidate)),)))

    assert result["contribution_model_version"] == "TVS_UNIVERSAL_EVIDENCE_CONTRIBUTION_V1"
    assert result["component_maximum"] == 30.0
    assert 0.0 < result["earned_points"] <= 30.0
    assert result["eligible_raw_evidence_count"] == 1
    assert result["legacy_requirement_role_weights_used"] is False


def test_contract_role_does_not_change_score_for_equivalent_evidence() -> None:
    evidence = _raw_record("ACCOUNT")
    primary_context = _context(
        "IDENTITY", (evidence,),
        contract={"requirements": [{"evidence_type": "ACCOUNT", "role": "PRIMARY", "level": "REQUIRED"}]},
    )
    supporting_context = _context(
        "IDENTITY", (evidence,),
        contract={"requirements": [{"evidence_type": "ACCOUNT", "role": "SUPPORTING", "level": "OPTIONAL"}]},
    )

    primary = score_claim_evidence(primary_context)
    supporting = score_claim_evidence(supporting_context)

    assert primary["earned_points"] == supporting["earned_points"]
    assert primary["legacy_requirement_role_weights_used"] is False
    assert primary["dimensions"]["required_evidence_coverage"] == 1.0
    assert supporting["dimensions"]["required_evidence_coverage"] is None


def test_different_institution_native_names_with_same_approved_target_score_equally() -> None:
    record_a = _iec_record("CLIENT_ACCOUNT_MASTER", evidence_id="iec-a")
    record_b = _iec_record("CUSTOMER_PROFILE_REGISTER", evidence_id="iec-b")

    score_a = score_claim_evidence(_context("IDENTITY", (record_a,)))
    score_b = score_claim_evidence(_context("IDENTITY", (record_b,)))

    assert score_a["earned_points"] == score_b["earned_points"]
    assert score_a["covered_assessment_purposes"] == ["account_identity"]
    assert score_b["covered_assessment_purposes"] == ["account_identity"]
    assert score_a["native_source_name_allowlists_used"] is False


def test_eligible_unclassified_evidence_still_contributes_quality_without_semantic_match() -> None:
    unclassified = SimpleNamespace(
        evidence_id="eligible-object-1",
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        source="institutional-api",
        eligible=True,
        metadata={
            "source_native_descriptor": {
                "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
                "native_key": "FIRM_PRIVATE_EXPORT_19",
                "mapping_status": "UNMAPPED",
            }
        },
    )
    result = score_claim_evidence(_context("IDENTITY", (unclassified,)))

    assert result["covered_assessment_purposes"] == []
    assert result["dimensions"]["canonical_purpose_coverage"] == 0.0
    assert result["dimensions"]["eligible_evidence_depth"] > 0.0
    assert result["earned_points"] > 0.0


def test_metric_native_aliases_map_to_same_canonical_metric_score() -> None:
    metric_a = _metric("firm_a_private_ratio_name", evidence_id="metric-a")
    metric_b = _metric("vendor_42_concentration_indicator", evidence_id="metric-b")

    score_a = score_claim_evidence(_context("RISK", metrics=(metric_a,)))
    score_b = score_claim_evidence(_context("RISK", metrics=(metric_b,)))

    assert score_a["source_metric_contribution"]["bonus_points"] > 0.0
    assert score_a["source_metric_contribution"]["bonus_points"] == score_b["source_metric_contribution"]["bonus_points"]
    assert score_a["source_metric_contribution"]["eligible_metric_keys"] == ("portfolio_concentration_ratio",)
    assert score_a["native_source_name_allowlists_used"] is False


def test_duplicate_records_for_same_canonical_metric_do_not_inflate_metric_breadth() -> None:
    first = _metric("private_metric_alpha", evidence_id="metric-a")
    duplicate = _metric("private_metric_beta", evidence_id="metric-b")
    single = score_claim_evidence(_context("RISK", metrics=(first,)))
    doubled = score_claim_evidence(_context("RISK", metrics=(first, duplicate)))

    assert doubled["source_metric_contribution"]["eligible_metric_groups"] == single["source_metric_contribution"]["eligible_metric_groups"]
    assert doubled["source_metric_contribution"]["bonus_points"] == single["source_metric_contribution"]["bonus_points"]
    assert doubled["eligible_source_metric_count"] == 2


def test_unapproved_or_out_of_scope_metric_cannot_contribute() -> None:
    baseline = score_claim_evidence(_context("RISK"))
    unapproved = score_claim_evidence(
        _context("RISK", metrics=(_metric("private_metric", mapping_status="UNMAPPED"),))
    )
    out_of_scope = score_claim_evidence(
        _context("RISK", metrics=(_metric("private_metric", scope_eligible=False),))
    )

    assert unapproved["source_metric_contribution"]["bonus_points"] == 0.0
    assert out_of_scope["source_metric_contribution"]["bonus_points"] == 0.0
    assert unapproved["earned_points"] == baseline["earned_points"]
    assert out_of_scope["earned_points"] == baseline["earned_points"]


def test_source_metric_absence_has_no_penalty_and_metric_bonus_is_capped() -> None:
    no_metric = score_claim_evidence(_context("RISK", (_raw_record("POSITION"),)))
    metrics = tuple(
        _metric(
            f"firm_metric_{index}",
            canonical_key=f"risk_measure_{index}",
            evidence_id=f"metric-{index}",
        )
        for index in range(1, 9)
    )
    many_metrics = score_claim_evidence(_context("RISK", (_raw_record("POSITION"),), metrics))

    assert no_metric["source_metric_contribution"]["absence_penalty"] == 0.0
    assert many_metrics["source_metric_contribution"]["bonus_points"] <= 4.0
    assert many_metrics["pre_source_metric_bonus_score"] == no_metric["pre_source_metric_bonus_score"]
    assert many_metrics["earned_points"] <= 30.0


def test_dimension_points_reconcile_to_core_score() -> None:
    result = score_claim_evidence(_context("IDENTITY", (_raw_record("ACCOUNT"),)))

    assert sum(result["dimension_points"].values()) == pytest.approx(
        result["raw_core_score"], abs=0.02
    )
    assert result["source_diversity_contribution"]["absence_penalty"] == 0.0


def test_evidence_engine_does_not_skip_metric_only_scoring_channel() -> None:
    metric = _metric("firm_reported_risk_ratio")
    context = VerificationContext(
        scope=VerificationScope(
            claim_schema_id=1,
            workspace_id=1,
            metadata={"claim_type": "RISK"},
        ),
        evidence_profile=EvidenceProfile(
            providers=("institutional-metrics-api",),
            metadata={
                "provenance": {"state": "AVAILABLE"},
                "v2_claim_analytical_contract": claim_analytical_contract("RISK"),
            },
            total_objects=1,
        ),
        eligible_evidence_records=(),
        source_metric_support_records=(metric,),
        coverage_context={"state": "AVAILABLE"},
        sufficiency_context={"state": "AVAILABLE"},
    )

    _assessment, component = EvidenceAssessmentEngine().assess(context)

    assert component.details["eligible_source_metric_count"] == 1
    assert component.details["source_metric_contribution"]["bonus_points"] > 0.0
    assert component.earned_points == component.details["earned_points"]
    assert component.status != "UNAVAILABLE"


def test_source_count_is_diagnostic_only_and_does_not_bias_institutional_architecture():
    one_source = score_claim_evidence(
        _context(
            "RISK",
            (
                _raw_record("POSITION", evidence_id="position-a", source="one-firm-system"),
                _raw_record("POSITION", evidence_id="position-b", source="one-firm-system"),
            ),
        )
    )
    two_sources = score_claim_evidence(
        _context(
            "RISK",
            (
                _raw_record("POSITION", evidence_id="position-a", source="firm-system-a"),
                _raw_record("POSITION", evidence_id="position-b", source="custodian-system-b"),
            ),
        )
    )

    assert one_source["source_diversity_contribution"]["contribution_points"] == 0.0
    assert two_sources["source_diversity_contribution"]["contribution_points"] == 0.0
    assert one_source["source_diversity_contribution"]["absence_penalty"] == 0.0
    assert two_sources["source_diversity_contribution"]["scored_as_independent_corroboration"] is False
    assert one_source["earned_points"] == two_sources["earned_points"]


def test_raw_evidence_depth_does_not_change_when_same_inventory_is_split_across_systems():
    records_one_system = (
        _raw_record("POSITION", evidence_id="p-1", source="one-platform"),
        _raw_record("POSITION", evidence_id="p-2", source="one-platform"),
        _raw_record("POSITION", evidence_id="p-3", source="one-platform"),
        _raw_record("POSITION", evidence_id="p-4", source="one-platform"),
    )
    records_two_systems = (
        _raw_record("POSITION", evidence_id="p-1", source="platform-a"),
        _raw_record("POSITION", evidence_id="p-2", source="platform-a"),
        _raw_record("POSITION", evidence_id="p-3", source="platform-b"),
        _raw_record("POSITION", evidence_id="p-4", source="platform-b"),
    )

    one_system = score_claim_evidence(_context("RISK", records_one_system))
    two_systems = score_claim_evidence(_context("RISK", records_two_systems))

    assert one_system["dimensions"]["eligible_evidence_depth"] == two_systems["dimensions"]["eligible_evidence_depth"]
    assert one_system["earned_points"] == two_systems["earned_points"]


@pytest.mark.parametrize("claim_type", CLAIM_TYPES)
def test_approved_metric_mapping_can_contribute_for_any_claim_type_without_native_allowlist(claim_type: str) -> None:
    metric = _metric(
        "a_firm_specific_metric_identifier",
        claim_type=claim_type,
        canonical_key="institutional_operational_health_ratio",
        evidence_id=f"metric-{claim_type.lower()}",
    )
    result = score_claim_evidence(_context(claim_type, metrics=(metric,)))

    assert result["source_metric_contribution"]["bonus_points"] > 0.0
    assert result["source_metric_contribution"]["native_key_allowlist_used"] is False
    assert result["eligible_source_metric_count"] == 1


def _with_raw_mapping_inventory(context, descriptors):
    profile_metadata = dict(context.evidence_profile.metadata)
    profile_metadata["v2_source_native_record_inventory"] = {
        "source_records": tuple(descriptors),
    }
    context.evidence_profile.metadata = profile_metadata
    return context


def _inventory_descriptor(evidence_id, native_key, target, claim_type):
    return {
        "object_kind": "INSTITUTIONAL_SOURCE_RECORD",
        "evidence_id": evidence_id,
        "native_key": native_key,
        "source_system_id": "institutional-registry-api",
        "observed_at": "2026-10-31T10:00:00Z",
        "source_payload_hash": f"payload-hash-{evidence_id}",
        "mapping_status": "APPROVED",
        "mapping_version": "MAPPING_V4",
        "mapping_fingerprint": "server-approved-fingerprint",
        "target_semantic_type": target,
        "claim_types": [claim_type],
    }


@pytest.mark.parametrize("claim_type", CLAIM_TYPES)
def test_inventory_mapping_joins_only_to_eligible_raw_records_across_all_claim_types(claim_type: str) -> None:
    contract = claim_analytical_contract(claim_type)
    purposes = tuple(
        contract.get("primary", ()) or ()
    ) or tuple(contract.get("supporting", ()) or ()) or tuple(contract.get("corroborating", ()) or ())
    target = str(next(iter(purposes)))
    record = SimpleNamespace(
        evidence_id=f"eligible-{claim_type.lower()}",
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        eligible=True,
        source=None,
        metadata={},
    )
    descriptor = _inventory_descriptor(
        record.evidence_id,
        f"private-native-name-{claim_type.lower()}",
        target,
        claim_type,
    )
    # This second descriptor exists in the profile inventory but has no eligible
    # evidence record with the same ID and therefore must earn no credit.
    inventory_only = _inventory_descriptor(
        f"not-eligible-{claim_type.lower()}",
        "another-native-name",
        target,
        claim_type,
    )
    context = _with_raw_mapping_inventory(
        _context(claim_type, (record,)),
        (descriptor, inventory_only),
    )

    result = score_claim_evidence(context)

    assert result["eligible_raw_evidence_count"] == 1
    assert target.strip().lower() in result["covered_assessment_purposes"]
    assert result["dimensions"]["canonical_purpose_coverage"] > 0.0
    assert result["source_traceable_count"] == 1


def test_raw_iec_native_aliases_receive_equal_score_from_inventory_mapping() -> None:
    def score(native_key, evidence_id):
        record = SimpleNamespace(
            evidence_id=evidence_id,
            evidence_type="INSTITUTIONAL_SOURCE_RECORD",
            eligible=True,
            metadata={},
        )
        descriptor = _inventory_descriptor(
            evidence_id,
            native_key,
            "ACCOUNT_IDENTITY",
            "IDENTITY",
        )
        return score_claim_evidence(
            _with_raw_mapping_inventory(
                _context("IDENTITY", (record,)),
                (descriptor,),
            )
        )

    first = score("CLIENT_ACCOUNT_MASTER", "record-a")
    second = score("CUSTOMER_PROFILE_REGISTER", "record-b")

    assert first["earned_points"] == second["earned_points"]
    assert first["covered_assessment_purposes"] == ["account_identity"]
    assert second["covered_assessment_purposes"] == ["account_identity"]


def test_inventory_descriptor_cannot_grant_semantic_credit_when_claim_mapping_is_not_approved_for_claim() -> None:
    record = SimpleNamespace(
        evidence_id="eligible-identity-record",
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        eligible=True,
        metadata={},
    )
    descriptor = _inventory_descriptor(
        record.evidence_id,
        "CUSTOMER_PROFILE",
        "ACCOUNT_IDENTITY",
        "RISK",  # Mapping is approved for a different claim type only.
    )
    result = score_claim_evidence(
        _with_raw_mapping_inventory(_context("IDENTITY", (record,)), (descriptor,))
    )

    assert result["covered_assessment_purposes"] == []
    assert result["eligible_raw_evidence_count"] == 1
    assert result["earned_points"] > 0.0


def test_inventory_mapping_for_noneligible_object_is_not_joined_to_tvs_score() -> None:
    record = SimpleNamespace(
        evidence_id="eligible-but-unmapped-record",
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        eligible=True,
        metadata={},
    )
    inventory_descriptor = _inventory_descriptor(
        "excluded-record-id",
        "CLIENT_ACCOUNT_MASTER",
        "ACCOUNT_IDENTITY",
        "IDENTITY",
    )
    result = score_claim_evidence(
        _with_raw_mapping_inventory(_context("IDENTITY", (record,)), (inventory_descriptor,))
    )

    assert result["covered_assessment_purposes"] == []
    assert result["dimensions"]["canonical_purpose_coverage"] == 0.0
    assert result["eligible_raw_evidence_count"] == 1
