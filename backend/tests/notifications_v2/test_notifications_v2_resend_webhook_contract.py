from __future__ import annotations

import ast
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND / "app" / "services" / "notifications_v2"
SQL_ROOT = ROOT / "sql"


def read(path: Path) -> str:
    assert path.is_file(), f"Required Notifications V2 Batch 3 artifact missing: {path}"
    return path.read_text(encoding="utf-8")


def test_resend_webhook_route_is_registered_on_api_and_only_signature_authenticated():
    main = read(BACKEND / "app/main.py")
    route = read(BACKEND / "app/api/routes/resend_webhooks_v2.py")
    assert "from app.api.routes.resend_webhooks_v2 import router as resend_notifications_webhooks_v2_router" in main
    assert 'app.include_router(resend_notifications_webhooks_v2_router, prefix="/api")' in main
    assert '"/api/webhooks/resend/notifications-v2"' in main
    assert "verify_resend_webhook_signature(" in route
    assert route.index("verify_resend_webhook_signature(") < route.index("parse_resend_notification_webhook(") < route.index("SessionLocal()")
    assert "svix-id" in route and "svix-timestamp" in route and "svix-signature" in route
    assert "_MAX_WEBHOOK_BODY_BYTES = 64 * 1024" in route
    assert "RESEND_WEBHOOK_SECRET" in route
    assert "RESEND_WEBHOOK_SECRET" in read(BACKEND / "app/core/config.py")


def test_browser_csrf_guard_exempts_only_the_signed_resend_callback_path():
    main = read(BACKEND / "app/main.py")
    guard = main.split("async def p0b_cookie_csrf_guard", 1)[1].split("@app.middleware", 1)[0]
    assert 'request.url.path == "/api/webhooks/resend/notifications-v2"' in guard
    assert "return await call_next(request)" in guard
    assert "verify_resend_webhook_signature" in read(BACKEND / "app/api/routes/resend_webhooks_v2.py")


def test_resend_delivery_tag_is_added_only_to_notifications_email_transport():
    email = read(BACKEND / "app/services/email_service.py")
    provider = read(ROOT / "delivery/providers/resend_email.py")
    worker = read(ROOT / "dispatcher/worker.py")
    assert "tags: list[dict[str, str]] | None = None" in email
    assert 'message["tags"] = tags' in email
    assert '"ttl_notification_delivery_id"' in provider
    assert 'delivery_id=str(claim["out_delivery_id"])' in worker
    assert "tags=" not in email.split("def send_verification_email", 1)[1]
    assert "send_password_reset_email" not in provider


def test_delivery_event_parser_supports_resend_types_and_normalized_recipient_hashes():
    parser = read(ROOT / "delivery/resend_webhook.py")
    for event_type in (
        "email.delivered",
        "email.delivery_delayed",
        "email.bounced",
        "email.complained",
        "email.suppressed",
    ):
        assert event_type in parser
    assert 'bounce_subtype == "suppressed"' in parser
    assert 'suppression_reason = "PROVIDER_SUPPRESSED"' in parser
    assert 'suppression_reason = "HARD_BOUNCE"' in parser
    assert "hashlib.sha256(recipient.encode" in parser
    assert "return None" in parser  # unrelated, untagged Resend events are ignored


def test_resend_webhook_preflight_is_read_only_and_checks_production_prerequisites():
    preflight = read(SQL_ROOT / "033_notifications_v2_resend_webhook_preflight_read_only.sql")
    lowered = preflight.lower()
    assert "create " not in lowered
    assert "alter " not in lowered
    assert "drop " not in lowered
    for token in (
        "postgresql_17_or_newer",
        "builtin_sha256_available",
        "owner_is_forced_rls_bypass_operator",
        "required_01c_tables_present",
        "01c_delivery_tables_rls_forced",
        "owner_required_table_privileges_present",
        "new_event_and_suppression_tables_absent",
        "new_function_absent",
    ):
        assert token in preflight


