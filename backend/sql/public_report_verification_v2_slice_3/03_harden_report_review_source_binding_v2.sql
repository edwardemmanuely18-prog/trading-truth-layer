-- TTL Public Report Verification V2 / Slice 3 additive hardening.
-- Ensures a review snapshot binds to the exact PTL preview row and its linked AIV2 registration.
-- Adds no rows and never updates existing artifact, report, evidence or lineage records.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

DO $preflight$
DECLARE
    v_branch text;
    v_bad_rows bigint;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_WRONG_NEON_TARGET';
    END IF;
    IF to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_REQUIRED_TABLE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND c.conname='ck_ttl_ptl_report_review_classification_disclosure_v2'
    ) OR to_regprocedure('public.ttl_ptl_report_review_source_guard_v2()') IS NOT NULL
      OR EXISTS (
        SELECT 1 FROM pg_trigger t
        WHERE t.tgrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND t.tgname='trg_ttl_ptl_report_review_source_guard_v2'
          AND NOT t.tgisinternal
      ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_OBJECT_COLLISION';
    END IF;
    SELECT count(*) INTO v_bad_rows
    FROM public.ttl_ptl_report_publication_reviews_v2
    WHERE source_classification IN ('CONFIDENTIAL','RESTRICTED')
      AND disclosure_mode <> 'REDACTED_SUMMARY';
    IF v_bad_rows <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_EXISTING_REVIEW_DISCLOSURE_REQUIRES_RECONCILIATION';
    END IF;
END
$preflight$;

ALTER TABLE public.ttl_ptl_report_publication_reviews_v2
    ADD CONSTRAINT ck_ttl_ptl_report_review_classification_disclosure_v2
    CHECK (source_classification='INTERNAL' OR disclosure_mode='REDACTED_SUMMARY');

CREATE OR REPLACE FUNCTION public.ttl_ptl_report_review_source_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog'
AS $guard$
DECLARE
    v_ptl record;
    v_aiv2 record;
    v_handoff_id text;
BEGIN
    SELECT artifact_id, artifact_version, artifact_type, classification,
           artifact_status, publication_authorized, external_access_enabled,
           purpose_code, integrity_artifact_id, integrity_artifact_version,
           integrity_manifest_sha256, artifact_metadata_json, source_lineage_json
      INTO v_ptl
      FROM public.ttl_ptl_artifacts_v2
     WHERE workspace_id=NEW.workspace_id
       AND artifact_id=NEW.ptl_artifact_id
       AND artifact_version=NEW.ptl_artifact_version;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_SOURCE_PTL_ARTIFACT_NOT_FOUND';
    END IF;

    IF v_ptl.artifact_type <> NEW.source_type
       OR v_ptl.classification <> NEW.source_classification
       OR v_ptl.artifact_status <> 'GENERATED_INTERNAL_PREVIEW'
       OR v_ptl.publication_authorized IS DISTINCT FROM false
       OR v_ptl.external_access_enabled IS DISTINCT FROM false
       OR v_ptl.integrity_artifact_id IS DISTINCT FROM NEW.integrity_artifact_id
       OR v_ptl.integrity_artifact_version IS DISTINCT FROM NEW.integrity_artifact_version
       OR lower(btrim(v_ptl.integrity_manifest_sha256::text)) <> lower(btrim(NEW.integrity_manifest_sha256::text)) THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_SOURCE_ARTIFACT_OR_AIV2_LINK_MISMATCH';
    END IF;

    IF NEW.source_type='ALLOCATOR_DUE_DILIGENCE_REPORT' THEN
        IF NEW.source_reference <> 'PTL_ARTIFACT:' || NEW.ptl_artifact_id::text
           OR NEW.source_version <> NEW.ptl_artifact_version::text
           OR NEW.report_type <> 'ALLOCATOR_DUE_DILIGENCE_REPORT'
           OR v_ptl.purpose_code <> 'ALLOCATOR_DUE_DILIGENCE' THEN
            RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_ALLOCATOR_SOURCE_IDENTITY_MISMATCH';
        END IF;
    ELSIF NEW.source_type='INVESTIGATION_REPORT_PROJECTION' THEN
        v_handoff_id := substring(NEW.source_reference FROM length('PTL_IIS_HANDOFF:') + 1);
        IF v_handoff_id IS NULL OR v_handoff_id NOT LIKE 'IIS-RPT-DIST-%'
           OR NEW.report_type <> 'IIS_INVESTIGATION_REPORT'
           OR v_ptl.purpose_code <> 'PUBLICATION_REVIEW'
           OR v_ptl.classification <> 'RESTRICTED'
           OR coalesce(v_ptl.artifact_metadata_json ->> 'handoff_id','') <> v_handoff_id
           OR coalesce(v_ptl.source_lineage_json -> 'internal_source_refs' ->> 'handoff_id','') <> v_handoff_id THEN
            RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_IIS_HANDOFF_BINDING_MISMATCH';
        END IF;
    ELSE
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_UNSUPPORTED_SOURCE_TYPE';
    END IF;

    SELECT workspace_id, artifact_id, artifact_version, manifest_sha256,
           classification, producer_domain, producer_kind,
           producer_artifact_ref, producer_version, artifact_role
      INTO v_aiv2
      FROM public.ttl_artifact_integrity_records_v2
     WHERE workspace_id=NEW.workspace_id
       AND artifact_id=NEW.integrity_artifact_id
       AND artifact_version=NEW.integrity_artifact_version;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_AIV2_REGISTRATION_NOT_FOUND';
    END IF;
    IF NEW.ptl_artifact_id IS DISTINCT FROM NEW.integrity_artifact_id
       OR lower(btrim(v_aiv2.manifest_sha256::text)) <> lower(btrim(NEW.integrity_manifest_sha256::text))
       OR v_aiv2.classification <> NEW.source_classification
       OR v_aiv2.producer_domain <> 'PUBLIC_TRUST_LAYER'
       OR v_aiv2.producer_kind <> NEW.source_type
       OR v_aiv2.producer_artifact_ref <> NEW.ptl_artifact_id::text
       OR v_aiv2.producer_version <> 'PTL_ARTIFACT_SERVICE/1.0.0'
       OR v_aiv2.artifact_role <> 'PTL_INTERNAL_ARTIFACT' THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_AIV2_PRODUCER_BINDING_MISMATCH';
    END IF;
    RETURN NEW;
END;
$guard$;

ALTER FUNCTION public.ttl_ptl_report_review_source_guard_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_report_review_source_guard_v2() FROM PUBLIC, ttl_app_runtime;

CREATE TRIGGER trg_ttl_ptl_report_review_source_guard_v2
    BEFORE INSERT ON public.ttl_ptl_report_publication_reviews_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_report_review_source_guard_v2();

COMMENT ON FUNCTION public.ttl_ptl_report_review_source_guard_v2() IS
    'Validates exact PTL preview identity and matching AIV2 artifact/version/manifest/producer before a non-claim report review snapshot can be inserted.';

COMMIT;
