-- NOTIFICATIONS V2 / PLATFORM AUDIENCE / 029 — READ-ONLY POSTCHECK
-- Execute on neondb as neondb_owner after 028. No DDL/DML is performed.
DO $platform_audience_postcheck$
DECLARE
  v_receipt_rls boolean;
  v_receipt_force_rls boolean;
  v_inbox_rls boolean;
  v_inbox_force_rls boolean;
  v_source_rls_count integer;
  v_owner_source_policy_count integer;
  v_trigger_count integer;
  v_old_trigger_count integer;
  v_publisher_owner text;
  v_visibility_owner text;
  v_platform_visibility_execute boolean;
  v_platform_receipt_policy boolean;
  v_platform_inbox_select_policy boolean;
  v_platform_inbox_update_policy boolean;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_POSTCHECK_WRONG_DATABASE_OR_ROLE';
  END IF;

  SELECT relrowsecurity,relforcerowsecurity
    INTO v_receipt_rls,v_receipt_force_rls
    FROM pg_class WHERE oid='public.ttl_notification_event_receipts_v2'::regclass;
  SELECT relrowsecurity,relforcerowsecurity
    INTO v_inbox_rls,v_inbox_force_rls
    FROM pg_class WHERE oid='public.ttl_notifications_inbox_v2'::regclass;

  SELECT count(*) INTO v_source_rls_count
    FROM pg_class c
   WHERE c.oid IN (
     'public.ttl_feedback_items_v1'::regclass,
     'public.ttl_feedback_events_v1'::regclass,
     'public.ttl_feedback_platform_access_grants_v1'::regclass
   ) AND c.relrowsecurity AND c.relforcerowsecurity;

  SELECT count(*) INTO v_owner_source_policy_count
    FROM pg_policies
   WHERE schemaname='public'
     AND tablename IN (
       'ttl_feedback_items_v1',
       'ttl_feedback_events_v1',
       'ttl_feedback_platform_access_grants_v1'
     )
     AND policyname IN (
       'ttl_notifications_platform_feedback_owner_read_items_v2',
       'ttl_notifications_platform_feedback_owner_read_events_v2',
       'ttl_notifications_platform_feedback_owner_read_grants_v2'
     );

  SELECT EXISTS (
    SELECT 1 FROM pg_policies
     WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2'
       AND policyname='ttl_notification_event_receipts_platform_select_v2'
       AND roles @> ARRAY['ttl_app_runtime']::name[]
  ) INTO v_platform_receipt_policy;
  SELECT EXISTS (
    SELECT 1 FROM pg_policies
     WHERE schemaname='public' AND tablename='ttl_notifications_inbox_v2'
       AND policyname='ttl_notifications_inbox_platform_recipient_select_v2'
       AND roles @> ARRAY['ttl_app_runtime']::name[]
  ) INTO v_platform_inbox_select_policy;
  SELECT EXISTS (
    SELECT 1 FROM pg_policies
     WHERE schemaname='public' AND tablename='ttl_notifications_inbox_v2'
       AND policyname='ttl_notifications_inbox_platform_recipient_update_v2'
       AND roles @> ARRAY['ttl_app_runtime']::name[]
  ) INTO v_platform_inbox_update_policy;

  SELECT count(*) INTO v_trigger_count
    FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_feedback_events_v1'::regclass
     AND t.tgname='trg_ttl_notifications_after_feedback_submission_v2'
     AND NOT t.tgisinternal;
  SELECT count(*) INTO v_old_trigger_count
    FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_feedback_events_v1'::regclass
     AND t.tgname='trg_ttl_feedback_notifications_after_submission_v2'
     AND NOT t.tgisinternal;

  SELECT pg_get_userbyid(p.proowner) INTO v_publisher_owner
    FROM pg_proc p
   WHERE p.oid=to_regprocedure(
     'public.ttl_notifications_publish_feedback_submission_v2(uuid,uuid,timestamptz)'
   );
  SELECT pg_get_userbyid(p.proowner) INTO v_visibility_owner
    FROM pg_proc p
   WHERE p.oid=to_regprocedure(
     'public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)'
   );
  SELECT has_function_privilege(
    'ttl_app_runtime',
    'public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)',
    'EXECUTE'
  ) INTO v_platform_visibility_execute;

  IF NOT COALESCE(v_receipt_rls,false) OR NOT COALESCE(v_receipt_force_rls,false)
     OR NOT COALESCE(v_inbox_rls,false) OR NOT COALESCE(v_inbox_force_rls,false)
     OR v_source_rls_count <> 3
     OR v_owner_source_policy_count <> 3
     OR NOT v_platform_receipt_policy
     OR NOT v_platform_inbox_select_policy
     OR NOT v_platform_inbox_update_policy
     OR v_trigger_count <> 1
     OR v_old_trigger_count <> 0
     OR v_publisher_owner IS DISTINCT FROM 'neondb_owner'
     OR v_visibility_owner IS DISTINCT FROM 'neondb_owner'
     OR NOT v_platform_visibility_execute
     OR EXISTS (
       SELECT 1
         FROM pg_proc p
         CROSS JOIN LATERAL aclexplode(
           COALESCE(p.proacl,acldefault('f',p.proowner))
         ) a
        WHERE p.oid=to_regprocedure(
          'public.ttl_notifications_platform_receipt_visible_to_current_user_v2(uuid)'
        )
          AND a.grantee=0
          AND a.privilege_type='EXECUTE'
     )
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','SELECT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','recipient_state','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE')
     OR has_function_privilege(
       'ttl_app_runtime',
       'public.ttl_notifications_publish_feedback_submission_v2(uuid,uuid,timestamptz)',
       'EXECUTE'
     )
     OR has_function_privilege(
       'ttl_app_runtime',
       'public.ttl_notifications_after_feedback_submission_v2()',
       'EXECUTE'
     )
     OR NOT EXISTS (
       SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
          AND conname='fk_ttl_notifications_inbox_recipient_user_v2'
     )
     OR NOT EXISTS (
       SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_notifications_inbox_v2'::regclass
          AND conname='ck_ttl_notifications_inbox_scope_template_v2'
     )
     OR to_regclass('public.uq_ttl_notification_event_receipt_platform_idempotency_v2') IS NULL
     OR to_regclass('public.uq_ttl_notifications_inbox_platform_recipient_v2') IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_AUDIENCE_POSTCHECK_FAILED';
  END IF;

  RAISE NOTICE 'NOTIFICATIONS_PLATFORM_AUDIENCE_POSTCHECK=PASS';
END
$platform_audience_postcheck$;

SELECT
  (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_notification_event_receipts_v2'::regclass)
       AS receipt_rls_forced,
  (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_notifications_inbox_v2'::regclass)
       AS inbox_rls_forced,
  (SELECT count(*) FROM pg_trigger
    WHERE tgrelid='public.ttl_feedback_events_v1'::regclass
      AND tgname='trg_ttl_notifications_after_feedback_submission_v2'
      AND NOT tgisinternal) AS shared_feedback_trigger_count,
  (SELECT count(*) FROM pg_trigger
    WHERE tgrelid='public.ttl_feedback_events_v1'::regclass
      AND tgname='trg_ttl_feedback_notifications_after_submission_v2'
      AND NOT tgisinternal) AS obsolete_feedback_trigger_count,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','SELECT') AS runtime_inbox_select,
  has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','recipient_state','UPDATE') AS runtime_recipient_state_update,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT') AS runtime_direct_insert_denied,
  has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE') AS runtime_delete_denied,
  to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL AS legacy_projection_retained;
