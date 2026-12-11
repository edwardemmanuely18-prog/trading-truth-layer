-- DG-05 read-only preflight. Run on the approved Data Governance acceptance branch.
SELECT jsonb_pretty(jsonb_build_object(
    'report', 'TTL_DG05_RETENTION_GOVERNANCE_PREFLIGHT',
    'mode', 'READ_ONLY_CATALOG_METADATA_ONLY',
    'database', current_database(),
    'sql_editor_role', current_user,
    'runtime_role_exists', EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime'),
    'workspace_id_type', (
        SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspaces' AND column_name='id'
    ),
    'user_id_type', (
        SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='users' AND column_name='id'
    ),
    'gen_random_uuid_available', to_regprocedure('gen_random_uuid()') IS NOT NULL,
    'runtime_public_usage', has_schema_privilege('ttl_app_runtime','public','USAGE'),
    'runtime_public_create', has_schema_privilege('ttl_app_runtime','public','CREATE'),
    'existing_policy_headers', (SELECT count(*) FROM public.ttl_dg_retention_policies_v2),
    'existing_policy_versions', (SELECT count(*) FROM public.ttl_dg_retention_policy_versions_v2),
    'non_draft_policy_versions', (
        SELECT count(*) FROM public.ttl_dg_retention_policy_versions_v2 WHERE status <> 'DRAFT'
    ),
    'policies_without_versions', (
        SELECT count(*) FROM public.ttl_dg_retention_policies_v2 p
        WHERE NOT EXISTS (
            SELECT 1 FROM public.ttl_dg_retention_policy_versions_v2 v
            WHERE v.workspace_id=p.workspace_id AND v.policy_id=p.policy_id
        )
    ),
    'duplicate_policy_record_scope_keys', (
        SELECT count(*) FROM (
            SELECT workspace_id, policy_id, record_type_code
            FROM public.ttl_dg_retention_policies_v2
            GROUP BY workspace_id, policy_id, record_type_code HAVING count(*) > 1
        ) duplicate_keys
    ),
    'duplicate_policy_version_identity_keys', (
        SELECT count(*) FROM (
            SELECT workspace_id, policy_id, version_number, policy_version_id
            FROM public.ttl_dg_retention_policy_versions_v2
            GROUP BY workspace_id, policy_id, version_number, policy_version_id HAVING count(*) > 1
        ) duplicate_keys
    ),
    'new_tables_already_present', (
        SELECT COALESCE(jsonb_agg(t.table_name ORDER BY t.table_name),'[]'::jsonb)
        FROM (VALUES
            ('ttl_dg_retention_policy_submissions_v2'),
            ('ttl_dg_retention_policy_decisions_v2'),
            ('ttl_dg_retention_policy_activation_events_v2'),
            ('ttl_dg_retention_policy_current_v2')
        ) AS t(table_name)
        WHERE to_regclass('public.'||quote_ident(t.table_name)) IS NOT NULL
    ),
    'existing_dg03_status_constraint', EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname='ck_ttl_dg_retention_status'
          AND conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
    )
));
