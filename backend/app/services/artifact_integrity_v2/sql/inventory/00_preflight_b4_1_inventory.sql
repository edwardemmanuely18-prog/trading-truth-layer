-- B4.1 preflight: immutable object inventory.
-- Read-only. Execute against the intended Neon acceptance branch as neondb_owner.
BEGIN READ ONLY;

SELECT
    current_database() AS database_name,
    current_user AS current_role,
    current_setting('transaction_read_only') AS transaction_read_only,
    (current_database() = 'neondb') AS expected_database,
    (current_user = 'neondb_owner') AS expected_owner_role;

SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

SELECT
    to_regclass('public.workspaces') AS workspaces_table,
    to_regclass('public.ttl_artifact_integrity_records_v2') AS integrity_records,
    to_regclass('public.ttl_artifact_integrity_components_v2') AS integrity_components,
    to_regclass('public.ttl_artifact_integrity_events_v2') AS integrity_events,
    to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') AS append_only_trigger_function;

SELECT
    c.relname,
    c.relkind,
    c.relrowsecurity,
    c.relforcerowsecurity,
    pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_inventory_runs_v2',
      'ttl_artifact_integrity_inventory_objects_v2'
  )
ORDER BY c.relname;

-- B1 base tables must remain protected by RLS + FORCE RLS.
SELECT
    c.relname,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls_enabled,
    (c.relrowsecurity AND c.relforcerowsecurity) AS acceptable_for_inventory
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2'
  )
ORDER BY c.relname;

-- Existing B1 record-table runtime privileges must remain least-privilege.
SELECT
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT') AS runtime_can_select,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'INSERT') AS runtime_can_insert,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'UPDATE') AS runtime_can_update,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'DELETE') AS runtime_can_delete,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'TRUNCATE') AS runtime_can_truncate,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'REFERENCES') AS runtime_can_references,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'TRIGGER') AS runtime_can_create_trigger;

SELECT
    name,
    CASE WHEN to_regclass('public.' || name) IS NULL THEN NULL
         ELSE to_regclass('public.' || name)::text END AS existing_relation
FROM (VALUES
    ('ix_ttl_artifact_integrity_inventory_runs_created_v2'),
    ('ix_ttl_artifact_integrity_inventory_objects_key_v2'),
    ('ix_ttl_artifact_integrity_inventory_objects_retention_v2')
) AS expected(name);

SELECT
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT') AS runtime_can_select_integrity_records,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'INSERT') AS runtime_can_insert_integrity_records,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'UPDATE') AS runtime_can_update_integrity_records,
    has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'DELETE') AS runtime_can_delete_integrity_records;

ROLLBACK;
