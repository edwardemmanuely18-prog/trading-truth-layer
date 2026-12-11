from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService
from app.services.claim_operations_v2.evidence_eligibility import EvidenceEligibilityRecord
from app.services.evidence_contract_v2.registry import claim_analytical_contract
from app.services.verification_v2.evidence.evidence_engine import EvidenceAssessmentEngine
from app.services.verification_v2.scoring.claim_evidence_scoring import score_claim_evidence
from app.services.verification_v2.verification_context import build_verification_context
from app.services.verification_v2.verification_models import VerificationScope


def _approved_identity_metric(*, scope_eligible: bool = True) -> EvidenceEligibilityRecord:
    descriptor = {
        "object_kind": "SOURCE_METRIC",
        "evidence_id": "iec-metric-identity-1",
        "native_key": "account_count",
        "source_system_id": "test-institutional-source",
        "source_schema_version": "test-schema-v1",
        "source_reported_value": 7,
        "source_reported_unit": "count",
        "quantity_dimension": "COUNT",
        "period_start": "2026-10-01T00:00:00Z",
        "period_end": "2026-10-21T00:00:00Z",
        "reported_at": "2026-10-21T08:00:00Z",
        "mapping_status": "APPROVED",
        "mapping_version": "TEST_MAPPING_V1",
        "mapping_fingerprint": "test-mapping-fingerprint-1",
        "target_semantic_type": "SOURCE_METRIC",
        "claim_types": ["IDENTITY"],
    }
    return EvidenceEligibilityRecord(
        evidence_id="iec-metric-identity-1",
        eligible=False,  # not a normal required/supporting class match
        matched_requirements=(),
        excluded_reasons=("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH",),
        evidence_type="SOURCE_METRIC",
        metadata={
            "source_metric_scope_eligible": scope_eligible,
            "source_metric_scope_exclusion_reason": None if scope_eligible else "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE",
            "source_native_metric_descriptor": descriptor,
            "source_metric_key": "account_count",
        },
    )


def _materialized_registry_context(metric: EvidenceEligibilityRecord | None):
    account = SimpleNamespace(
        evidence_id="identity-account-1",
        evidence_type="ACCOUNT",
        source="registry-test",
        provider="registry-test",
        metadata={},
    )
    account_record = EvidenceEligibilityRecord(
        evidence_id="identity-account-1",
        eligible=True,
        matched_requirements=("ACCOUNT",),
        evidence_type="ACCOUNT",
        metadata={"source_engine_resolved": True},
    )
    records = (account_record, metric) if metric is not None else (account_record,)
    eligibility = SimpleNamespace(
        eligible_evidence={"ACCOUNT": (account,)},
        excluded_evidence={"SOURCE_METRIC": (metric,)} if metric is not None else {},
        claim_evidence={"ACCOUNT": (account,)},
        records=records,
        metadata={"raw_evidence_type_counts": {}, "coverage": {}},
        counts={
            "registered": len(records),
            "eligible": 1,
            "mapped": 1,
            "excluded": 0,
            "mapped_excluded": 0,
            "unmapped": 0,
            "non_eligible_or_unmapped": 0,
            "required_requirements": 1,
            "missing_required_requirements": 0,
        },
        requirements=(),
        missing_required_requirements=(),
    )
    registry = {"evidence": {"ACCOUNT": (account,)}, "evidence_profile": {}}
    envelope = ClaimMaterializationService._build_engine_registry_context(
        registry_context=registry,
        eligibility=eligibility,
    )
    return account, envelope


def _verification_context(metric: EvidenceEligibilityRecord | None):
    account, envelope = _materialized_registry_context(metric)
    scope = VerificationScope(
        claim_schema_id=49,
        workspace_id=1,
        period_start=datetime(2026, 10, 1),
        period_end=datetime(2026, 10, 31, 23, 59, 59),
        metadata={"claim_type": "IDENTITY"},
    )
    context = build_verification_context(
        scope=scope,
        registry_context=envelope,
    )
    return account, envelope, context


