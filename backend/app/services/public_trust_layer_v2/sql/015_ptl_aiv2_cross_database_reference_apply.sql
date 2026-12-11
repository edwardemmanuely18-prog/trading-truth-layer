-- TTL PTL V2 / AIV2 CROSS-DATABASE REFERENCE CORRECTION v1.0.0
-- APPLY ONLY ON THE PRIMARY APPLICATION DATABASE used by app.core.db.SessionLocal.
-- DO NOT APPLY on the notifications_acceptance AIV2 secondary branch.
-- Execute as the existing PTL artifact table AND validation-function owner.
-- Do not use ttl_app_runtime, the AIV2 runtime role, or the read-only neondb_owner inspection role.
--
-- This migration removes only the invalid local PostgreSQL FK to the separately
-- hosted AIV2 registry and replaces the deferred trigger's cross-database lookup
-- with local link-shape + same-transaction audit validation.
--
-- Preserved:
--   * existing PTL artifact rows and all four integrity-link columns
--   * ck_ttl_ptl_artifact_integrity_link_v2
--   * uq_ttl_ptl_artifact_integrity_record_v2
--   * same-transaction audit-event verification
--   * immutable-link update trigger
--   * RLS, FORCE RLS, policies, ACLs, role memberships and all AIV2 data
--
-- No records are updated, backfilled, deleted or rewritten.
BEGIN;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';

-- REQUIRED OPERATOR GATE:
-- First run the read-only 015 preflight, then verify in the Neon Console that
-- this SQL editor is connected to the PRIMARY APPLICATION branch used by
-- app.core.db.SessionLocal (not notifications_acceptance).
-- Only after that verification, uncomment this exact confirmation setting:
-- SET LOCAL ttl.ptl_aiv2_primary_branch_confirmed = 'PRIMARY_APPLICATION_BRANCH_CONFIRMED';

DO $preflight$
DECLARE
    v_fk_definition text;
    v_trigger_count integer;
    v_relrowsecurity boolean;
    v_audit_rowsecurity boolean;
    v_immutability_trigger_count integer;
    v_ptl_table_owner text;
    v_trigger_function_owner text;
