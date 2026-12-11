-- TTL PTL V2 / AIV2 CROSS-DATABASE REFERENCE CORRECTION v1.0.0
-- READ-ONLY POSTCHECK. Run against the primary application database.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

-- The invalid cross-database FK must be absent.
SELECT COUNT(*) AS cross_database_fk_remaining
FROM pg_constraint
WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND contype = 'f'
  AND confrelid = to_regclass('public.ttl_artifact_integrity_records_v2');

-- The local integrity-link shape check and local uniqueness index remain.
SELECT conname, contype, convalidated, pg_get_constraintdef(oid, true) AS definition
FROM pg_constraint
WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND conname = 'ck_ttl_ptl_artifact_integrity_link_v2';

SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'ttl_ptl_artifacts_v2'
  AND indexname = 'uq_ttl_ptl_artifact_integrity_record_v2';

-- The deferred trigger remains enabled/deferrable and its function must no longer
-- query the local AIV2 registry table.
SELECT t.tgname,
       t.tgenabled,
       t.tgdeferrable,
       t.tginitdeferred,
       p.prosecdef AS security_definer,
       (pg_get_functiondef(p.oid) ILIKE '%ttl_artifact_integrity_records_v2%') AS still_references_local_aiv2_registry,
       (pg_get_functiondef(p.oid) ILIKE '%audit_events%') AS retains_same_transaction_audit_check,
       pg_get_triggerdef(t.oid, true) AS trigger_definition
FROM pg_trigger t
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE t.tgrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND t.tgname = 'trg_ttl_ptl_validate_artifact_integrity_link_v2'
  AND NOT t.tgisinternal;

-- Integrity-link immutability remains enabled.
SELECT t.tgname, t.tgenabled, pg_get_triggerdef(t.oid, true) AS trigger_definition
FROM pg_trigger t
WHERE t.tgrelid = 'public.ttl_ptl_artifacts_v2'::regclass
  AND t.tgname = 'trg_ttl_ptl_integrity_link_immutable_v2'
  AND NOT t.tgisinternal;

-- All linked rows still conform to the preserved local pointer/link contract.
SELECT COUNT(*) AS linked_rows_with_non_shared_storage_key
FROM public.ttl_ptl_artifacts_v2
WHERE integrity_artifact_id IS NOT NULL
  AND left(storage_key, 8) <> 'ttlcas1-';

SELECT COUNT(*) AS malformed_integrity_link_rows
FROM public.ttl_ptl_artifacts_v2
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
);

-- Record counts and existing RLS remain unchanged/active.
SELECT COUNT(*) AS total_ptl_artifacts,
       COUNT(*) FILTER (WHERE integrity_artifact_id IS NULL) AS legacy_unlinked_artifacts,
       COUNT(*) FILTER (WHERE integrity_artifact_id IS NOT NULL) AS linked_artifacts
FROM public.ttl_ptl_artifacts_v2;

SELECT c.relname,
       c.relrowsecurity,
       c.relforcerowsecurity,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('ttl_ptl_artifacts_v2', 'audit_events')
ORDER BY c.relname;

ROLLBACK;