def test_materializer_keeps_optional_metric_out_of_required_evidence_and_passes_it_separately() -> None:
    metric = _approved_identity_metric(scope_eligible=True)
    _, envelope = _materialized_registry_context(metric)

    assert metric not in envelope["eligible_evidence_records"]
    assert len(envelope["source_metric_support_records"]) == 1
    support = envelope["source_metric_support_records"][0]
    assert support.eligible is False
    assert support.metadata["source_metric_scope_eligible"] is True
    assert support.metadata["source_metric_scoring_channel"] == "OPTIONAL_SUPPORTING_METRIC"


def test_identity_tvs_evidence_component_receives_approved_metric_bonus_from_canonical_contract() -> None:
    # The production Identity analytical contract has no generic SOURCE_METRIC
    # requirement. Curated optional candidates therefore must be activated by
    # claim type, without changing required evidence groups or the base denominator.
    identity_contract = claim_analytical_contract("IDENTITY")
    identity_contract_types = {
        str(value or "").strip().upper()
        for group in ("primary", "supporting", "corroborating")
        for value in (identity_contract.get(group, ()) or ())
    }
    assert "SOURCE_METRIC" not in identity_contract_types

    metric = _approved_identity_metric(scope_eligible=True)
    _, _, baseline_context = _verification_context(None)
    _, _, scored_context = _verification_context(metric)
    base = score_claim_evidence(baseline_context)
    scored = score_claim_evidence(scored_context)

    assert scored["pre_source_metric_bonus_score"] == base["pre_source_metric_bonus_score"]
    assert scored["source_metric_contribution"]["eligible_metric_keys"] == (
        "UNCLASSIFIED_METRIC_DIMENSION:COUNT",
    )
    assert 0.0 < scored["source_metric_contribution"]["bonus_points"] <= 4.0
    assert scored["source_metric_contribution"]["absence_penalty"] == 0.0
    assert scored["earned_points"] == min(
        30.0,
        base["pre_source_metric_bonus_score"] + scored["source_metric_contribution"]["bonus_points"],
    )

    # The canonical EvidenceAssessmentEngine is the runtime owner that consumes
    # score_claim_evidence; assert its returned component retains the same bonus.
    _, component = EvidenceAssessmentEngine().assess(scored_context)
    assert component.details["source_metric_contribution"]["bonus_points"] == scored["source_metric_contribution"]["bonus_points"]
    assert component.earned_points == scored["earned_points"]


def test_out_of_scope_metric_is_not_routed_into_optional_tvs_support_channel() -> None:
    metric = _approved_identity_metric(scope_eligible=False)
    _, envelope = _materialized_registry_context(metric)

    assert envelope["source_metric_support_records"] == ()
    _, _, context = _verification_context(metric)
    scored = score_claim_evidence(context)
    assert scored["source_metric_contribution"]["bonus_points"] == 0.0


def test_in_scope_unmapped_metric_is_in_inventory_but_does_not_increase_tvs_score() -> None:
    metric = _approved_identity_metric(scope_eligible=True)
    metadata = dict(metric.metadata)
    descriptor = dict(metadata["source_native_metric_descriptor"])
    descriptor.update({
        "mapping_status": "UNMAPPED",
        "mapping_version": None,
        "mapping_fingerprint": None,
        "target_semantic_type": None,
        "claim_types": [],
    })
    metadata["source_native_metric_descriptor"] = descriptor
    metric = EvidenceEligibilityRecord(
        evidence_id=metric.evidence_id,
        eligible=False,
        matched_requirements=(),
        excluded_reasons=("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH",),
        evidence_type="SOURCE_METRIC",
        metadata=metadata,
    )
    _, _, baseline_context = _verification_context(None)
    _, envelope, context = _verification_context(metric)
    baseline = score_claim_evidence(baseline_context)
    scored = score_claim_evidence(context)

    assert context.source_metric_support_records
    assert scored["pre_source_metric_bonus_score"] == baseline["pre_source_metric_bonus_score"]
    assert scored["source_metric_contribution"]["bonus_points"] == 0.0
    assert scored["earned_points"] == baseline["earned_points"]
