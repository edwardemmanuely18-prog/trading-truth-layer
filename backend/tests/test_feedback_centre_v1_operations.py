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


def test_fc_p04_route_inventory_counts_and_capabilities_are_source_controlled():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    inventory = json.loads(
        (root / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    routes = [
        row for row in inventory["routes"]
        if row.get("module") == "app.api.routes.feedback_centre_v1"
    ]
    assert len(routes) == 19
    assert inventory["router_registration_count"] == 65
    assert inventory["route_registration_count"] == 746
    assert inventory["unique_method_path_count"] == 742

    expected = {
        "read_platform_feedback_item": "feedback.triage|feedback.assign|feedback.investigate|feedback.decide|feedback.respond",
        "assign_platform_feedback": "feedback.assign",
        "update_platform_feedback_status": "feedback.triage",
        "add_platform_feedback_internal_note": "feedback.investigate",
        "send_platform_feedback_response": "feedback.respond",
        "decide_platform_feedback": "feedback.decide",
        "add_platform_feedback_link": "feedback.investigate",
    }
    for endpoint, grant in expected.items():
        row = next(item for item in routes if item["endpoint"] == endpoint)
        assert row["authorization_scope"] == "platform_feedback_grant:" + grant
        assert row["coverage_status"] == "auth_route_contract_review_required"
