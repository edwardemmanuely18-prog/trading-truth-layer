-- Read-only production preflight for workspace Public Trust & Verification preferences.
SELECT
    current_database() AS database_name,
    (SELECT version_num FROM alembic_version) AS current_alembic_revision,
    to_regclass('public.workspace_public_trust_preferences_v2') AS preferences_table,
    to_regclass('public.workspaces') IS NOT NULL AS workspaces_table_present,
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS runtime_role_present,
    EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='workspace_preferences' AND c.relrowsecurity
    ) AS existing_workspace_preferences_rls_enabled;
