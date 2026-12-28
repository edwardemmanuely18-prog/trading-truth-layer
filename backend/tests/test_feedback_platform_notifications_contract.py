from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
FC_SQL = BACKEND_ROOT / "app" / "services" / "feedback_centre_v1" / "sql"


def test_platform_feedback_notification_migration_is_additive_and_recipient_scoped():
    preflight = (FC_SQL / "035_fc_p09_platform_notifications_preflight_read_only.sql").read_text()
    apply = (FC_SQL / "036_fc_p09_platform_notifications_apply.sql").read_text()
    postcheck = (FC_SQL / "037_fc_p09_platform_notifications_postcheck_read_only.sql").read_text()

    assert "CREATE TABLE public.ttl_platform_notifications_v2" in apply
    assert "ttl_feedback_platform_notifications_owner_read_items_v2" in apply
    assert "ttl_feedback_platform_notifications_owner_read_events_v2" in apply
    assert "ttl_feedback_platform_notifications_owner_read_grants_v2" in apply
    assert "ENABLE ROW LEVEL SECURITY" in apply
    assert "FORCE ROW LEVEL SECURITY" in apply
    assert "recipient_user_id = NULLIF(current_setting('ttl.user_id', true),'')::integer" in apply
    assert "ttl.feedback_platform_access" in apply
    assert "GRANT SELECT ON TABLE public.ttl_platform_notifications_v2 TO ttl_app_runtime" in apply
    assert "GRANT UPDATE (recipient_state, read_at, archived_at, updated_at)" in apply
    assert "GRANT INSERT" not in apply
    assert "GRANT DELETE" not in apply
    assert "ON CONFLICT (source_domain, source_event_id, recipient_user_id) DO NOTHING" in apply
    assert "g.capability_code='feedback.triage'" in apply
    assert "g.grant_status='ACTIVE'" in apply
    assert "u.email_verified IS TRUE" in apply
    assert "g.user_id <> v_item.submitter_user_id" not in apply
    assert "feedback_type_code='security_privacy'" in apply
    assert "FC_P09_PLATFORM_NOTIFICATIONS_POSTCHECK=PASS" in postcheck
    assert "CREATE POLICY" not in preflight.upper()
    assert "CREATE TABLE" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "CREATE TABLE" not in preflight.upper()
    assert "CREATE POLICY" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()


def test_platform_feedback_notification_sql_publisher_requires_canonical_submission_event():
    apply = (FC_SQL / "036_fc_p09_platform_notifications_apply.sql").read_text()
    assert "ttl_feedback_notifications_publish_submission_v2" in apply
    assert "e.event_code='SUBMITTED'" in apply
    assert "e.actor_user_id=v_item.submitter_user_id" in apply
    assert "v_item.workflow_status <> 'RECEIVED'" in apply
    assert "SECURITY DEFINER" in apply
    assert "SET search_path TO 'pg_catalog', 'public'" in apply
    assert "REVOKE ALL ON FUNCTION public.ttl_feedback_notifications_publish_submission_v2(uuid)" in apply
    assert "GRANT EXECUTE" not in apply
    assert "CREATE TRIGGER trg_ttl_feedback_notifications_after_submission_v2" in apply
    assert "SECURITY DEFINER" in apply