BEGIN
    IF current_setting('ttl.ptl_aiv2_primary_branch_confirmed', true)
       IS DISTINCT FROM 'PRIMARY_APPLICATION_BRANCH_CONFIRMED' THEN
        RAISE EXCEPTION 'STOP: explicitly confirm that the SQL editor is connected to the primary application Neon branch after reviewing the read-only preflight';
    END IF;

    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'STOP: connect to the primary application neondb database';
    END IF;

    IF to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.audit_events') IS NULL THEN
        RAISE EXCEPTION 'STOP: primary PTL artifact or audit table is missing';
    END IF;

    SELECT pg_get_userbyid(c.relowner)
      INTO v_ptl_table_owner
      FROM pg_class c
     WHERE c.oid = 'public.ttl_ptl_artifacts_v2'::regclass;

    SELECT pg_get_userbyid(p.proowner)
      INTO v_trigger_function_owner
      FROM pg_proc p
     WHERE p.oid = 'public.ttl_ptl_validate_artifact_integrity_link_v2()'::regprocedure;

    IF current_user IS DISTINCT FROM v_ptl_table_owner
       OR current_user IS DISTINCT FROM v_trigger_function_owner THEN
        RAISE EXCEPTION 'STOP: execute only as the existing PTL table and validation-function owner; do not elevate ttl_app_runtime or the AIV2 runtime role';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
          AND conname = 'ck_ttl_ptl_artifact_integrity_link_v2'
          AND contype = 'c'
          AND convalidated IS TRUE
    ) THEN
        RAISE EXCEPTION 'STOP: validated PTL integrity-link shape constraint is missing';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_index i ON i.indexrelid = c.oid
        WHERE c.oid = 'public.uq_ttl_ptl_artifact_integrity_record_v2'::regclass
          AND c.relkind = 'i'
          AND i.indisvalid IS TRUE
    ) THEN
        RAISE EXCEPTION 'STOP: PTL unique AIV2-reference index is missing or invalid';
    END IF;

    SELECT pg_get_constraintdef(oid, true)
      INTO v_fk_definition
      FROM pg_constraint
     WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
       AND conname = 'fk_ttl_ptl_artifact_integrity_record_v2'
       AND contype = 'f';

    IF v_fk_definition IS NOT NULL
       AND (
           position('FOREIGN KEY (workspace_id, integrity_artifact_id, integrity_artifact_version)' IN v_fk_definition) = 0
           OR position('REFERENCES ttl_artifact_integrity_records_v2(workspace_id, artifact_id, artifact_version)' IN v_fk_definition) = 0
       ) THEN
        RAISE EXCEPTION 'STOP: named PTL integrity FK does not match the exact expected AIV2 cross-database key';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.ttl_ptl_artifacts_v2'::regclass
          AND contype = 'f'
          AND confrelid = to_regclass('public.ttl_artifact_integrity_records_v2')
          AND conname <> 'fk_ttl_ptl_artifact_integrity_record_v2'
    ) THEN
        RAISE EXCEPTION 'STOP: an additional unnamed or unexpected PTL-to-AIV2 registry FK exists';
    END IF;

    SELECT COUNT(*)
      INTO v_trigger_count
      FROM pg_trigger
     WHERE tgrelid = 'public.ttl_ptl_artifacts_v2'::regclass
       AND tgname = 'trg_ttl_ptl_validate_artifact_integrity_link_v2'
       AND tgfoid = to_regprocedure('public.ttl_ptl_validate_artifact_integrity_link_v2()')
       AND NOT tgisinternal
       AND tgenabled <> 'D'
       AND tgdeferrable IS TRUE
       AND tginitdeferred IS TRUE;

    IF v_trigger_count <> 1
       OR to_regprocedure('public.ttl_ptl_validate_artifact_integrity_link_v2()') IS NULL THEN
        RAISE EXCEPTION 'STOP: expected enabled DEFERRABLE INITIALLY DEFERRED PTL reference trigger is missing';
    END IF;

    SELECT relrowsecurity
      INTO v_relrowsecurity
      FROM pg_class
     WHERE oid = 'public.ttl_ptl_artifacts_v2'::regclass;

    IF v_relrowsecurity IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'STOP: PTL artifact RLS must remain enabled';
    END IF;

    SELECT relrowsecurity
      INTO v_audit_rowsecurity
      FROM pg_class
     WHERE oid = 'public.audit_events'::regclass;

    IF v_audit_rowsecurity IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'STOP: audit_events RLS must remain enabled for the same-transaction audit check';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'audit_events'
          AND cmd IN ('SELECT', 'ALL')
          AND lower(coalesce(qual, '')) LIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'STOP: workspace-scoped audit_events SELECT policy is required by the retained deferred audit validation';
    END IF;

    SELECT COUNT(*)
      INTO v_immutability_trigger_count
      FROM pg_trigger
     WHERE tgrelid = 'public.ttl_ptl_artifacts_v2'::regclass
       AND tgname = 'trg_ttl_ptl_integrity_link_immutable_v2'
       AND NOT tgisinternal
       AND tgenabled <> 'D';

    IF v_immutability_trigger_count <> 1 THEN
        RAISE EXCEPTION 'STOP: enabled PTL integrity-link immutability trigger is missing';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename = 'ttl_ptl_artifacts_v2'
          AND cmd IN ('INSERT', 'ALL')
          AND lower(coalesce(with_check, '')) LIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'STOP: existing workspace-scoped PTL INSERT RLS policy is missing';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.ttl_ptl_artifacts_v2
        WHERE integrity_artifact_id IS NOT NULL
          AND left(storage_key, 8) <> 'ttlcas1-'
    ) THEN
        RAISE EXCEPTION 'STOP: an existing integrity-linked PTL row does not contain a shared immutable CAS pointer';
    END IF;

    IF EXISTS (
        SELECT 1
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
        )
    ) THEN
        RAISE EXCEPTION 'STOP: pre-existing PTL integrity-link rows violate the retained local shape contract';
    END IF;

    RAISE NOTICE 'PREFLIGHT PASSED: primary PTL schema, local integrity contract, RLS and deferred audit trigger verified';
