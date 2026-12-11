-- TTL PTL Recipient Registry Phase 2.1 — read-only postcheck.
BEGIN;
SET TRANSACTION READ ONLY;
DO $postcheck$
DECLARE v_fn regprocedure; v_def text; v_guard_def text;
BEGIN
    IF current_database() <> 'neondb' OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_WRONG_TARGET';
    END IF;
    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_fn IS NULL THEN RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_RESOLVER_MISSING'; END IF;
    SELECT pg_get_functiondef(v_fn) INTO v_def;
    IF v_def NOT ILIKE '%event_payload%recipient_registration_id%'
       OR v_def NOT ILIKE '%event_payload%registration_version%'
       OR v_def NOT ILIKE '%RECIPIENT_GRANT_ISSUED%'
       OR v_def NOT ILIKE '%recipient_grant_id = grant_row.grant_id%'
       OR v_def NOT ILIKE '%registration.version_number%'
       OR v_def NOT ILIKE '%grant_row.audience_class = ''INTERNAL_USER''%'
       OR v_def NOT ILIKE '%TTL-INTERNAL-USER:%' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_VERSION_BINDING_OR_INTERNAL_PATH_FAILURE';
    END IF;
    SELECT pg_get_functiondef(to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()')) INTO v_guard_def;
    IF v_guard_def IS NULL OR v_guard_def NOT ILIKE '%event_payload%recipient_registration_id%'
       OR v_guard_def NOT ILIKE '%event_payload%registration_version%'
       OR v_guard_def NOT ILIKE '%FOR SHARE OF registration%' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_ACCESS_TRIGGER_VERSION_GUARD_FAILURE';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime',v_fn,'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_RUNTIME_EXECUTE_MISSING';
    END IF;
    IF EXISTS (SELECT 1 FROM aclexplode(coalesce((SELECT proacl FROM pg_proc WHERE oid=v_fn),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_fn)))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_PUBLIC_EXECUTE_PRESENT';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','TRUNCATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_RUNTIME_ACL_FAILURE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_class c WHERE c.oid IN (to_regclass('public.ttl_ptl_recipient_grants_v2'),to_regclass('public.ttl_ptl_recipient_grant_events_v2'))
               AND NOT (c.relrowsecurity AND c.relforcerowsecurity)) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_POSTCHECK_RLS_FAILURE';
    END IF;
END;
$postcheck$;
SELECT current_database() AS database_name,current_setting('server_version') AS postgres_version,
       current_setting('neon.branch_id',true) AS branch_id,current_setting('neon.project_id',true) AS project_id,
       current_user AS verification_role,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grant_table_insert,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','recipient_registration_id','INSERT') AS runtime_registration_link_column_insert,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_grant_event_table_insert,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT') AS runtime_access_event_table_insert,
       (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS historical_grants,
       (SELECT count(*) FROM public.ttl_ptl_recipient_access_events_v2) AS historical_access_events;
COMMIT;
