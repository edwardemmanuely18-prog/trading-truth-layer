-- TTL Windows Agent -> Provider Connector bridge postcheck.
-- READ ONLY. Run after 01_apply.sql. This script performs no mutations.

WITH function_info AS (
    SELECT
        p.oid,
        p.prosecdef,
        p.provolatile,
        p.proconfig,
        p.proacl,
        pg_get_function_identity_arguments(p.oid) AS identity_arguments
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND p.proname = 'ttl_windows_agent_authenticate_provider_enrollment_v1'
      AND pg_get_function_identity_arguments(p.oid) = 'p_agent_id uuid, p_token_hash character'
)
SELECT
    'function_exists_once' AS check_name,
    count(*) = 1 AS passed
FROM function_info
UNION ALL
SELECT
    'security_definer_enabled',
    coalesce(bool_and(prosecdef), false)
FROM function_info
UNION ALL
SELECT
    'stable_read_only_volatility',
    coalesce(bool_and(provolatile = 's'), false)
FROM function_info
UNION ALL
SELECT
    'fixed_search_path',
    coalesce(bool_and(proconfig @> ARRAY['search_path=pg_catalog, public']), false)
FROM function_info
UNION ALL
SELECT
    'runtime_role_can_execute',
    coalesce(bool_and(has_function_privilege('ttl_app_runtime', oid, 'EXECUTE')), false)
FROM function_info
UNION ALL
SELECT
    'public_role_cannot_execute',
    coalesce(bool_and(NOT has_function_privilege('public', oid, 'EXECUTE')), false)
FROM function_info
ORDER BY check_name;

SELECT
    current_database() AS database_name,
    current_user AS database_role,
    session_user AS session_role;
