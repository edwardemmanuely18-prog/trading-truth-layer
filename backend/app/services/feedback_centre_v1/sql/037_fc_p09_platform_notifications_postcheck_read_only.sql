-- FC-P09 / 037 — Platform-scoped Feedback Centre notification postcheck.
-- READ ONLY. Execute as neondb_owner after the apply script.

DO $fc_p09_postcheck$
DECLARE
  v_policies integer;
  v_rls boolean;
  v_force_rls boolean;
  v_function_owner text;
  v_trigger_count integer;
  v_source_policy_count integer;
  v_source_rls_count integer;
BEGIN
  SELECT c.relrowsecurity, c.relforcerowsecurity
    INTO v_rls, v_force_rls
    FROM pg_class c
   WHERE c.oid='public.ttl_platform_notifications_v2'::regclass;
  SELECT count(*) INTO v_policies
    FROM pg_policies
   WHERE schemaname='public'
     AND tablename='ttl_platform_notifications_v2'
     AND policyname IN (
       'ttl_platform_notifications_owner_v2',
       'ttl_platform_notifications_recipient_read_v2',
       'ttl_platform_notifications_recipient_update_v2'
     );
  SELECT pg_get_userbyid(p.proowner) INTO v_function_owner
    FROM pg_proc p
   WHERE p.oid=to_regprocedure(
     'public.ttl_feedback_notifications_publish_submission_v2(uuid)'
   );

  SELECT count(*) INTO v_trigger_count
    FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_feedback_events_v1'::regclass
     AND t.tgname='trg_ttl_feedback_notifications_after_submission_v2'
     AND NOT t.tgisinternal;

  SELECT count(*) INTO v_source_policy_count
    FROM pg_policies
   WHERE schemaname='public'
     AND tablename IN ('ttl_feedback_items_v1','ttl_feedback_events_v1','ttl_feedback_platform_access_grants_v1')
     AND policyname IN (
       'ttl_feedback_platform_notifications_owner_read_items_v2',
       'ttl_feedback_platform_notifications_owner_read_events_v2',
       'ttl_feedback_platform_notifications_owner_read_grants_v2'
     );

  SELECT count(*) INTO v_source_rls_count
    FROM pg_class c
   WHERE c.oid IN (
     'public.ttl_feedback_items_v1'::regclass,
     'public.ttl_feedback_events_v1'::regclass,
     'public.ttl_feedback_platform_access_grants_v1'::regclass
   )
     AND c.relrowsecurity AND c.relforcerowsecurity;

  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_force_rls,false)
     OR v_source_rls_count <> 3
     OR v_policies <> 3
     OR v_trigger_count <> 1
     OR v_source_policy_count <> 3
     OR v_function_owner <> 'neondb_owner'
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','SELECT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','recipient_state','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','DELETE')
     OR has_function_privilege(
       'ttl_app_runtime',
       'public.ttl_feedback_notifications_publish_submission_v2(uuid)',
       'EXECUTE'
     )
     OR has_function_privilege(
       'ttl_app_runtime',
       'public.ttl_feedback_notifications_after_event_v2()',
       'EXECUTE'
     ) THEN
    RAISE EXCEPTION 'FC_P09_PLATFORM_NOTIFICATIONS_POSTCHECK_FAILED';
  END IF;

  RAISE NOTICE 'FC_P09_PLATFORM_NOTIFICATIONS_POSTCHECK=PASS';
END
$fc_p09_postcheck$;

SELECT
  c.relrowsecurity AS row_level_security_enabled,
  c.relforcerowsecurity AS row_level_security_forced,
  (SELECT count(*) FROM pg_policies p
    WHERE p.schemaname='public'
      AND p.tablename='ttl_platform_notifications_v2') AS policy_count,
  has_table_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','SELECT') AS runtime_select,
  has_column_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','recipient_state','UPDATE') AS runtime_state_update,
  has_table_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','INSERT') AS runtime_insert_denied,
  has_table_privilege('ttl_app_runtime','public.ttl_platform_notifications_v2','DELETE') AS runtime_delete_denied
FROM pg_class c
WHERE c.oid='public.ttl_platform_notifications_v2'::regclass;
