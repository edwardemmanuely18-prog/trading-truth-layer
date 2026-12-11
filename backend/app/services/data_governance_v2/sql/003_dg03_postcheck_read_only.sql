-- DG-03 post-install verification. READ ONLY.
-- Run only against ttl-02b04a-notifications-acceptance / neondb after apply.
WITH target_tables AS (
    SELECT unnest(ARRAY[
        'ttl_dg_record_catalogue_v2',
        'ttl_dg_classification_assignments_v2',
        'ttl_dg_retention_policies_v2',
        'ttl_dg_retention_policy_versions_v2'
    ]) AS table_name
)
SELECT jsonb_pretty(jsonb_build_object(
    'report', 'TTL_DG03_REGISTRY_RETENTION_POSTCHECK',
    'mode', 'READ_ONLY_CATALOG_METADATA_ONLY',
    'database', current_database(),
    'sql_editor_role', current_user,
    'tables', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
            'table', t.table_name,
            'exists', c.oid IS NOT NULL,
            'rls_enabled', c.relrowsecurity,
            'rls_forced', c.relforcerowsecurity,
            'select', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') END,
            'table_insert', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') END,
            'table_update', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') END,
            'delete', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') END,
            'truncate', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'TRUNCATE') END,
            'references', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'REFERENCES') END,
            'trigger', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'TRIGGER') END
        ) ORDER BY t.table_name), '[]'::jsonb)
        FROM target_tables t
        LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || quote_ident(t.table_name))
    ),
    'column_privileges', jsonb_build_object(
        'classification', jsonb_build_object(
            'insert_workspace_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'workspace_id', 'INSERT'),
            'insert_record_type_code', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'record_type_code', 'INSERT'),
            'insert_classification_level', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'classification_level', 'INSERT'),
            'insert_sensitivity_level', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'sensitivity_level', 'INSERT'),
            'update_classification_level', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'classification_level', 'UPDATE'),
            'update_sensitivity_level', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'sensitivity_level', 'UPDATE'),
            'update_updated_by_user_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'updated_by_user_id', 'UPDATE'),
            'update_workspace_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'workspace_id', 'UPDATE'),
            'update_created_by_user_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_classification_assignments_v2', 'created_by_user_id', 'UPDATE')
        ),
        'retention_policy', jsonb_build_object(
            'insert_workspace_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policies_v2', 'workspace_id', 'INSERT'),
            'insert_policy_key', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policies_v2', 'policy_key', 'INSERT'),
            'insert_created_by_user_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policies_v2', 'created_by_user_id', 'INSERT'),
            'update_any_column', has_table_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policies_v2', 'UPDATE')
        ),
        'retention_version', jsonb_build_object(
            'insert_policy_name', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policy_versions_v2', 'policy_name', 'INSERT'),
            'insert_created_by_user_id', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policy_versions_v2', 'created_by_user_id', 'INSERT'),
            'insert_status', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policy_versions_v2', 'status', 'INSERT'),
            'update_status', has_column_privilege('ttl_app_runtime', 'public.ttl_dg_retention_policy_versions_v2', 'status', 'UPDATE')
        )
    ),
    'catalogue_scope_counts', (
        SELECT jsonb_build_object(
            'workspace_assignable', count(*) FILTER (WHERE scope_kind='WORKSPACE'),
            'account_security', count(*) FILTER (WHERE scope_kind='ACCOUNT_SECURITY'),
            'platform', count(*) FILTER (WHERE scope_kind='PLATFORM')
        ) FROM public.ttl_dg_record_catalogue_v2
    ),
    'policies', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
            'table', tablename, 'policy', policyname, 'command', cmd, 'roles', roles,
            'using', qual, 'with_check', with_check
        ) ORDER BY tablename, policyname), '[]'::jsonb)
        FROM pg_policies
        WHERE schemaname='public' AND tablename LIKE 'ttl_dg_%_v2'
    ),
    'workspace_fk_delete_actions', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
            'table', c.relname, 'constraint', con.conname, 'delete_action',
            CASE con.confdeltype WHEN 'r' THEN 'RESTRICT' WHEN 'a' THEN 'NO ACTION' ELSE con.confdeltype::text END
        ) ORDER BY c.relname), '[]'::jsonb)
        FROM pg_constraint con
        JOIN pg_class c ON c.oid=con.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND con.contype='f'
          AND c.relname IN ('ttl_dg_classification_assignments_v2','ttl_dg_retention_policies_v2','ttl_dg_retention_policy_versions_v2')
    ),
    'sequences_created', (
        SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind='S' AND c.relname LIKE 'ttl_dg_%'
    ),
    'runtime_role_bypassrls', (SELECT rolbypassrls FROM pg_roles WHERE rolname='ttl_app_runtime')
));
