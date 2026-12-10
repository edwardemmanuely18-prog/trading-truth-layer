from __future__ import annotations

import copy
from unittest.mock import patch

import pytest

from app.services.investigation_center_v2.contracts.finding_review import (
    FindingReviewContractError,
    normalize_approval_payload,
    normalize_review_payload,
)
from app.services.investigation_center_v2.domain.finding_review import (
    FindingReviewConflict,
    approval_target_status,
    require_approver_assignment,
    require_reviewer_assignment,
    review_target_status,
    validate_approver_separation,
    validate_reviewer_separation,
)
from app.services.investigation_center_v2.services.finding_review import (
    FindingReviewService,
    FindingReviewServiceConflict,
    FindingReviewServiceValidationError,
)


REVIEW_BASE = {
    "review_decision": "RECOMMEND",
    "rationale": "The record is sufficiently supported within the approved scope.",
    "reviewer_comments": ["The evidence lineage and limitations are adequately disclosed."],
    "challenge_references": [],
    "idempotency_key": "review-key-0001",
}
APPROVAL_BASE = {
    "decision": "APPROVE",
    "rationale": "The independent review recommendation is accepted for this exact version.",
    "idempotency_key": "decision-key-0001",
}


def test_normalize_recommendation_review():
    result = normalize_review_payload(REVIEW_BASE, record_type="FINDING")
    assert result["review_decision"] == "RECOMMEND"
    assert result["reviewer_comments"] == REVIEW_BASE["reviewer_comments"]
    assert result["challenge_references"] == []


def test_normalize_challenge_requires_exact_reference():
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE"}
    with pytest.raises(FindingReviewContractError, match="requires at least one exact"):
        normalize_review_payload(payload, record_type="FINDING")


def test_normalize_finding_challenge_reference_shape():
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
        {"reference_type": "EVIDENCE_RELATIONSHIP", "reference_id": "rel-001"}
    ]}
    result = normalize_review_payload(payload, record_type="FINDING")
    assert result["challenge_references"][0]["reference_id"] == "rel-001"


def test_finding_review_rejects_conclusion_reference_type():
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
        {"reference_type": "FINDING_VERSION", "reference_id": "f-001", "reference_version": 1}
    ]}
    with pytest.raises(FindingReviewContractError, match="Unsupported finding challenge"):
        normalize_review_payload(payload, record_type="FINDING")


def test_conclusion_challenge_requires_exact_finding_version():
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
        {"reference_type": "FINDING_VERSION", "reference_id": "f-001", "reference_version": 2}
    ]}
    result = normalize_review_payload(payload, record_type="CONCLUSION")
    assert result["challenge_references"][0]["reference_version"] == 2


def test_conclusion_challenge_rejects_missing_version():
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
        {"reference_type": "FINDING_VERSION", "reference_id": "f-001"}
    ]}
    with pytest.raises(FindingReviewContractError, match="missing or unsupported fields"):
        normalize_review_payload(payload, record_type="CONCLUSION")


def test_review_rationale_minimum_is_enforced():
    with pytest.raises(FindingReviewContractError, match="16 to 5000"):
        normalize_review_payload({**REVIEW_BASE, "rationale": "too short"}, record_type="FINDING")


def test_review_comments_are_bounded():
    with pytest.raises(FindingReviewContractError, match="at most 50"):
        normalize_review_payload({**REVIEW_BASE, "reviewer_comments": ["x"] * 51}, record_type="FINDING")


def test_review_rejects_unknown_fields():
    with pytest.raises(FindingReviewContractError, match="unsupported fields"):
        normalize_review_payload({**REVIEW_BASE, "approve": True}, record_type="FINDING")


def test_review_requires_idempotency_key():
    with pytest.raises(FindingReviewContractError):
        normalize_review_payload({**REVIEW_BASE, "idempotency_key": "short"}, record_type="FINDING")


def test_normalize_final_approval():
    result = normalize_approval_payload(APPROVAL_BASE)
    assert result["decision"] == "APPROVE"


def test_final_decision_rejects_reviewer_recommendation_as_decision_value():
    with pytest.raises(FindingReviewContractError, match="Unsupported approval decision"):
        normalize_approval_payload({**APPROVAL_BASE, "decision": "RECOMMEND"})


def test_review_only_accepts_under_review_state():
    assert review_target_status("UNDER_REVIEW", "RECOMMEND") == "UNDER_REVIEW"
    with pytest.raises(FindingReviewConflict, match="UNDER_REVIEW"):
        review_target_status("DRAFT", "RECOMMEND")


