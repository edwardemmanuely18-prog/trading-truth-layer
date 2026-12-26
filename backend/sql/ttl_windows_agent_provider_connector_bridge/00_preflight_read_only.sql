-- TTL Windows Agent -> Provider Connector bridge preflight.
-- READ ONLY. Run against the intended acceptance branch before 01_apply.sql.
-- This script performs no DDL, DML, role changes, or configuration updates.

WITH checks AS (
    SELECT 'runtime_role_exists' AS check_name,
           EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS passed
    UNION ALL
    SELECT 'windows_agent_table_exists',
           to_regclass('public.ttl_windows_agents_v2') IS NOT NULL
    UNION ALL
    SELECT 'workspace_membership_table_exists',
           to_regclass('public.workspace_memberships') IS NOT NULL
    UNION ALL
    SELECT 'bridge_function_not_already_installed',
           to_regprocedure('public.ttl_windows_agent_authenticate_provider_enrollment_v1(uuid,character)') IS NULL
)
SELECT check_name, passed
FROM checks
ORDER BY check_name;

SELECT
    current_database() AS database_name,
    current_user AS database_role,
    session_user AS session_role,
    current_setting('server_version') AS server_version;
