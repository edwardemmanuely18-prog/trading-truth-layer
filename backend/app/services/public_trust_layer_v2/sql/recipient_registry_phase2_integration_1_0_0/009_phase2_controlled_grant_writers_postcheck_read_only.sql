-- TTL PTL D08 controlled-writer postcheck. Read-only; exact acceptance target only.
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
    v_resolver_security_definer boolean;
    v_trigger regprocedure;
    v_trigger_def text;
    v_trigger_owner text;
    v_trigger_security_definer boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_WRONG_TARGET_OR_OPERATOR';
    END IF;
    v_issue := to_regprocedure('public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz)');
    v_revoke := to_regprocedure('public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)');
    IF v_issue IS NULL OR v_revoke IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_WRITER_FUNCTION_MISSING';
    END IF;
    SELECT pg_get_userbyid(p.proowner), pg_get_functiondef(p.oid)
      INTO v_issue_owner, v_issue_def FROM pg_proc p WHERE p.oid=v_issue;
    IF v_issue_owner <> 'neondb_owner' OR NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_issue) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_ISSUE_OWNER_OR_SECURITY_MODE_INVALID';
    END IF;
    SELECT pg_get_userbyid(p.proowner), pg_get_functiondef(p.oid)
      INTO v_revoke_owner, v_revoke_def FROM pg_proc p WHERE p.oid=v_revoke;
    IF v_revoke_owner <> 'neondb_owner' OR NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_revoke) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_REVOKE_OWNER_OR_SECURITY_MODE_INVALID';
    END IF;
    IF v_issue_def NOT ILIKE '%session_user <> ''ttl_app_runtime''%'
       OR v_issue_def NOT ILIKE '%current_setting(''ttl.workspace_id''%'
       OR v_issue_def NOT ILIKE '%current_setting(''ttl.user_id''%'
       OR v_issue_def NOT ILIKE '%email_verified IS TRUE%'
       OR v_issue_def NOT ILIKE '%registration.version_number%'
       OR v_issue_def NOT ILIKE '%RECIPIENT_GRANT_ISSUED%'
       OR v_issue_def NOT ILIKE '%pg_advisory_xact_lock%'
       OR v_revoke_def NOT ILIKE '%session_user <> ''ttl_app_runtime''%'
       OR v_revoke_def NOT ILIKE '%current_setting(''ttl.workspace_id''%'
       OR v_revoke_def NOT ILIKE '%current_setting(''ttl.user_id''%'
       OR v_revoke_def NOT ILIKE '%membership_status=''active''%'
       OR v_revoke_def NOT ILIKE '%event_type=''REVOKED''%' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_FUNCTION_CONTRACT_INVALID';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime',v_issue,'EXECUTE')
       OR NOT has_function_privilege('ttl_app_runtime',v_revoke,'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_RUNTIME_EXECUTE_MISSING';
    END IF;
    v_resolver := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    v_trigger := to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()');
    IF v_resolver IS NULL OR v_trigger IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_VERSION_BINDING_COMPONENT_MISSING';
    END IF;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef, pg_get_functiondef(p.oid)
      INTO v_resolver_owner, v_resolver_security_definer, v_resolver_def
      FROM pg_proc p WHERE p.oid=v_resolver;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef, pg_get_functiondef(p.oid)
      INTO v_trigger_owner, v_trigger_security_definer, v_trigger_def
      FROM pg_proc p WHERE p.oid=v_trigger;
    IF v_resolver_owner <> 'neondb_owner' OR v_resolver_security_definer IS DISTINCT FROM true
       OR v_trigger_owner <> 'neondb_owner' OR v_trigger_security_definer IS DISTINCT FROM false
       OR NOT EXISTS (
            SELECT 1 FROM pg_trigger t
            WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
              AND t.tgfoid=v_trigger AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
       ) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_ACCESS_FUNCTION_OWNER_OR_TRIGGER_ATTACHMENT_INVALID';
    END IF;
    IF v_resolver_def NOT ILIKE '%event_payload%recipient_registration_id%'
       OR v_resolver_def NOT ILIKE '%event_payload%registration_version%'
       OR v_resolver_def NOT ILIKE '%RECIPIENT_GRANT_ISSUED%'
       OR v_resolver_def NOT ILIKE '%registration.version_number%'
       OR v_resolver_def NOT ILIKE '%grant_row.audience_class = ''INTERNAL_USER''%'
       OR v_trigger_def NOT ILIKE '%event_payload%recipient_registration_id%'
       OR v_trigger_def NOT ILIKE '%event_payload%registration_version%'
       OR v_trigger_def NOT ILIKE '%RECIPIENT_GRANT_ISSUED%'
       OR v_trigger_def NOT ILIKE '%registration.version_number%'
       OR v_trigger_def NOT ILIKE '%FOR SHARE OF registration%' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_VERSION_BINDING_CONTRACT_INVALID';
    END IF;
    IF EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_issue),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_issue)))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
       OR EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_revoke),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_revoke)))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
       OR EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_resolver),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_resolver)))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
       OR EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_trigger),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_trigger)))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_PUBLIC_EXECUTE_PRESENT';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime',v_resolver,'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_RESOLVER_RUNTIME_EXECUTE_MISSING';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','TRUNCATE') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_DIRECT_RUNTIME_WRITE_PRIVILEGE_PRESENT';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolbypassrls IS FALSE)
       OR EXISTS (SELECT 1 FROM pg_class c WHERE c.oid IN ('public.ttl_ptl_recipient_grants_v2'::regclass,'public.ttl_ptl_recipient_grant_events_v2'::regclass)
                  AND NOT (c.relrowsecurity AND c.relforcerowsecurity)) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_POSTCHECK_RLS_OR_RUNTIME_BYPASS_FAILURE';
    END IF;
END;
$postcheck$;
SELECT current_database() AS database_name,
       current_setting('server_version') AS postgres_version,
       current_setting('neon.branch_id',true) AS branch_id,
       current_setting('neon.project_id',true) AS project_id,
       current_user AS verification_role,
       has_function_privilege('ttl_app_runtime','public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz)','EXECUTE') AS runtime_issue_writer_execute,
       has_function_privilege('ttl_app_runtime','public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)','EXECUTE') AS runtime_revoke_writer_execute,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grants_insert,
       has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grants_column_insert,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_grant_events_insert,
       has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_grant_events_column_insert,
       (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS preserved_grants,
       (SELECT count(*) FROM public.ttl_ptl_recipient_grant_events_v2) AS preserved_grant_events;
COMMIT;