def test_challenge_returns_subject_to_draft_without_changing_outcome():
    assert review_target_status("UNDER_REVIEW", "CHALLENGE") == "DRAFT"
    assert review_target_status("UNDER_REVIEW", "RETURN_FOR_REVISION") == "DRAFT"


def test_approval_requires_latest_recommendation():
    review = {"review_decision": "RECOMMEND"}
    assert approval_target_status("UNDER_REVIEW", "APPROVE", review) == "APPROVED"
    with pytest.raises(FindingReviewConflict, match="latest independent review"):
        approval_target_status("UNDER_REVIEW", "APPROVE", {"review_decision": "CHALLENGE"})


def test_decline_or_return_does_not_invent_rejected_workflow_state():
    review = {"review_decision": "RECOMMEND"}
    assert approval_target_status("UNDER_REVIEW", "RETURN_FOR_REVISION", review) == "DRAFT"
    assert approval_target_status("UNDER_REVIEW", "DECLINE_APPROVAL", review) == "DRAFT"


def test_author_cannot_review_own_record():
    with pytest.raises(FindingReviewConflict, match="author, submitter or case initiator"):
        validate_reviewer_separation(actor_id="author", creator_id="author", submitter_id="submitter", initiator_id="initiator")


def test_submitter_cannot_review_own_submission():
    with pytest.raises(FindingReviewConflict, match="author, submitter or case initiator"):
        validate_reviewer_separation(actor_id="submitter", creator_id="author", submitter_id="submitter", initiator_id="initiator")


def test_initiator_cannot_review():
    with pytest.raises(FindingReviewConflict, match="author, submitter or case initiator"):
        validate_reviewer_separation(actor_id="initiator", creator_id="author", submitter_id="submitter", initiator_id="initiator")


def test_approver_must_differ_from_reviewer():
    with pytest.raises(FindingReviewConflict, match="reviewer"):
        validate_approver_separation(actor_id="reviewer", creator_id="author", submitter_id="submitter",
                                     initiator_id="initiator", reviewer_id="reviewer")


def test_approver_must_differ_from_author():
    with pytest.raises(FindingReviewConflict, match="author"):
        validate_approver_separation(actor_id="author", creator_id="author", submitter_id="submitter",
                                     initiator_id="initiator", reviewer_id="reviewer")


def test_reviewer_assignment_must_be_explicit():
    assert require_reviewer_assignment({"role": "REVIEWER", "assignment_id": "assignment-1"}) == "assignment-1"
    with pytest.raises(FindingReviewConflict, match="REVIEWER"):
        require_reviewer_assignment({"role": "INVESTIGATOR", "assignment_id": "assignment-1"})


def test_approver_assignment_must_be_explicit():
    assert require_approver_assignment({"role": "APPROVER", "assignment_id": "assignment-2"}) == "assignment-2"
    with pytest.raises(FindingReviewConflict, match="APPROVER"):
        require_approver_assignment({"role": "REVIEWER", "assignment_id": "assignment-1"})


def test_challenge_target_must_belong_to_exact_finding_version():
    record = {"evidence_relationships": [{"relationship_id": "rel-1"}]}
    FindingReviewService._validate_challenge_targets("FINDING", record, [
        {"reference_type": "EVIDENCE_RELATIONSHIP", "reference_id": "rel-1"}
    ])
    with pytest.raises(FindingReviewServiceValidationError, match="exact finding version"):
        FindingReviewService._validate_challenge_targets("FINDING", record, [
            {"reference_type": "EVIDENCE_RELATIONSHIP", "reference_id": "rel-other"}
        ])


def test_conclusion_challenge_target_must_be_exact_linked_finding_version():
    record = {"finding_references": [{"finding_id": "f-1", "finding_version": 3}]}
    FindingReviewService._validate_challenge_targets("CONCLUSION", record, [
        {"reference_type": "FINDING_VERSION", "reference_id": "f-1", "reference_version": 3}
    ])
    with pytest.raises(FindingReviewServiceValidationError, match="exact finding version"):
        FindingReviewService._validate_challenge_targets("CONCLUSION", record, [
            {"reference_type": "FINDING_VERSION", "reference_id": "f-1", "reference_version": 2}
        ])


class FakeDB:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class FakeAnalysisRepository:
    def get_case(self, workspace_id, investigation_id, for_update=False):
        return {"authority_status": "AUTHORIZED", "status": "ANALYSIS", "initiated_by_user_id": "initiator",
                "correlation_id": "corr-1"}

    def get_scope(self, case):
        return {"scope_version_id": "scope-1", "scope_version_number": 1}


