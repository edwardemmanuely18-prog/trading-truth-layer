-- TTL Public Report Verification V2 — Slice 5 additive migration.
-- Adds the immutable RPT2 locator to a report-review snapshot, binding the
-- pre-rendered PDF QR to the exact report identity later published by PTL.
DO $install_guard$
DECLARE
    v_branch text;
    v_review_count bigint;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_INSTALL_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_INSTALL_WRONG_NEON_TARGET';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name='ttl_ptl_report_publication_reviews_v2'
          AND column_name='public_report_id'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_INSTALL_COLUMN_ALREADY_EXISTS';
    END IF;
    SELECT count(*) INTO v_review_count
    FROM public.ttl_ptl_report_publication_reviews_v2;
    IF v_review_count <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_INSTALL_EXISTING_REVIEWS_REQUIRE_EXPLICIT_RECONCILIATION';
    END IF;
END
$install_guard$;

ALTER TABLE public.ttl_ptl_report_publication_reviews_v2
    ADD COLUMN public_report_id varchar(37) NOT NULL;

ALTER TABLE public.ttl_ptl_report_publication_reviews_v2
    ADD CONSTRAINT ck_ttl_ptl_report_review_public_report_id_v2
    CHECK (public_report_id ~ '^RPT2-[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$');

ALTER TABLE public.ttl_ptl_report_publication_reviews_v2
    ADD CONSTRAINT uq_ttl_ptl_report_review_public_report_id_v2
    UNIQUE (public_report_id);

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
       OR lower(btrim(v_ptl.integrity_manifest_sha256::text)) <> lower(btrim(NEW.integrity_manifest_sha256::text))
       OR coalesce(v_ptl.artifact_metadata_json -> 'public_report_verification_v2' ->> 'report_id','') <> NEW.public_report_id
       OR coalesce(v_ptl.artifact_metadata_json -> 'public_report_verification_v2' ->> 'verification_path','') <> ('/verify/report/' || NEW.public_report_id)
       OR coalesce(v_ptl.artifact_metadata_json -> 'public_report_verification_v2' ->> 'status','') <> 'PENDING_PUBLICATION'
       OR coalesce(v_ptl.artifact_metadata_json -> 'public_report_verification_v2' ->> 'qr_role','') <> 'PUBLIC_REPORT_VERIFICATION_LOCATOR_V2' THEN
        RAISE EXCEPTION 'TTL_PTL_REPORT_REVIEW_SOURCE_ARTIFACT_OR_RPT2_BINDING_MISMATCH';
    END IF;

    IF NEW.source_type='ALLOCATOR_DUE_DILIGENCE_REPORT' THEN
        IF NEW.source_reference <> ('PTL_ARTIFACT:' || NEW.ptl_artifact_id::text)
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

COMMENT ON COLUMN public.ttl_ptl_report_publication_reviews_v2.public_report_id IS
    'Pre-rendered immutable RPT2 identity embedded in the exact PTL PDF before AIV2 registration; public resolution is permitted only after independent PTL report publication approval.';
