from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
FC_SQL = BACKEND_ROOT / "app" / "services" / "feedback_centre_v1" / "sql"
NOTIFICATIONS_SQL = BACKEND_ROOT / "app" / "services" / "notifications_v2" / "sql"


def test_feedback_alerts_use_shared_notifications_v2_storage():
    preflight = (FC_SQL / "035_fc_p09_platform_notifications_preflight_read_only.sql").read_text()
    legacy_apply = (FC_SQL / "036_fc_p09_platform_notifications_apply.sql").read_text()
    postcheck = (FC_SQL / "037_fc_p09_platform_notifications_postcheck_read_only.sql").read_text()
    preflight_shared = (NOTIFICATIONS_SQL / "027_notifications_v2_platform_audience_preflight_read_only.sql").read_text()
    apply_shared = (NOTIFICATIONS_SQL / "028_notifications_v2_platform_audience_apply.sql").read_text()

    # The former FC-P09 apply entry point must never create a second inbox table.
    assert "FC_P09_SHARED_NOTIFICATIONS_V2_028_OWNS_PLATFORM_INBOX" in legacy_apply
    assert "CREATE TABLE public.ttl_platform_notifications_v2" not in legacy_apply
    assert "ttl_platform_notifications_v2" not in postcheck or "legacy_projection_retained" in postcheck

    # Platform and workspace audiences share the same receipt and inbox tables.
    assert "ADD COLUMN scope_kind varchar(16) NOT NULL DEFAULT 'WORKSPACE'" in apply_shared
    assert "ALTER COLUMN workspace_id DROP NOT NULL" in apply_shared
    assert "scope_kind='WORKSPACE' AND workspace_id IS NOT NULL" in apply_shared
    assert "scope_kind='PLATFORM' AND workspace_id IS NULL" in apply_shared
    assert "template_key='workspace_notice_v1'" in apply_shared
    assert "template_key='platform_notice_v1'" in apply_shared
    assert "CREATE POLICY ttl_notifications_inbox_platform_recipient_select_v2" in apply_shared
    assert "CREATE POLICY ttl_notifications_inbox_platform_recipient_update_v2" in apply_shared
    assert "recipient_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer" in apply_shared
    assert "ttl.feedback_platform_access" in apply_shared
    assert "uq_ttl_notifications_inbox_platform_recipient_v2" in apply_shared

    # If the legacy projection exists, import its recipient state and keep it.
    assert "INSERT INTO public.ttl_notifications_inbox_v2" in apply_shared
    # Allocate new shared inbox IDs rather than copying legacy UUIDs into the
    # globally keyed Notifications V2 table; preserve recipient state/timestamps.
    assert "l.notification_id" not in apply_shared
    assert "notification_id,scope_kind" not in apply_shared
    assert "l.recipient_state" in apply_shared
    assert "DROP TABLE" not in apply_shared.upper()
    assert "DROP TRIGGER IF EXISTS trg_ttl_feedback_notifications_after_submission_v2" in apply_shared

    # FC-P09's replacement preflight/postcheck are read-only and direct operators
    # to the single shared Notifications V2 migration.
    assert "NOTIFICATIONS_V2_027_028" in preflight
    assert "CREATE TABLE" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "CREATE POLICY" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()


def test_shared_feedback_publisher_uses_the_canonical_submission_event_and_safe_recipient_scope():
    apply_shared = (NOTIFICATIONS_SQL / "028_notifications_v2_platform_audience_apply.sql").read_text()

    assert "ttl_notifications_publish_feedback_submission_v2" in apply_shared
    assert "e.event_id=p_event_id" in apply_shared
    assert "e.event_code='SUBMITTED'" in apply_shared
    assert "SELECT i.feedback_id,i.workspace_id,i.submitter_user_id" in apply_shared
    assert "e.actor_kind='CUSTOMER'" in apply_shared
    assert "e.actor_user_id=v_item.submitter_user_id" in apply_shared
    assert "e.visibility_class='CUSTOMER_VISIBLE'" in apply_shared
    assert "v_item.workflow_status <> 'RECEIVED'" in apply_shared
    assert "SECURITY DEFINER" in apply_shared
    assert "SET search_path TO 'pg_catalog','public'" in apply_shared
    assert "REVOKE ALL ON FUNCTION public.ttl_notifications_publish_feedback_submission_v2" in apply_shared
    assert "g.capability_code='feedback.triage'" in apply_shared
    assert "g.grant_status='ACTIVE'" in apply_shared
    assert "g.effective_from <= transaction_timestamp()" in apply_shared
    assert "g.revoked_at IS NULL" in apply_shared
    assert "u.email_verified IS TRUE" in apply_shared
    assert "feedback_type_code='security_privacy'" in apply_shared
    assert "'platform_notice_v1'" in apply_shared
    assert "ON CONFLICT (receipt_id,recipient_user_id) WHERE scope_kind='PLATFORM' DO NOTHING" in apply_shared
    assert "CREATE TRIGGER trg_ttl_notifications_after_feedback_submission_v2" in apply_shared



