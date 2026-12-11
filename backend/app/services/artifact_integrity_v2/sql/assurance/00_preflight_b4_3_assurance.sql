-- TTL Artifact Integrity V2 — B4.3 Institutional Assurance preflight.
-- Read-only. Review every result set. Manual execution only.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS current_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_database() = 'neondb' AS expected_database,
       current_user = 'neondb_owner' AS expected_owner_role;

SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

SELECT expected.name,
       to_regclass('public.' || expected.name)::text AS relation_name,
       expected.expected_state
FROM (VALUES
    ('workspaces', 'MUST_EXIST'),
    ('ttl_artifact_integrity_records_v2', 'MUST_EXIST'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'MUST_EXIST'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'MUST_EXIST'),
    ('ttl_artifact_integrity_assurance_cases_v2', 'MUST_BE_ABSENT'),
    ('ttl_artifact_integrity_assurance_case_findings_v2', 'MUST_BE_ABSENT'),
    ('ttl_artifact_integrity_assurance_reviews_v2', 'MUST_BE_ABSENT'),
    ('ttl_artifact_integrity_assurance_events_v2', 'MUST_BE_ABSENT'),
    ('ttl_artifact_integrity_assurance_reports_v2', 'MUST_BE_ABSENT')
) AS expected(name, expected_state)
ORDER BY expected.name;

SELECT c.relname,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_reconciliation_runs_v2',
      'ttl_artifact_integrity_reconciliation_findings_v2'
  )
ORDER BY c.relname;

SELECT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'SELECT') AS runtime_can_select_reconciliation_runs,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'SELECT') AS runtime_can_select_reconciliation_findings,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT') AS runtime_can_select_integrity_records,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'UPDATE') AS runtime_can_update_reconciliation_runs,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'DELETE') AS runtime_can_delete_reconciliation_runs,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'UPDATE') AS runtime_can_update_reconciliation_findings,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'DELETE') AS runtime_can_delete_reconciliation_findings;

SELECT to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()')::text AS append_only_trigger_function;

SELECT c.relname AS table_name, t.tgname, t.tgenabled,
       pg_get_triggerdef(t.oid) AS trigger_definition
FROM pg_trigger t
JOIN pg_class c ON c.oid=t.tgrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND NOT t.tgisinternal
  AND c.relname IN (
      'ttl_artifact_integrity_reconciliation_runs_v2',
      'ttl_artifact_integrity_reconciliation_findings_v2'
  )
ORDER BY c.relname, t.tgname;

SELECT expected.name,
       to_regclass('public.' || expected.name)::text AS existing_relation
FROM (VALUES
    ('ttl_artifact_integrity_assurance_cases_v2'),
    ('ttl_artifact_integrity_assurance_case_findings_v2'),
    ('ttl_artifact_integrity_assurance_reviews_v2'),
    ('ttl_artifact_integrity_assurance_events_v2'),
    ('ttl_artifact_integrity_assurance_reports_v2'),
    ('ix_ttl_artifact_integrity_assurance_cases_created_v2'),
    ('ix_ttl_artifact_integrity_assurance_findings_source_v2'),
    ('ix_ttl_artifact_integrity_assurance_reviews_actor_v2'),
    ('ix_ttl_artifact_integrity_assurance_events_type_v2'),
    ('ix_ttl_artifact_integrity_assurance_reports_created_v2'),
    ('uq_ttl_artifact_integrity_assurance_event_decision_v2')
) AS expected(name)
ORDER BY expected.name;

SELECT current_database() = 'neondb'
   AND current_user = 'neondb_owner'
   AND current_setting('transaction_read_only') = 'on'
   AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
   AND (SELECT data_type FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspaces' AND column_name='id') = 'integer'
   AND NOT EXISTS (
       SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='public' AND c.relname IN (
          'ttl_artifact_integrity_records_v2',
          'ttl_artifact_integrity_reconciliation_runs_v2',
          'ttl_artifact_integrity_reconciliation_findings_v2'
       ) AND (c.relkind <> 'r' OR c.relrowsecurity IS DISTINCT FROM TRUE OR c.relforcerowsecurity IS DISTINCT FROM TRUE)
   )
   AND has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'SELECT')
   AND has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'SELECT')
   AND has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT')
   AND NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'UPDATE')
   AND NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_runs_v2', 'DELETE')
   AND NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'UPDATE')
   AND NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_reconciliation_findings_v2', 'DELETE')
   AND to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NOT NULL
   AND (SELECT COUNT(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND NOT t.tgisinternal AND t.tgenabled='O'
          AND c.relname IN ('ttl_artifact_integrity_reconciliation_runs_v2','ttl_artifact_integrity_reconciliation_findings_v2')
          AND pg_get_triggerdef(t.oid) LIKE '%ttl_reject_artifact_integrity_mutation_v2%') = 2
   AND NOT EXISTS (
       SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='public' AND c.relname IN (
          'ttl_artifact_integrity_assurance_cases_v2',
          'ttl_artifact_integrity_assurance_case_findings_v2',
          'ttl_artifact_integrity_assurance_reviews_v2',
          'ttl_artifact_integrity_assurance_events_v2',
          'ttl_artifact_integrity_assurance_reports_v2',
          'ix_ttl_artifact_integrity_assurance_cases_created_v2',
          'ix_ttl_artifact_integrity_assurance_findings_source_v2',
          'ix_ttl_artifact_integrity_assurance_reviews_actor_v2',
          'ix_ttl_artifact_integrity_assurance_events_type_v2',
          'ix_ttl_artifact_integrity_assurance_reports_created_v2',
          'uq_ttl_artifact_integrity_assurance_event_decision_v2'
       )
   ) AS preflight_ready;

ROLLBACK;
