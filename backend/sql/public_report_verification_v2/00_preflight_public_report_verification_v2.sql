-- TTL Public Report Verification V2 — READ-ONLY PREFLIGHT
-- Approved initial target: notifications_acceptance / neondb / neondb_owner.
-- This script performs no DDL or data mutation.

DO $preflight$
DECLARE
    v_role record;
    v_branch text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_WRONG_NEON_BRANCH';
    END IF;

    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.users') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
       OR to_regclass('public.ttl_artifact_integrity_events_v2') IS NULL
       OR to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_AIV2_OR_CORE_FOUNDATION_MISSING';
    END IF;

    IF to_regclass('public.ttl_public_report_registry_v2') IS NOT NULL
       OR to_regclass('public.ttl_public_report_registry_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_TABLE_COLLISION';
    END IF;

    IF to_regprocedure('public.ttl_prv2_validate_report_artifact_link()') IS NOT NULL
       OR to_regprocedure('public.ttl_prv2_validate_report_event()') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_FUNCTION_COLLISION';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND policyname IN (
              'ttl_prv2_registry_workspace_select',
              'ttl_prv2_registry_workspace_insert',
              'ttl_prv2_registry_public_select',
              'ttl_prv2_events_workspace_select',
              'ttl_prv2_events_workspace_insert',
              'ttl_prv2_events_public_select',
              'ttl_prv2_aiv2_records_public_select',
              'ttl_prv2_aiv2_events_public_select'
          )
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_POLICY_NAME_COLLISION';
    END IF;

    SELECT rolname, rolsuper, rolbypassrls
      INTO v_role
      FROM pg_roles
     WHERE rolname = 'ttl_app_runtime';
    IF NOT FOUND OR v_role.rolsuper OR v_role.rolbypassrls THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_RUNTIME_ROLE_MISSING_OR_ELEVATED';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid = c.conrelid
        JOIN pg_namespace n ON n.oid = t.relnamespace
        WHERE n.nspname = 'public'
          AND t.relname = 'ttl_artifact_integrity_records_v2'
          AND c.contype IN ('p','u')
          AND pg_get_constraintdef(c.oid) ILIKE '%workspace_id, artifact_id, artifact_version%'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_AIV2_COMPOSITE_IDENTITY_CONSTRAINT_MISSING';
    END IF;

    IF (
        SELECT count(*)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relname IN ('ttl_artifact_integrity_records_v2', 'ttl_artifact_integrity_events_v2')
          AND c.relrowsecurity AND c.relforcerowsecurity
    ) <> 2 THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_AIV2_RLS_NOT_ENABLED_AND_FORCED';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_events_v2', 'SELECT') THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_AIV2_RUNTIME_READ_PRIVILEGE_MISSING';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public'
          AND tablename='ttl_artifact_integrity_records_v2'
          AND policyname='ttl_artifact_integrity_records_select_v2'
          AND cmd='SELECT'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public'
          AND tablename='ttl_artifact_integrity_events_v2'
          AND policyname='ttl_artifact_integrity_events_select_v2'
          AND cmd='SELECT'
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_PREFLIGHT_AIV2_WORKSPACE_RLS_POLICIES_MISSING';
    END IF;

    RAISE NOTICE 'TTL_PRV2_PREFLIGHT_PASSED branch_id=% database=% role=%',
        v_branch, current_database(), current_user;
END
$preflight$;

SELECT current_database() AS database_name,
       current_user AS sql_editor_role,
       current_setting('neon.branch_id', true) AS neon_branch_id,
       to_regclass('public.ttl_artifact_integrity_records_v2') IS NOT NULL AS aiv2_records_present,
       to_regclass('public.ttl_artifact_integrity_events_v2') IS NOT NULL AS aiv2_events_present,
       to_regclass('public.ttl_public_report_registry_v2') IS NULL AS registry_table_name_available,
       to_regclass('public.ttl_public_report_registry_events_v2') IS NULL AS registry_event_table_name_available;