def test_platform_audience_postcheck_verifies_shared_inbox_security_boundary():
    postcheck = (
        NOTIFICATIONS_SQL
        / "029_notifications_v2_platform_audience_postcheck_read_only.sql"
    ).read_text()

    assert "NOTIFICATIONS_PLATFORM_AUDIENCE_POSTCHECK=PASS" in postcheck
    assert "relforcerowsecurity" in postcheck
    assert "ttl_notifications_inbox_platform_recipient_select_v2" in postcheck
    assert "ttl_notifications_inbox_platform_recipient_update_v2" in postcheck
    assert "ttl_notifications_platform_receipt_visible_to_current_user_v2" in postcheck
    assert "fk_ttl_notifications_inbox_recipient_user_v2" in postcheck
    assert "ck_ttl_notifications_inbox_scope_template_v2" in postcheck
    assert "obsolete_feedback_trigger_count" in postcheck
    assert "runtime_direct_insert_denied" in postcheck
    assert "runtime_delete_denied" in postcheck
    assert "CREATE POLICY" not in postcheck.upper()
    assert "ALTER TABLE" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()



def test_platform_audience_preflight_fails_closed_before_partial_or_unsafe_apply():
    preflight = (
        NOTIFICATIONS_SQL
        / "027_notifications_v2_platform_audience_preflight_read_only.sql"
    ).read_text()

    assert "NOTIFICATIONS_PLATFORM_POSTGRESQL_16_REQUIRED" in preflight
    assert "email_verified" in preflight
    assert "NOTIFICATIONS_PLATFORM_SOURCE_COLUMN_CONTRACT_INVALID" in preflight
    assert "relrowsecurity" in preflight
    assert "relforcerowsecurity" in preflight
    assert "scope_kind_columns_already_present" in preflight
    assert "platform_inbox_constraints_already_present" in preflight
    assert "platform_inbox_indexes_already_present" in preflight
    assert "current_user <> 'neondb_owner'" in preflight
    assert "CREATE TABLE" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "CREATE POLICY" not in preflight.upper()



