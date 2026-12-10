-- B4.1 postcheck: read-only verification of immutable workspace-scoped inventory.
BEGIN READ ONLY;

SELECT
    current_database() AS database_name,
    current_user AS current_role,
    current_setting('transaction_read_only') AS transaction_read_only;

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

SELECT
    c.relname,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls_enabled,
    pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2'
  )
ORDER BY c.relname;

SELECT
    tablename,
    policyname,
    cmd,
    roles,
    qual,
    with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
      'ttl_artifact_integrity_inventory_runs_v2',
      'ttl_artifact_integrity_inventory_objects_v2'
  )
ORDER BY tablename, policyname;

SELECT
    table_name,
    privilege_type,
    has_table_privilege('ttl_app_runtime', 'public.' || table_name, privilege_type) AS runtime_has_privilege
FROM (VALUES
    ('ttl_artifact_integrity_inventory_runs_v2'),
    ('ttl_artifact_integrity_inventory_objects_v2')
) AS t(table_name)
CROSS JOIN (VALUES
    ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'),
    ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')
) AS p(privilege_type)
ORDER BY table_name, privilege_type;

SELECT
    tgname,
    c.relname AS table_name,
    tgenabled,
    pg_get_triggerdef(t.oid) AS definition
FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_inventory_runs_v2',
      'ttl_artifact_integrity_inventory_objects_v2'
  )
  AND NOT t.tgisinternal
ORDER BY c.relname, tgname;

SELECT
    c.relname AS table_name,
    conname,
    contype,
    convalidated
FROM pg_constraint con
JOIN pg_class c ON c.oid = con.conrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_inventory_runs_v2',
      'ttl_artifact_integrity_inventory_objects_v2'
  )
ORDER BY c.relname, conname;

SELECT
    i.relname AS index_name,
    t.relname AS table_name,
    ix.indisvalid AS index_valid,
    ix.indisready AS index_ready,
    pg_get_indexdef(i.oid) AS index_definition
FROM pg_class i
JOIN pg_index ix ON ix.indexrelid = i.oid
JOIN pg_class t ON t.oid = ix.indrelid
JOIN pg_namespace n ON n.oid = i.relnamespace
WHERE n.nspname = 'public'
  AND i.relname IN (
      'ix_ttl_artifact_integrity_inventory_runs_created_v2',
      'ix_ttl_artifact_integrity_inventory_objects_key_v2',
      'ix_ttl_artifact_integrity_inventory_objects_retention_v2'
  )
ORDER BY i.relname;

SELECT
    (SELECT count(*) FROM public.ttl_artifact_integrity_inventory_runs_v2) AS inventory_run_rows_visible_to_owner,
    (SELECT count(*) FROM public.ttl_artifact_integrity_inventory_objects_v2) AS inventory_object_rows_visible_to_owner,
    'B4.1 stores metadata-only completed inventories; object bodies are never read or changed' AS verification_note;

ROLLBACK;
