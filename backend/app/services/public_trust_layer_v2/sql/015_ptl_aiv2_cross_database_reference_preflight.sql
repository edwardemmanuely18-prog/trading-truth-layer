-- TTL PTL V2 / AIV2 CROSS-DATABASE REFERENCE CORRECTION
-- READ-ONLY PREFLIGHT ONLY.
-- Run against the primary application database used by app.core.db.SessionLocal.
-- Do NOT run this against the notifications_acceptance AIV2 secondary branch.
-- Use neondb_owner on the primary application's Neon branch.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '3s';

-- 1. Confirm the selected primary application database/role.
SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       inet_server_addr()::text AS server_address,
       current_setting('transaction_read_only') AS transaction_read_only;

-- 2. Confirm required PTL and audit tables, plus the existing RLS posture.
SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('ttl_ptl_artifacts_v2', 'audit_events')
ORDER BY c.relname;

-- 3. Inspect current link constraints. The invalid cross-database FK must be
-- visible here before the apply script is run.
SELECT conname AS constraint_name,
       contype AS constraint_type,
       convalidated AS validated,
       pg_get_constraintdef(oid, true) AS definition
FROM pg_constraint
WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND conname IN (
      'ck_ttl_ptl_artifact_integrity_link_v2',
      'fk_ttl_ptl_artifact_integrity_record_v2'
  )
ORDER BY conname;

-- 4. Inspect the deferred validation trigger and its current function body.
SELECT t.tgname AS trigger_name,
       t.tgenabled AS trigger_enabled,
       t.tgdeferrable AS deferrable,
       t.tginitdeferred AS initially_deferred,
       p.prosecdef AS security_definer,
       pg_get_triggerdef(t.oid, true) AS trigger_definition,
       pg_get_functiondef(p.oid) AS function_definition
FROM pg_trigger t
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE t.tgrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND t.tgname IN (
      'trg_ttl_ptl_validate_artifact_integrity_link_v2',
      'trg_ttl_ptl_integrity_link_immutable_v2'
  )
  AND NOT t.tgisinternal
ORDER BY t.tgname;

-- 5. Confirm the local check constraint, uniqueness index and immutable-link trigger.
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'ttl_ptl_artifacts_v2'
  AND indexname = 'uq_ttl_ptl_artifact_integrity_record_v2';

-- 6. Read-only integrity-link shape scan. This does not attempt to resolve
-- AIV2 references in this database; those belong to the independent AIV2 branch.
SELECT COUNT(*) AS total_ptl_artifacts,
       COUNT(*) FILTER (
           WHERE integrity_artifact_id IS NOT NULL
             AND integrity_artifact_version IS NOT NULL
             AND integrity_manifest_sha256 IS NOT NULL
             AND integrity_signing_key_id IS NOT NULL
       ) AS fully_linked_rows,
       COUNT(*) FILTER (
           WHERE integrity_artifact_id IS NULL
             AND integrity_artifact_version IS NULL
             AND integrity_manifest_sha256 IS NULL
             AND integrity_signing_key_id IS NULL
       ) AS legacy_unlinked_rows,
       COUNT(*) FILTER (
           WHERE NOT (
               (integrity_artifact_id IS NULL
                AND integrity_artifact_version IS NULL
                AND integrity_manifest_sha256 IS NULL
                AND integrity_signing_key_id IS NULL)
               OR
               (integrity_artifact_id IS NOT NULL
                AND integrity_artifact_version IS NOT NULL
                AND integrity_artifact_version = artifact_version
                AND integrity_artifact_version >= 1
                AND integrity_manifest_sha256 IS NOT NULL
                AND btrim(integrity_manifest_sha256) ~ '^[0-9a-f]{64}$'
                AND integrity_signing_key_id IS NOT NULL
                AND length(btrim(integrity_signing_key_id)) BETWEEN 1 AND 96)
           )
       ) AS malformed_link_rows,
       COUNT(*) FILTER (
           WHERE integrity_artifact_id IS NOT NULL
             AND left(storage_key, 8) <> 'ttlcas1-'
       ) AS linked_rows_with_non_shared_storage_key
FROM public.ttl_ptl_artifacts_v2;

-- 7. Preserve and confirm existing workspace RLS policies; no ACL/RLS
-- modifications are part of this correction.
SELECT schemaname, tablename, policyname, roles, cmd,
       qual AS using_expression,
       with_check AS check_expression
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN ('ttl_ptl_artifacts_v2', 'audit_events')
ORDER BY tablename, policyname;

ROLLBACK;
