import pytest

from app.services.feedback_centre_v1.operations_contracts import (
    customer_status_for_workflow,
    validate_feedback_target_uri,
    validate_feedback_workflow_transition,
)


def test_fc_p04_workflow_transitions_are_explicit_and_conservative():
    validate_feedback_workflow_transition("RECEIVED", "TRIAGE")
    validate_feedback_workflow_transition("RESOLVED", "UNDER_REVIEW")
    validate_feedback_workflow_transition("DUPLICATE", "CLOSED")
    with pytest.raises(ValueError, match="FEEDBACK_WORKFLOW_TRANSITION_NOT_ALLOWED"):
        validate_feedback_workflow_transition("CLOSED", "TRIAGE")
    with pytest.raises(ValueError, match="FEEDBACK_WORKFLOW_TRANSITION_NOT_ALLOWED"):
        validate_feedback_workflow_transition("RECEIVED", "CLOSED")
    assert customer_status_for_workflow("INVESTIGATION")[0] == "Investigating"


def test_fc_p04_engineering_links_reject_unsafe_uri_schemes_and_credentials():
    assert validate_feedback_target_uri("https://git.example.test/pull/42") == "https://git.example.test/pull/42"
    assert validate_feedback_target_uri(None) is None
    with pytest.raises(ValueError, match="FEEDBACK_LINK_URI_MUST_BE_HTTPS_WITHOUT_CREDENTIALS"):
        validate_feedback_target_uri("http://git.example.test/pull/42")
    with pytest.raises(ValueError, match="FEEDBACK_LINK_URI_MUST_BE_HTTPS_WITHOUT_CREDENTIALS"):
        validate_feedback_target_uri("https://user:secret@git.example.test/pull/42")


def test_assignment_request_requires_exactly_one_target_and_expected_version():
    from app.schemas.feedback_centre_v1 import FeedbackAssignmentRequest

    with pytest.raises(ValueError):
        FeedbackAssignmentRequest(
            expected_row_version=1,
            assigned_team_code="product",
            assigned_user_id=11,
            assignment_reason="Reason is long enough.",
        )
    with pytest.raises(ValueError):
        FeedbackAssignmentRequest(
            expected_row_version=1,
            assignment_reason="Reason is long enough.",
        )


def test_decision_visibility_requires_customer_rationale():
    from app.schemas.feedback_centre_v1 import FeedbackDecisionCreate

    with pytest.raises(ValueError):
        FeedbackDecisionCreate(
            expected_row_version=1,
            decision_code="PLANNED",
            internal_rationale="The work is planned.",
            customer_visibility="SUMMARY_ONLY",
        )
    hidden = FeedbackDecisionCreate(
        expected_row_version=1,
        decision_code="PLANNED",
        internal_rationale="The work is planned.",
        customer_visibility="HIDDEN",
    )
    assert hidden.customer_rationale is None
