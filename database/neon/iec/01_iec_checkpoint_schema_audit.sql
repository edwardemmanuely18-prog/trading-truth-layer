-- TTL IEC checkpoint schema audit (READ ONLY)
-- Run this in Neon SQL Editor connected to the reviewed dedicated iec-staging endpoint.
-- Expected database: neondb. This script performs no writes.

-- 1) Confirm connection context. The hostname must also be checked in Neon UI/connection details.
SELECT
    current_database() AS connected_database,
    current_schema() AS current_schema,
    current_setting('server_version') AS postgres_version,
    (current_database() = 'neondb') AS expected_database_name;

-- 2) Check prerequisite Registry objects and checkpoint table presence.
SELECT
    to_regclass('public.v2_evidence_registry') IS NOT NULL AS canonical_registry_present,
    EXISTS (
        SELECT 1
        FROM pg_class t
        JOIN pg_namespace n ON n.oid = t.relnamespace
        JOIN pg_index ix ON ix.indrelid = t.oid
        JOIN pg_class i ON i.oid = ix.indexrelid
        WHERE n.nspname = 'public'
          AND t.relname = 'v2_evidence_registry'
          AND i.relname = 'uq_v2_evidence_registry_workspace_hash'
          AND ix.indisunique AND ix.indisvalid AND ix.indislive
    ) AS registry_workspace_hash_unique_index_valid,
    to_regclass('public.iec_institutional_acquisition_checkpoints') IS NOT NULL AS checkpoint_table_present;

-- 3) Inspect existing checkpoint columns. Returns zero rows when the table is absent.
SELECT column_name, data_type, character_maximum_length, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'iec_institutional_acquisition_checkpoints'
ORDER BY ordinal_position;

-- 4) Inspect checkpoint constraints. Returns zero rows when the table is absent.
SELECT c.conname AS constraint_name,
       c.contype AS constraint_type,
       c.convalidated AS is_validated,
       pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
WHERE c.conrelid = to_regclass('public.iec_institutional_acquisition_checkpoints')
ORDER BY c.conname;

-- 5) Inspect checkpoint indexes. Returns zero rows when the table is absent.
SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'iec_institutional_acquisition_checkpoints'
ORDER BY indexname;
