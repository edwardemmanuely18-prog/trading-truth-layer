-- TTL materialized Trust Intelligence state compressed sidecar v1.
-- Additive only. Canonical UCS snapshot/revision rows are never modified.
CREATE TABLE IF NOT EXISTS public.ucs_ti_materialized_state_projections (
    workspace_id INTEGER NOT NULL,
    claim_id BIGINT NOT NULL,
    version_number INTEGER NOT NULL,
    composite_snapshot_id VARCHAR(255) NOT NULL,
    projection_schema_version SMALLINT NOT NULL DEFAULT 1,
    snapshot_revision_id VARCHAR(36) NULL,
    source_kind VARCHAR(24) NOT NULL,
    source_claim_hash VARCHAR(128) NULL,
    source_hash_verified BOOLEAN NOT NULL DEFAULT FALSE,
    projection_status VARCHAR(16) NOT NULL DEFAULT 'PARTIAL',
    missing_fields JSONB NOT NULL DEFAULT '[]'::jsonb,
    payload_zlib BYTEA NOT NULL,
    payload_sha256 VARCHAR(64) NOT NULL,
    payload_uncompressed_bytes INTEGER NOT NULL,
    payload_compressed_bytes INTEGER NOT NULL,
    source_generated_at TIMESTAMPTZ NULL,
    projected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_ucs_ti_materialized_state_projections
        PRIMARY KEY (workspace_id, claim_id, version_number, composite_snapshot_id, projection_schema_version),
    CONSTRAINT fk_ucs_ti_materialized_state_revision_scope
        FOREIGN KEY (snapshot_revision_id, workspace_id, claim_id, version_number)
        REFERENCES public.ucs_claim_snapshot_revisions
            (snapshot_revision_id, workspace_id, claim_id, version_number)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ucs_ti_materialized_state_workspace_positive CHECK (workspace_id > 0),
    CONSTRAINT ck_ucs_ti_materialized_state_claim_positive CHECK (claim_id > 0),
    CONSTRAINT ck_ucs_ti_materialized_state_version_positive CHECK (version_number > 0),
    CONSTRAINT ck_ucs_ti_materialized_state_schema_positive CHECK (projection_schema_version > 0),
    CONSTRAINT ck_ucs_ti_materialized_state_source_kind
        CHECK (source_kind IN ('IMMUTABLE_REVISION', 'LEGACY_SNAPSHOT')),
    CONSTRAINT ck_ucs_ti_materialized_state_provenance CHECK (
        (source_kind = 'IMMUTABLE_REVISION'
          AND snapshot_revision_id IS NOT NULL
          AND source_claim_hash ~ '^[0-9a-fA-F]{64}$'
          AND source_hash_verified = TRUE)
        OR
        (source_kind = 'LEGACY_SNAPSHOT'
          AND snapshot_revision_id IS NULL
          AND source_claim_hash IS NULL
          AND source_hash_verified = FALSE)
    ),
    CONSTRAINT ck_ucs_ti_materialized_state_status
        CHECK (projection_status IN ('COMPLETE', 'PARTIAL')),
    CONSTRAINT ck_ucs_ti_materialized_state_missing_fields_array
        CHECK (jsonb_typeof(missing_fields) = 'array'),
    CONSTRAINT ck_ucs_ti_materialized_state_payload_hash_length
        CHECK (length(payload_sha256) = 64),
    CONSTRAINT ck_ucs_ti_materialized_state_uncompressed_positive
        CHECK (payload_uncompressed_bytes > 0),
    CONSTRAINT ck_ucs_ti_materialized_state_compressed_positive
        CHECK (payload_compressed_bytes > 0)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_ucs_ti_materialized_state_revision_version
    ON public.ucs_ti_materialized_state_projections
        (workspace_id, snapshot_revision_id, projection_schema_version)
    WHERE snapshot_revision_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_ucs_ti_materialized_state_lookup
    ON public.ucs_ti_materialized_state_projections
        (workspace_id, claim_id, version_number, projection_schema_version);

ALTER TABLE public.ucs_ti_materialized_state_projections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_materialized_state_projections FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS ucs_ti_materialized_state_workspace_select ON public.ucs_ti_materialized_state_projections;
DROP POLICY IF EXISTS ucs_ti_materialized_state_workspace_select ON public.ucs_ti_materialized_state_projections;
CREATE POLICY ucs_ti_materialized_state_workspace_select
    ON public.ucs_ti_materialized_state_projections
    FOR SELECT
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', TRUE), '')::INTEGER);

DROP POLICY IF EXISTS ucs_ti_materialized_state_workspace_insert ON public.ucs_ti_materialized_state_projections;
DROP POLICY IF EXISTS ucs_ti_materialized_state_workspace_insert ON public.ucs_ti_materialized_state_projections;
CREATE POLICY ucs_ti_materialized_state_workspace_insert
    ON public.ucs_ti_materialized_state_projections
    FOR INSERT
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', TRUE), '')::INTEGER);

REVOKE ALL ON TABLE public.ucs_ti_materialized_state_projections FROM PUBLIC;
GRANT SELECT, INSERT ON TABLE public.ucs_ti_materialized_state_projections TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.reject_ucs_ti_materialized_state_projection_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
AS $ttl$
BEGIN
    RAISE EXCEPTION 'ucs_ti_materialized_state_projections is append-only; % is prohibited', TG_OP;
END;
$ttl$;
REVOKE ALL ON FUNCTION public.reject_ucs_ti_materialized_state_projection_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS trg_ucs_ti_materialized_state_no_update_delete
    ON public.ucs_ti_materialized_state_projections;
DROP TRIGGER IF EXISTS trg_ucs_ti_materialized_state_no_update_delete ON public.ucs_ti_materialized_state_projections;
CREATE TRIGGER trg_ucs_ti_materialized_state_no_update_delete
    BEFORE UPDATE OR DELETE ON public.ucs_ti_materialized_state_projections
    FOR EACH ROW EXECUTE FUNCTION public.reject_ucs_ti_materialized_state_projection_mutation();

DROP TRIGGER IF EXISTS trg_ucs_ti_materialized_state_no_truncate
    ON public.ucs_ti_materialized_state_projections;
DROP TRIGGER IF EXISTS trg_ucs_ti_materialized_state_no_truncate ON public.ucs_ti_materialized_state_projections;
CREATE TRIGGER trg_ucs_ti_materialized_state_no_truncate
    BEFORE TRUNCATE ON public.ucs_ti_materialized_state_projections
    FOR EACH STATEMENT EXECUTE FUNCTION public.reject_ucs_ti_materialized_state_projection_mutation();

COMMENT ON TABLE public.ucs_ti_materialized_state_projections IS
    'Append-only compressed materialized TI Overview/Subdomain read model; canonical snapshot remains authoritative.';
COMMENT ON COLUMN public.ucs_ti_materialized_state_projections.payload_zlib IS
    'Deterministic zlib-compressed bounded TI Overview/Subdomain response envelope.';
