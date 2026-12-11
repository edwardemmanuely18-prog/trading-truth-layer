from datetime import datetime, timezone

import pytest

from app.services.investigation_center_v2.contracts.evidence import (
    EvidenceValidationError,
    normalize_evidence_link,
    normalize_evidence_requirement,
    normalize_preservation,
)


def _approved_scope():
    return {
        "included_subjects": [{"type": "FUND", "id": "fund-001"}],
        "jurisdictions": ["TZ", "GB"],
        "time_window": {
            "start_at": "2026-01-01T00:00:00Z",
            "end_at": "2026-12-31T23:59:59Z",
        },
    }


def _requirement_payload():
    return {
        "requirement_code": "BROKER-STATEMENT",
        "title": "Broker statement for the investigated period",
        "purpose": "Establish the broker-reported holdings and activity for the relevant period.",
        "evidence_family": "FINANCIAL",
        "record_types": ["BANK_STATEMENT", "CUSTODY_HOLDING"],
        "required_fields": ["account_id", "period_start", "period_end"],
        "scope": {
            "included_subjects": [{"type": "FUND", "id": "fund-001"}],
            "jurisdictions": ["TZ"],
            "time_window": {
                "start_at": "2026-02-01T00:00:00Z",
                "end_at": "2026-10-31T23:59:59Z",
            },
        },
        "question_id": "question-001",
        "minimum_coverage_ratio": 0.95,
        "minimum_independent_sources": 2,
        "independence_expectation": "Independent provider and administrator records",
        "limitations": ["Publication delay may affect the final reporting day"],
        "next_action": "Request missing month-end confirmation",
        "idempotency_key": "evidence-req-key-001",
    }


def test_evidence_requirement_is_bound_to_approved_subject_jurisdiction_and_time():
    result = normalize_evidence_requirement(_requirement_payload(), _approved_scope())
    assert result["scope"]["included_subjects"] == [{"type": "FUND", "id": "fund-001"}]
    assert result["scope"]["jurisdictions"] == ["TZ"]
    assert result["minimum_independent_sources"] == 2


def test_evidence_requirement_rejects_subject_outside_authorized_mandate():
    payload = _requirement_payload()
    payload["scope"]["included_subjects"] = [{"type": "FUND", "id": "other-fund"}]
    with pytest.raises(EvidenceValidationError, match="exceeds"):
        normalize_evidence_requirement(payload, _approved_scope())


def test_evidence_requirement_rejects_jurisdiction_and_time_expansion():
    payload = _requirement_payload()
    payload["scope"]["jurisdictions"] = ["TZ", "US"]
    with pytest.raises(EvidenceValidationError, match="jurisdiction"):
        normalize_evidence_requirement(payload, _approved_scope())
    payload = _requirement_payload()
    payload["scope"]["time_window"]["start_at"] = "2025-12-31T23:59:59Z"
    with pytest.raises(EvidenceValidationError, match="exceeds"):
        normalize_evidence_requirement(payload, _approved_scope())


def test_evidence_requirement_requires_planning_or_canonical_claim_anchor():
    payload = _requirement_payload()
    payload.pop("question_id")
    with pytest.raises(EvidenceValidationError, match="link to a question"):
        normalize_evidence_requirement(payload, _approved_scope())


def test_evidence_link_requires_rationale_and_valid_independence_basis():
    payload = {
        "canonical_evidence_id": "canonical-evidence-001",
        "relationship_type": "SUPPORTS",
        "target_type": "QUESTION",
        "target_id": "question-001",
        "independence_status": "INDEPENDENT",
        "independence_basis": "Provider source is independently operated and separately maintained.",
        "relevance_rationale": "This record directly addresses the reporting discrepancy under review.",
    }
    assert normalize_evidence_link(payload)["relationship_type"] == "SUPPORTS"
    payload["independence_basis"] = "short"
    with pytest.raises(EvidenceValidationError, match="independence"):
        normalize_evidence_link(payload)


def test_preservation_requires_timezone_aware_transfer_and_valid_integrity_status():
    base = {
        "action_type": "CUSTODY_TRANSFER",
        "reason": "Transfer the registered evidence copy to the approved secure custodian.",
        "handling_instruction": "Keep the source object sealed and preserve the transfer receipt.",
        "transfer_from": "Evidence Officer",
        "transfer_to": "Secure Custodian",
        "transfer_occurred_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
        "idempotency_key": "preservation-key-001",
    }
    assert normalize_preservation(base)["transfer_to"] == "Secure Custodian"
    base["transfer_occurred_at"] = "2026-05-01T10:00:00"
    with pytest.raises(EvidenceValidationError, match="timezone"):
        normalize_preservation(base)
    base["transfer_occurred_at"] = "2026-05-01T10:00:00Z"
    base["integrity_status"] = "MAGIC"
    with pytest.raises(EvidenceValidationError, match="integrity_status"):
        normalize_preservation(base)


def test_requirement_code_is_generated_deterministically_when_omitted():
    approved_scope = {
        "included_subjects": [{"type": "FUND", "id": "fund-001"}],
        "jurisdictions": ["ZZ"],
        "time_window": {
            "start_at": "2026-01-01T00:00:00+00:00",
            "end_at": "2027-01-01T00:00:00+00:00",
        },
    }
    payload = {
        "title": "Institutional account statements",
        "purpose": "Establish account activity during the approved investigation period.",
        "evidence_family": "ACCOUNT_ACTIVITY",
        "record_types": ["STATEMENT"],
        "required_fields": ["period", "currency"],
        "scope": approved_scope,
        "question_id": "iis-question:question-001",
        "idempotency_key": "evidence-requirement-test-001",
    }
    result = normalize_evidence_requirement(payload, approved_scope)
    retry_result = normalize_evidence_requirement(payload, approved_scope)
    different_key_result = normalize_evidence_requirement(
        {**payload, "idempotency_key": "evidence-requirement-test-002"}, approved_scope,
    )
    assert result["requirement_code"].startswith("ER-")
    assert len(result["requirement_code"]) == 23
    assert result["requirement_code"].isupper()
    assert retry_result["requirement_code"] == result["requirement_code"]
    assert different_key_result["requirement_code"] != result["requirement_code"]
