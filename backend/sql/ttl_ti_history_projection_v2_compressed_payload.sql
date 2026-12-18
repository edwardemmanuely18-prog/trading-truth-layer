-- TTL TI history projection v2 compressed transport payload.
-- Additive only: preserves all immutable v1 rows, RLS, grants, and triggers.
ALTER TABLE public.ucs_ti_history_projections
    ADD COLUMN IF NOT EXISTS payload_zlib BYTEA;

DO $ttl$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_ucs_ti_history_projection_v2_payload_required'
          AND conrelid = 'public.ucs_ti_history_projections'::regclass
    ) THEN
        ALTER TABLE public.ucs_ti_history_projections
            ADD CONSTRAINT ck_ucs_ti_history_projection_v2_payload_required
            CHECK (projection_schema_version < 2 OR payload_zlib IS NOT NULL);
    END IF;
END
$ttl$;

COMMENT ON COLUMN public.ucs_ti_history_projections.payload_zlib IS
    'Version 2 deterministic zlib-compressed JSON envelope for fast TI history transport; v1 rows remain NULL.';
