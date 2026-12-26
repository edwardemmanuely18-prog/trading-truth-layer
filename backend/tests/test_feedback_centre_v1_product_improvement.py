from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.feedback_centre_v1 import (
    FeedbackProductImprovementLinkCreate,
    FeedbackSatisfactionCreate,
)
from app.services.feedback_centre_v1.product_improvement import (
    _IDEMPOTENCY_RE,
    validate_feedback_link_target,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SQL_ROOT = BACKEND_ROOT / "app/services/feedback_centre_v1/sql"


def _sql(name: str) -> str:
    return (SQL_ROOT / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("kind", "system", "reference", "uri"),
    [
        ("ENGINEERING", "github", "TTL-431", "https://github.com/acme/ttl/issues/431"),
        ("ROADMAP", "linear", "ROADMAP-26", None),
        ("RELEASE", "internal", "v2.8.0", "https://releases.example.com/ttl/v2.8.0"),
        ("PULL_REQUEST", "github", "PR-102", None),
        ("DEPLOYMENT", "other", "prod-eu-2026-12-26", None),
    ],
)
def test_product_improvement_link_targets_are_normalized_and_https_only(kind, system, reference, uri):
    result = validate_feedback_link_target(
        link_kind=kind,
        target_system=system,
        target_reference=reference,
        target_uri=uri,
    )
    assert result == (kind, system, reference, uri)


@pytest.mark.parametrize(
    ("kind", "system", "reference", "uri"),
    [
        ("UNKNOWN", "github", "TTL-1", None),
        ("ENGINEERING", "unknown", "TTL-1", None),
        ("ENGINEERING", "github", " ", None),
        ("ENGINEERING", "github", "TTL-1", "http://github.com/acme/ttl/issues/1"),
        ("ENGINEERING", "github", "TTL-1", "https://localhost/private"),
        ("ENGINEERING", "github", "TTL-1", "https://127.0.0.1/private"),
        ("ENGINEERING", "github", "TTL-1", "https://user:pass@example.com/path"),
        ("ENGINEERING", "github", "TTL-1", "https://example.com/path?token=secret"),
        ("ENGINEERING", "github", "TTL-1", "https://example.com:8443/path"),
    ],
)
def test_product_improvement_link_target_rejects_unsafe_values(kind, system, reference, uri):
    with pytest.raises(ValueError):
        validate_feedback_link_target(
            link_kind=kind,
            target_system=system,
            target_reference=reference,
            target_uri=uri,
        )


def test_product_improvement_payloads_reject_invalid_kinds_and_non_https_targets():
    with pytest.raises(ValidationError):
        FeedbackProductImprovementLinkCreate(
            expected_row_version=1,
            link_kind="UNKNOWN",
            target_system="github",
            target_reference="TTL-431",
        )
    with pytest.raises(ValidationError):
        FeedbackProductImprovementLinkCreate(
            expected_row_version=1,
            link_kind="ENGINEERING",
            target_system="github",
            target_reference="TTL-431",
            target_uri="http://github.com/acme/ttl/issues/431",
        )
    payload = FeedbackProductImprovementLinkCreate(
        expected_row_version=5,
        link_kind="ENGINEERING",
        target_system="github",
        target_reference="TTL-431",
        target_uri="https://github.com/acme/ttl/issues/431",
    )
    assert payload.expected_row_version == 5


def test_satisfaction_payload_is_strictly_bounded_and_idempotency_key_is_strict():
    assert FeedbackSatisfactionCreate(rating=5, is_helpful=True).rating == 5
    with pytest.raises(ValidationError):
        FeedbackSatisfactionCreate(rating=True)
    with pytest.raises(ValidationError):
        FeedbackSatisfactionCreate(rating="5")
    with pytest.raises(ValidationError):
        FeedbackSatisfactionCreate(rating=6)
    assert _IDEMPOTENCY_RE.fullmatch("fc-sat-20261226-1234567890") is not None
    assert _IDEMPOTENCY_RE.fullmatch("short") is None


def test_fc_p06_satisfaction_and_link_service_preserve_tenant_version_and_audit_contracts():
    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/product_improvement.py").read_text(encoding="utf-8")
    assert ".with_for_update()" in service
    assert "_check_version(item, expected_row_version)" in service
    assert "FeedbackItemV1.workspace_id == workspace_id" in service
    assert "FeedbackItemV1.submitter_user_id == user_id" in service
    assert 'FeedbackItemV1.feedback_type_code != "security_privacy"' in service
    assert 'item.workflow_status in {"RESOLVED", "CLOSED"} and item.resolved_at is not None' in service
    assert "FEEDBACK_SATISFACTION_ALREADY_SUBMITTED" in service
    assert "FEEDBACK_SATISFACTION_REQUIRES_RESOLUTION" in service
    assert "uq_ttl_feedback_satisfaction_item_v1" in (BACKEND_ROOT / "app/models/feedback_centre_v1.py").read_text(encoding="utf-8")
    assert "_add_platform_feedback_event(" in service
    assert "_audit_platform_feedback_action(" in service
    assert "FEEDBACK_SATISFACTION_SUBMITTED" in service
    assert "_same_satisfaction_payload(" in service


def test_fc_p06_link_lifecycle_is_immutable_except_retirement_and_is_idempotently_unique():
    model = (BACKEND_ROOT / "app/models/feedback_centre_v1.py").read_text(encoding="utf-8")
    link_model = model.split("class FeedbackLinkV1(Base):", 1)[1].split("class FeedbackAttachmentV1(Base):", 1)[0]
    assert "uq_ttl_feedback_link_active_target_v1" in link_model
    assert "target_uri" in link_model and "target_reference" in link_model
    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/product_improvement.py").read_text(encoding="utf-8")
    assert "FEEDBACK_LINK_ALREADY_ACTIVE" in service
    assert 'link.link_status = "RETIRED"' in service
    assert "link.retired_at = _utcnow()" in service
    assert "target_uri" not in service.split("def retire_feedback_improvement_link", 1)[1].split("def _customer_item_locked", 1)[0]


def test_fc_p06_migrations_preflight_apply_and_postcheck_are_separated():
    preflight = _sql("025_fc_p06_product_improvement_preflight_read_only.sql")
    apply = _sql("026_fc_p06_product_improvement_apply.sql")
    postcheck = _sql("027_fc_p06_product_improvement_postcheck_read_only.sql")
    assert "CREATE POLICY" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "GRANT " not in preflight.upper()
    assert "CREATE TABLE" not in preflight.upper()
    assert "BEGIN;" in apply and "COMMIT;" in apply
    assert "DROP POLICY IF EXISTS ttl_feedback_links_platform_v1" in apply
    assert "ttl_feedback_links_investigator_select_v1" in apply
    assert "ttl_feedback_links_manager_insert_v1" in apply
    assert "ttl_feedback_links_manager_retire_v1" in apply
    assert "ttl_feedback_satisfaction_customer_select_v1" in apply
    assert "ttl_feedback_satisfaction_customer_insert_v1" in apply
    assert "feedback.investigate" not in apply
    assert "feedback_record_manage" in apply
    assert "CREATE UNIQUE INDEX uq_ttl_feedback_link_active_target_v1" in apply
    assert "target_reference" in apply and "target_uri" in apply
    assert "GRANT UPDATE (link_status,retired_at)" in apply
    assert "GRANT INSERT (" in apply and "satisfaction_id" in apply
    assert "REVOKE DELETE" in apply
    assert "ttl_feedback_attachments_v1" not in apply
    assert "ttl_feedback_security_payloads_v1" not in apply
    assert "CREATE POLICY" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()
    assert "relrowsecurity" in postcheck and "relforcerowsecurity" in postcheck
    assert "has_column_privilege" in postcheck
    assert "feedback_investigate_access" in postcheck
    assert "security_privacy" in postcheck
    assert "uq_ttl_feedback_link_active_target_v1" in postcheck
    assert "ttl_feedback_attachments_v1" in postcheck


def test_fc_p06_routes_check_platform_grants_before_rls_context_and_keep_customer_scope():
    routes = (BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py").read_text(encoding="utf-8")
    route_block = routes.split("# FC-P06 — Product Improvement Integration", 1)[1]
    assert route_block.count("_require_feedback_centre_enabled()") == 5
    for handler in (
        "def list_feedback_improvement_links_route",
        "def create_feedback_improvement_link_route",
        "def retire_feedback_improvement_link_route",
    ):
        body = route_block.split(handler, 1)[1].split("\n\n@router.", 1)[0]
        assert body.index("capability_code=\"feedback.investigate\"") < body.index("list_feedback_improvement_links(") if handler.endswith("list_feedback_improvement_links_route") else True
        if not handler.endswith("list_feedback_improvement_links_route"):
            assert body.index("capability_code=\"feedback.investigate\"") < body.index("create_feedback_improvement_link(") if handler.endswith("create_feedback_improvement_link_route") else body.index("capability_code=\"feedback.investigate\"") < body.index("retire_feedback_improvement_link(")
        assert "record_manage=True" in body if not handler.endswith("list_feedback_improvement_links_route") else "record_manage=True" not in body
    assert "require_v2_workspace_access" in route_block
    assert "idempotency_key: str = Header(alias=\"Idempotency-Key\"" in route_block


def test_fc_p07_existing_feedback_security_boundaries_are_not_weakened_by_fc_p06():
    sql_root = SQL_ROOT
    p04 = (sql_root / "020_fc_p04_operations_rls_apply.sql").read_text(encoding="utf-8")
    p05 = (sql_root / "023_fc_p05_intelligence_apply.sql").read_text(encoding="utf-8")
    p06 = _sql("026_fc_p06_product_improvement_apply.sql")
    postcheck = _sql("027_fc_p06_product_improvement_postcheck_read_only.sql")
    routes = (BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py").read_text(encoding="utf-8")
    context = (BACKEND_ROOT / "app/core/rls_context.py").read_text(encoding="utf-8")
    for marker in (
        "feedback_record_manage", "feedback_investigate_access",
        "feedback_respond_access", "feedback_security_access",
        "INTERNAL_ONLY", "DECISION_PUBLISHED",
    ):
        assert marker in p04
    assert "feedback_investigate_access" in p05
    assert "feedback_security_access" not in p05
    assert "security_access=security_access" in routes
    assert "feedback_security_access=security_access" in context
    assert "feedback_attachment_scan_access" in context
    assert "feedback_attachment_purge_access" in context
    assert "trg_ttl_feedback_attachment_guard_v1" in _sql("002_fc_p02_schema_rls_apply.sql")
    assert "TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED" in routes
    assert "ttl_feedback_attachments_v1" not in p06
    assert "ttl_feedback_security_payloads_v1" not in p06
    assert "has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE')" in postcheck
    assert "has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','DELETE')" in postcheck
    assert "has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','DELETE')" in postcheck

def test_internal_operations_projection_exposes_link_controls_only_from_verified_rls_grants():
    service = (BACKEND_ROOT / "app/services/feedback_centre_v1/service.py").read_text(encoding="utf-8")
    projection = service.split("def get_platform_feedback_item", 1)[1]
    assert "context_values(db)" in projection
    assert 'feedback_scope.get("feedback_investigate_access") == "true"' in projection
    assert 'feedback_scope.get("feedback_record_manage") == "true"' in projection
    assert '"can_read_improvement_links": can_read_improvement_links' in projection
    assert '"can_manage_improvement_links": can_manage_improvement_links' in projection
