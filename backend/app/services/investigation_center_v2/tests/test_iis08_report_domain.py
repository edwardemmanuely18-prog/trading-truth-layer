import pytest
from app.services.investigation_center_v2.domain.reporting import (
    ReportContractConflict, next_report_version_status,
    validate_report_reviewer_separation, validate_report_approver_separation,
    validate_current_approved_scope,
)

def test_report_status_transitions_are_explicit():
    assert next_report_version_status("DRAFT", "SUBMIT") == "SUBMITTED"
    assert next_report_version_status("SUBMITTED", "RECOMMEND_APPROVAL") == "REVIEW_RECOMMENDED"
    assert next_report_version_status("REVIEW_RECOMMENDED", "APPROVE") == "APPROVED"
    assert next_report_version_status("SUBMITTED", "RETURN_FOR_REVISION") == "RETURNED"
    assert next_report_version_status("REVIEW_RECOMMENDED", "DECLINE_APPROVAL") == "REJECTED"

def test_draft_cannot_be_approved_without_submission_and_review():
    with pytest.raises(ReportContractConflict): next_report_version_status("DRAFT", "APPROVE")

def test_reviewer_must_be_independent_of_author_submitter_and_case_initiator():
    for prohibited in ("author", "submitter", "initiator"):
        args = {"actor_id": prohibited, "author_id": "author", "submitter_id": "submitter", "initiator_id": "initiator"}
        with pytest.raises(ReportContractConflict): validate_report_reviewer_separation(**args)
    validate_report_reviewer_separation(actor_id="reviewer", author_id="author", submitter_id="submitter", initiator_id="initiator")

def test_approver_must_be_independent_of_author_submitter_reviewer_and_initiator():
    args = {"author_id": "author", "submitter_id": "submitter", "reviewer_id": "reviewer", "initiator_id": "initiator"}
    for actor in args.values():
        with pytest.raises(ReportContractConflict): validate_report_approver_separation(actor_id=actor, **args)
    validate_report_approver_separation(actor_id="approver", **args)

def test_report_contract_must_bind_to_exact_current_approved_scope_version():
    scope = {"status": "APPROVED", "scope_version_id": "scope-2", "version_number": 2}
    validate_current_approved_scope({"scope_version_id": "scope-2", "scope_version_number": 2}, scope)
    with pytest.raises(ReportContractConflict):
        validate_current_approved_scope({"scope_version_id": "scope-1", "scope_version_number": 1}, scope)