def test_customer_visible_staff_replies_publish_safe_workspace_notifications():
    preflight = (FC_SQL / "038_fc_p10_customer_reply_notifications_preflight_read_only.sql").read_text()
    apply = (FC_SQL / "039_fc_p10_customer_reply_notifications_apply.sql").read_text()
    postcheck = (FC_SQL / "040_fc_p10_customer_reply_notifications_postcheck_read_only.sql").read_text()

    # Preflight and postcheck are inspection-only and require the shared inbox.
    assert "FC_P10_CUSTOMER_REPLY_NOTIFICATION_PREFLIGHT=PASS" in preflight
    assert "CREATE " not in preflight.upper()
    assert "ALTER " not in preflight.upper()
    assert "INSERT " not in preflight.upper()
    assert "UPDATE " not in preflight.upper()
    assert "FC_P10_CUSTOMER_REPLY_NOTIFICATION_POSTCHECK=PASS" in postcheck
    assert "CREATE " not in postcheck.upper()
    assert "ALTER " not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()

    # The publisher is a fixed-search-path SECURITY DEFINER owned by the DB owner.
    assert "CREATE OR REPLACE FUNCTION public.ttl_notifications_publish_feedback_customer_response_v2" in apply
    assert "SECURITY DEFINER" in apply
    assert "SET search_path TO 'pg_catalog','public'" in apply
    assert "ALTER FUNCTION public.ttl_notifications_publish_feedback_customer_response_v2" in apply
    assert "FROM PUBLIC,ttl_app_runtime" in apply
    assert "CREATE TRIGGER trg_ttl_notifications_after_feedback_staff_response_v2" in apply
    assert "WHEN (NEW.author_kind='TTL_STAFF' AND NEW.visibility_class='CUSTOMER_VISIBLE')" in apply

    # Recipient identity and content classification come only from the source item/message.
    assert "i.submitter_user_id" in apply
    assert "m.author_user_id" in apply
    assert "m.author_kind" in apply
    assert "m.visibility_class" in apply
    assert "m.created_at" in apply
    assert "i.allow_contact" in apply
    assert "IF v_allow_contact" in apply
    assert "v_author_kind IS DISTINCT FROM 'TTL_STAFF'" in apply
    assert "v_visibility_class IS DISTINCT FROM 'CUSTOMER_VISIBLE'" in apply
    assert "v_submitter_user_id=p_actor_user_id" in apply

    # The receipt is deterministic and the inbox targets only the original submitter.
    assert "'feedback-response:' || p_message_id::text" in apply
    assert "'FEEDBACK_CUSTOMER_RESPONSE_SENT'" in apply
    assert "'INTERNAL_USER',p_actor_user_id::text" in apply
    assert "nobody" not in apply.lower()
    assert "v_submitter_user_id" in apply
    assert "m.user_id=v_submitter_user_id" in apply
    assert "COALESCE(wp.notifications_enabled,true)" in apply
    assert "COALESCE(wp.in_app_enabled,true)" in apply
    assert "COALESCE(up.in_app_enabled,true)" in apply
    assert "'TTL staff replied to your feedback'" in apply
    assert "A reply is available for feedback " in apply

    # Message bodies never enter notification receipt or inbox content, and no
    # email outbox is written by this in-app-only notification contract.
    assert "body_text" not in apply.lower()
    assert "ttl_notification_delivery_outbox_v2" not in apply
    assert "email_delivery" not in apply.lower()
    assert "INTO public.ttl_notifications_inbox_v2" in apply
    assert "ON CONFLICT (workspace_id,receipt_id,recipient_user_id) DO NOTHING" in apply

    # Existing customer-visible TTL staff replies are backfilled through the
    # same idempotent publisher before the transaction commits.
    assert "DO $fc_p10_backfill$" in apply
    assert "WHERE m.author_kind='TTL_STAFF'" in apply
    assert "AND m.visibility_class='CUSTOMER_VISIBLE'" in apply
    assert "PERFORM public.ttl_notifications_publish_feedback_customer_response_v2(" in apply
    assert "v_missing_receipts<>0" in postcheck
    assert "v_missing_inbox<>0" in postcheck
    assert "ttl.notifications_inbox_v2" not in postcheck.lower() or "ttl_notifications_inbox_v2" in postcheck



def test_customer_reply_notification_postcheck_accounts_for_contact_consent_and_self_replies():
    apply = (FC_SQL / "039_fc_p10_customer_reply_notifications_apply.sql").read_text()
    postcheck = (FC_SQL / "040_fc_p10_customer_reply_notifications_postcheck_read_only.sql").read_text()
    preflight = (FC_SQL / "038_fc_p10_customer_reply_notifications_preflight_read_only.sql").read_text()

    assert "i.allow_contact" in apply
    assert "IF v_allow_contact" in apply
    assert "allow_contact" in preflight
    assert "m.author_user_id<>i.submitter_user_id" in postcheck
    assert "i.allow_contact IS TRUE" in postcheck



def test_customer_reply_notification_postcheck_accounts_for_contact_consent_and_self_replies():
    apply = (FC_SQL / "039_fc_p10_customer_reply_notifications_apply.sql").read_text()
    postcheck = (FC_SQL / "040_fc_p10_customer_reply_notifications_postcheck_read_only.sql").read_text()
    preflight = (FC_SQL / "038_fc_p10_customer_reply_notifications_preflight_read_only.sql").read_text()

    assert "i.allow_contact" in apply
    assert "IF v_allow_contact" in apply
    assert "allow_contact" in preflight
    assert "i.allow_contact IS TRUE" in postcheck
    assert "m.author_user_id<>i.submitter_user_id" in postcheck

    missing_receipts = postcheck.split("SELECT count(*) INTO v_missing_receipts", 1)[1].split(
        "SELECT count(*) INTO v_missing_inbox", 1
    )[0]
    assert "i.allow_contact IS TRUE" in missing_receipts
    assert "m.author_user_id<>i.submitter_user_id" in missing_receipts
