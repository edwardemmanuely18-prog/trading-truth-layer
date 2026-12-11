-- IIS-08-03 shared artifact-integrity linkage: READ-ONLY POST-INSTALL VERIFICATION
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema='public' AND table_name='ttl_iis_report_artifacts_v2'
  AND column_name IN (
      'integrity_artifact_id','integrity_artifact_version',
      'integrity_manifest_sha256','integrity_signing_key_id'
  )
ORDER BY column_name;

SELECT conname AS constraint_name, contype AS constraint_type,
       pg_get_constraintdef(oid) AS definition, convalidated AS validated
FROM pg_constraint
WHERE conrelid='public.ttl_iis_report_artifacts_v2'::regclass
  AND conname IN ('ck_iis0803_artifact_integrity_link_v2','fk_iis0803_artifact_integrity_record_v2')
ORDER BY conname;

SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname='public' AND tablename='ttl_iis_report_artifacts_v2'
  AND indexname='uq_iis0803_artifact_integrity_record_v2';

SELECT t.tgname AS trigger_name, t.tgenabled AS trigger_enabled,
       p.proname AS function_name,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       pg_get_functiondef(p.oid) AS function_definition,
       pg_get_triggerdef(t.oid) AS trigger_definition
FROM pg_trigger t
JOIN pg_proc p ON p.oid=t.tgfoid
WHERE t.tgrelid='public.ttl_iis_report_artifacts_v2'::regclass
  AND t.tgname='trg_iis0803_validate_artifact_integrity_link_v2'
  AND NOT t.tgisinternal;

-- Existing table RLS settings are reported, not altered by this migration.
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
      'ttl_iis_report_artifacts_v2','ttl_investigation_events_v2',
      'ttl_artifact_integrity_records_v2','ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2','ttl_artifact_integrity_signing_keys_v2'
  )
ORDER BY c.relname;

-- Effective runtime privileges: no new GRANT is part of this migration.
WITH target(table_name) AS (
    VALUES
      ('ttl_iis_report_artifacts_v2'),
      ('ttl_investigation_events_v2'),
      ('ttl_artifact_integrity_records_v2'),
      ('ttl_artifact_integrity_components_v2'),
      ('ttl_artifact_integrity_events_v2'),
      ('ttl_artifact_integrity_signing_keys_v2')
)
SELECT t.table_name,
       has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'DELETE') AS runtime_delete,
       has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'TRUNCATE') AS runtime_truncate
FROM target t
WHERE to_regclass('public.' || t.table_name) IS NOT NULL
ORDER BY t.table_name;

-- The IIS artifact and case-event INSERT/SELECT policies must remain tenant-bound.
SELECT schemaname, tablename, policyname, permissive, roles, cmd,
       qual AS using_expression,
       with_check AS check_expression
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_iis_report_artifacts_v2','ttl_investigation_events_v2')
  AND ('ttl_app_runtime'=ANY(roles) OR 'public'=ANY(roles))
ORDER BY tablename, policyname;

SELECT count(*) FILTER (WHERE integrity_artifact_id IS NULL) AS legacy_unlinked_artifacts,
       count(*) FILTER (WHERE integrity_artifact_id IS NOT NULL) AS linked_artifacts,
       count(*) AS total_iis_artifacts
FROM public.ttl_iis_report_artifacts_v2;

ROLLBACK;
