-- PTL recipient approver-attestation postcheck. Read-only; run after apply.
BEGIN;
SET TRANSACTION READ ONLY;
DO $postcheck$
DECLARE
 v_issue regprocedure;
 v_revoke regprocedure;
 v_issue_def text;
 v_revoke_def text;
 v_issue_owner text;
 v_revoke_owner text;
 v_resolver regprocedure;
 v_resolver_def text;
 v_resolver_owner text;
 v_resolver_secdef boolean;
 v_guard regprocedure;
 v_guard_def text;
 v_guard_owner text;
 v_guard_secdef boolean;
BEGIN
 IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_WRONG_TARGET_OR_OPERATOR';
 END IF;
 v_issue := to_regprocedure('public.ttl_ptl_issue_recipient_grant_v2(p_grant_id uuid,p_workspace_id integer,p_publication_id uuid,p_publication_version integer,p_disclosure_snapshot_id uuid,p_disclosure_sha256 text,p_audience_class text,p_purpose_code text,p_recipient_reference_sha256 text,p_recipient_registration_id uuid,p_registration_version integer,p_attestation_sha256 text,p_attestation_event_id uuid,p_token_sha256 text,p_actor_user_id integer,p_request_fingerprint text,p_expires_at timestamptz)');
 v_revoke := to_regprocedure('public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)');
 v_resolver := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
 v_guard := to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()');
 IF v_issue IS NULL OR v_revoke IS NULL OR v_resolver IS NULL OR v_guard IS NULL THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_FUNCTION_MISSING';
 END IF;
 SELECT pg_get_userbyid(proowner),pg_get_functiondef(oid) INTO v_issue_owner,v_issue_def FROM pg_proc WHERE oid=v_issue;
 SELECT pg_get_userbyid(proowner),pg_get_functiondef(oid) INTO v_revoke_owner,v_revoke_def FROM pg_proc WHERE oid=v_revoke;
 SELECT pg_get_userbyid(proowner),prosecdef,pg_get_functiondef(oid) INTO v_resolver_owner,v_resolver_secdef,v_resolver_def FROM pg_proc WHERE oid=v_resolver;
 SELECT pg_get_userbyid(proowner),prosecdef,pg_get_functiondef(oid) INTO v_guard_owner,v_guard_secdef,v_guard_def FROM pg_proc WHERE oid=v_guard;
 IF v_issue_owner <> 'neondb_owner' OR NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_issue)
    OR v_revoke_owner <> 'neondb_owner' OR NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_revoke)
    OR v_resolver_owner <> 'neondb_owner' OR v_resolver_secdef IS DISTINCT FROM true
    OR v_guard_owner <> 'neondb_owner' OR v_guard_secdef IS DISTINCT FROM false THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_OWNER_OR_SECURITY_MODE_INVALID';
 END IF;
 IF v_issue_def NOT ILIKE '%p_attestation_sha256%'
    OR v_issue_def NOT ILIKE '%p_attestation_event_id%'
    OR v_issue_def NOT ILIKE '%GRANT_ATTESTED%'
    OR v_issue_def NOT ILIKE '%recipient_attestation_event_id%'
    OR v_issue_def NOT ILIKE '%current_setting(''ttl.workspace_id''%'
    OR v_issue_def NOT ILIKE '%current_setting(''ttl.user_id''%'
    OR v_issue_def NOT ILIKE '%email_verified IS TRUE%'
    OR v_issue_def NOT ILIKE '%pg_advisory_xact_lock%' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_ISSUE_CONTRACT_INVALID';
 END IF;
 IF NOT has_function_privilege('ttl_app_runtime',v_issue,'EXECUTE')
    OR NOT has_function_privilege('ttl_app_runtime',v_revoke,'EXECUTE')
    OR EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_issue),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_issue)))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
    OR EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_revoke),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_revoke)))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_EXECUTE_ACL_INVALID';
 END IF;
 IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','DELETE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','TRUNCATE') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_DIRECT_RUNTIME_DML_PRESENT';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
                AND conname='ck_ttl_ptl_recipient_registration_assurance_v2' AND convalidated AND pg_get_constraintdef(oid) LIKE '%APPROVER_ATTESTED%')
    OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
                AND conname='ck_ttl_ptl_recipient_event_type_v2' AND convalidated AND pg_get_constraintdef(oid) LIKE '%GRANT_ATTESTED%') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_CONSTRAINT_INVALID';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='public.ttl_ptl_recipient_grants_v2'::regclass AND relrowsecurity AND relforcerowsecurity)
    OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='public.ttl_ptl_recipient_grant_events_v2'::regclass AND relrowsecurity AND relforcerowsecurity)
    OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
                   AND t.tgfoid=v_guard AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal)
    OR v_resolver_def NOT ILIKE '%registration.version_number%'
    OR v_resolver_def NOT ILIKE '%event_payload%registration_version%'
    OR v_guard_def NOT ILIKE '%registration.version_number%'
    OR v_guard_def NOT ILIKE '%FOR SHARE OF registration%' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_POSTCHECK_ACCESS_BINDING_INVALID';
 END IF;
END;
$postcheck$;
SELECT current_database() AS database_name,
 current_setting('neon.branch_id',true) AS neon_branch_id,
 current_setting('neon.project_id',true) AS neon_project_id,
 current_user AS verification_role,
 has_function_privilege('ttl_app_runtime','public.ttl_ptl_issue_recipient_grant_v2(p_grant_id uuid,p_workspace_id integer,p_publication_id uuid,p_publication_version integer,p_disclosure_snapshot_id uuid,p_disclosure_sha256 text,p_audience_class text,p_purpose_code text,p_recipient_reference_sha256 text,p_recipient_registration_id uuid,p_registration_version integer,p_attestation_sha256 text,p_attestation_event_id uuid,p_token_sha256 text,p_actor_user_id integer,p_request_fingerprint text,p_expires_at timestamptz)','EXECUTE') AS runtime_issue_execute,
 has_function_privilege('ttl_app_runtime','public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)','EXECUTE') AS runtime_revoke_execute,
 has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grants_insert,
 has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grants_column_insert,
 has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_events_insert,
 has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_events_column_insert,
 (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS grants_after_apply,
 (SELECT count(*) FROM public.ttl_ptl_recipient_grant_events_v2) AS grant_events_after_apply,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2) AS recipient_events_after_apply;
COMMIT;
