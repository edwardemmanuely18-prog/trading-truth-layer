from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.feedback_centre_v1 import (
    FeedbackOperationsAssignmentCreate,
    FeedbackOperationsCustomerResponseCreate,
    FeedbackOperationsDecisionCreate,
    FeedbackOperationsInternalNoteCreate,
    FeedbackOperationsTransitionCreate,
    FeedbackOperationsTriageUpdate,
)
from app.services.feedback_centre_v1.service import _FEEDBACK_ALLOWED_TRANSITIONS


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SQL_ROOT = BACKEND_ROOT / "app/services/feedback_centre_v1/sql"


def test_operations_payloads_require_version_and_owned_assignment():
    with pytest.raises(ValidationError):
        FeedbackOperationsTriageUpdate(internal_priority="P1")
    with pytest.raises(ValidationError):
        FeedbackOperationsAssignmentCreate(
            expected_row_version=1,
            assignment_reason="Initial review",
        )
    assignment = FeedbackOperationsAssignmentCreate(
        expected_row_version=3,
        assigned_team_code="TRUST_OPS",
        assignment_reason="Initial review",
    )
    assert assignment.expected_row_version == 3
    assert assignment.assigned_team_code == "TRUST_OPS"


def test_customer_visible_decision_requires_separate_customer_rationale():
    with pytest.raises(ValidationError):
        FeedbackOperationsDecisionCreate(
            expected_row_version=4,
            decision_code="PLANNED",
            internal_rationale="Accepted into roadmap review.",
            customer_visible=True,
        )
    decision = FeedbackOperationsDecisionCreate(
        expected_row_version=4,
        decision_code="PLANNED",
        internal_rationale="Accepted into roadmap review.",
        customer_visible=True,
        customer_rationale="We plan to evaluate this improvement.",
    )
    assert decision.customer_visible is True


def test_response_and_internal_note_payloads_preserve_concurrency_contract():
    response = FeedbackOperationsCustomerResponseCreate(
        expected_row_version=2,
        body_text="The issue is under investigation.",
    )
    note = FeedbackOperationsInternalNoteCreate(
        expected_row_version=2,
        note="Reproduced against the production release.",
    )
    assert response.expected_row_version == note.expected_row_version == 2


def test_workflow_transition_schema_and_service_state_machine_include_duplicate():
    transition = FeedbackOperationsTransitionCreate(
        expected_row_version=2,
        to_status="DUPLICATE",
        customer_visible=True,
        internal_reason="Matches an existing report.",
    )
    assert transition.to_status == "DUPLICATE"
    assert "DUPLICATE" in _FEEDBACK_ALLOWED_TRANSITIONS["TRIAGE"]
    assert "DUPLICATE" in _FEEDBACK_ALLOWED_TRANSITIONS["UNDER_REVIEW"]
    assert "DUPLICATE" in _FEEDBACK_ALLOWED_TRANSITIONS["INVESTIGATION"]
    assert "DUPLICATE" not in _FEEDBACK_ALLOWED_TRANSITIONS["RECEIVED"]


def test_operations_migrations_are_ordered_transactional_and_read_only_at_edges():
    preflight = (SQL_ROOT / "019_fc_p04_operations_rls_preflight_read_only.sql").read_text()
    apply = (SQL_ROOT / "020_fc_p04_operations_rls_apply.sql").read_text()
    postcheck = (SQL_ROOT / "021_fc_p04_operations_rls_postcheck_read_only.sql").read_text()
    assert "DO $fc_p04_ops_preflight$" in preflight
    assert "CREATE POLICY" not in preflight.upper()
    assert "GRANT " not in preflight.upper()
    assert "BEGIN;" in apply and "COMMIT;" in apply
    assert apply.index("BEGIN;") < apply.index("LOCK TABLE") < apply.index("COMMIT;")
    assert "feedback_record_manage" in apply
    assert "feedback_respond_access" in apply
    assert "DECISION_PUBLISHED" in apply
    assert "WITHDRAWAL_REQUESTED" in apply
    assert "feedback_security_access" in apply
    assert "feedback_investigate_access" in apply
    assert "ttl_feedback_assignment_select_v1" in apply
    assert "TTL_FEEDBACK_DECISION_SELECT_V1" in apply.upper()
    assert "REVOKE UPDATE,DELETE ON public.ttl_feedback_decisions_v1" in apply
    assert "CREATE POLICY" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()
    assert "has_table_privilege" in postcheck
    assert "feedback_investigate_access" in postcheck
    assert "attachment_runtime=unchanged" in postcheck


def test_operations_service_keeps_optimistic_version_checks_and_audit_events():
    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/service.py").read_text()
    required = [
        "_check_feedback_row_version(item, expected_row_version)",
        "item.row_version += 1",
        "_audit_platform_feedback_action(",
        "FEEDBACK_ASSIGNED",
        "FEEDBACK_DECISION_RECORDED",
        "FEEDBACK_STATUS_CHANGED",
        "INTERNAL_ONLY",
    ]
    for marker in required:
        assert marker in service


