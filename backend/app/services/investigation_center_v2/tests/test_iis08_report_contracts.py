from __future__ import annotations
import pytest
from app.services.investigation_center_v2.contracts.reporting import (
    REPORT_TYPES, AUDIENCE_DISCLOSURE_LAYERS, ReportContractValidationError,
    normalize_report_contract, normalize_report_review, normalize_report_approval, sha256_json,
)

HASH = "a" * 64

def valid_contract(**overrides):
    payload = {
        "report_type": "DETAILED_INVESTIGATION_REPORT",
        "title": "Investigation report on the observed discrepancy",
        "purpose": "Document the approved investigative result and its supporting basis.",
        "audience": "INTERNAL_REVIEWER",
        "disclosure_layer": "DETAILED_WORKPAPERS",
        "classification": "RESTRICTED",
        "scope_version_id": "scope-version-0004",
        "scope_version_number": 4,
        "methodology": {
            "methodology_ref": "methodology-iis-08",
            "methodology_name": "Evidence-led discrepancy examination",
            "methodology_version": "2.1",
            "description": "A documented procedure for comparing scoped institutional records.",
            "criteria": ["Compare exact source versions", "Assess contradictory evidence"],
            "assumptions": ["The cited source hashes are canonical"],
            "exclusions": ["No independent legal opinion is issued"],
            "limitations": ["External domain references are not revalidated by IIS"],
        },
        "source_references": [
            {"source_domain": "IIS", "object_type": "FINDING_VERSION", "canonical_id": "finding-0009",
             "source_version": "2", "content_sha256": HASH, "relationship": "SUPPORTS"},
            {"source_domain": "UCS", "object_type": "CLAIM_SNAPSHOT", "canonical_id": "ucs-snapshot-001",
             "source_version": "7", "source_snapshot_ref": "ucs:claim:55:v7:composite-001",
             "relationship": "CONTEXTUALIZES"},
        ],
        "layout_id": "institutional_standard",
        "layout_version": "1.0.0",
        "idempotency_key": "iis-report-create-0001",
    }
    payload.update(overrides)
    return payload

def test_exact_seven_iis_report_types_are_supported():
    assert REPORT_TYPES == {
        "EXECUTIVE_INVESTIGATION_SUMMARY", "DETAILED_INVESTIGATION_REPORT",
        "EVIDENCE_DISCREPANCY_REPORT", "TEMPORAL_RECONSTRUCTION_REPORT",
        "FINANCIAL_RECONCILIATION_INVESTIGATION_REPORT", "INSTITUTIONAL_EVENT_REPORT",
        "ACTION_FOLLOW_UP_REPORT",
    }
    for report_type in REPORT_TYPES:
        assert normalize_report_contract(valid_contract(report_type=report_type))["report_type"] == report_type

def test_all_five_audiences_have_explicit_disclosure_layer_allow_lists():
    assert set(AUDIENCE_DISCLOSURE_LAYERS) == {"INTERNAL_REVIEWER", "MANAGEMENT", "ALLOCATOR", "AUTHORIZED_EXTERNAL", "PUBLIC"}
    for audience, permitted in AUDIENCE_DISCLOSURE_LAYERS.items():
        for layer in permitted:
            assert normalize_report_contract(valid_contract(audience=audience, disclosure_layer=layer))["disclosure_layer"] == layer
        for layer in {"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT", "DETAILED_WORKPAPERS"} - set(permitted):
            with pytest.raises(ReportContractValidationError):
                normalize_report_contract(valid_contract(audience=audience, disclosure_layer=layer))

def test_public_reports_cannot_select_restricted_workpapers():
    with pytest.raises(ReportContractValidationError):
        normalize_report_contract(valid_contract(audience="PUBLIC", disclosure_layer="DETAILED_WORKPAPERS"))

def test_allocator_and_external_audiences_cannot_select_detailed_workpapers():
    for audience in ("ALLOCATOR", "AUTHORIZED_EXTERNAL"):
        with pytest.raises(ReportContractValidationError):
            normalize_report_contract(valid_contract(audience=audience, disclosure_layer="DETAILED_WORKPAPERS"))