class FakeReviewRepository:
    def __init__(self, record_type="FINDING"):
        self.record_type = record_type
        if record_type == "FINDING":
            self.record = {
                "finding_id": "finding-1", "finding_version": 1, "scope_version_id": "scope-1",
                "scope_version_number": 1, "workflow_status": "UNDER_REVIEW", "created_by_user_id": "author",
                "payload_hash": "a" * 64,
                "evidence_relationships": [{"relationship_id": "rel-1"}],
            }
        else:
            self.record = {
                "conclusion_id": "conclusion-1", "conclusion_version": 1, "scope_version_id": "scope-1",
                "scope_version_number": 1, "workflow_status": "UNDER_REVIEW", "created_by_user_id": "author",
                "payload_hash": "b" * 64,
                "finding_references": [{"finding_id": "finding-1", "finding_version": 1}],
            }
        self.reviews = []
        self.decisions = []
        self.review_keys = {}
        self.decision_keys = {}
        self.incompatible = False

    def get_record(self, workspace_id, investigation_id, record_type, record_id, version, for_update=False):
        return self.record

    def get_submission_actor(self, **kwargs):
        return "submitter"

    def lock_idempotency(self, **kwargs):
        return None

    def find_review_by_key(self, **kwargs):
        return self.review_keys.get(kwargs["key"])

    def insert_review(self, *, values, **kwargs):
        row = {
            "review_id": values["review_id"], "review_decision": values["decision"],
            "reviewer_user_id": values["actor_id"], "reviewer_assignment_id": values["assignment_id"],
            "record_payload_hash": values["record_payload_hash"], "payload_hash": values["payload_hash"],
            "reviewed_at": "2026-11-11T00:00:00Z",
        }
        self.reviews.append(row)
        self.review_keys[values["idempotency_key"]] = row

    def get_latest_review(self, **kwargs):
        return self.reviews[-1] if self.reviews else None

    def update_status(self, *, current_status, target_status, **kwargs):
        if self.record["workflow_status"] != current_status:
            return False
        self.record["workflow_status"] = target_status
        return True

    def find_decision_by_key(self, **kwargs):
        return self.decision_keys.get(kwargs["key"])

    def insert_decision(self, *, values, **kwargs):
        row = {"decision_id": values["decision_id"], "decision": values["decision"],
               "payload_hash": values["payload_hash"]}
        self.decisions.append(row)
        self.decision_keys[values["idempotency_key"]] = row

    def has_incompatible_reviewer_role(self, **kwargs):
        return self.incompatible

    def list_history(self, **kwargs):
        return {"reviews": copy.deepcopy(self.reviews), "decisions": copy.deepcopy(self.decisions)}


@pytest.fixture

def service_stack():
    db = FakeDB()
    record_type = "FINDING"
    repo = FakeReviewRepository(record_type)
    service = FindingReviewService(db, repository=repo, analysis_repository=FakeAnalysisRepository())

    def access(db, *, action, **kwargs):
        if action == "REVIEW_ANALYSIS":
            return {"role": "REVIEWER", "assignment_id": "reviewer-assignment"}
        if action == "APPROVE":
            return {"role": "APPROVER", "assignment_id": "approver-assignment"}
        return {"role": "OBSERVER", "assignment_id": "read-assignment"}

    with patch("app.services.investigation_center_v2.services.finding_review.require_case_access", side_effect=access), \
         patch("app.services.investigation_center_v2.services.finding_review.append_event", return_value={"event_id": "event-1"}):
        yield service, repo, db


def test_service_records_recommendation_without_approving(service_stack):
    service, repo, db = service_stack
    result = service.review_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=REVIEW_BASE, actor_id="reviewer", purpose="Independent finding review",
    )
    assert result["workflow_status"] == "UNDER_REVIEW"
    assert repo.record["workflow_status"] == "UNDER_REVIEW"
    assert len(repo.reviews) == 1 and not repo.decisions
    assert db.commits == 1 and db.rollbacks == 0


def test_service_final_approval_requires_separate_approver(service_stack):
    service, repo, db = service_stack
    service.review_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=REVIEW_BASE, actor_id="reviewer", purpose="Independent finding review",
    )
    result = service.decide_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=APPROVAL_BASE, actor_id="approver", purpose="Final finding approval review",
    )
    assert result["workflow_status"] == "APPROVED"
    assert repo.record["workflow_status"] == "APPROVED"
    assert repo.decisions[0]["decision"] == "APPROVE"
    assert db.commits == 2


