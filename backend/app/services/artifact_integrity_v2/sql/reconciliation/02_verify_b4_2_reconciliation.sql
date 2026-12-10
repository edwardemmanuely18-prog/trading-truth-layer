-- B4.2 read-only post-install verification.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS current_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'ttl_artifact_integrity_reconciliation_runs_v2',
    'ttl_artifact_integrity_reconciliation_findings_v2'
  )
ORDER BY c.relname;


SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'ttl_artifact_integrity_reconciliation_runs_v2'
  AND column_name IN (
    'database_transaction_isolation', 'reference_catalog_cutoff_at',
    'integrity_records_created_after_inventory_start_count',
    'provider_write_once', 'provider_versioned_reads', 'provider_read_after_write',
    'provider_version_inventory', 'provider_retention_locked',
    'provider_includes_all_versions', 'provider_includes_delete_markers',
    'inventory_snapshot_integrity_complete', 'exact_version_content_checks_complete',
    'signed_reference_catalog_complete'
  )
ORDER BY column_name;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
    'ttl_artifact_integrity_reconciliation_runs_v2',
    'ttl_artifact_integrity_reconciliation_findings_v2'
  )
ORDER BY tablename, policyname;

SELECT table_name, privilege_type,
       has_table_privilege('ttl_app_runtime', 'public.' || table_name, privilege_type) AS runtime_has_privilege
FROM (VALUES
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'SELECT'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'INSERT'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'UPDATE'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'DELETE'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'TRUNCATE'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'REFERENCES'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'TRIGGER'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'SELECT'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'INSERT'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'UPDATE'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'DELETE'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'TRUNCATE'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'REFERENCES'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'TRIGGER')
) AS expected(table_name, privilege_type)
ORDER BY table_name, privilege_type;

SELECT tgname, c.relname AS table_name, tgenabled,
       pg_get_triggerdef(t.oid) AS definition
FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND NOT t.tgisinternal
  AND tgname IN (
    'trg_ttl_artifact_integrity_reconciliation_runs_immutable_v2',
    'trg_ttl_artifact_integrity_reconciliation_findings_immutable_v2'
  )
ORDER BY tgname;

SELECT c.relname AS table_name, con.conname AS constraint_name,
       con.contype AS constraint_type, con.convalidated AS validated,
       con.condeferrable AS is_deferrable, con.condeferred AS initially_deferred
FROM pg_constraint con
JOIN pg_class c ON c.oid = con.conrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'ttl_artifact_integrity_reconciliation_runs_v2',
    'ttl_artifact_integrity_reconciliation_findings_v2'
  )
ORDER BY c.relname, con.conname;

SELECT c.relname AS table_name, expected.constraint_name,
       (con.conname IS NOT NULL AND con.convalidated) AS expected_constraint_valid
FROM (VALUES
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'ck_ttl_artifact_integrity_reconciliation_complete_evidence_v2'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'ck_ttl_artifact_integrity_reconciliation_database_isolation_v2'),
    ('ttl_artifact_integrity_reconciliation_runs_v2', 'ck_ttl_artifact_integrity_reconciliation_counts_v2'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'ck_ttl_artifact_integrity_reconciliation_finding_version_v2'),
    ('ttl_artifact_integrity_reconciliation_findings_v2', 'ck_ttl_artifact_integrity_reconciliation_finding_detail_v2')
) AS expected(table_name, constraint_name)
LEFT JOIN pg_class c ON c.relname = expected.table_name
LEFT JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
LEFT JOIN pg_constraint con ON con.conrelid = c.oid AND con.conname = expected.constraint_name
WHERE n.nspname = 'public'
ORDER BY expected.table_name, expected.constraint_name;

SELECT i.relname AS index_name, t.relname AS table_name,
       ix.indisvalid AS index_valid, ix.indisready AS index_ready,
       pg_get_indexdef(i.oid) AS index_definition
FROM pg_class i
JOIN pg_index ix ON ix.indexrelid = i.oid
JOIN pg_class t ON t.oid = ix.indrelid
JOIN pg_namespace n ON n.oid = i.relnamespace
WHERE n.nspname = 'public'
  AND i.relname IN (
    'ix_ttl_artifact_integrity_reconciliation_runs_created_v2',
    'ix_ttl_artifact_integrity_reconciliation_findings_code_v2',
    'ix_ttl_artifact_integrity_reconciliation_findings_object_v2'
  )
ORDER BY i.relname;

SELECT
    COUNT(*) AS reconciliation_run_rows_visible_to_owner,
    COUNT(*) FILTER (WHERE provider_write_once IS NOT TRUE) AS runs_without_write_once_capability,
    COUNT(*) FILTER (WHERE provider_versioned_reads IS NOT TRUE) AS runs_without_versioned_read_capability,
    COUNT(*) FILTER (WHERE provider_read_after_write IS NOT TRUE) AS runs_without_read_after_write_capability,
    COUNT(*) FILTER (WHERE provider_version_inventory IS NOT TRUE) AS runs_without_version_inventory_capability,
    COUNT(*) FILTER (WHERE provider_retention_locked IS NOT TRUE) AS runs_without_retention_lock_capability,
    COUNT(*) FILTER (WHERE inventory_snapshot_integrity_complete IS NOT TRUE) AS runs_with_unverified_inventory_snapshot
FROM public.ttl_artifact_integrity_reconciliation_runs_v2;

SELECT
    (SELECT COUNT(*) FROM public.ttl_artifact_integrity_reconciliation_runs_v2) AS reconciliation_run_rows_visible_to_owner,
    (SELECT COUNT(*) FROM public.ttl_artifact_integrity_reconciliation_findings_v2) AS reconciliation_finding_rows_visible_to_owner,
    'B4.2 installs metadata and findings structures only; no reconciliation is executed by SQL' AS verification_note;

ROLLBACK;
