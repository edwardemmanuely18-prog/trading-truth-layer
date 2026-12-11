-- TTL IIS V2 / IIS-01 — Canonical subject resolution and IEC parent-source context
-- PostgreSQL / Neon. Additive, transaction-wrapped migration.
-- Run only after the matching read-only preflight succeeds.
-- This migration does not contact IEC, test connections, discover APIs or acquire evidence.

BEGIN;

SET LOCAL search_path TO public;

DO $$
BEGIN
    IF to_regclass('public.ttl_iis_intakes_v2') IS NULL
       OR to_regclass('public.iec_institutional_profiles') IS NULL
       OR to_regclass('public.iec_institutional_system_connections') IS NULL
       OR to_regclass('public.iec_source_nodes') IS NULL THEN
        RAISE EXCEPTION 'IIS-01 source-context prerequisites are incomplete; run IIS01_SOURCE_CONTEXT_NEON_PREFLIGHT.sql';
    END IF;
END $$;

-- Existing intakes were created with canonical IDs, so historical rows are RESOLVED.
ALTER TABLE ttl_iis_intakes_v2
    ADD COLUMN IF NOT EXISTS subject_resolution_status VARCHAR(16) NOT NULL DEFAULT 'RESOLVED';

-- Safe identity/topology snapshot only. No credentials, URLs, grants or evidence payloads.
ALTER TABLE ttl_iis_intakes_v2
    ADD COLUMN IF NOT EXISTS iec_source_context_json JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ck_iis_intake_subject_resolution_status;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT ck_iis_intake_subject_resolution_status
    CHECK (subject_resolution_status IN ('PENDING', 'RESOLVED'));

-- A PENDING subject has a reported label but deliberately has no canonical "id" key.
-- A RESOLVED subject retains the existing type + canonical ID contract.
ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ck_iis_intake_subject;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT ck_iis_intake_subject CHECK (
        jsonb_typeof(subject_reference_json) = 'object'
        AND subject_reference_json ? 'type'
        AND jsonb_typeof(subject_reference_json->'type') = 'string'
        AND COALESCE(length(trim(subject_reference_json->>'type')), 0) > 0
        AND (
            NOT (subject_reference_json ? 'reported_label')
            OR (
                jsonb_typeof(subject_reference_json->'reported_label') = 'string'
                AND COALESCE(length(trim(subject_reference_json->>'reported_label')), 0) BETWEEN 1 AND 512
            )
        )
        AND NOT (
            subject_resolution_status = 'PENDING'
            AND upper(subject_reference_json->>'type') = 'CLAIM'
        )
        AND (
            (
                subject_resolution_status = 'RESOLVED'
                AND subject_reference_json ? 'id'
                AND jsonb_typeof(subject_reference_json->'id') = 'string'
                AND COALESCE(length(trim(subject_reference_json->>'id')), 0) > 0
            )
            OR
            (
                subject_resolution_status = 'PENDING'
                AND NOT (subject_reference_json ? 'id')
                AND subject_reference_json ? 'reported_label'
                AND jsonb_typeof(subject_reference_json->'reported_label') = 'string'
                AND COALESCE(length(trim(subject_reference_json->>'reported_label')), 0) BETWEEN 1 AND 512
            )
        )
    );

ALTER TABLE ttl_iis_intakes_v2
    DROP CONSTRAINT IF EXISTS ck_iis_intake_iec_source_context;
ALTER TABLE ttl_iis_intakes_v2
    ADD CONSTRAINT ck_iis_intake_iec_source_context
    CHECK (jsonb_typeof(iec_source_context_json) = 'object');

CREATE INDEX IF NOT EXISTS ix_iis_intakes_workspace_subject_resolution
    ON ttl_iis_intakes_v2(workspace_id, subject_resolution_status, created_at DESC);

COMMENT ON COLUMN ttl_iis_intakes_v2.subject_resolution_status IS
    'PENDING means the reported label is retained without a canonical subject ID; case creation is blocked until the owning domain resolves it.';
COMMENT ON COLUMN ttl_iis_intakes_v2.iec_source_context_json IS
    'Workspace/profile-scoped snapshot of selected registered IEC parent and existing child connections; identifiers and safe labels/state only.';

COMMIT;