def test_service_challenge_returns_version_to_draft(service_stack):
    service, repo, db = service_stack
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
        {"reference_type": "EVIDENCE_RELATIONSHIP", "reference_id": "rel-1"}
    ]}
    result = service.review_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=payload, actor_id="reviewer", purpose="Challenge finding evidence basis",
    )
    assert result["workflow_status"] == "DRAFT"
    assert repo.record["workflow_status"] == "DRAFT"
    assert len(repo.reviews) == 1


def test_service_review_idempotency_replay_after_challenge(service_stack):
    service, repo, db = service_stack
    payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
        {"reference_type": "EVIDENCE_RELATIONSHIP", "reference_id": "rel-1"}
    ]}
    first = service.review_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=payload, actor_id="reviewer", purpose="Challenge finding evidence basis",
    )
    second = service.review_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=payload, actor_id="reviewer", purpose="Challenge finding evidence basis",
    )
    assert first["review_id"] == second["review_id"]
    assert second["replayed"] is True
    assert len(repo.reviews) == 1


def test_service_approval_rejects_same_user_as_reviewer(service_stack):
    service, repo, db = service_stack
    service.review_finding(
        workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
        payload=REVIEW_BASE, actor_id="reviewer", purpose="Independent finding review",
    )
    with pytest.raises(FindingReviewServiceConflict, match="reviewer"):
        service.decide_finding(
            workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
            payload=APPROVAL_BASE, actor_id="reviewer", purpose="Final finding approval review",
        )
    assert repo.record["workflow_status"] == "UNDER_REVIEW"
    assert not repo.decisions


def test_service_rejects_reviewer_with_incompatible_case_role(service_stack):
    service, repo, db = service_stack
    repo.incompatible = True
    with pytest.raises(FindingReviewServiceConflict, match="operational or approver assignment"):
        service.review_finding(
            workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
            payload=REVIEW_BASE, actor_id="reviewer", purpose="Independent finding review",
        )
    assert not repo.reviews


def test_service_conclusion_review_uses_exact_linked_finding_version():
    db = FakeDB()
    repo = FakeReviewRepository("CONCLUSION")
    service = FindingReviewService(db, repository=repo, analysis_repository=FakeAnalysisRepository())
    def access(db, *, action, **kwargs):
        return {"role": "REVIEWER" if action == "REVIEW_ANALYSIS" else "APPROVER",
                "assignment_id": "reviewer-assignment" if action == "REVIEW_ANALYSIS" else "approver-assignment"}
    with patch("app.services.investigation_center_v2.services.finding_review.require_case_access", side_effect=access), \
         patch("app.services.investigation_center_v2.services.finding_review.append_event", return_value={"event_id": "event-c"}):
        payload = {**REVIEW_BASE, "review_decision": "CHALLENGE", "challenge_references": [
            {"reference_type": "FINDING_VERSION", "reference_id": "finding-1", "reference_version": 1}
        ]}
        result = service.review_conclusion(
            workspace_id=7, investigation_id="case-1", record_id="conclusion-1", version=1,
            payload=payload, actor_id="reviewer", purpose="Challenge conclusion evidence basis",
        )
    assert result["workflow_status"] == "DRAFT"
    assert repo.record["workflow_status"] == "DRAFT"


def test_service_rollback_if_event_append_fails(service_stack):
    service, repo, db = service_stack
    with patch("app.services.investigation_center_v2.services.finding_review.append_event", side_effect=RuntimeError("ledger unavailable")):
        with pytest.raises(RuntimeError, match="ledger unavailable"):
            service.review_finding(
                workspace_id=7, investigation_id="case-1", record_id="finding-1", version=1,
                payload=REVIEW_BASE, actor_id="reviewer", purpose="Independent finding review",
            )
    assert db.rollbacks == 1


def test_history_read_uses_case_read_authorization_available_to_approvers(service_stack):
    service, repo, db = service_stack
    with patch("app.services.investigation_center_v2.services.finding_review.require_case_access",
               return_value={"role": "APPROVER", "assignment_id": "approver-assignment"}) as access:
        result = service.get_finding_review_history(
            workspace_id=7, investigation_id="case-1", finding_id="finding-1", finding_version=1,
            actor_id="approver", purpose="Read finding review history",
        )
    assert result == {"reviews": [], "decisions": []}
    assert access.call_args.kwargs["action"] == "READ"
