-- TTL Provider Enrollment V2 connector credential renewal postcheck.
-- READ ONLY. Run after 01_apply.sql. This script performs no mutations.

WITH function_info AS (
    SELECT
        p.oid,
        p.prosecdef,
        p.proconfig,
        pg_get_functiondef(p.oid) AS definition
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND p.proname = 'ttl_provider_connector_authenticate_v1'
      AND pg_get_function_identity_arguments(p.oid) =
          'p_connector_id character varying, p_credential_token_hash character varying'
)
SELECT 'function_exists_once' AS check_name, count(*) = 1 AS passed
FROM function_info
UNION ALL
SELECT 'security_definer_enabled', coalesce(bool_and(prosecdef), false)
FROM function_info
UNION ALL
SELECT 'fixed_search_path', coalesce(bool_and(proconfig @> ARRAY['search_path=pg_catalog, public']), false)
FROM function_info
UNION ALL
SELECT 'runtime_role_can_execute', coalesce(bool_and(has_function_privilege('ttl_app_runtime', oid, 'EXECUTE')), false)
FROM function_info
UNION ALL
SELECT 'public_role_cannot_execute', coalesce(bool_and(NOT has_function_privilege('public', oid, 'EXECUTE')), false)
FROM function_info
UNION ALL
SELECT 'credential_expiry_is_service_enforced',
       coalesce(bool_and(
           position('credential_expires_at' in definition) = 0
           AND position('clock_timestamp' in definition) = 0
       ), false)
FROM function_info
UNION ALL
SELECT 'exact_hash_and_reauth_state_required',
       coalesce(bool_and(
           position('credential_token_hash = p_credential_token_hash' in definition) > 0
           AND position('reauth_required' in definition) > 0
           AND position('revoked_at IS NULL' in definition) > 0
       ), false)
FROM function_info
ORDER BY check_name;

SELECT current_database() AS database_name,
       current_user AS database_role,
       session_user AS session_role;
