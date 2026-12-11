from __future__ import annotations

import pytest

from app.services.investigation_center_v2.domain.action_completion import (
    ActionCompletionConflict,
    require_independent_validator,
    require_resolution_basis,
    validate_completion_submission,
    validation_state_for_decision,
)


@pytest.mark.parametrize("status", ["EVIDENCE_PENDING", "VALIDATION_REJECTED"])
def test_evidence_submission_only_after_owner_reported_completion(status):
    validate_completion_submission({
        "current_status": "COMPLETED",
        "completion_validation_status": status,
        "issue_resolution_status": "UNRESOLVED",
    })


@pytest.mark.parametrize(("action_status", "validation_status"), [
    ("IN_PROGRESS", "EVIDENCE_PENDING"),
    ("COMPLETED", "NOT_STARTED"),
    ("COMPLETED", "AWAITING_VALIDATION"),
    ("COMPLETED", "VALIDATED"),
])
def test_evidence_submission_rejects_wrong_action_or_validation_state(action_status, validation_status):
    with pytest.raises(ActionCompletionConflict):
        validate_completion_submission({
            "current_status": action_status,
            "completion_validation_status": validation_status,
            "issue_resolution_status": "UNRESOLVED",
        })


def test_resolved_action_cannot_accept_new_completion_evidence():
    with pytest.raises(ActionCompletionConflict, match="resolved"):
        validate_completion_submission({
            "current_status": "COMPLETED",
            "completion_validation_status": "EVIDENCE_PENDING",
            "issue_resolution_status": "RESOLVED",
        })


@pytest.mark.parametrize(("actor", "excluded"), [
    ("initiator", {"case_initiator_id": "initiator"}),
    ("creator", {"action_creator_id": "creator"}),
    ("owner", {"action_owner_id": "owner"}),
    ("submitter", {"evidence_submitter_id": "submitter"}),
])
def test_validator_must_be_independent(actor, excluded):
    base = {
        "case_initiator_id": "case-manager",
        "action_creator_id": "action-creator",
        "action_owner_id": "action-owner",
        "evidence_submitter_id": "evidence-submitter",
    }
    base.update(excluded)
    with pytest.raises(ActionCompletionConflict, match="independent"):
        require_independent_validator(validator_id=actor, **base)


def test_independent_validator_is_accepted():
    require_independent_validator(
        validator_id="independent-reviewer", case_initiator_id="initiator",
        action_creator_id="creator", action_owner_id="owner",
        evidence_submitter_id="submitter",
    )


@pytest.mark.parametrize(("decision", "expected"), [("ACCEPT", "VALIDATED"), ("REJECT", "VALIDATION_REJECTED")])
def test_validation_decision_maps_to_separate_validation_state(decision, expected):
    assert validation_state_for_decision(decision) == expected


def test_resolution_requires_exact_validated_completed_action():
    require_resolution_basis(
        resolution_status="RESOLVED", completion_validation_status="VALIDATED",
        current_action_status="COMPLETED",
    )
    with pytest.raises(ActionCompletionConflict, match="validation"):
        require_resolution_basis(
            resolution_status="RESOLVED", completion_validation_status="AWAITING_VALIDATION",
            current_action_status="COMPLETED",
        )
    with pytest.raises(ActionCompletionConflict, match="COMPLETED"):
        require_resolution_basis(
            resolution_status="RESOLVED", completion_validation_status="VALIDATED",
            current_action_status="IN_PROGRESS",
        )


@pytest.mark.parametrize("action_status", ["REJECTED", "REFERRED", "CANCELLED", "COMPLETED"])
def test_not_applicable_is_limited_to_terminal_or_completed_actions(action_status):
    require_resolution_basis(
        resolution_status="NOT_APPLICABLE", completion_validation_status="NOT_STARTED",
        current_action_status=action_status,
    )


def test_not_applicable_rejected_for_open_action():
    with pytest.raises(ActionCompletionConflict, match="NOT_APPLICABLE"):
        require_resolution_basis(
            resolution_status="NOT_APPLICABLE", completion_validation_status="NOT_STARTED",
            current_action_status="IN_PROGRESS",
        )
