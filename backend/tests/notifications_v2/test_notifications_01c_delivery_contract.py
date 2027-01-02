from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SQL_ROOT = BACKEND / "app" / "services" / "notifications_v2" / "sql"
MODEL = BACKEND / "app" / "models" / "notifications_delivery_v2.py"
WORKER = BACKEND / "app" / "services" / "notifications_v2" / "dispatcher" / "worker.py"
PROVIDER = BACKEND / "app" / "services" / "notifications_v2" / "delivery" / "providers" / "resend_email.py"
ENQUEUE = BACKEND / "app" / "services" / "notifications_v2" / "delivery" / "enqueue.py"


def read(path: Path) -> str:
    assert path.is_file(), f"Required NOTIFICATIONS-01C artifact missing: {path}"
    return path.read_text(encoding="utf-8")


def test_three_delivery_tables_and_workspace_consistent_foreign_keys():
    model = read(MODEL)
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    for table in (
        "ttl_notifications_inbox_v2",
        "ttl_notification_delivery_outbox_v2",
        "ttl_notification_delivery_attempts_v2",
    ):
        assert table in model
        assert f"CREATE TABLE public.{table}" in sql
    assert "FOREIGN KEY (workspace_id, receipt_id)" in sql
    assert "FOREIGN KEY (workspace_id, recipient_user_id)" in sql
    assert "FOREIGN KEY (workspace_id, notification_id)" in sql
    assert "FOREIGN KEY (workspace_id, delivery_id)" in sql


def test_all_three_new_tables_force_rls_and_no_worker_direct_table_grants():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    assert sql.count("ENABLE ROW LEVEL SECURITY") == 3
    assert sql.count("FORCE ROW LEVEL SECURITY") == 3
    assert "GRANT SELECT ON TABLE public.ttl_notifications_inbox_v2 TO ttl_app_runtime" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_notification_delivery_outbox_v2" not in sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_notification_delivery_attempts_v2" not in sql
    assert "ttl_notifications_dispatcher_worker" in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_claim_next_email_delivery_v2" in sql


def test_dispatcher_claim_and_complete_are_secdef_role_gated_and_lease_fenced():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    assert sql.count("LANGUAGE plpgsql\nSECURITY DEFINER") == 3
    assert sql.count("\nSET search_path = pg_catalog, public\nAS") == 3
    assert "session_user <> 'ttl_notifications_dispatcher_worker'" in sql
    assert "FOR UPDATE SKIP LOCKED" in sql
    assert "lease_token=p_lease_token" in sql
    assert "NOTIFICATIONS_DISPATCHER_LEASE_STALE" in sql
    assert "attempt_status='ABANDONED'" in sql
    assert "p_lease_seconds IS NULL" in sql
    assert "p_result_code IS NULL" in sql


def test_enqueue_requires_verified_context_active_membership_and_allowlisted_template():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    enqueue = sql.split("CREATE OR REPLACE FUNCTION public.ttl_notifications_enqueue_recipient_v2", 1)[1].split("CREATE OR REPLACE FUNCTION public.ttl_notifications_claim_next_email_delivery_v2", 1)[0]
    assert "session_user <> 'ttl_app_runtime'" in enqueue
    assert "current_setting('ttl.workspace_id', true)" in enqueue
    assert "current_setting('ttl.user_id', true)" in enqueue
    assert "membership_status='active'" in enqueue
    assert "p_template_key IS DISTINCT FROM 'workspace_notice_v1'" in enqueue
    assert "ON CONFLICT (workspace_id, receipt_id, recipient_user_id) DO NOTHING" in enqueue
    assert "p_template_key IS DISTINCT FROM 'workspace_notice_v1'" in enqueue


def test_resend_adapter_preserves_security_email_service_and_does_not_log_recipients():
    provider = read(PROVIDER)
    assert "from app.services.email_service import EmailDeliveryResult, send_email" in provider
    assert "send_email(" in provider
    assert "api_key_missing" in provider
    assert "provider_transient_response" in provider
    assert "recipient_email" in provider
    assert "logger" not in provider.lower()
    assert "send_password_reset_email" not in provider


