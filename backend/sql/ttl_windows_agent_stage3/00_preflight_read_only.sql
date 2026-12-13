-- TTL Windows Agent Stage 3 | read-only preflight
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT current_database() AS database_name,
       current_user AS ddl_role,
       session_user AS session_role,
       current_setting('server_version') AS server_version,
       current_setting('transaction_read_only') AS transaction_read_only,
       EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner') AS ddl_role_exists,
       EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') AS runtime_role_exists,
       to_regclass('public.workspaces') IS NOT NULL AS workspaces_exists,
       to_regclass('public.workspace_memberships') IS NOT NULL AS workspace_memberships_exists;

DO $preflight$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_WRONG_DDL_ROLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_RUNTIME_ROLE_MISSING';
    END IF;
    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_BASE_SCHEMA_MISSING';
    END IF;
    IF to_regclass('public.ttl_windows_agents_v2') IS NOT NULL
       OR to_regclass('public.ttl_windows_agent_pairing_codes_v2') IS NOT NULL
       OR to_regclass('public.ttl_windows_agent_challenges_v2') IS NOT NULL
       OR to_regclass('public.ttl_windows_agent_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_OBJECT_EXISTS_REVIEW_BEFORE_APPLY';
    END IF;
END;
$preflight$;

ROLLBACK;
