-- TTL Workspace Lifecycle WLC-01 Batch 1 — read-only database preflight.
-- Execute only on the registered notifications_acceptance branch, database neondb.
-- This script performs catalog reads and counts only. No writes are executed.
SELECT jsonb_pretty(jsonb_build_object(
    'report', 'TTL_WLC01_BATCH1_DATABASE_PREFLIGHT',
    'mode', 'READ_ONLY_CATALOG_METADATA_AND_COUNT_ONLY',
    'database', current_database(),
    'sql_editor_role', current_user,
    'workspace_count', (SELECT count(*) FROM public.workspaces),
    'workspace_id_type', (
        SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspaces' AND column_name='id'
    ),
    'users_id_type', (
        SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='users' AND column_name='id'
    ),
    'workspace_table_owner', (
        SELECT pg_get_userbyid(c.relowner)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='workspaces' AND c.relkind='r'
    ),
    'runtime_role', (
        SELECT jsonb_build_object(
            'exists', true, 'rolname', r.rolname, 'rolsuper', r.rolsuper,
            'rolcanlogin', r.rolcanlogin, 'rolcreatedb', r.rolcreatedb,
            'rolbypassrls', r.rolbypassrls, 'rolcreaterole', r.rolcreaterole,
            'memberships', COALESCE((
                SELECT jsonb_agg(parent.rolname ORDER BY parent.rolname)
                FROM pg_auth_members m JOIN pg_roles parent ON parent.oid=m.roleid
                WHERE m.member=r.oid
            ), '[]'::jsonb)
        ) FROM pg_roles r WHERE r.rolname='ttl_app_runtime'
    ),
    'runtime_schema_privileges', jsonb_build_object(
        'public_usage', has_schema_privilege('ttl_app_runtime','public','USAGE'),
        'public_create', has_schema_privilege('ttl_app_runtime','public','CREATE')
    ),
    'workspace_delete_privilege', has_table_privilege('ttl_app_runtime','public.workspaces','DELETE'),
    'gen_random_uuid_exists', to_regprocedure('public.gen_random_uuid()') IS NOT NULL
        OR to_regprocedure('gen_random_uuid()') IS NOT NULL,
    'existing_target_objects', COALESCE((
        SELECT jsonb_agg(x.object_name ORDER BY x.object_name)
        FROM (VALUES
            ('ttl_workspace_lifecycle_states_v2'),
            ('ttl_workspace_lifecycle_events_v2'),
            ('ttl_workspace_lifecycle_initialize_v2'),
            ('ttl_workspace_lifecycle_event_immutable_v2'),
            ('trg_ttl_workspace_lifecycle_initialize_v2')
        ) AS x(object_name)
        WHERE CASE
            WHEN x.object_name LIKE 'trg_%' THEN EXISTS (
                SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
                JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND c.relname='workspaces'
                  AND t.tgname=x.object_name AND NOT t.tgisinternal
            )
            WHEN x.object_name LIKE '%_v2' OR x.object_name LIKE '%immutable%' THEN
                to_regclass('public.' || x.object_name) IS NOT NULL
                OR to_regprocedure('public.' || x.object_name || '()') IS NOT NULL
            ELSE to_regprocedure('public.' || x.object_name || '()') IS NOT NULL
        END
    ), '[]'::jsonb),
    'existing_workspace_rls', (
        SELECT jsonb_build_object('enabled', c.relrowsecurity, 'forced', c.relforcerowsecurity)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='workspaces' AND c.relkind='r'
    ),
    'workspace_root_triggers', COALESCE((
        SELECT jsonb_agg(jsonb_build_object('name',t.tgname,'enabled',t.tgenabled) ORDER BY t.tgname)
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='workspaces' AND NOT t.tgisinternal
    ), '[]'::jsonb)
)) AS jsonb_pretty;
