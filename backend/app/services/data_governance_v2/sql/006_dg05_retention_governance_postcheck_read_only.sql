-- DG05 read-only postcheck.
-- Reads catalog metadata and row counts only. Contains no DDL or DML.
SELECT jsonb_pretty(jsonb_build_object(
  'report', 'TTL_DG05_RETENTION_GOVERNANCE_POSTCHECK',
  'mode', 'READ_ONLY_CATALOG_AND_ROW_COUNT_INSPECTION',
  'database', current_database(),
  'postgres_version', current_setting('server_version'),
  'execution_role', current_user,
  'transaction_read_only', current_setting('transaction_read_only'),

  'tables', (
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table', expected.table_name,
      'exists', c.oid IS NOT NULL,
      'owner', CASE WHEN c.oid IS NULL THEN NULL ELSE pg_get_userbyid(c.relowner) END,
      'rls_enabled', COALESCE(c.relrowsecurity, false),
      'rls_forced', COALESCE(c.relforcerowsecurity, false),
      'runtime_select', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') END,
      'runtime_table_insert', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') END,
      'runtime_table_update', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') END,
      'runtime_delete', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') END,
      'runtime_truncate', CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime', c.oid, 'TRUNCATE') END,
      'policies', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
          'name', p.policyname, 'command', p.cmd, 'roles', p.roles,
          'using', p.qual, 'with_check', p.with_check
        ) ORDER BY p.policyname), '[]'::jsonb)
        FROM pg_policies p
        WHERE p.schemaname = 'public' AND p.tablename = expected.table_name
      )
    ) ORDER BY expected.table_name), '[]'::jsonb)
    FROM (VALUES
      ('ttl_dg_retention_policies_v2'),
      ('ttl_dg_retention_policy_versions_v2'),
      ('ttl_dg_retention_policy_submissions_v2'),
      ('ttl_dg_retention_policy_decisions_v2'),
      ('ttl_dg_retention_policy_activation_events_v2'),
      ('ttl_dg_retention_policy_current_v2')
    ) AS expected(table_name)
    LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || quote_ident(expected.table_name))
  ),

  'row_counts', jsonb_build_object(
    'policy_headers', (SELECT count(*) FROM public.ttl_dg_retention_policies_v2),
    'policy_versions', (SELECT count(*) FROM public.ttl_dg_retention_policy_versions_v2),
    'submissions', (SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2),
    'decisions', (SELECT count(*) FROM public.ttl_dg_retention_policy_decisions_v2),
    'activation_events', (SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2),
    'current_projection', (SELECT count(*) FROM public.ttl_dg_retention_policy_current_v2)
  ),

  'actor_separation_constraints', (
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table', cl.relname, 'name', con.conname,
      'validated', con.convalidated, 'definition', pg_get_constraintdef(con.oid)
    ) ORDER BY con.conname), '[]'::jsonb)
    FROM pg_constraint con
    JOIN pg_class cl ON cl.oid = con.conrelid
    JOIN pg_namespace ns ON ns.oid = cl.relnamespace
    WHERE ns.nspname = 'public'
      AND (
        (cl.relname = 'ttl_dg_retention_policy_submissions_v2'
          AND con.conname = 'ck_ttl_dg_retention_submission_actor_independent_v2')
        OR
        (cl.relname = 'ttl_dg_retention_policy_activation_events_v2'
          AND con.conname = 'ck_ttl_dg_retention_activation_actor_separation_v3')
      )
  ),

  'draft_status_check', (
    SELECT jsonb_build_object(
      'exists', true,
      'validated', con.convalidated,
      'definition', pg_get_constraintdef(con.oid),
      'expression', pg_get_expr(con.conbin, con.conrelid),
      'matches_expected_draft_only_expression',
        pg_get_expr(con.conbin, con.conrelid) = '((status)::text = ''DRAFT''::text)'
    )
    FROM pg_constraint con
    WHERE con.conname = 'ck_ttl_dg_retention_status'
      AND con.conrelid = 'public.ttl_dg_retention_policy_versions_v2'::regclass
  ),

  'actor_violation_counts', jsonb_build_object(
    'submission_author_self_submit', (
      SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2
      WHERE submitted_by_user_id = policy_author_user_id
    ),
    'decision_author_or_submitter_self_review', (
      SELECT count(*) FROM public.ttl_dg_retention_policy_decisions_v2
      WHERE decided_by_user_id IN (policy_author_user_id, submitted_by_user_id)
    ),
    'activation_actor_overlap', (
      SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2
      WHERE policy_author_user_id = submitted_by_user_id
         OR activated_by_user_id IN (policy_author_user_id, submitted_by_user_id, decided_by_user_id)
    )
  ),

  'submission_actor_separation_violations', (
    SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2
    WHERE submitted_by_user_id = policy_author_user_id
  ),

  'activation_actor_separation_violations', (
    SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2
    WHERE policy_author_user_id = submitted_by_user_id
       OR activated_by_user_id IN (policy_author_user_id, submitted_by_user_id, decided_by_user_id)
  ),

  'governance_triggers', (
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table', cl.relname, 'name', tg.tgname,
      'enabled', tg.tgenabled <> 'D',
      'enabled_mode', tg.tgenabled,
      'definition', pg_get_triggerdef(tg.oid)
    ) ORDER BY cl.relname, tg.tgname), '[]'::jsonb)
    FROM pg_trigger tg
    JOIN pg_class cl ON cl.oid = tg.tgrelid
    JOIN pg_namespace ns ON ns.oid = cl.relnamespace
    WHERE ns.nspname = 'public' AND NOT tg.tgisinternal
      AND tg.tgname IN (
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

  'runtime_column_grants', jsonb_build_object(
    'insert_columns', (
      SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'table', table_name, 'column', column_name
      ) ORDER BY table_name, column_name), '[]'::jsonb)
      FROM (
        SELECT DISTINCT table_name, column_name
        FROM information_schema.column_privileges
        WHERE table_schema = 'public'
          AND grantee = 'ttl_app_runtime'
          AND privilege_type = 'INSERT'
          AND table_name IN (
            'ttl_dg_retention_policy_submissions_v2',
            'ttl_dg_retention_policy_decisions_v2',
            'ttl_dg_retention_policy_activation_events_v2',
            'ttl_dg_retention_policy_current_v2'
          )
      ) g
    ),
    'update_columns', (
      SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'table', table_name, 'column', column_name
      ) ORDER BY table_name, column_name), '[]'::jsonb)
      FROM (
        SELECT DISTINCT table_name, column_name
        FROM information_schema.column_privileges
        WHERE table_schema = 'public'
          AND grantee = 'ttl_app_runtime'
          AND privilege_type = 'UPDATE'
          AND table_name IN (
            'ttl_dg_retention_policy_submissions_v2',
            'ttl_dg_retention_policy_decisions_v2',
            'ttl_dg_retention_policy_activation_events_v2',
            'ttl_dg_retention_policy_current_v2'
          )
      ) g
    )
  ),

  'required_unique_indexes', (
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'name', ci.relname, 'table', ct.relname,
      'unique', i.indisunique, 'valid', i.indisvalid,
      'definition', pg_get_indexdef(i.indexrelid)
    ) ORDER BY ci.relname), '[]'::jsonb)
    FROM pg_index i
    JOIN pg_class ci ON ci.oid = i.indexrelid
    JOIN pg_class ct ON ct.oid = i.indrelid
    JOIN pg_namespace ns ON ns.oid = ct.relnamespace
    WHERE ns.nspname = 'public'
      AND ci.relname IN (
        'uq_ttl_dg_retention_policy_record_scope_v2',
        'uq_ttl_dg_retention_version_identity_v2'
      )
  ),

  'current_projection_orphans', (
    SELECT count(*)
    FROM public.ttl_dg_retention_policy_current_v2 c
    LEFT JOIN public.ttl_dg_retention_policy_activation_events_v2 a
      ON a.workspace_id = c.workspace_id
     AND a.record_type_code = c.record_type_code
     AND a.policy_id = c.policy_id
     AND a.activation_event_id = c.activation_event_id
     AND a.policy_version_id = c.policy_version_id
     AND a.version_number = c.version_number
     AND a.activated_by_user_id = c.activated_by_user_id
    WHERE a.activation_event_id IS NULL
  ),

  'runtime_delete_or_truncate_table_grants', (
    SELECT count(*)
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relname IN (
        'ttl_dg_retention_policies_v2',
        'ttl_dg_retention_policy_versions_v2',
        'ttl_dg_retention_policy_submissions_v2',
        'ttl_dg_retention_policy_decisions_v2',
        'ttl_dg_retention_policy_activation_events_v2',
        'ttl_dg_retention_policy_current_v2'
      )
      AND (
        has_table_privilege('ttl_app_runtime', c.oid, 'DELETE')
        OR has_table_privilege('ttl_app_runtime', c.oid, 'TRUNCATE')
      )
  )
));
