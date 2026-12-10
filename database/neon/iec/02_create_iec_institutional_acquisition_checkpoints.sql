-- TTL IEC checkpoint table: direct SQL for Neon (not Alembic)
-- TARGET: dedicated iec-staging endpoint, database neondb, schema public.
-- First run 01_iec_checkpoint_schema_audit.sql and inspect every result set.
-- This script will FAIL and ROLLBACK if the target database, canonical Registry prerequisite,
-- expected unique index, or absent-table precondition is not satisfied.
-- No migration metadata is read or written.

BEGIN;

DO $iec_checkpoint_guard$
DECLARE
    registry_index_ok boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'IEC checkpoint SQL blocked: connected database is not the approved neondb target';
    END IF;

    IF to_regclass('public.v2_evidence_registry') IS NULL THEN
        RAISE EXCEPTION 'IEC checkpoint SQL blocked: public.v2_evidence_registry is missing';
    END IF;

    SELECT EXISTS (
        SELECT 1
        FROM pg_class t
        JOIN pg_namespace n ON n.oid = t.relnamespace
        JOIN pg_index ix ON ix.indrelid = t.oid
        JOIN pg_class i ON i.oid = ix.indexrelid
        WHERE n.nspname = 'public'
          AND t.relname = 'v2_evidence_registry'
          AND i.relname = 'uq_v2_evidence_registry_workspace_hash'
          AND ix.indisunique AND ix.indisvalid AND ix.indislive
    ) INTO registry_index_ok;

    IF NOT registry_index_ok THEN
        RAISE EXCEPTION 'IEC checkpoint SQL blocked: canonical Registry workspace/hash unique index is not valid';
    END IF;

    IF to_regclass('public.iec_institutional_acquisition_checkpoints') IS NOT NULL THEN
        RAISE EXCEPTION 'IEC checkpoint SQL blocked: checkpoint table already exists; audit its schema instead of recreating it';
    END IF;
END;
$iec_checkpoint_guard$;

CREATE TABLE public.iec_institutional_acquisition_checkpoints (
    checkpoint_key VARCHAR(64) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    institutional_profile_id VARCHAR(128) NOT NULL,
    source_node_id VARCHAR(128) NOT NULL,
    psc_id VARCHAR(128) NOT NULL,
    connection_id VARCHAR(128) NOT NULL,
    authorization_grant_ref VARCHAR(128) NOT NULL,
    request_id VARCHAR(128) NOT NULL,
    requirement_id VARCHAR(128) NOT NULL,
    dataset_key VARCHAR(64) NOT NULL,
    cursor_ciphertext TEXT NULL,
    cursor_fingerprint VARCHAR(64) NULL,
    seen_cursor_fingerprints_json JSON NOT NULL DEFAULT '[]'::json,
    registered_evidence_refs_json JSON NOT NULL DEFAULT '[]'::json,
    registered_source_metric_refs_json JSON NOT NULL DEFAULT '[]'::json,
    pages_committed INTEGER NOT NULL DEFAULT 0,
    records_committed INTEGER NOT NULL DEFAULT 0,
    metrics_committed INTEGER NOT NULL DEFAULT 0,
    bytes_committed INTEGER NOT NULL DEFAULT 0,
    source_snapshot_id VARCHAR(256) NULL,
    state VARCHAR(32) NOT NULL DEFAULT 'IN_PROGRESS',
    lease_owner VARCHAR(128) NULL,
    lease_expires_at TIMESTAMP WITH TIME ZONE NULL,
    page_retry_count INTEGER NOT NULL DEFAULT 0,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    completed_at TIMESTAMP WITH TIME ZONE NULL,
    last_error_code VARCHAR(128) NULL,
    version INTEGER NOT NULL DEFAULT 1,
    CONSTRAINT ck_iec_checkpoint_state
        CHECK (state IN ('IN_PROGRESS', 'PARTIAL', 'COMPLETED', 'FAILED', 'EXPIRED')),
    CONSTRAINT ck_iec_checkpoint_counters_nonnegative
        CHECK (pages_committed >= 0 AND records_committed >= 0 AND metrics_committed >= 0 AND bytes_committed >= 0 AND page_retry_count >= 0),
    CONSTRAINT ck_iec_checkpoint_version_positive
        CHECK (version >= 1)
);

CREATE INDEX public.ix_iec_checkpoint_scope_state
    ON public.iec_institutional_acquisition_checkpoints (workspace_id, institutional_profile_id, state);
CREATE INDEX public.ix_iec_checkpoint_lease
    ON public.iec_institutional_acquisition_checkpoints (state, lease_expires_at);
CREATE INDEX public.ix_iec_checkpoint_expiry
    ON public.iec_institutional_acquisition_checkpoints (expires_at);

COMMIT;

-- After successful COMMIT, run 03_verify_iec_checkpoint_schema.sql.