def test_operation_routes_check_grants_before_setting_platform_rls_context():
    routes = (BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py").read_text()
    helper_start = routes.index("def _require_feedback_platform_context")
    helper_end = routes.index("def _require_feedback_platform_detail_context", helper_start)
    helper = routes[helper_start:helper_end]
    assert helper.index("require_active_platform_feedback_grant") < helper.index("set_rls_feedback_context")
    assert 'capability_code="feedback.respond"' in routes
    assert "record_manage=True" in routes
    assert "respond_access=True" in routes
    assert "investigate_access=True" in routes


def test_customer_visible_decisions_and_transitions_verify_response_grant_before_rls_context():
    routes = (BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py").read_text(encoding="utf-8")
    decision_start = routes.index("def record_platform_feedback_decision_route")
    transition_start = routes.index("def transition_platform_feedback_item_route", decision_start)
    decision_body = routes[decision_start:transition_start]
    transition_body = routes[transition_start:]
    for body in (decision_body, transition_body):
        response_check = body.index('capability_code="feedback.respond"')
        platform_context = body.index("_require_feedback_platform_context(")
        assert response_check < platform_context


def test_operations_routes_are_explicitly_inventoried():
    inventory = __import__("json").loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    expected = {
        ("GET", "/api/platform/feedback/v1/overview"),
        ("GET", "/api/platform/feedback/v1/items/{feedback_id}"),
        ("PATCH", "/api/platform/feedback/v1/items/{feedback_id}/triage"),
        ("PUT", "/api/platform/feedback/v1/items/{feedback_id}/assignment"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/internal-notes"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/responses"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/decisions"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/transitions"),
    }
    actual = {(row["method"], row["path"]) for row in inventory["routes"] if row.get("module") == "app.api.routes.feedback_centre_v1"}
    assert expected.issubset(actual)

def test_internal_operations_migration_does_not_enable_attachment_uploads():
    apply = (SQL_ROOT / "020_fc_p04_operations_rls_apply.sql").read_text().lower()
    assert "ttl_feedback_attachments_v1" not in apply
    routes = (BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py").read_text()
    assert "TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED" in routes
    context = (BACKEND_ROOT / "app/core/rls_context.py").read_text()
    assert "feedback_investigate_access" in context
    assert "feedback_investigate_access=investigate_access" in context


def test_operations_detail_projection_includes_versioned_customer_form_labels_and_answers():
    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/service.py").read_text(encoding="utf-8")
    forms = (BACKEND_ROOT / "app/services/feedback_centre_v1/forms.py").read_text(encoding="utf-8")
    start = service.index("def get_platform_feedback_item(")
    end = service.index("\ndef update_platform_feedback_triage(", start)
    projection = service[start:end]
    assert "get_feedback_form_catalogue(active_type_codes={item.feedback_type_code})" in projection
    assert '"form_display_name": form["display_name"] if form else None' in projection
    assert '"form_answers": dict(item.form_answers_json or {})' in projection
    assert '"form_answer_labels": {field["key"]: field["label"] for field in form_fields}' in projection
    assert '"positive_feedback"' in forms and '"What worked well?"' in forms



def test_platform_feedback_audit_write_uses_one_shot_scoped_rls_flag():
    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/service.py").read_text(encoding="utf-8")
    start = service.index("def _audit_platform_feedback_action(")
    end = service.index("\n\ndef get_platform_feedback_item(", start)
    writer = service[start:end]
    assert "set_rls_feedback_platform_audit_context(db, event_type=event_type, enabled=True)" in writer
    assert "provenance_scope=\"PLATFORM\"" in writer
    assert "set_rls_feedback_platform_audit_context(db, event_type=event_type, enabled=False)" in writer
    assert "finally:" in writer



def test_platform_audit_service_writer_does_not_require_audit_select_policy():
    audit_service = (BACKEND_ROOT / "app/services/audit_service.py").read_text(encoding="utf-8")
    start = audit_service.index("def log_audit_event_without_returning(")
    writer = audit_service[start:]
    assert "INSERT INTO public.audit_events" in writer
    assert "db.execute(" in writer
    sql_start = writer.index("INSERT INTO public.audit_events")
    sql_end = writer.index('"""', sql_start)
    sql_statement = writer[sql_start:sql_end]
    assert "RETURNING" not in sql_statement.upper()
    assert "provenance_scope" in writer
    assert "_resolve_provenance_scope(workspace_id, provenance_scope)" in writer
    assert "_safe_json(metadata)" in writer

    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/service.py").read_text(encoding="utf-8")
    start = service.index("def _audit_platform_feedback_action(")
    end = service.index("\ndef get_platform_feedback_item(", start)
    operation_audit = service[start:end]
    assert "log_audit_event_without_returning(" in operation_audit
    assert "log_audit_event(" not in operation_audit
