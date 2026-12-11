-- TTL IEC checkpoint schema verification (READ ONLY)
-- Run after the direct SQL create script. Performs no writes.

SELECT
    current_database() AS connected_database,
    (current_database() = 'neondb') AS expected_database_name,
    to_regclass('public.v2_evidence_registry') IS NOT NULL AS canonical_registry_present,
    to_regclass('public.iec_institutional_acquisition_checkpoints') IS NOT NULL AS checkpoint_table_present;

WITH expected(column_name, data_type, char_length, is_nullable) AS (
    VALUES
      ('checkpoint_key', 'character varying', 64, 'NO'),
      ('workspace_id', 'integer', NULL, 'NO'),
      ('institutional_profile_id', 'character varying', 128, 'NO'),
      ('source_node_id', 'character varying', 128, 'NO'),
      ('psc_id', 'character varying', 128, 'NO'),
      ('connection_id', 'character varying', 128, 'NO'),
      ('authorization_grant_ref', 'character varying', 128, 'NO'),
      ('request_id', 'character varying', 128, 'NO'),
      ('requirement_id', 'character varying', 128, 'NO'),
      ('dataset_key', 'character varying', 64, 'NO'),
      ('cursor_ciphertext', 'text', NULL, 'YES'),
      ('cursor_fingerprint', 'character varying', 64, 'YES'),
      ('seen_cursor_fingerprints_json', 'json', NULL, 'NO'),
      ('registered_evidence_refs_json', 'json', NULL, 'NO'),
      ('registered_source_metric_refs_json', 'json', NULL, 'NO'),
      ('pages_committed', 'integer', NULL, 'NO'),
      ('records_committed', 'integer', NULL, 'NO'),
      ('metrics_committed', 'integer', NULL, 'NO'),
      ('bytes_committed', 'integer', NULL, 'NO'),
      ('source_snapshot_id', 'character varying', 256, 'YES'),
      ('state', 'character varying', 32, 'NO'),
      ('lease_owner', 'character varying', 128, 'YES'),
      ('lease_expires_at', 'timestamp with time zone', NULL, 'YES'),
      ('page_retry_count', 'integer', NULL, 'NO'),
      ('started_at', 'timestamp with time zone', NULL, 'NO'),
      ('updated_at', 'timestamp with time zone', NULL, 'NO'),
      ('expires_at', 'timestamp with time zone', NULL, 'NO'),
      ('completed_at', 'timestamp with time zone', NULL, 'YES'),
      ('last_error_code', 'character varying', 128, 'YES'),
      ('version', 'integer', NULL, 'NO')
), actual AS (
    SELECT column_name, data_type, character_maximum_length AS char_length, is_nullable
    FROM information_schema.columns
    WHERE table_schema='public' AND table_name='iec_institutional_acquisition_checkpoints'
)
SELECT e.column_name,
       (a.column_name IS NOT NULL) AS present,
       (a.data_type = e.data_type AND a.char_length IS NOT DISTINCT FROM e.char_length AND a.is_nullable = e.is_nullable) AS contract_match,
       a.data_type AS actual_type,
       a.char_length AS actual_length,
       a.is_nullable AS actual_nullable
FROM expected e
LEFT JOIN actual a USING (column_name)
ORDER BY e.column_name;

SELECT c.conname AS constraint_name,
       c.contype AS constraint_type,
       c.convalidated AS is_validated,
       pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
WHERE c.conrelid = to_regclass('public.iec_institutional_acquisition_checkpoints')
ORDER BY c.conname;

SELECT i.relname AS index_name, ix.indisunique AS is_unique, ix.indisvalid AS is_valid,
       ix.indislive AS is_live, pg_get_indexdef(i.oid) AS index_definition
FROM pg_class t
JOIN pg_namespace n ON n.oid=t.relnamespace
JOIN pg_index ix ON ix.indrelid=t.oid
JOIN pg_class i ON i.oid=ix.indexrelid
WHERE n.nspname='public' AND t.relname='iec_institutional_acquisition_checkpoints'
ORDER BY i.relname;

SELECT EXISTS (
    SELECT 1 FROM pg_class t
    JOIN pg_namespace n ON n.oid=t.relnamespace
    JOIN pg_index ix ON ix.indrelid=t.oid
    JOIN pg_class i ON i.oid=ix.indexrelid
    WHERE n.nspname='public' AND t.relname='v2_evidence_registry'
      AND i.relname='uq_v2_evidence_registry_workspace_hash'
      AND ix.indisunique AND ix.indisvalid AND ix.indislive
) AS registry_workspace_hash_unique_index_valid;


WITH expected_constraints(constraint_name, expected_type) AS (
    VALUES
      ('iec_institutional_acquisition_checkpoints_pkey', 'p'),
      ('ck_iec_checkpoint_state', 'c'),
      ('ck_iec_checkpoint_counters_nonnegative', 'c'),
      ('ck_iec_checkpoint_version_positive', 'c')
), actual_constraints AS (
    SELECT conname, contype, convalidated, pg_get_constraintdef(oid) AS definition
    FROM pg_constraint
    WHERE conrelid = to_regclass('public.iec_institutional_acquisition_checkpoints')
)
SELECT e.constraint_name,
       (a.conname IS NOT NULL) AS present,
       (a.contype = e.expected_type AND a.convalidated) AS contract_match,
       a.definition AS actual_definition
FROM expected_constraints e
LEFT JOIN actual_constraints a ON a.conname=e.constraint_name
ORDER BY e.constraint_name;

WITH expected_indexes(index_name, index_columns) AS (
    VALUES
      ('ix_iec_checkpoint_scope_state', '(workspace_id, institutional_profile_id, state)'),
      ('ix_iec_checkpoint_lease', '(state, lease_expires_at)'),
      ('ix_iec_checkpoint_expiry', '(expires_at)')
), actual_indexes AS (
    SELECT i.relname AS index_name, ix.indisunique, ix.indisvalid, ix.indislive, pg_get_indexdef(i.oid) AS definition
    FROM pg_class t
    JOIN pg_namespace n ON n.oid=t.relnamespace
    JOIN pg_index ix ON ix.indrelid=t.oid
    JOIN pg_class i ON i.oid=ix.indexrelid
    WHERE n.nspname='public' AND t.relname='iec_institutional_acquisition_checkpoints'
)
SELECT e.index_name,
       (a.index_name IS NOT NULL) AS present,
       (a.index_name IS NOT NULL AND NOT a.indisunique AND a.indisvalid AND a.indislive
         AND position(e.index_columns IN lower(replace(a.definition, '"', ''))) > 0) AS contract_match,
       a.definition AS actual_definition
FROM expected_indexes e
LEFT JOIN actual_indexes a ON a.index_name=e.index_name
ORDER BY e.index_name;