def test_methodology_requires_versioned_identity_and_explicit_criteria():
    good = normalize_report_contract(valid_contract())
    assert good["methodology"]["methodology_version"] == "2.1"
    broken = valid_contract()
    broken["methodology"] = {**broken["methodology"], "criteria": []}
    with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)

def test_unknown_methodology_fields_are_rejected_not_silently_accepted():
    broken = valid_contract()
    broken["methodology"] = {**broken["methodology"], "calculated_trust_score": 99}
    with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)

def test_source_snapshot_requires_exact_not_moving_source_version():
    broken = valid_contract()
    broken["source_references"][0]["source_version"] = "latest"
    with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)

def test_iis_owned_references_require_exact_content_hash_and_supported_object_type():
    for ref in (
        {"source_domain": "IIS", "object_type": "FINDING_VERSION", "canonical_id": "f-1", "source_version": "2"},
        {"source_domain": "IIS", "object_type": "ARBITRARY_TABLE", "canonical_id": "f-1", "source_version": "2", "content_sha256": HASH},
    ):
        broken = valid_contract()
        broken["source_references"] = [ref]
        with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)

def test_versioned_iis_sources_require_a_positive_exact_version_number():
    for version in ("0", "-1", "2.5", "v2"):
        broken = valid_contract()
        broken["source_references"][0]["source_version"] = version
        with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)

def test_temporal_and_replay_objects_use_their_immutable_version_contract():
    for object_type in ("TEMPORAL_RECONSTRUCTION", "HISTORICAL_REPLAY"):
        ref = {"source_domain": "IIS", "object_type": object_type, "canonical_id": "temporal-0001",
               "source_version": "1", "content_sha256": HASH}
        assert normalize_report_contract(valid_contract(source_references=[ref]))["source_references"][0]["source_version"] == "1"
        ref["source_version"] = "2"
        with pytest.raises(ReportContractValidationError): normalize_report_contract(valid_contract(source_references=[ref]))

def test_case_and_scope_references_are_captured_automatically_not_caller_supplied():
    for object_type in ("INVESTIGATION_CASE", "SCOPE_VERSION"):
        ref = {"source_domain": "IIS", "object_type": object_type, "canonical_id": "scope-0001",
               "source_version": "1", "content_sha256": HASH}
        with pytest.raises(ReportContractValidationError): normalize_report_contract(valid_contract(source_references=[ref]))

def test_source_references_require_snapshot_or_content_hash_and_are_unique():
    broken = valid_contract()
    broken["source_references"][1].pop("source_snapshot_ref")
    with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)
    duplicate = valid_contract()
    duplicate["source_references"] = [duplicate["source_references"][0], duplicate["source_references"][0]]
    with pytest.raises(ReportContractValidationError): normalize_report_contract(duplicate)

def test_case_scope_and_idempotency_fields_are_mandatory():
    for field in ("scope_version_id", "scope_version_number", "idempotency_key"):
        broken = valid_contract(); broken.pop(field)
        with pytest.raises(ReportContractValidationError): normalize_report_contract(broken)

def test_review_and_approval_decisions_are_explicit_and_rationales_are_meaningful():
    review = normalize_report_review({"decision": "RECOMMEND_APPROVAL", "rationale": "The report evidence and method are adequately supported.", "idempotency_key": "review-key-0001"})
    approval = normalize_report_approval({"decision": "APPROVE", "rationale": "The report is accepted for internal case governance.", "idempotency_key": "approval-key-01"})
    assert review["decision"] == "RECOMMEND_APPROVAL" and approval["decision"] == "APPROVE"
    with pytest.raises(ReportContractValidationError): normalize_report_review({"decision": "APPROVE", "rationale": "too short", "idempotency_key": "review-key-0002"})

def test_contract_hash_is_independent_of_mapping_key_order():
    left = {"a": 1, "nested": {"z": 2, "b": 3}}
    right = {"nested": {"b": 3, "z": 2}, "a": 1}
    assert sha256_json(left) == sha256_json(right)
