-- TTL Provider Enrollment V2 connector credential renewal preflight.
-- READ ONLY. Run against the intended acceptance database before 01_apply.sql.
-- No DDL, DML, role, policy, or setting changes are performed.

WITH checks AS (
    SELECT 'runtime_role_exists' AS check_name,
           EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS passed
    UNION ALL
    SELECT 'provider_connectors_table_exists',
           to_regclass('public.provider_connectors') IS NOT NULL
    UNION ALL
    SELECT 'connector_authentication_function_exists',
           to_regprocedure('public.ttl_provider_connector_authenticate_v1(character varying,character varying)') IS NOT NULL
)
SELECT check_name, passed
FROM checks
ORDER BY check_name;

SELECT
    current_database() AS database_name,
    current_user AS database_role,
    session_user AS session_role,
    current_setting('server_version') AS server_version;

SELECT
    p.oid::regprocedure AS function_signature,
    p.prosecdef AS security_definer,
    p.proconfig AS function_settings,
    pg_get_functiondef(p.oid) AS current_definition
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'ttl_provider_connector_authenticate_v1';
