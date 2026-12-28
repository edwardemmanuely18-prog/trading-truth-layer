-- FC-P10 / 038 — READ-ONLY preflight for customer-facing TTL staff reply notifications.
-- Requires the shared Notifications V2 receipt/inbox tables; creates no objects and changes no data.
DO $fc_p10_preflight$
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls
  ) THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_OWNER_MUST_BYPASS_RLS';
  END IF;

  IF to_regclass('public.ttl_feedback_messages_v1') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
     OR to_regclass('public.ttl_notifications_inbox_v2') IS NULL
     OR to_regclass('public.ttl_workspace_notification_policies_v2') IS NULL
     OR to_regclass('public.ttl_user_notification_preferences_v2') IS NULL
     OR to_regclass('public.workspace_memberships') IS NULL THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_REQUIRED_TABLE_MISSING';
  END IF;

  IF (
    SELECT count(*) FROM information_schema.columns
    WHERE table_schema='public'
      AND (
        (table_name='ttl_feedback_messages_v1' AND column_name IN
          ('message_id','feedback_id','workspace_id','author_user_id','author_kind','visibility_class','created_at'))
        OR (table_name='ttl_feedback_items_v1' AND column_name IN
          ('feedback_id','workspace_id','submitter_user_id','public_reference','allow_contact','contact_channel'))
        OR (table_name='ttl_notification_event_receipts_v2' AND column_name IN
          ('receipt_id','scope_kind','workspace_id','source_domain','source_event_id','schema_version',
           'source_event_type','source_entity_type','source_entity_id','occurred_at','actor_kind','actor_id',
           'severity','visibility_class','correlation_id','causation_id','safe_context_json','payload_sha256'))
        OR (table_name='ttl_notifications_inbox_v2' AND column_name IN
          ('workspace_id','scope_kind','receipt_id','recipient_user_id','template_key','title_text',
           'summary_text','in_app_visible','recipient_state'))
        OR (table_name='ttl_workspace_notification_policies_v2' AND column_name IN
          ('workspace_id','notifications_enabled','in_app_enabled'))
        OR (table_name='ttl_user_notification_preferences_v2' AND column_name IN
          ('workspace_id','user_id','in_app_enabled'))
        OR (table_name='workspace_memberships' AND column_name IN
          ('workspace_id','user_id','membership_status'))
      )
  ) < 7+6+18+9+3+3+3 THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_REQUIRED_COLUMN_CONTRACT_INVALID';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_class
    WHERE oid='public.ttl_notification_event_receipts_v2'::regclass
      AND relrowsecurity AND relforcerowsecurity
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_class
    WHERE oid='public.ttl_notifications_inbox_v2'::regclass
      AND relrowsecurity AND relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_NOTIFICATIONS_RLS_MUST_REMAIN_FORCED';
  END IF;

  IF NOT has_table_privilege('neondb_owner','public.ttl_feedback_messages_v1','SELECT')
     OR NOT has_table_privilege('neondb_owner','public.ttl_feedback_items_v1','SELECT')
     OR NOT has_table_privilege('neondb_owner','public.ttl_notification_event_receipts_v2','SELECT')
     OR NOT has_table_privilege('neondb_owner','public.ttl_notification_event_receipts_v2','INSERT')
     OR NOT has_table_privilege('neondb_owner','public.ttl_notifications_inbox_v2','INSERT')
     OR NOT has_table_privilege('neondb_owner','public.ttl_workspace_notification_policies_v2','SELECT')
     OR NOT has_table_privilege('neondb_owner','public.ttl_user_notification_preferences_v2','SELECT')
     OR NOT has_table_privilege('neondb_owner','public.workspace_memberships','SELECT') THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_OWNER_TABLE_PRIVILEGES_INVALID';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE') THEN
    RAISE EXCEPTION 'FC_P10_CUSTOMER_REPLY_RUNTIME_INBOX_PRIVILEGES_INVALID';
  END IF;

  RAISE NOTICE 'FC_P10_CUSTOMER_REPLY_NOTIFICATION_PREFLIGHT=PASS';
END
$fc_p10_preflight$;

SELECT
  (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_notification_event_receipts_v2'::regclass) AS receipt_rls_forced,
  (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_notifications_inbox_v2'::regclass) AS inbox_rls_forced,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','SELECT') AS runtime_inbox_select,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT') AS runtime_direct_insert_denied,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE') AS runtime_delete_denied,
  (SELECT count(*) FROM pg_trigger
    WHERE tgrelid='public.ttl_feedback_messages_v1'::regclass
      AND tgname='trg_ttl_notifications_after_feedback_staff_response_v2'
      AND NOT tgisinternal) AS existing_staff_reply_trigger_count,
  to_regprocedure('public.ttl_notifications_publish_feedback_customer_response_v2(uuid,uuid,integer,integer,timestamptz)')
    IS NOT NULL AS existing_staff_reply_publisher;