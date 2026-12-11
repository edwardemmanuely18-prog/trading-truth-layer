-- TTL Shared Artifact Integrity B1.1 — READ-ONLY POST-INSTALL VERIFICATION
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS table_owner,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete,
       has_table_privilege('ttl_app_runtime', c.oid, 'TRUNCATE') AS runtime_truncate
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2',
      'ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY c.relname;

SELECT schemaname, tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2',
      'ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY tablename, policyname;

SELECT event_object_table AS table_name,
       trigger_name,
       action_timing,
       event_manipulation,
       action_statement
FROM information_schema.triggers
WHERE trigger_schema = 'public'
  AND trigger_name LIKE 'trg_ttl_artifact_integrity%'
ORDER BY event_object_table, trigger_name, event_manipulation;

SELECT conname AS constraint_name,
       conrelid::regclass AS table_name,
       confrelid::regclass AS references_table,
       pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conname = 'fk_ttl_artifact_integrity_record_signing_key_v2';

SELECT count(*) AS integrity_tables_present
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2',
      'ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  ) AND c.relkind = 'r';

ROLLBACK;
