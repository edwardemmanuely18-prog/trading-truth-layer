-- B4.2 read-only preflight: workspace-scoped integrity reconciliation.
-- Run manually as neondb_owner on the intended Neon acceptance branch/database.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS current_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       (current_database() = 'neondb') AS expected_database,
       (current_user = 'neondb_owner') AS expected_owner_role;

SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

-- Existing foundation and B4.1 relations must be present. B4.2 targets must be absent.
SELECT name, to_regclass('public.' || name) AS relation_name,
       CASE WHEN name IN (
           'ttl_artifact_integrity_reconciliation_runs_v2',
           'ttl_artifact_integrity_reconciliation_findings_v2'
       ) THEN 'MUST_BE_ABSENT' ELSE 'MUST_EXIST' END AS expected_state
FROM (VALUES
    ('workspaces'),
    ('ttl_artifact_integrity_records_v2'),
    ('ttl_artifact_integrity_components_v2'),
    ('ttl_artifact_integrity_events_v2'),
    ('ttl_artifact_integrity_signing_keys_v2'),
    ('ttl_artifact_integrity_signing_key_events_v2'),
    ('ttl_artifact_integrity_inventory_runs_v2'),
    ('ttl_artifact_integrity_inventory_objects_v2'),
    ('ttl_artifact_integrity_reconciliation_runs_v2'),
    ('ttl_artifact_integrity_reconciliation_findings_v2')
) AS required(name)
ORDER BY name;

-- All seven existing integrity/inventory tables must retain RLS + FORCE RLS.
SELECT c.relname, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'ttl_artifact_integrity_records_v2',
    'ttl_artifact_integrity_components_v2',
    'ttl_artifact_integrity_events_v2',
    'ttl_artifact_integrity_signing_keys_v2',
    'ttl_artifact_integrity_signing_key_events_v2',
    'ttl_artifact_integrity_inventory_runs_v2',
    'ttl_artifact_integrity_inventory_objects_v2'
  )
ORDER BY c.relname;

-- B4.1 capability fields consumed by B4.2 must exist in the installed schema.
-- Capability values are evidence; false values are allowed and yield LIMITED reconciliation, not a failed schema preflight.
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'ttl_artifact_integrity_inventory_runs_v2'
  AND column_name IN (
    'provider_write_once', 'provider_versioned_reads', 'provider_read_after_write',
    'provider_retention_locked', 'provider_includes_all_versions',
    'provider_includes_delete_markers', 'provider_version_inventory',
    'inventory_consistency', 'provider_snapshot_id_sha256'
  )
ORDER BY column_name;

SELECT
    COUNT(*) AS inventory_runs_visible_to_owner,
    COUNT(*) FILTER (WHERE provider_write_once IS NOT TRUE
        OR provider_versioned_reads IS NOT TRUE
        OR provider_read_after_write IS NOT TRUE
        OR provider_version_inventory IS NOT TRUE) AS existing_runs_missing_provider_capabilities,
    COUNT(*) FILTER (WHERE provider_includes_all_versions IS NOT TRUE
        OR provider_includes_delete_markers IS NOT TRUE) AS inventories_without_full_version_coverage
FROM public.ttl_artifact_integrity_inventory_runs_v2;

-- B4.2 uses B4.1 started_at as a conservative reference-catalog cutoff and
-- integrity-record created_at to avoid calling later registrations missing
-- from an earlier provider inventory.
SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND ((table_name = 'ttl_artifact_integrity_inventory_runs_v2' AND column_name = 'started_at')
    OR (table_name = 'ttl_artifact_integrity_records_v2' AND column_name = 'created_at'))
ORDER BY table_name, column_name;

-- Read-only reconciliation needs these SELECT grants; write paths remain unchanged.
SELECT
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_runs_v2', 'SELECT') AS runtime_can_select_inventory_runs,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_objects_v2', 'SELECT') AS runtime_can_select_inventory_objects,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT') AS runtime_can_select_integrity_records,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_components_v2', 'SELECT') AS runtime_can_select_integrity_components,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_keys_v2', 'SELECT') AS runtime_can_select_public_keys,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT') AS runtime_can_select_key_events,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_runs_v2', 'INSERT') AS runtime_can_insert_inventory_runs,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_runs_v2', 'UPDATE') AS runtime_can_update_inventory_runs,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_inventory_objects_v2', 'UPDATE') AS runtime_can_update_inventory_objects,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'UPDATE') AS runtime_can_update_integrity_records;

-- Check all B4.2 tables and index names without referencing absent tables in privilege functions.
SELECT name, to_regclass('public.' || name) AS existing_relation
FROM (VALUES
    ('ttl_artifact_integrity_reconciliation_runs_v2'),
    ('ttl_artifact_integrity_reconciliation_findings_v2'),
    ('ix_ttl_artifact_integrity_reconciliation_runs_created_v2'),
    ('ix_ttl_artifact_integrity_reconciliation_findings_code_v2'),
    ('ix_ttl_artifact_integrity_reconciliation_findings_object_v2')
) AS expected(name)
ORDER BY name;

SELECT to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') AS append_only_trigger_function;

ROLLBACK;
