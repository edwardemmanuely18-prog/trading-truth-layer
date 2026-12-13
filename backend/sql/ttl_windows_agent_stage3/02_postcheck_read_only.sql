-- TTL Windows Agent Stage 3 | read-only postcheck
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

DO $postcheck$
DECLARE
    v_table_count integer;
    v_function_count integer;
    v_rls_count integer;
    v_public_execute_count integer;
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_WRONG_DDL_ROLE';
    END IF;
    SELECT count(*) INTO v_table_count
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind='r'
      AND c.relname IN (
        'ttl_windows_agents_v2',
        'ttl_windows_agent_pairing_codes_v2',
        'ttl_windows_agent_challenges_v2',
        'ttl_windows_agent_events_v2'
      );
    SELECT count(*) INTO v_rls_count
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname IN (
        'ttl_windows_agents_v2',
        'ttl_windows_agent_pairing_codes_v2',
        'ttl_windows_agent_challenges_v2',
        'ttl_windows_agent_events_v2'
      ) AND c.relrowsecurity;
    SELECT count(*) INTO v_function_count
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname LIKE 'ttl_windows_agent_%_v1';
    SELECT count(*) INTO v_public_execute_count
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
    WHERE n.nspname='public'
      AND p.proname LIKE 'ttl_windows_agent_%_v1'
      AND acl.grantee=0 AND acl.privilege_type='EXECUTE';

    IF v_table_count <> 4 OR v_rls_count <> 4 OR v_function_count <> 7 OR v_public_execute_count <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_POSTCHECK_FAILED';
    END IF;
END;
$postcheck$;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
    'ttl_windows_agents_v2',
    'ttl_windows_agent_pairing_codes_v2',
    'ttl_windows_agent_challenges_v2',
    'ttl_windows_agent_events_v2'
  )
ORDER BY c.relname;

SELECT p.oid::regprocedure AS function_signature,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       pg_get_userbyid(p.proowner) AS function_owner,
       has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_execute,
       EXISTS (
           SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
           WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname LIKE 'ttl_windows_agent_%_v1'
ORDER BY p.proname;

SELECT 'ttl_windows_agents_v2' AS table_name, count(*) AS persisted_rows FROM public.ttl_windows_agents_v2
UNION ALL SELECT 'ttl_windows_agent_pairing_codes_v2', count(*) FROM public.ttl_windows_agent_pairing_codes_v2
UNION ALL SELECT 'ttl_windows_agent_challenges_v2', count(*) FROM public.ttl_windows_agent_challenges_v2
UNION ALL SELECT 'ttl_windows_agent_events_v2', count(*) FROM public.ttl_windows_agent_events_v2;

ROLLBACK;
