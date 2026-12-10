-- TTL Public Report Verification V2 — Slice 5 read-only preflight.
-- Target: project delicate-cake-62865462 / branch br-round-dust-al1pfdjf / neondb.
DO $preflight$
DECLARE
    v_branch text;
    v_review_count bigint;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_WRONG_NEON_TARGET';
    END IF;
    IF to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_public_report_registry_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_REQUIRED_V2_FOUNDATION_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name='ttl_ptl_report_publication_reviews_v2'
          AND column_name='public_report_id'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_COLUMN_ALREADY_EXISTS';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND c.conname='ck_ttl_ptl_report_review_public_report_id_v2'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_CONSTRAINT_NAME_COLLISION';
    END IF;
    SELECT count(*) INTO v_review_count
    FROM public.ttl_ptl_report_publication_reviews_v2;
    IF v_review_count <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_EXISTING_REVIEWS_REQUIRE_EXPLICIT_RECONCILIATION';
    END IF;
    IF to_regprocedure('public.ttl_ptl_report_review_source_guard_v2()') IS NULL
       OR NOT EXISTS (
            SELECT 1 FROM pg_trigger t
            WHERE t.tgrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
              AND t.tgname='trg_ttl_ptl_report_review_source_guard_v2'
              AND NOT t.tgisinternal
       ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_SOURCE_BINDING_GUARD_MISSING';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifacts_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_artifact_integrity_records_v2','SELECT') THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_PREFLIGHT_RUNTIME_SOURCE_READ_PRIVILEGE_MISSING';
    END IF;
    RAISE NOTICE 'TTL_PRV2_S5_PREFLIGHT_PASSED branch=% review_rows=%', v_branch, v_review_count;
END
$preflight$;
