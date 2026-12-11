-- TTL Artifact Integrity V2 — B4.3 Institutional Assurance post-install verification.
-- Read-only. Review every result set. This script does not create or execute assurance cases.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS current_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT c.relname,
       c.relkind,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname IN (
    'ttl_artifact_integrity_assurance_cases_v2',
    'ttl_artifact_integrity_assurance_case_findings_v2',
    'ttl_artifact_integrity_assurance_reviews_v2',
    'ttl_artifact_integrity_assurance_events_v2',
    'ttl_artifact_integrity_assurance_reports_v2'
)
ORDER BY c.relname;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public' AND tablename IN (
    'ttl_artifact_integrity_assurance_cases_v2',
    'ttl_artifact_integrity_assurance_case_findings_v2',
    'ttl_artifact_integrity_assurance_reviews_v2',
    'ttl_artifact_integrity_assurance_events_v2',
    'ttl_artifact_integrity_assurance_reports_v2'
)
ORDER BY tablename, policyname;

SELECT table_name, privilege_type,
       has_table_privilege('ttl_app_runtime', 'public.' || table_name, privilege_type) AS runtime_has_privilege
FROM (VALUES
    ('ttl_artifact_integrity_assurance_cases_v2','SELECT'),('ttl_artifact_integrity_assurance_cases_v2','INSERT'),('ttl_artifact_integrity_assurance_cases_v2','UPDATE'),('ttl_artifact_integrity_assurance_cases_v2','DELETE'),('ttl_artifact_integrity_assurance_cases_v2','TRUNCATE'),('ttl_artifact_integrity_assurance_cases_v2','REFERENCES'),('ttl_artifact_integrity_assurance_cases_v2','TRIGGER'),
    ('ttl_artifact_integrity_assurance_case_findings_v2','SELECT'),('ttl_artifact_integrity_assurance_case_findings_v2','INSERT'),('ttl_artifact_integrity_assurance_case_findings_v2','UPDATE'),('ttl_artifact_integrity_assurance_case_findings_v2','DELETE'),('ttl_artifact_integrity_assurance_case_findings_v2','TRUNCATE'),('ttl_artifact_integrity_assurance_case_findings_v2','REFERENCES'),('ttl_artifact_integrity_assurance_case_findings_v2','TRIGGER'),
    ('ttl_artifact_integrity_assurance_reviews_v2','SELECT'),('ttl_artifact_integrity_assurance_reviews_v2','INSERT'),('ttl_artifact_integrity_assurance_reviews_v2','UPDATE'),('ttl_artifact_integrity_assurance_reviews_v2','DELETE'),('ttl_artifact_integrity_assurance_reviews_v2','TRUNCATE'),('ttl_artifact_integrity_assurance_reviews_v2','REFERENCES'),('ttl_artifact_integrity_assurance_reviews_v2','TRIGGER'),
    ('ttl_artifact_integrity_assurance_events_v2','SELECT'),('ttl_artifact_integrity_assurance_events_v2','INSERT'),('ttl_artifact_integrity_assurance_events_v2','UPDATE'),('ttl_artifact_integrity_assurance_events_v2','DELETE'),('ttl_artifact_integrity_assurance_events_v2','TRUNCATE'),('ttl_artifact_integrity_assurance_events_v2','REFERENCES'),('ttl_artifact_integrity_assurance_events_v2','TRIGGER'),
    ('ttl_artifact_integrity_assurance_reports_v2','SELECT'),('ttl_artifact_integrity_assurance_reports_v2','INSERT'),('ttl_artifact_integrity_assurance_reports_v2','UPDATE'),('ttl_artifact_integrity_assurance_reports_v2','DELETE'),('ttl_artifact_integrity_assurance_reports_v2','TRUNCATE'),('ttl_artifact_integrity_assurance_reports_v2','REFERENCES'),('ttl_artifact_integrity_assurance_reports_v2','TRIGGER')
) AS p(table_name, privilege_type)
ORDER BY table_name, privilege_type;

SELECT t.tgname, c.relname AS table_name, t.tgenabled,
       pg_get_triggerdef(t.oid) AS definition
FROM pg_trigger t
JOIN pg_class c ON c.oid=t.tgrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND NOT t.tgisinternal
  AND c.relname IN (
    'ttl_artifact_integrity_assurance_cases_v2',
    'ttl_artifact_integrity_assurance_case_findings_v2',
    'ttl_artifact_integrity_assurance_reviews_v2',
    'ttl_artifact_integrity_assurance_events_v2',
    'ttl_artifact_integrity_assurance_reports_v2'
  )
