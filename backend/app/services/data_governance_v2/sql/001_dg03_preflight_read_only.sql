-- DG-03 registry/retention foundation preflight.
-- READ ONLY. Run in Neon SQL Editor with branch selector set to
-- ttl-02b04a-notifications-acceptance and database neondb.
WITH target_role AS (
    SELECT oid, rolname, rolsuper, rolbypassrls, rolcanlogin, rolcreatedb, rolcreaterole
    FROM pg_roles WHERE rolname = 'ttl_app_runtime'
), target_objects AS (
    SELECT unnest(ARRAY[
        'ttl_dg_record_catalogue_v2',
        'ttl_dg_classification_assignments_v2',
        'ttl_dg_retention_policies_v2',
        'ttl_dg_retention_policy_versions_v2'
    ]) AS object_name
)
SELECT jsonb_pretty(jsonb_build_object(
    'report', 'TTL_DG03_REGISTRY_RETENTION_PREFLIGHT',
    'mode', 'READ_ONLY_CATALOG_METADATA_ONLY',
    'database', current_database(),
    'sql_editor_role', current_user,
    'public_schema_create_for_editor', has_schema_privilege(current_user, 'public', 'CREATE'),
    'public_schema_usage_for_runtime', has_schema_privilege('ttl_app_runtime', 'public', 'USAGE'),
    'runtime_role', (SELECT to_jsonb(target_role) FROM target_role),
    'runtime_role_memberships', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object('parent_role', parent.rolname, 'member_role', member.rolname)), '[]'::jsonb)
        FROM pg_auth_members m
        JOIN pg_roles parent ON parent.oid=m.roleid
        JOIN pg_roles member ON member.oid=m.member
        WHERE member.rolname='ttl_app_runtime'
    ),
    'runtime_can_create_public_objects', has_schema_privilege('ttl_app_runtime', 'public', 'CREATE'),
    'runtime_can_use_public_schema', has_schema_privilege('ttl_app_runtime', 'public', 'USAGE'),
    'runtime_has_no_schema_create', NOT has_schema_privilege('ttl_app_runtime', 'public', 'CREATE'),
    'runtime_has_no_bypassrls', COALESCE((SELECT NOT rolsuper AND NOT rolbypassrls FROM pg_roles WHERE rolname='ttl_app_runtime'), false),
    'runtime_audit_insert', has_table_privilege('ttl_app_runtime', 'public.audit_events', 'INSERT'),
    'gen_random_uuid_exists', to_regprocedure('gen_random_uuid()') IS NOT NULL,
    'gen_random_uuid_execute_for_runtime', CASE WHEN to_regprocedure('gen_random_uuid()') IS NULL THEN false ELSE has_function_privilege('ttl_app_runtime', 'gen_random_uuid()', 'EXECUTE') END,
    'existing_target_objects', (
        SELECT COALESCE(jsonb_agg(o.object_name ORDER BY o.object_name), '[]'::jsonb)
        FROM target_objects o
        WHERE to_regclass('public.' || quote_ident(o.object_name)) IS NOT NULL
    ),
    'workspaces_id_type', (
        SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspaces' AND column_name='id'
    ),
    'runtime_governance_column_privileges', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
            'table', table_name,
            'column', column_name,
            'insert', has_column_privilege('ttl_app_runtime', 'public.' || quote_ident(table_name), column_name, 'INSERT'),
            'update', has_column_privilege('ttl_app_runtime', 'public.' || quote_ident(table_name), column_name, 'UPDATE')
        ) ORDER BY table_name, ordinal_position), '[]'::jsonb)
        FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name IN (
            'ttl_dg_classification_assignments_v2',
            'ttl_dg_retention_policies_v2',
            'ttl_dg_retention_policy_versions_v2'
          )
    ),
    'existing_runtime_governance_privileges', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
            'table', t.table_name,
            'select', has_table_privilege('ttl_app_runtime', 'public.' || quote_ident(t.table_name), 'SELECT'),
            'insert', has_table_privilege('ttl_app_runtime', 'public.' || quote_ident(t.table_name), 'INSERT'),
            'update', has_table_privilege('ttl_app_runtime', 'public.' || quote_ident(t.table_name), 'UPDATE'),
            'delete', has_table_privilege('ttl_app_runtime', 'public.' || quote_ident(t.table_name), 'DELETE'),
            'truncate', has_table_privilege('ttl_app_runtime', 'public.' || quote_ident(t.table_name), 'TRUNCATE')
        )), '[]'::jsonb)
        FROM information_schema.tables t
        WHERE t.table_schema='public' AND t.table_name LIKE 'ttl_dg_%_v2'
    )
));
