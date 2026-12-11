-- PTL V2 shared artifact-integrity linkage — READ-ONLY VERIFICATION
-- Execute only on ttl-02b04a-notifications-acceptance / neondb / neondb_owner.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';

-- RESULT 1: current database/role and read-only mode.
SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

-- RESULT 2: four additive nullable linkage columns.
SELECT column_name, data_type, is_nullable, character_maximum_length
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'ttl_ptl_artifacts_v2'
  AND column_name IN ('integrity_artifact_id','integrity_artifact_version','integrity_manifest_sha256','integrity_signing_key_id')
ORDER BY ordinal_position;

-- RESULT 3: validated check and composite foreign key.
SELECT conname AS constraint_name,
       contype AS constraint_type,
       pg_get_constraintdef(oid) AS definition,
       convalidated AS validated
FROM pg_constraint
WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND conname IN ('ck_ttl_ptl_artifact_integrity_link_v2','fk_ttl_ptl_artifact_integrity_record_v2')
ORDER BY conname;

-- RESULT 4: exact partial uniqueness index.
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public' AND tablename = 'ttl_ptl_artifacts_v2'
  AND indexname = 'uq_ttl_ptl_artifact_integrity_record_v2';

-- RESULT 5: trigger definitions and invoker/security configuration.
SELECT t.tgname AS trigger_name,
       t.tgenabled AS trigger_enabled,
       t.tgdeferrable AS deferrable,
       t.tginitdeferred AS initially_deferred,
       p.proname AS function_name,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       pg_get_triggerdef(t.oid) AS trigger_definition
FROM pg_trigger t
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE t.tgrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND t.tgname IN ('trg_ttl_ptl_validate_artifact_integrity_link_v2','trg_ttl_ptl_integrity_link_immutable_v2')
  AND NOT t.tgisinternal
ORDER BY t.tgname;

-- RESULT 6: existing PTL/audit RLS and effective runtime ACL are unchanged.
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
      'ttl_ptl_artifacts_v2','audit_events',
      'ttl_artifact_integrity_records_v2','ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2','ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY c.relname;

-- RESULT 7: existing policies remain workspace-scoped.
SELECT schemaname, tablename, policyname, roles, cmd,
       qual AS using_expression, with_check AS check_expression
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
      'ttl_ptl_artifacts_v2','audit_events',
      'ttl_artifact_integrity_records_v2','ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2','ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY tablename, policyname;

-- RESULT 8: history is preserved; no rows are backfilled by the migration.
SELECT COUNT(*) AS total_ptl_artifacts,
       COUNT(*) FILTER (WHERE integrity_artifact_id IS NULL) AS legacy_unlinked_artifacts,
       COUNT(*) FILTER (WHERE integrity_artifact_id IS NOT NULL) AS linked_artifacts
FROM public.ttl_ptl_artifacts_v2;

ROLLBACK;