ORDER BY c.relname, t.tgname;

SELECT conrelid::regclass::text AS table_name, conname AS constraint_name,
       contype AS constraint_type, convalidated AS validated
FROM pg_constraint
WHERE conrelid IN (
    'public.ttl_artifact_integrity_assurance_cases_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_case_findings_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_reviews_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_events_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_reports_v2'::regclass
)
ORDER BY table_name, constraint_name;

SELECT indexrelid::regclass::text AS index_name, indrelid::regclass::text AS table_name,
       indisvalid AS index_valid, indisready AS index_ready,
       pg_get_indexdef(indexrelid) AS index_definition
FROM pg_index
WHERE indrelid IN (
    'public.ttl_artifact_integrity_assurance_cases_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_case_findings_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_reviews_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_events_v2'::regclass,
    'public.ttl_artifact_integrity_assurance_reports_v2'::regclass
)
ORDER BY index_name;

SELECT 'cases' AS table_name, COUNT(*) AS rows_visible_to_owner FROM public.ttl_artifact_integrity_assurance_cases_v2
UNION ALL SELECT 'case_findings', COUNT(*) FROM public.ttl_artifact_integrity_assurance_case_findings_v2
UNION ALL SELECT 'reviews', COUNT(*) FROM public.ttl_artifact_integrity_assurance_reviews_v2
UNION ALL SELECT 'events', COUNT(*) FROM public.ttl_artifact_integrity_assurance_events_v2
UNION ALL SELECT 'reports', COUNT(*) FROM public.ttl_artifact_integrity_assurance_reports_v2
ORDER BY table_name;

SELECT
    (SELECT COUNT(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname IN (
        'ttl_artifact_integrity_assurance_cases_v2',
        'ttl_artifact_integrity_assurance_case_findings_v2',
        'ttl_artifact_integrity_assurance_reviews_v2',
        'ttl_artifact_integrity_assurance_events_v2',
        'ttl_artifact_integrity_assurance_reports_v2'
     ) AND c.relrowsecurity IS TRUE AND c.relforcerowsecurity IS TRUE) = 5 AS all_tables_have_rls_force,
    (SELECT COUNT(*) FROM pg_policies WHERE schemaname='public' AND tablename IN (
        'ttl_artifact_integrity_assurance_cases_v2',
        'ttl_artifact_integrity_assurance_case_findings_v2',
        'ttl_artifact_integrity_assurance_reviews_v2',
        'ttl_artifact_integrity_assurance_events_v2',
        'ttl_artifact_integrity_assurance_reports_v2'
     ) AND roles @> ARRAY['ttl_app_runtime']::name[] AND cmd IN ('SELECT','INSERT')) = 10 AS all_workspace_policies_present,
    NOT EXISTS (
        SELECT 1 FROM (VALUES
          ('ttl_artifact_integrity_assurance_cases_v2'),
          ('ttl_artifact_integrity_assurance_case_findings_v2'),
          ('ttl_artifact_integrity_assurance_reviews_v2'),
          ('ttl_artifact_integrity_assurance_events_v2'),
          ('ttl_artifact_integrity_assurance_reports_v2')
        ) v(table_name)
        WHERE has_table_privilege('ttl_app_runtime','public.'||v.table_name,'UPDATE')
           OR has_table_privilege('ttl_app_runtime','public.'||v.table_name,'DELETE')
           OR has_table_privilege('ttl_app_runtime','public.'||v.table_name,'TRUNCATE')
           OR has_table_privilege('ttl_app_runtime','public.'||v.table_name,'TRIGGER')
           OR has_table_privilege('ttl_app_runtime','public.'||v.table_name,'REFERENCES')
    ) AS runtime_mutations_prohibited,
    (SELECT COUNT(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
       JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname IN (
        'ttl_artifact_integrity_assurance_cases_v2',
        'ttl_artifact_integrity_assurance_case_findings_v2',
        'ttl_artifact_integrity_assurance_reviews_v2',
        'ttl_artifact_integrity_assurance_events_v2',
        'ttl_artifact_integrity_assurance_reports_v2'
     ) AND NOT t.tgisinternal AND t.tgenabled='O'
       AND pg_get_triggerdef(t.oid) LIKE '%ttl_reject_artifact_integrity_mutation_v2%') = 5 AS all_append_only_triggers_enabled;

ROLLBACK;
