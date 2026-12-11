-- DG-05 read-only postcheck. Run after the additive apply script.
SELECT jsonb_pretty(jsonb_build_object(
    'report', 'TTL_DG05_RETENTION_GOVERNANCE_POSTCHECK',
    'mode', 'READ_ONLY_CATALOG_METADATA_ONLY',
    'database', current_database(),
    'tables', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
            'table', t.table_name,
            'exists', c.oid IS NOT NULL,
            'owner', CASE WHEN c.oid IS NULL THEN NULL ELSE pg_get_userbyid(c.relowner) END,
            'rls_enabled', COALESCE(c.relrowsecurity,false),
            'rls_forced', COALESCE(c.relforcerowsecurity,false),
            'runtime_select', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'SELECT') END,
            'runtime_insert', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'INSERT') END,
            'runtime_update', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') END,
            'runtime_delete', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'DELETE') END,
            'runtime_truncate', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'TRUNCATE') END,
            'policies', (
                SELECT COALESCE(jsonb_agg(jsonb_build_object('name',p.policyname,'command',p.cmd,'using',p.qual,'with_check',p.with_check)),'[]'::jsonb)
                FROM pg_policies p WHERE p.schemaname='public' AND p.tablename=t.table_name
            )
        ) ORDER BY t.table_name),'[]'::jsonb)
        FROM (VALUES
            ('ttl_dg_retention_policy_submissions_v2'),
            ('ttl_dg_retention_policy_decisions_v2'),
            ('ttl_dg_retention_policy_activation_events_v2'),
            ('ttl_dg_retention_policy_current_v2')
        ) AS t(table_name)
        LEFT JOIN pg_class c ON c.oid=to_regclass('public.'||quote_ident(t.table_name))
    ),
    'immutable_draft_status_check_preserved', EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname='ck_ttl_dg_retention_status'
          AND conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
          AND pg_get_constraintdef(oid) ILIKE '%status = ''DRAFT''%'
    ),
    'governance_triggers', (
        SELECT count(*) FROM pg_trigger
        WHERE NOT tgisinternal AND tgname IN (
            'trg_ttl_dg_retention_submission_immutable_v2',
            'trg_ttl_dg_retention_submission_no_truncate_v2',
            'trg_ttl_dg_retention_decision_immutable_v2',
            'trg_ttl_dg_retention_decision_no_truncate_v2',
            'trg_ttl_dg_retention_activation_immutable_v2',
            'trg_ttl_dg_retention_activation_no_truncate_v2',
            'trg_ttl_dg_retention_activation_validate_v2',
            'trg_ttl_dg_retention_current_projection_guard_v2'
        )
    ),
    'required_unique_indexes', (
        SELECT count(*) FROM pg_class c JOIN pg_index i ON i.indexrelid=c.oid
        WHERE c.relname IN (
            'uq_ttl_dg_retention_policy_record_scope_v2',
            'uq_ttl_dg_retention_version_identity_v2'
        ) AND i.indisunique
    ),
    'current_projection_orphans', (
        SELECT count(*) FROM public.ttl_dg_retention_policy_current_v2 c
        LEFT JOIN public.ttl_dg_retention_policy_activation_events_v2 a
          ON a.workspace_id=c.workspace_id AND a.record_type_code=c.record_type_code
         AND a.policy_id=c.policy_id AND a.activation_event_id=c.activation_event_id
         AND a.policy_version_id=c.policy_version_id AND a.version_number=c.version_number
         AND a.activated_by_user_id=c.activated_by_user_id
        WHERE a.activation_event_id IS NULL
    ),
    'new_runtime_delete_or_truncate_grants', (
        SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname IN (
            'ttl_dg_retention_policy_submissions_v2','ttl_dg_retention_policy_decisions_v2',
            'ttl_dg_retention_policy_activation_events_v2','ttl_dg_retention_policy_current_v2'
          )
          AND (has_table_privilege('ttl_app_runtime',c.oid,'DELETE') OR has_table_privilege('ttl_app_runtime',c.oid,'TRUNCATE'))
    ),
    'existing_policy_headers', (SELECT count(*) FROM public.ttl_dg_retention_policies_v2),
    'existing_policy_versions', (SELECT count(*) FROM public.ttl_dg_retention_policy_versions_v2),
    'preexisting_submissions', (SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2),
    'preexisting_decisions', (SELECT count(*) FROM public.ttl_dg_retention_policy_decisions_v2),
    'preexisting_activation_events', (SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2),
    'current_active_policies', (SELECT count(*) FROM public.ttl_dg_retention_policy_current_v2)
));