def test_resend_webhook_apply_is_one_transaction_with_single_function_and_trigger():
    sql = read(SQL_ROOT / "034_notifications_v2_resend_webhook_apply.sql")
    assert sql.count("BEGIN;") == 1
    assert sql.count("COMMIT;") == 1
    assert sql.count("CREATE TABLE public.ttl_notification_resend_events_v2") == 1
    assert sql.count("CREATE TABLE public.ttl_notification_email_suppressions_v2") == 1
    assert sql.count("CREATE OR REPLACE FUNCTION public.ttl_notifications_apply_resend_event_v2") == 1
    assert sql.count("CREATE OR REPLACE FUNCTION public.ttl_notifications_suppress_new_email_v2") == 1
    assert sql.count("CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2") == 1
    assert "pg_catalog.sha256" in sql
    assert "FOR UPDATE OF o" in sql
    assert "ON CONFLICT (provider_event_id) DO NOTHING" in sql
    assert "NOTIFICATIONS_RESEND_EVENT_ID_COLLISION" in sql
    assert "RECIPIENT_EMAIL_SUPPRESSED" in sql
    assert "BEFORE INSERT OR UPDATE OF delivery_status" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql


def test_resend_webhook_database_routines_use_narrow_secdef_grant_and_no_raw_recipient_storage():
    sql = read(SQL_ROOT / "034_notifications_v2_resend_webhook_apply.sql")
    assert sql.count("LANGUAGE plpgsql\nSECURITY DEFINER") == 2
    assert sql.count("SET search_path = pg_catalog, public") == 2
    assert "session_user <> 'ttl_app_runtime'" in sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2" in sql
    assert "REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2" in sql
    assert "GRANT SELECT" not in sql
    event_table = sql.split("CREATE TABLE public.ttl_notification_resend_events_v2", 1)[1].split(");", 1)[0]
    suppression_table = sql.split("CREATE TABLE public.ttl_notification_email_suppressions_v2", 1)[1].split(");", 1)[0]
    for persisted_columns in (event_table, suppression_table):
        assert "recipient_email" not in persisted_columns.lower()
        assert "to_address" not in persisted_columns.lower()
        assert " email " not in persisted_columns.lower()
    assert "recipient_sha256 char(64)" in event_table
    assert "recipient_sha256 char(64)" in suppression_table
    assert "REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_app_runtime" in sql
    assert "REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_app_runtime" in sql



def test_notification_delivery_model_matches_resend_provider_metadata_migration():
    model = read(BACKEND / "app/models/notifications_delivery_v2.py")
    outbox = model.split("class NotificationDeliveryOutboxV2", 1)[1].split(
        "class NotificationDeliveryAttemptV2", 1
    )[0]
    assert "provider_delivery_status = Column(String(24), nullable=True)" in outbox
    assert "provider_delivery_event_at = Column(DateTime(timezone=True), nullable=True)" in outbox
    assert "provider_delivery_status IN ('DELIVERED','DELIVERY_DELAYED','BOUNCED','COMPLAINED','SUPPRESSED')" in outbox
    assert "RECIPIENT_EMAIL_SUPPRESSED" in outbox

def test_resend_webhook_postcheck_covers_rls_function_ownership_trigger_and_public_grants():
    postcheck = read(SQL_ROOT / "035_notifications_v2_resend_webhook_postcheck_read_only.sql")
    for token in (
        "new_tables_rls_enabled_and_forced",
        "apply_function_fixed_path_secdef",
        "api_runtime_narrow_function_execute_only",
        "trigger_function_fixed_path_secdef",
        "suppression_trigger_before_row_insert_and_update",
        "apply_function_not_public_executable",
        "postcheck_passed",
        "failed_checks",
    ):
        assert token in postcheck


def test_resend_webhook_rollback_is_explicit_and_refuses_to_drop_audit_data():
    rollback = read(SQL_ROOT / "036_notifications_v2_resend_webhook_rollback.sql")
    assert "CONFIRM_DROP_NOTIFICATIONS_033_EVENT_AND_SUPPRESSION_DATA" in rollback
    assert "EXISTS (SELECT 1 FROM public.ttl_notification_resend_events_v2)" in rollback
    assert "EXISTS (SELECT 1 FROM public.ttl_notification_email_suppressions_v2)" in rollback
    assert "DROP TABLE IF EXISTS public.ttl_notification_email_suppressions_v2" in rollback
    assert "DROP TABLE IF EXISTS public.ttl_notification_resend_events_v2" in rollback


def test_python_batch3_sources_parse():
    sources = (
        BACKEND / "app/api/routes/resend_webhooks_v2.py",
        BACKEND / "app/services/notifications_v2/delivery/resend_webhook.py",
        BACKEND / "app/services/notifications_v2/delivery/providers/resend_email.py",
        BACKEND / "app/services/notifications_v2/dispatcher/worker.py",
    )
    for path in sources:
        ast.parse(read(path), filename=str(path))
