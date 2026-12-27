-- MT4 connection-scoped bridge authentication preflight (read-only).
-- Run against the same production database and role topology used by TTL API.
SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    session_user AS session_role,
    to_regclass('public.provider_connections') IS NOT NULL AS provider_connections_present,
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS ttl_app_runtime_role_present,
    to_regprocedure('pg_catalog.sha256(bytea)') IS NOT NULL AS sha256_function_present,
    EXISTS (
        SELECT 1
          FROM pg_policies
         WHERE schemaname = 'public'
           AND tablename = 'provider_connections'
           AND cmd IN ('SELECT', 'ALL')
           AND roles @> ARRAY['ttl_app_runtime']::name[]
    ) AS runtime_workspace_select_policy_present;
