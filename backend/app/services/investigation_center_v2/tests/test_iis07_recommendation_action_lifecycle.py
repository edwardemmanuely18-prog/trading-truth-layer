from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.investigation_center_v2.domain.recommendation_actions import (
    ActionLifecycleConflict,
    ensure_deferred_period_elapsed,
    require_recommendation_revision,
    require_recommendation_submission,
    response_action_status,
    validate_action_transition,
    validate_milestone_updates,
    validate_scope_binding,
)


@pytest.mark.parametrize(("decision", "expected"), [
    ("ACCEPT", "OUTSTANDING"), ("MODIFY", "OUTSTANDING"), ("REJECT", "REJECTED"),
    ("DEFER", "DEFERRED"), ("REFER", "REFERRED"),
])
def test_management_disposition_maps_to_separate_action_state(decision, expected):
    assert response_action_status(decision) == expected


def test_only_draft_recommendation_can_be_submitted():
    assert require_recommendation_submission("DRAFT") == "SUBMITTED"
    with pytest.raises(ActionLifecycleConflict, match="DRAFT"):
        require_recommendation_submission("RESPONDED")


def test_recommendation_revision_must_be_sequential_and_unanswered():
    require_recommendation_revision(current_version=1, next_version=2, current_status="SUBMITTED",
                                    has_management_response=False, has_action=False)
    with pytest.raises(ActionLifecycleConflict, match="advance exactly one"):
        require_recommendation_revision(current_version=1, next_version=3, current_status="SUBMITTED",
                                        has_management_response=False, has_action=False)
    with pytest.raises(ActionLifecycleConflict, match="management response or action"):
        require_recommendation_revision(current_version=1, next_version=2, current_status="SUBMITTED",
                                        has_management_response=True, has_action=False)


@pytest.mark.parametrize(("current", "target"), [
    ("OUTSTANDING", "IN_PROGRESS"), ("OUTSTANDING", "OVERDUE"),
    ("IN_PROGRESS", "DISPUTED"), ("DISPUTED", "ESCALATED"),
    ("DEFERRED", "CANCELLED"), ("REFERRED", "OUTSTANDING"),
])
def test_permitted_action_transitions(current, target):
    validate_action_transition(current, target)


@pytest.mark.parametrize(("current", "target"), [
    ("REJECTED", "OUTSTANDING"), ("COMPLETED", "IN_PROGRESS"),
    ("CANCELLED", "OUTSTANDING"), ("DEFERRED", "IN_PROGRESS"),
])
def test_terminal_or_invalid_action_transitions_are_rejected(current, target):
    with pytest.raises(ActionLifecycleConflict):
        validate_action_transition(current, target)


def test_scope_binding_rejects_action_mutation_after_scope_amendment():
    with pytest.raises(ActionLifecycleConflict, match="older approved scope"):
        validate_scope_binding({"scope_version_id": "scope-1", "scope_version_number": 1},
                               {"scope_version_id": "scope-2", "scope_version_number": 2})


def test_scope_binding_accepts_exact_scope_identity_and_version():
    validate_scope_binding({"scope_version_id": "scope-2", "scope_version_number": 2},
                           {"scope_version_id": "scope-2", "scope_version_number": 2})


def test_milestone_progress_is_projected_without_mutating_plan_snapshot():
    plan = {"milestones": [{"milestone_code": "ASSESS", "status": "NOT_STARTED"}]}
    projection = validate_milestone_updates(plan, [{
        "milestone_code": "ASSESS", "status": "IN_PROGRESS", "progress_note": "Assessment activity is underway."
    }])
    assert projection[0]["status"] == "IN_PROGRESS"
    assert plan["milestones"][0]["status"] == "NOT_STARTED"


def test_milestone_cannot_be_reported_complete_before_started():
    with pytest.raises(ActionLifecycleConflict, match="transition"):
        validate_milestone_updates({"milestones": [{"milestone_code": "ASSESS", "status": "NOT_STARTED"}]}, [{
            "milestone_code": "ASSESS", "status": "REPORTED_COMPLETE", "progress_note": "Reported complete by owner."
        }])


def test_milestone_rejects_unknown_code():
    with pytest.raises(ActionLifecycleConflict, match="does not belong"):
        validate_milestone_updates({"milestones": []}, [{
            "milestone_code": "UNKNOWN", "status": "IN_PROGRESS", "progress_note": "A milestone update was recorded."
        }])


def test_deferred_action_cannot_reactivate_before_due_timestamp():
    later = datetime.now(timezone.utc) + timedelta(days=2)
    with pytest.raises(ActionLifecycleConflict, match="before its deferral date"):
        ensure_deferred_period_elapsed(later.isoformat())


def test_deferred_action_can_reactivate_after_deferral_period():
    earlier = datetime.now(timezone.utc) - timedelta(days=1)
    ensure_deferred_period_elapsed(earlier.isoformat())


def test_missing_deferral_date_is_rejected():
    with pytest.raises(ActionLifecycleConflict, match="no deferred_until"):
        ensure_deferred_period_elapsed(None)


def test_naive_deferral_timestamp_is_rejected():
    with pytest.raises(ActionLifecycleConflict, match="timezone"):
        ensure_deferred_period_elapsed("2026-12-01T12:00:00")
