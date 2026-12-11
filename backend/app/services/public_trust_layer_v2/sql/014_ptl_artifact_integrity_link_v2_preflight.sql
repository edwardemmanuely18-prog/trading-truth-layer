-- PTL V2 shared artifact-integrity linkage — READ-ONLY PREFLIGHT
-- Execute only on ttl-02b04a-notifications-acceptance / neondb / neondb_owner.
-- This script performs catalog/ACL inspection only; it makes no changes.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '3s';

-- RESULT 1: confirm the connected database and read-only execution role.
SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       current_setting('transaction_read_only') AS transaction_read_only;

-- RESULT 2: confirm least-privilege role attributes.
SELECT rolname, rolsuper, rolbypassrls, rolinherit, rolcanlogin
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

-- RESULT 3: PTL and shared integrity table ownership/RLS posture.
SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS table_owner,
       c.reltuples::bigint AS estimated_rows
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind = 'r'
  AND c.relname IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2',
      'ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2',
      'ttl_ptl_artifacts_v2',
      'audit_events'
  )
ORDER BY c.relname;

-- RESULT 4: exact columns/types needed by the FK and commit-time binding trigger.
SELECT table_name, column_name, data_type, udt_name, is_nullable, character_maximum_length
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (
      (table_name = 'ttl_ptl_artifacts_v2' AND column_name IN (
          'workspace_id','artifact_id','artifact_version','artifact_type','classification',
          'storage_key','file_name','media_type','content_sha256','byte_length','created_by_user_id',
          'integrity_artifact_id','integrity_artifact_version','integrity_manifest_sha256','integrity_signing_key_id'
      ))
      OR (table_name = 'ttl_artifact_integrity_records_v2' AND column_name IN (
          'workspace_id','artifact_id','artifact_version','producer_domain','producer_kind',
          'producer_artifact_ref','producer_version','artifact_role','file_name','media_type',
          'classification','byte_length','content_sha256','manifest_sha256','signing_key_id',
          'storage_key','storage_immutable','actor_user_id'
      ))
      OR (table_name = 'audit_events' AND column_name IN (
          'event_type','entity_type','entity_id','actor_id','workspace_id','new_state'
      ))
  )
ORDER BY table_name, ordinal_position;

-- RESULT 5: current effective runtime privileges. The migration adds no grants.
SELECT t.table_name,
       has_table_privilege('ttl_app_runtime', format('public.%I', t.table_name), 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', format('public.%I', t.table_name), 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', format('public.%I', t.table_name), 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', format('public.%I', t.table_name), 'DELETE') AS runtime_delete,
       has_table_privilege('ttl_app_runtime', format('public.%I', t.table_name), 'TRUNCATE') AS runtime_truncate
FROM (VALUES
    ('ttl_ptl_artifacts_v2'),
    ('audit_events'),
    ('ttl_artifact_integrity_records_v2'),
    ('ttl_artifact_integrity_components_v2'),
    ('ttl_artifact_integrity_events_v2'),
    ('ttl_artifact_integrity_signing_keys_v2'),
    ('ttl_artifact_integrity_signing_key_events_v2')
) AS t(table_name)
ORDER BY t.table_name;

-- RESULT 6: existing RLS policies. Workspace-scoped SELECT/INSERT must remain in place.
SELECT schemaname, tablename, policyname, permissive, roles, cmd,
       qual AS using_expression,
       with_check AS check_expression
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
      'ttl_ptl_artifacts_v2', 'audit_events',
      'ttl_artifact_integrity_records_v2', 'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2', 'ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY tablename, policyname;

-- RESULT 7: object-name collision checks; all must be absent before installation.
SELECT
    to_regprocedure('public.ttl_ptl_validate_artifact_integrity_link_v2()') AS validation_function_collision,
    to_regprocedure('public.ttl_ptl_reject_artifact_integrity_link_update_v2()') AS immutability_function_collision,
    EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_ttl_ptl_artifact_integrity_link_v2') AS check_constraint_collision,
    EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ttl_ptl_artifact_integrity_record_v2') AS foreign_key_collision,
    EXISTS (SELECT 1 FROM pg_class WHERE relname = 'uq_ttl_ptl_artifact_integrity_record_v2') AS unique_index_collision,
    EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_ttl_ptl_validate_artifact_integrity_link_v2') AS validation_trigger_collision,
    EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_ttl_ptl_integrity_link_immutable_v2') AS immutability_trigger_collision;

-- RESULT 8: current PTL row count and schema state. The link columns are
-- expected to be absent before installation, so this preflight never queries them.
SELECT COUNT(*) AS total_ptl_artifacts,
       (SELECT COUNT(*)
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'ttl_ptl_artifacts_v2'
           AND column_name IN (
               'integrity_artifact_id', 'integrity_artifact_version',
               'integrity_manifest_sha256', 'integrity_signing_key_id'
           )) AS integrity_link_columns_present,
       CASE
           WHEN (SELECT COUNT(*)
                   FROM information_schema.columns
                  WHERE table_schema = 'public'
                    AND table_name = 'ttl_ptl_artifacts_v2'
                    AND column_name IN (
                        'integrity_artifact_id', 'integrity_artifact_version',
                        'integrity_manifest_sha256', 'integrity_signing_key_id'
                    )) = 0 THEN 'NOT_INSTALLED'
           ELSE 'PARTIAL_OR_ALREADY_INSTALLED'
       END AS integrity_link_schema_state
FROM public.ttl_ptl_artifacts_v2;

ROLLBACK;
