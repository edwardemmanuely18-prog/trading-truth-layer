-- IIS-08-03 shared artifact-integrity link: READ-ONLY PREFLIGHT
-- Execute as neondb_owner against the intended neondb branch.
-- This script makes no schema, privilege, policy, or data changes.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '3s';

SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT r.rolname,
       r.rolsuper,
       r.rolbypassrls,
       r.rolinherit,
       r.rolcanlogin
FROM pg_roles r
WHERE r.rolname IN ('neondb_owner','ttl_app_runtime')
ORDER BY r.rolname;

-- Existing table ownership and RLS posture. The IIS table's existing RLS is
-- preserved as found; it is not FORCE-enabled by this migration. The shared
-- integrity registry must retain the FORCE RLS posture accepted in Batch 1.
SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS table_owner,
       c.reltuples::bigint AS estimated_rows
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
      'ttl_iis_report_artifacts_v2',
      'ttl_investigation_events_v2',
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2',
      'ttl_artifact_integrity_signing_keys_v2'
  )
ORDER BY c.relname;

-- Current effective privileges for the API role. Expected on IIS artifacts:
-- SELECT/INSERT true; UPDATE/DELETE/TRUNCATE false. The case event writer
-- requires SELECT/INSERT. Shared registry tables require only the exact
-- Batch 1 SELECT/INSERT or SELECT privileges; no grants are made here.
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
       to_regclass('public.' || t.table_name) IS NOT NULL AS table_present,
       CASE WHEN to_regrole('ttl_app_runtime') IS NOT NULL AND to_regclass('public.' || t.table_name) IS NOT NULL THEN has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'SELECT') END AS runtime_select,
       CASE WHEN to_regrole('ttl_app_runtime') IS NOT NULL AND to_regclass('public.' || t.table_name) IS NOT NULL THEN has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'INSERT') END AS runtime_insert,
       CASE WHEN to_regrole('ttl_app_runtime') IS NOT NULL AND to_regclass('public.' || t.table_name) IS NOT NULL THEN has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'UPDATE') END AS runtime_update,
       CASE WHEN to_regrole('ttl_app_runtime') IS NOT NULL AND to_regclass('public.' || t.table_name) IS NOT NULL THEN has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'DELETE') END AS runtime_delete,
       CASE WHEN to_regrole('ttl_app_runtime') IS NOT NULL AND to_regclass('public.' || t.table_name) IS NOT NULL THEN has_table_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'TRUNCATE') END AS runtime_truncate,
       CASE WHEN to_regrole('ttl_app_runtime') IS NOT NULL AND to_regclass('public.' || t.table_name) IS NOT NULL THEN has_any_column_privilege('ttl_app_runtime', to_regclass('public.' || t.table_name), 'INSERT') END AS runtime_any_column_insert
FROM target t
ORDER BY t.table_name;

-- Show the exact RLS policies applied to the API role and PUBLIC. Review every
-- applicable INSERT/SELECT policy for workspace binding through ttl.workspace_id.
SELECT schemaname, tablename, policyname, permissive, roles, cmd,
       qual AS using_expression,
       with_check AS check_expression
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_iis_report_artifacts_v2','ttl_investigation_events_v2')
  AND (
      'ttl_app_runtime' = ANY(roles)
      OR 'public' = ANY(roles)
  )
ORDER BY tablename, policyname;

-- Proposed columns and object-name collisions. NULL means no current object.
SELECT column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name='ttl_iis_report_artifacts_v2'
  AND column_name IN (
      'integrity_artifact_id',
      'integrity_artifact_version',
      'integrity_manifest_sha256',
      'integrity_signing_key_id'
  )
ORDER BY column_name;

SELECT
    to_regclass('public.uq_iis0803_artifact_integrity_record_v2') AS unique_index_collision,
    to_regprocedure('public.ttl_iis0803_validate_artifact_integrity_link_v2()') AS function_collision,
    CASE WHEN to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL THEN NULL
         ELSE EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conname IN (
                'ck_iis0803_artifact_integrity_link_v2',
                'fk_iis0803_artifact_integrity_record_v2'
            ) AND conrelid=to_regclass('public.ttl_iis_report_artifacts_v2')
         ) END AS constraint_collision,
    CASE WHEN to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL THEN NULL
         ELSE EXISTS (
            SELECT 1 FROM pg_trigger
            WHERE tgname='trg_iis0803_validate_artifact_integrity_link_v2'
              AND tgrelid=to_regclass('public.ttl_iis_report_artifacts_v2')
              AND NOT tgisinternal
         ) END AS trigger_collision;

ROLLBACK;
