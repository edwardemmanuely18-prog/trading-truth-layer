-- Read-only verification: schema, fail-closed defaults, RLS and workspace boundaries.
SELECT
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls_enabled,
    (SELECT count(*) FROM pg_policies p WHERE p.schemaname='public' AND p.tablename='workspace_public_trust_preferences_v2') AS rls_policy_count,
    has_table_privilege('ttl_app_runtime', 'public.workspace_public_trust_preferences_v2', 'SELECT') AS runtime_can_select,
    has_table_privilege('ttl_app_runtime', 'public.workspace_public_trust_preferences_v2', 'INSERT') AS runtime_can_insert,
    has_table_privilege('ttl_app_runtime', 'public.workspace_public_trust_preferences_v2', 'UPDATE') AS runtime_can_update,
    has_table_privilege('ttl_app_runtime', 'public.workspace_public_trust_preferences_v2', 'DELETE') AS runtime_can_delete
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname='workspace_public_trust_preferences_v2';

SELECT column_name, data_type, column_default
FROM information_schema.columns
WHERE table_schema='public' AND table_name='workspace_public_trust_preferences_v2'
ORDER BY ordinal_position;

SELECT count(*) AS configured_rows FROM public.workspace_public_trust_preferences_v2;
