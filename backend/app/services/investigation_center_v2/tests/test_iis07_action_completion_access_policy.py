from __future__ import annotations

import pytest

from pathlib import Path
from app.services.investigation_center_v2.policies.access_policy import assignment_allows
from app.services.investigation_center_v2.services.action_completion_evidence import (
    ActionCompletionEvidenceService,
    ActionCompletionServiceConflict,
)
from app.services.investigation_center_v2.contracts.analysis import sha256_json


SUBJECT = {"type": "ACCOUNT", "id": "account-123"}
CASE = {
    "subject_reference_json": SUBJECT,
    "claim_id": None,
    "version_number": None,
    "case_classification": "CONFIDENTIAL",
}
BOUNDARY = {"subject_reference": SUBJECT, "claim_id": None, "claim_version": None}


def assignment(role: str, action_ceiling: str) -> dict:
    return {
        "role": role,
        "actions_json": [action_ceiling],
        "clearance_level": "CONFIDENTIAL",
        "access_boundary_json": BOUNDARY,
    }


def test_case_managers_and_investigators_can_submit_as_the_designated_owner():
    for role in ("CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"):
        assert assignment_allows(assignment(role, "UPDATE"), CASE, "SUBMIT_ACTION_EVIDENCE")


def test_reviewer_with_review_ceiling_can_validate_completion_and_assess_resolution():
    reviewer = assignment("REVIEWER", "REVIEW")
    assert assignment_allows(reviewer, CASE, "VALIDATE_ACTION_COMPLETION")
    assert assignment_allows(reviewer, CASE, "ASSESS_ISSUE_RESOLUTION")


def test_operational_roles_cannot_validate_or_assess_issue_resolution():
    for role in ("CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR"):
        assert not assignment_allows(assignment(role, "UPDATE"), CASE, "VALIDATE_ACTION_COMPLETION")
        assert not assignment_allows(assignment(role, "UPDATE"), CASE, "ASSESS_ISSUE_RESOLUTION")


def test_reviewer_cannot_submit_owner_completion_evidence():
    assert not assignment_allows(assignment("REVIEWER", "REVIEW"), CASE, "SUBMIT_ACTION_EVIDENCE")


def test_specialist_actions_require_the_correct_assignment_ceiling():
    assert not assignment_allows(assignment("REVIEWER", "UPDATE"), CASE, "VALIDATE_ACTION_COMPLETION")
    assert not assignment_allows(assignment("CASE_MANAGER", "REVIEW"), CASE, "SUBMIT_ACTION_EVIDENCE")


def test_resolution_assessment_workspace_capability_is_reserved_for_independent_reviewers():
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/authorization_v2/policies.py").read_text(encoding="utf-8")
    reviewer_start = source.index("V2_ROLE_INDEPENDENT_REVIEWER: frozenset(")
    reviewer_end = source.index("V2_ROLE_OBSERVER: frozenset(", reviewer_start)
    claim_start = source.index("V2_ROLE_CLAIM_OPERATIONS_OFFICER: frozenset(")
    claim_end = source.index("V2_ROLE_VERIFICATION_OFFICER: frozenset(", claim_start)
    assert "INVESTIGATION_ACTION_RESOLUTION_ASSESS" in source[reviewer_start:reviewer_end]
    assert "INVESTIGATION_ACTION_RESOLUTION_ASSESS" not in source[claim_start:claim_end]


class _Repo:
    def __init__(self):
        self.calls = []

    def lock_action(self, **kwargs):
        self.calls.append(("lock", kwargs))

    def find_submission_by_idempotency(self, **kwargs):
        self.calls.append(("replay", kwargs))
        return None


class _ActionRepo:
    def get_action(self, **kwargs):
        return {
            "current_status": "COMPLETED",
            "completion_validation_status": "EVIDENCE_PENDING",
            "action_plan": {
                "responsible_party": {"party_type": "INTERNAL_USER", "party_id": "owner-1"},
                "owner_assignment_id": "assignment-owner-1",
            },
        }


class _DB:
    pass


def test_completion_evidence_submission_rejects_non_owner_before_registry_resolution():
    repo = _Repo()
    service = ActionCompletionEvidenceService(
        _DB(), repository=repo, action_repository=_ActionRepo(),
        analysis_repository=object(), registry_adapter=object(),
    )
    service._context = lambda **kwargs: (
        {"initiated_by_user_id": "initiator-1"},
        {"scope_version_id": "scope-1", "scope_version_number": 1},
        {"assignment_id": "assignment-owner-1"},
    )
    service._assert_scope = lambda action, scope: None
    service._resolve_registry_links = lambda **kwargs: (_ for _ in ()).throw(
        AssertionError("Registry lookup must not occur for a non-owner")
    )
    payload = {
        "evidence_link_ids": ["evidence-link-1"],
        "submission_rationale": "The designated action owner has completed all acceptance criteria.",
        "idempotency_key": "owner-guard-test-0001",
    }
    with pytest.raises(ActionCompletionServiceConflict, match="designated internal action owner"):
        service.submit_completion_evidence(
            workspace_id=1, investigation_id="case-1", action_id="action-1",
            payload=payload, actor_id="not-owner", purpose="Attempted completion evidence submission",
        )
    assert [name for name, _ in repo.calls] == ["lock", "replay"]
