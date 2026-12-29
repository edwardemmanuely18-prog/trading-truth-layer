-- PTL recipient identity-attestation guard postcheck. Read-only.
BEGIN;
SET TRANSACTION READ ONLY;
DO $postcheck$
DECLARE
 v_grant_guard text;
 v_access_guard text;
 v_resolver text;
BEGIN
 IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_POSTCHECK_WRONG_TARGET_OR_OPERATOR';
 END IF;
 SELECT pg_get_functiondef('public.ttl_ptl_recipient_require_verified_grant_registration_v2()'::regprocedure) INTO v_grant_guard;
 SELECT pg_get_functiondef('public.ttl_ptl_recipient_access_event_registration_guard_v2()'::regprocedure) INTO v_access_guard;
 SELECT pg_get_functiondef('public.ttl_ptl_resolve_recipient_access_v2(text,text)'::regprocedure) INTO v_resolver;
 IF v_grant_guard NOT ILIKE '%APPROVER_ATTESTED%'
    OR v_grant_guard NOT ILIKE '%GRANT_ATTESTED%'
    OR v_grant_guard NOT ILIKE '%verified_by_user_id%'
    OR v_access_guard NOT ILIKE '%APPROVER_ATTESTED%'
    OR v_access_guard NOT ILIKE '%recipient_attestation_event_id%'
    OR v_resolver NOT ILIKE '%recipient_attestation_event_id%'
    OR v_resolver NOT ILIKE '%APPROVER_ATTESTED%'
    OR v_resolver NOT ILIKE '%recipient_attestation_event_id%' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_POSTCHECK_FUNCTION_CONTRACT_INVALID';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_recipient_grants_v2'::regclass
     AND t.tgfoid='public.ttl_ptl_recipient_require_verified_grant_registration_v2()'::regprocedure
     AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal)
    OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
     AND t.tgfoid='public.ttl_ptl_recipient_access_event_registration_guard_v2()'::regprocedure
     AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_POSTCHECK_TRIGGER_INVALID';
 END IF;
 IF NOT has_function_privilege('ttl_app_runtime','public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,uuid,text,integer,text,timestamptz)','EXECUTE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_POSTCHECK_PRIVILEGE_INVALID';
 END IF;
END;
$postcheck$;
SELECT current_database() AS database_name,
 current_setting('neon.branch_id',true) AS neon_branch_id,
 current_setting('neon.project_id',true) AS neon_project_id,
 current_user AS verification_role,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2 WHERE identity_assurance_level='APPROVER_ATTESTED') AS approver_attested_registrations,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2 WHERE event_type='GRANT_ATTESTED') AS grant_attestation_events,
 (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS grants_after_apply;
COMMIT;
