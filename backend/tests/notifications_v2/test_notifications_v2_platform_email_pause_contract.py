from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_platform_email_pause_migration_defaults_closed_and_keeps_policy_table_private():
    sql_dir = ROOT / "app/services/notifications_v2/sql"
    apply_sql = (sql_dir / "038_notifications_v2_platform_email_pause_apply.sql").read_text(encoding="utf-8")
    assert "workspace_email_enabled boolean NOT NULL DEFAULT false" in apply_sql
    assert "ENABLE ROW LEVEL SECURITY" in apply_sql
    assert "FORCE ROW LEVEL SECURITY" in apply_sql
    assert "REVOKE ALL ON TABLE public.ttl_notifications_platform_delivery_policy_v2 FROM ttl_app_runtime" in apply_sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_workspace_email_available_v2() TO ttl_app_runtime" in apply_sql
    assert "UPDATE public.ttl_workspace_notification_policies_v2" in apply_sql
    assert "SET email_enabled = false" in apply_sql
    assert "PLATFORM_EMAIL_PAUSED" in apply_sql
    assert "ttl_user_notification_preferences_v2" not in apply_sql.split("UPDATE public.ttl_workspace_notification_policies_v2", 1)[1].split(
        "-- Close active email work", 1
    )[0]


def test_enqueue_and_claim_paths_both_enforce_platform_pause_without_disabling_in_app():
    sql_dir = ROOT / "app/services/notifications_v2/sql"
    apply_sql = (sql_dir / "038_notifications_v2_platform_email_pause_apply.sql").read_text(encoding="utf-8")
    enqueue_start = apply_sql.index("CREATE OR REPLACE FUNCTION public.ttl_notifications_enqueue_recipient_v2")
    claim_start = apply_sql.index("CREATE OR REPLACE FUNCTION public.ttl_notifications_claim_next_email_delivery_v2")
    enqueue = apply_sql[enqueue_start:claim_start]
    claim = apply_sql[claim_start:]
    assert "v_platform_email_enabled := public.ttl_notifications_workspace_email_available_v2();" in enqueue
    assert "v_email_eligible := v_platform_email_enabled AND v_workspace_email_enabled AND v_user_email_enabled;" in enqueue
    assert "INSERT INTO public.ttl_notifications_inbox_v2" in enqueue
    assert "IF NOT public.ttl_notifications_workspace_email_available_v2() THEN" in claim
    assert "RETURN;" in claim


def test_workspace_policy_api_reports_effective_email_availability_and_rejects_reenable():
    source = (ROOT / "app/services/notifications_v2/inbox/service.py").read_text(encoding="utf-8")
    assert "def _workspace_email_delivery_available(db: Session) -> bool:" in source
    assert "public.ttl_notifications_workspace_email_available_v2()" in source
    assert '"email_delivery_available": email_delivery_available' in source
    assert 'if updates.get("email_enabled") is True and not email_delivery_available:' in source
    assert "Workspace email notifications are currently disabled platform-wide." in source
