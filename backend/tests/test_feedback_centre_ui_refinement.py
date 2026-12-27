from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.feedback_centre_v1.service import _decode_cursor, _encode_cursor

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SERVICE_PATH = BACKEND_ROOT / "app/services/feedback_centre_v1/service.py"
ROUTE_PATH = BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py"
SCHEMA_PATH = BACKEND_ROOT / "app/schemas/feedback_centre_v1.py"


def test_customer_list_cursor_round_trips_for_created_and_updated_sort_orders():
    created_at = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
    updated_at = datetime(2026, 12, 27, 11, 0, tzinfo=timezone.utc)
    feedback_id = uuid4()
    item = SimpleNamespace(
        created_at=created_at,
        updated_at=updated_at,
        feedback_id=feedback_id,
    )

    created_cursor = _encode_cursor(item, sort_by="created_at")
    updated_cursor = _encode_cursor(item, sort_by="updated_at")

    assert _decode_cursor(created_cursor, sort_by="created_at") == (created_at, feedback_id)
    assert _decode_cursor(updated_cursor, sort_by="updated_at") == (updated_at, feedback_id)
    with pytest.raises(ValueError, match="FEEDBACK_CURSOR_INVALID"):
        _decode_cursor(updated_cursor, sort_by="created_at")
    with pytest.raises(ValueError, match="FEEDBACK_CURSOR_INVALID"):
        _decode_cursor(created_cursor, sort_by="updated_at")


def test_customer_register_service_keeps_filter_count_and_cursor_ordering_stable():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    list_body = service.split("def list_customer_feedback(", 1)[1].split(
        "def get_customer_feedback_item(", 1
    )[0]
    assert "FeedbackItemV1.workspace_id == workspace_id" in list_body
    assert "FeedbackItemV1.submitter_user_id == user_id" in list_body
    assert "FeedbackItemV1.workflow_status == status_filter" in list_body
    assert "FeedbackItemV1.feedback_type_code == type_filter" in list_body
    assert "FeedbackItemV1.product_area_code == area_filter" in list_body
    assert "FeedbackItemV1.title.icontains(search_term, autoescape=True)" in list_body
    assert "FeedbackItemV1.public_reference.icontains(search_term, autoescape=True)" in list_body
    assert "sort_by not in {\"created_at\", \"updated_at\"}" in list_body
    assert list_body.index("total_count = int(query.order_by(None).count())") < list_body.index(
        "decoded = _decode_cursor(cursor, sort_by=sort_by)"
    )
    assert "sort_column.desc(), FeedbackItemV1.feedback_id.desc()" in list_body
    assert '"total_count": total_count' in list_body
    assert "_encode_cursor(rows[-1], sort_by=sort_by)" in list_body


def test_customer_overview_counts_only_the_authenticated_workspace_submitter():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    overview = service.split("def get_customer_feedback_overview(", 1)[1].split(
        "def _decode_cursor(", 1
    )[0]
    assert "FeedbackItemV1.workspace_id == workspace_id" in overview
    assert "FeedbackItemV1.submitter_user_id == user_id" in overview
    assert '"total_submissions": total' in overview
    assert '"received": received' in overview
    assert '"action_tracking": action_tracking' in overview
    assert '"awaiting_customer": status_counts.get("AWAITING_SUBMITTER", 0)' in overview
    assert '"resolved": status_counts.get("RESOLVED", 0)' in overview
    assert '"closed": status_counts.get("CLOSED", 0) + status_counts.get("DUPLICATE", 0)' in overview


def test_customer_overview_route_uses_workspace_membership_and_customer_response_contract():
    routes = ROUTE_PATH.read_text(encoding="utf-8")
    route = routes.split('"/workspaces/{workspace_id}/feedback/v1/overview"', 1)[1].split(
        '"/workspaces/{workspace_id}/feedback/v1/items"', 1
    )[0]
    assert "Depends(require_v2_workspace_access)" in route
    assert "_require_matching_workspace(workspace_id, access)" in route
    assert "workspace_id=access.workspace_id" in route
    assert "user_id=access.user_id" in route
    assert "response_model=FeedbackOverviewResponse" in routes
    schemas = SCHEMA_PATH.read_text(encoding="utf-8")
    assert "class FeedbackOverviewResponse(BaseModel)" in schemas
    assert "total_count: int = 0" in schemas
