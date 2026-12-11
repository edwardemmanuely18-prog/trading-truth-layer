-- TTL Public Report Verification V2 / Slice 3
-- Read-only preflight for the independent PTL report-level publication review ledger.
-- Target: notifications_acceptance only. No DDL or data mutation is performed.

DO $preflight$
DECLARE
    v_branch text;
    v_runtime record;
    v_owner_bypass boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_WRONG_NEON_TARGET';
    END IF;

    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.users') IS NULL
       OR to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_public_report_registry_v2') IS NULL
       OR to_regclass('public.ttl_public_report_registry_events_v2') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_REQUIRED_FOUNDATION_MISSING';
    END IF;

    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_PTL_IMMUTABILITY_GUARD_MISSING';
    END IF;

    SELECT rolsuper, rolbypassrls INTO v_runtime
    FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_runtime.rolsuper OR v_runtime.rolbypassrls THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_RUNTIME_ROLE_MISSING_OR_ELEVATED';
    END IF;

    SELECT rolbypassrls INTO v_owner_bypass
    FROM pg_roles WHERE rolname='neondb_owner';
    IF NOT FOUND OR v_owner_bypass IS NOT TRUE THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_SCHEMA_OWNER_RLS_CONTRACT_INVALID';
    END IF;

    IF to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_report_publication_review_events_v2') IS NOT NULL
       OR to_regprocedure('public.ttl_ptl_report_review_event_guard_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_OBJECT_COLLISION';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_artifacts_v2'::regclass
          AND c.contype='p'
          AND pg_get_constraintdef(c.oid) ILIKE 'PRIMARY KEY (workspace_id, artifact_id, artifact_version)'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_PTL_ARTIFACT_COMPOSITE_IDENTITY_MISSING';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_artifact_integrity_records_v2'::regclass
          AND c.contype='p'
          AND pg_get_constraintdef(c.oid) ILIKE 'PRIMARY KEY (workspace_id, artifact_id, artifact_version)'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_AIV2_COMPOSITE_IDENTITY_MISSING';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifacts_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_artifact_integrity_records_v2','SELECT') THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_PREFLIGHT_RUNTIME_SOURCE_READ_PRIVILEGE_MISSING';
    END IF;

    RAISE NOTICE 'TTL_PRV2_S3_PREFLIGHT_PASSED branch=%', v_branch;
END
$preflight$;

SELECT current_database() AS database_name,
       current_user AS schema_owner_role,
       current_setting('neon.branch_id', true) AS branch_id,
       to_regclass('public.ttl_ptl_artifacts_v2') IS NOT NULL AS ptl_artifacts_present,
       to_regclass('public.ttl_artifact_integrity_records_v2') IS NOT NULL AS aiv2_records_present,
       to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NULL AS review_table_name_available,
       to_regclass('public.ttl_ptl_report_publication_review_events_v2') IS NULL AS review_event_table_name_available;