END
$preflight$;

-- Remove only the cross-database FK. No rows or referenced AIV2 data are touched.
ALTER TABLE public.ttl_ptl_artifacts_v2
    DROP CONSTRAINT IF EXISTS fk_ttl_ptl_artifact_integrity_record_v2;

-- Keep the deferred trigger and its same-transaction audit guarantee, but remove
-- the invalid SELECT against ttl_artifact_integrity_records_v2 in this database.
-- Exact AIV2 record verification now occurs in ptl_integration.py through the
-- request-bound, workspace-RLS-scoped AIV2 session before its transaction commits.
CREATE OR REPLACE FUNCTION public.ttl_ptl_validate_artifact_integrity_link_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
    v_expected_event_type text;
BEGIN
    IF NEW.integrity_artifact_id IS NULL
       AND NEW.integrity_artifact_version IS NULL
       AND NEW.integrity_manifest_sha256 IS NULL
       AND NEW.integrity_signing_key_id IS NULL THEN
        RETURN NEW;
    END IF;

    IF NEW.integrity_artifact_id IS NULL
       OR NEW.integrity_artifact_version IS NULL
       OR NEW.integrity_artifact_version <> NEW.artifact_version
       OR NEW.integrity_artifact_version < 1
       OR NEW.integrity_manifest_sha256 IS NULL
       OR btrim(NEW.integrity_manifest_sha256) !~ '^[0-9a-f]{64}$'
       OR NEW.integrity_signing_key_id IS NULL
       OR length(btrim(NEW.integrity_signing_key_id)) NOT BETWEEN 1 AND 96 THEN
        RAISE EXCEPTION 'PTL artifact integrity link must be complete and version/hash/key consistent'
            USING ERRCODE = '23514';
    END IF;

    IF left(NEW.storage_key, 8) <> 'ttlcas1-' THEN
        RAISE EXCEPTION 'PTL integrity-linked artifact must use a shared immutable CAS pointer'
            USING ERRCODE = '23514';
    END IF;

    -- The AIV2 registry lives on an independent Neon database. Do not attempt a
    -- local SQL FK/trigger lookup. The application verifier checked the exact
    -- AIV2 workspace, producer, actor, version, manifest, signer, final bytes,
    -- immutable storage reference and retention state before committing AIV2.
    -- Keep the PTL-local audit event requirement in the same PTL transaction.
    v_expected_event_type := 'PTL_' || NEW.artifact_type || '_GENERATED';

    IF NOT EXISTS (
        SELECT 1
          FROM public.audit_events a
         WHERE a.workspace_id = NEW.workspace_id::text
           AND a.actor_id = NEW.created_by_user_id::text
           AND a.entity_type = 'PTL_ARTIFACT'
           AND a.entity_id = NEW.artifact_id::text || ':v' || NEW.artifact_version::text
           AND a.event_type = v_expected_event_type
           AND a.new_state IS NOT NULL
           AND (a.new_state::jsonb ->> 'artifact_version') = NEW.artifact_version::text
           AND (a.new_state::jsonb ->> 'publication_authorized') = 'false'
           AND (a.new_state::jsonb ->> 'external_access_enabled') = 'false'
           AND (a.new_state::jsonb ->> 'integrity_artifact_id') = NEW.integrity_artifact_id::text
           AND (a.new_state::jsonb ->> 'integrity_artifact_version') = NEW.integrity_artifact_version::text
           AND (a.new_state::jsonb ->> 'integrity_manifest_sha256') = btrim(NEW.integrity_manifest_sha256)
           AND (a.new_state::jsonb ->> 'integrity_signing_key_id') = NEW.integrity_signing_key_id
    ) THEN
        RAISE EXCEPTION 'PTL integrity link lacks its exact same-transaction generated-artifact audit event'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END
$function$;

COMMIT;

SELECT 'TTL_PTL_AIV2_CROSS_DATABASE_REFERENCE_CORRECTION_COMMITTED' AS installation_result;