def test_notification_template_is_allowlisted_and_html_escapes_dynamic_text():
    templates = read(BACKEND / "app/services/notifications_v2/delivery/templates.py")
    assert "template_key != \"workspace_notice_v1\"" in templates
    assert "html.escape(title, quote=True)" in templates
    assert "html.escape(summary, quote=True)" in templates
    assert "html_body" in templates


def test_worker_uses_separate_database_identity_and_disabled_by_default_flag():
    db = read(BACKEND / "app/core/db.py")
    config = read(BACKEND / "app/core/config.py")
    worker = read(WORKER)
    assert '"notifications_dispatcher": ("ttl_notifications_dispatcher_worker", 1, 1)' in db
    assert "TTL_NOTIFICATIONS_DISPATCHER_ENABLED: bool = False" in config
    assert "TTL_DATABASE_SERVICE=notifications_dispatcher" in worker
    assert "TTL_NOTIFICATIONS_DISPATCHER_ENABLED is false" in worker
    assert "RESEND_API_KEY is not configured" in worker
    assert "EMAIL_FROM is not configured" in worker
    assert "get_db" not in worker


def test_enqueue_service_requires_verified_scope_and_does_not_resolve_roles_itself():
    enqueue = read(ENQUEUE)
    assert "context_values(db)" in enqueue
    assert "NOTIFICATIONS_VERIFIED_WORKSPACE_SCOPE_REQUIRED" in enqueue
    assert "Authorization V2" in enqueue
    assert "recipient_user_id" in enqueue


def test_retry_and_provider_acceptance_states_are_truthful():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    provider = read(PROVIDER)
    assert "ACCEPTED_BY_PROVIDER" in sql
    assert "RETRY_SCHEDULED" in sql
    assert "FAILED_FINAL" in sql
    assert "SUPPRESSED" in sql
    assert "DELIVERED" not in sql
    assert "RETRYABLE_FAILURE" in provider
    assert "PERMANENT_FAILURE" in provider
    assert "100 <= status_code <= 599" in provider
    assert "at-least-once" in provider


def test_preflight_postcheck_and_guarded_rollback_exist():
    pre = read(SQL_ROOT / "005_notifications_v2_delivery_preflight_read_only.sql").upper()
    post = read(SQL_ROOT / "007_notifications_v2_delivery_postcheck_read_only.sql")
    rollback = read(SQL_ROOT / "008_notifications_v2_delivery_rollback.sql")
    assert "CREATE " not in pre and "ALTER " not in pre and "DROP " not in pre
    assert "postcheck_passed" in post and "failed_checks" in post
    assert "CONFIRM_DROP_NOTIFICATIONS_01C_DATA" in rollback
    assert "POSTGRESQL_16_OR_NEWER" in pre
    assert "OPERATOR_CAN_CREATE_ROLES" in pre
    assert "DEFINER_HAS_REFERENCE_TABLE_PRIVILEGES" in pre
    assert "API_RUNTIME_NOT_MEMBER_OF_DISPATCHER_ROLES" in pre
    assert "PG_AUTH_MEMBERS" in pre
    assert "PG_HAS_ROLE('TTL_APP_RUNTIME','TTL_NOTIFICATIONS_DISPATCHER'" not in pre


def test_01d_recipient_router_does_not_add_event_intake_or_provider_webhook_routes():
    # 01D adds only the approved recipient inbox/preferences and Settings-policy
    # operations. Source event intake and provider callback routes remain deferred.
    route_path = BACKEND / "app/api/routes/notifications_v2.py"
    assert route_path.is_file()
    import ast
    tree = ast.parse(read(route_path), filename=str(route_path))
    registered_paths = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if decorator.func.attr in {"get", "post", "patch", "put", "delete"} and decorator.args:
                arg = decorator.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    registered_paths.append(arg.value.lower())
    assert len(set(registered_paths)) == 6
    assert len(registered_paths) >= len(set(registered_paths))
    assert not any("webhook" in path or "events" in path or "intake" in path for path in registered_paths)
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql").lower()
    assert "paddle" not in sql and "entitlement" not in sql and "quota" not in sql


