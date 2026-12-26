from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.feedback_centre_v1.customer_projection import _customer_item, _customer_timeline_event


def _item(workflow_status: str):
    return SimpleNamespace(
        feedback_id=uuid4(),
        workspace_id=7,
        public_reference="TTL-FB-2026-000001",
        feedback_type_code="bug_report",
        sentiment_code="unspecified",
        form_version="1.0",
        form_answers_json={},
        product_area_code="dashboard",
        title="Sample feedback",
        description="A customer-visible description.",
        expected_outcome="Expected",
        actual_outcome="Observed",
        reproduction_steps="Step one",
        frequency_code="once",
        user_impact=None,
        visibility="PRIVATE",
        customer_status_label="Received",
        customer_status_summary=None,
        decision_visibility="HIDDEN",
        customer_decision_code=None,
        customer_decision_rationale=None,
        created_at=None,
        updated_at=None,
        row_version=1,
        workflow_status=workflow_status,
    )


@pytest.mark.parametrize(
    ("workflow_status", "expected_allowed"),
    [
        ("NEW", True),
        ("UNDER_REVIEW", True),
        ("RESOLVED", False),
        ("CLOSED", False),
    ],
)
def test_customer_projection_exposes_reply_permission_without_internal_status(
    workflow_status: str,
    expected_allowed: bool,
):
    response = _customer_item(_item(workflow_status))

    assert response["customer_reply_allowed"] is expected_allowed
    assert response["customer_status_label"] == "Received"
    assert "workflow_status" not in response
    assert "internal_severity" not in response
    assert "internal_priority" not in response

def test_customer_projection_exposes_only_allowlisted_customer_timeline_events():
    visible = SimpleNamespace(
        visibility_class="CUSTOMER_VISIBLE",
        event_code="WITHDRAWAL_REQUESTED",
        event_id=uuid4(),
        occurred_at=None,
        from_status="UNDER_REVIEW",
        to_status="UNDER_REVIEW",
        actor_user_id=123,
        safe_metadata_json={"source": "CUSTOMER_REQUEST"},
    )
    internal = SimpleNamespace(
        visibility_class="INTERNAL_ONLY",
        event_code="ASSIGNED",
        event_id=uuid4(),
        occurred_at=None,
        from_status="TRIAGE",
        to_status="UNDER_REVIEW",
        actor_user_id=456,
        safe_metadata_json={},
    )
    unexpected = SimpleNamespace(
        visibility_class="CUSTOMER_VISIBLE",
        event_code="STAFF_NOTE",
        event_id=uuid4(),
        occurred_at=None,
        from_status=None,
        to_status=None,
        actor_user_id=None,
        safe_metadata_json={},
    )

    projected = _customer_timeline_event(visible)
    assert projected == {
        "event_id": visible.event_id,
        "event_code": "WITHDRAWAL_REQUESTED",
        "occurred_at": None,
    }
    assert _customer_timeline_event(internal) is None
    assert _customer_timeline_event(unexpected) is None
