-- NOTIFICATIONS V2 / PLATFORM SOURCE PROJECTOR / 032 — READ-ONLY POSTCHECK
-- Run on neondb as neondb_owner after 031. This check supersedes the 029
-- trigger-name expectations because 031 moves Feedback Centre SUBMITTED events
-- from the synchronous inbox publisher into the existing durable source outbox.

DO $platform_projector_postcheck$
DECLARE
  v_required_columns integer;
  v_forced_rls boolean;
  v_trigger_count integer;
  v_previous_feedback_trigger_count integer;
  v_obsolete_feedback_trigger_count integer;
  v_append_owner text;
  v_trigger_owner text;
  v_grant_check_owner text;
  v_next_owner text;
  v_project_owner text;
  v_append_security_definer boolean;
  v_trigger_security_definer boolean;
  v_grant_security_definer boolean;
  v_next_security_definer boolean;
  v_project_security_definer boolean;
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_WRONG_DATABASE_OR_ROLE';
  END IF;

  SELECT count(*) INTO v_required_columns
    FROM information_schema.columns
   WHERE table_schema='public'
     AND (
       (table_name='ttl_notification_source_event_outbox_v2' AND column_name='scope_kind')
       OR (table_name='ttl_notification_source_event_recipients_v2' AND column_name IN
         ('scope_kind','platform_access_grant_id','platform_grant_version'))
     );
  IF v_required_columns<>4 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_COLUMNS_INVALID';
  END IF;

  SELECT COALESCE(bool_and(c.relrowsecurity AND c.relforcerowsecurity),false)
    INTO v_forced_rls
    FROM pg_class c
   WHERE c.oid IN (
     'public.ttl_notification_source_event_outbox_v2'::regclass,
     'public.ttl_notification_source_event_recipients_v2'::regclass
   );
  IF NOT v_forced_rls THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_RLS_INVALID';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_scope_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_domain_type_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_actor_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND conname='ck_ttl_notification_source_event_recipient_policy_pair_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_recipients_v2'::regclass
       AND conname='ck_ttl_notification_source_recipient_scope_v2'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_notification_source_event_recipients_v2'::regclass
       AND conname='fk_ttl_notification_source_recipient_platform_grant_v2'
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_CONSTRAINTS_INVALID';
  END IF;

  IF to_regclass('public.uq_ttl_notification_source_event_platform_idempotency_v2') IS NULL
     OR to_regclass('public.uq_ttl_notification_source_event_platform_key_v2') IS NULL
     OR to_regclass('public.uq_ttl_notification_source_recipient_platform_user_v2') IS NULL
     OR to_regclass('public.uq_ttl_notification_event_receipt_platform_idempotency_v2') IS NULL
     OR to_regclass('public.uq_ttl_notifications_inbox_platform_recipient_v2') IS NULL THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_INDEXES_INVALID';
  END IF;

  SELECT count(*) INTO v_trigger_count
    FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_feedback_events_v1'::regclass
     AND t.tgname='trg_ttl_notifications_feedback_after_submission_v2'
     AND NOT t.tgisinternal;
  SELECT count(*) INTO v_previous_feedback_trigger_count
    FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_feedback_events_v1'::regclass
     AND t.tgname='trg_ttl_notifications_after_feedback_submission_v2'
     AND NOT t.tgisinternal;
  SELECT count(*) INTO v_obsolete_feedback_trigger_count
    FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_feedback_events_v1'::regclass
     AND t.tgname='trg_ttl_feedback_notifications_after_submission_v2'
     AND NOT t.tgisinternal;
  IF v_trigger_count<>1 OR v_previous_feedback_trigger_count<>0 OR v_obsolete_feedback_trigger_count<>0 THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_TRIGGER_INVALID';
  END IF;

  SELECT pg_get_userbyid(p.proowner),p.prosecdef INTO v_append_owner,v_append_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure('public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)');
  SELECT pg_get_userbyid(p.proowner),p.prosecdef INTO v_trigger_owner,v_trigger_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure('public.ttl_notifications_feedback_after_submission_v2()');
  SELECT pg_get_userbyid(p.proowner),p.prosecdef INTO v_grant_check_owner,v_grant_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure('public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)');
  SELECT pg_get_userbyid(p.proowner),p.prosecdef INTO v_next_owner,v_next_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure('public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)');
  SELECT pg_get_userbyid(p.proowner),p.prosecdef INTO v_project_owner,v_project_security_definer
    FROM pg_proc p
   WHERE p.oid=to_regprocedure('public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)');

  IF v_append_owner IS DISTINCT FROM 'neondb_owner' OR NOT COALESCE(v_append_security_definer,false)
     OR v_trigger_owner IS DISTINCT FROM 'neondb_owner' OR NOT COALESCE(v_trigger_security_definer,false)
     OR v_grant_check_owner IS DISTINCT FROM 'neondb_owner' OR NOT COALESCE(v_grant_security_definer,false)
     OR v_next_owner IS DISTINCT FROM 'neondb_owner' OR NOT COALESCE(v_next_security_definer,false)
     OR v_project_owner IS DISTINCT FROM 'neondb_owner' OR NOT COALESCE(v_project_security_definer,false) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_FUNCTION_OWNERSHIP_INVALID';
  END IF;

  IF EXISTS (
       SELECT 1 FROM pg_proc p
       CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
        WHERE p.oid=to_regprocedure('public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)')
          AND a.grantee=0 AND a.privilege_type='EXECUTE'
     )
     OR has_function_privilege('ttl_app_runtime','public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)','EXECUTE')
     OR has_function_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)','EXECUTE')
     OR has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)','EXECUTE')
     OR EXISTS (
       SELECT 1 FROM pg_proc p
       CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
        WHERE p.oid=to_regprocedure('public.ttl_notifications_feedback_after_submission_v2()')
          AND a.grantee=0 AND a.privilege_type='EXECUTE'
     )
     OR has_function_privilege('ttl_app_runtime','public.ttl_notifications_feedback_after_submission_v2()','EXECUTE')
     OR has_function_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_feedback_after_submission_v2()','EXECUTE')
     OR has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_feedback_after_submission_v2()','EXECUTE') THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_PUBLISHER_GRANTS_INVALID';
  END IF;

  IF NOT has_function_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)','EXECUTE')
     OR EXISTS (
       SELECT 1 FROM pg_proc p
       CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
        WHERE p.oid=to_regprocedure('public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)')
          AND a.grantee=0 AND a.privilege_type='EXECUTE'
     )
     OR has_function_privilege('ttl_app_runtime','public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)','EXECUTE')
     OR has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)','EXECUTE')
     OR NOT has_function_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)','EXECUTE')
     OR NOT has_function_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)','EXECUTE')
     OR has_function_privilege('ttl_app_runtime','public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)','EXECUTE')
     OR has_function_privilege('ttl_app_runtime','public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)','EXECUTE')
     OR has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)','EXECUTE')
     OR has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)','EXECUTE') THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_WORKER_GRANTS_INVALID';
  END IF;

  IF has_table_privilege('ttl_notifications_source_projector_worker','public.ttl_notification_source_event_outbox_v2','INSERT')
     OR has_table_privilege('ttl_notifications_source_projector_worker','public.ttl_notification_source_event_recipients_v2','INSERT')
     OR has_table_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_inbox_v2','INSERT')
     OR has_table_privilege('ttl_notifications_source_projector_worker','public.ttl_notifications_inbox_v2','DELETE') THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK_WORKER_TABLE_GRANTS_INVALID';
  END IF;

  RAISE NOTICE 'NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK=PASS';
END
$platform_projector_postcheck$;

SELECT
  (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.ttl_notification_source_event_outbox_v2'::regclass) AS outbox_rls_forced,
  (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.ttl_notification_source_event_recipients_v2'::regclass) AS recipients_rls_forced,
  (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.ttl_feedback_events_v1'::regclass AND tgname='trg_ttl_notifications_feedback_after_submission_v2' AND NOT tgisinternal) AS platform_source_trigger_count,
  (SELECT count(*) FROM public.ttl_notification_source_event_outbox_v2 WHERE scope_kind='WORKSPACE') AS workspace_source_events,
  (SELECT count(*) FROM public.ttl_notification_source_event_recipients_v2 WHERE scope_kind='WORKSPACE') AS workspace_recipient_snapshots;