def test_email_subject_rejects_header_controls_at_service_and_database_boundaries():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    enqueue = read(ENQUEUE)
    model = read(MODEL)
    assert "COALESCE(p_title_text,'') ~ '[[:cntrl:]]'" in sql
    assert "title_text !~ '[[:cntrl:]]'" in sql
    assert "any(ord(ch) < 32 or ord(ch) == 127 for ch in title)" in enqueue
    assert "title_text !~ '[[:cntrl:]]'" in model


def test_provider_template_validation_is_final_failure_not_unbounded_retry():
    provider = read(PROVIDER)
    assert "except ValueError:" in provider
    assert 'outcome="PERMANENT_FAILURE"' in provider
    assert 'error_type="notification_content_invalid"' in provider


def test_python_sources_parse():
    for path in (MODEL, WORKER, PROVIDER, ENQUEUE, BACKEND / "app/services/notifications_v2/delivery/templates.py"):
        ast.parse(read(path), filename=str(path))


def test_inbox_rls_rechecks_active_membership_and_recipient_self_scope():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    assert "recipient_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer" in sql
    assert sql.count("m.membership_status='active'") >= 5
    assert "ck_ttl_notifications_inbox_state_timestamps_v2" in sql


def test_delivery_and_attempt_state_constraints_match_claim_and_completion_lifecycle():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    for constraint_name in (
        "ck_ttl_notification_delivery_lease_state_v2",
        "ck_ttl_notification_delivery_accepted_state_v2",
        "ck_ttl_notification_delivery_suppression_state_v2",
        "ck_ttl_notification_delivery_attempt_completion_v2",
    ):
        assert constraint_name in sql
    assert "delivery_status='PROCESSING' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL" in sql


def test_worker_has_no_direct_table_grants_and_uses_inherit_only_capability_membership():
    sql = read(SQL_ROOT / "006_notifications_v2_delivery_apply.sql")
    assert "GRANT ttl_notifications_dispatcher TO ttl_notifications_dispatcher_worker WITH INHERIT TRUE, SET FALSE" in sql
    assert "REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_delivery_outbox_v2" in sql
    assert "REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_delivery_attempts_v2" in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_claim_next_email_delivery_v2" in sql
    post = read(SQL_ROOT / "007_notifications_v2_delivery_postcheck_read_only.sql")
    assert "api_and_worker_have_no_outbox_attempt_direct_privileges" in post


def test_template_renders_escaped_plain_text_without_arbitrary_markup():
    from app.services.notifications_v2.delivery.templates import render_notification_email

    rendered = render_notification_email(
        template_key="workspace_notice_v1",
        title_text="<script>alert(1)</script>",
        summary_text="A & B\n<iframe src=x>",
    )
    assert "<script>" not in rendered.html_body
    assert "&lt;script&gt;" in rendered.html_body
    assert "A &amp; B<br>&lt;iframe" in rendered.html_body


def test_template_rejects_unregistered_template_and_email_header_controls():
    from app.services.notifications_v2.delivery.templates import render_notification_email

    import pytest
    with pytest.raises(ValueError, match="NOTIFICATIONS_TEMPLATE_NOT_ALLOWLISTED"):
        render_notification_email(template_key="unknown", title_text="Title", summary_text="Summary")
    with pytest.raises(ValueError, match="NOTIFICATIONS_TITLE_INVALID"):
        render_notification_email(template_key="workspace_notice_v1", title_text="Title\r\nBcc: x@y", summary_text="Summary")
