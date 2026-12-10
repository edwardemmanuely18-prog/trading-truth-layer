-- TTL PTL Public Verification Capability Install 1.0.0
-- Execute only after reviewing 00_preflight_public_verification_capability.sql.
-- Run on Primary / neondb / neondb_owner. Atomic DDL; no DML or backfill.
-- Adds one narrowly scoped SECURITY DEFINER locator and SELECT-only policies.

BEGIN;

DO $guard$
DECLARE
    v_bypass_rls boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_WRONG_DATABASE: expected neondb';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_WRONG_ROLE: execute as neondb_owner';
    END IF;

    SELECT rolbypassrls INTO v_bypass_rls
    FROM pg_roles WHERE rolname = current_user;
    IF coalesce(v_bypass_rls, false) IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_OWNER_MUST_BYPASS_RLS';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime' AND rolsuper = false AND rolbypassrls = false) THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_RUNTIME_ROLE_INVALID';
    END IF;

    IF to_regclass('public.ucs_claims') IS NULL
       OR to_regclass('public.ucs_claim_snapshots') IS NULL
       OR to_regclass('public.ucs_claim_governance_records') IS NULL THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_REQUIRED_TABLE_MISSING';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_class WHERE oid = 'public.ucs_claims'::regclass AND relrowsecurity)
       OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid = 'public.ucs_claim_snapshots'::regclass AND relrowsecurity)
       OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid = 'public.ucs_claim_governance_records'::regclass AND relrowsecurity) THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_RLS_MUST_REMAIN_ENABLED';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_class
        WHERE oid IN (
            'public.ucs_claims'::regclass,
            'public.ucs_claim_snapshots'::regclass,
            'public.ucs_claim_governance_records'::regclass
        )
          AND relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_FORCE_RLS_BASELINE_CHANGED: refusing to alter current security mode';
    END IF;

    IF (
        SELECT count(*) FROM pg_policies
        WHERE schemaname = 'public'
          AND tablename IN ('ucs_claims', 'ucs_claim_snapshots', 'ucs_claim_governance_records')
          AND policyname = 'ttl_app_runtime_workspace_select'
          AND cmd = 'SELECT'
    ) <> 3 THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_WORKSPACE_POLICIES_CHANGED: expected all three existing workspace SELECT policies';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime', 'public.ucs_claims', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ucs_claim_snapshots', 'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime', 'public.ucs_claim_governance_records', 'SELECT') THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_RUNTIME_SELECT_PRIVILEGE_MISSING';
    END IF;

    IF to_regprocedure('public.ttl_resolve_public_ucs_certificate(text)') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_FUNCTION_ALREADY_EXISTS: refusing to replace existing function';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname = 'public'
          AND policyname IN (
            'ttl_app_runtime_public_verification_claim_select',
            'ttl_app_runtime_public_verification_snapshot_select',
            'ttl_app_runtime_public_verification_governance_select'
          )
    ) THEN
        RAISE EXCEPTION 'PTL_PUBLIC_VERIFY_POLICY_NAME_COLLISION: refusing to replace existing policy';
    END IF;
END
$guard$;

CREATE FUNCTION public.ttl_resolve_public_ucs_certificate(p_certificate_id text)
RETURNS TABLE (
    workspace_id integer,
    claim_id bigint,
    version_number integer,
    composite_snapshot_id text
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
    WITH candidates AS MATERIALIZED (
        SELECT
            s.workspace_id,
            s.claim_id,
            s.version_number,
            s.composite_snapshot_id
        FROM public.ucs_claim_snapshots AS s
        INNER JOIN public.ucs_claims AS c
          ON c.workspace_id = s.workspace_id
         AND c.id = s.claim_id
         AND c.version_number = s.version_number
        WHERE p_certificate_id ~ '^TVS2-[0-9A-Fa-f]{32}$'
          AND s.bundle_json #>> '{verification,certificate_id}' = p_certificate_id
          AND s.public_claim_directory_projection_json ->> 'certificate_id' = p_certificate_id
          AND s.public_claim_directory_projection_json #>> '{verification,certificate_id}' = p_certificate_id
          AND upper(coalesce(c.lifecycle::text, '')) = 'LOCKED'
          AND upper(coalesce(c.visibility::text, '')) = 'PUBLIC'
        ORDER BY s.workspace_id, s.claim_id, s.version_number
        LIMIT 2
    )
    SELECT
        max(candidates.workspace_id)::integer,
        max(candidates.claim_id)::bigint,
        max(candidates.version_number)::integer,
        max(candidates.composite_snapshot_id)::text
    FROM candidates
    HAVING count(*) = 1;
$function$;

ALTER FUNCTION public.ttl_resolve_public_ucs_certificate(text) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_resolve_public_ucs_certificate(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_resolve_public_ucs_certificate(text) TO ttl_app_runtime;

CREATE POLICY ttl_app_runtime_public_verification_claim_select
ON public.ucs_claims
AS PERMISSIVE
FOR SELECT
TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
    AND id = NULLIF(current_setting('ttl.public_verification_claim_id', true), '')::bigint
    AND version_number = NULLIF(current_setting('ttl.public_verification_version_number', true), '')::integer
    AND upper(coalesce(lifecycle, '')) = 'LOCKED'
    AND upper(coalesce(visibility, '')) = 'PUBLIC'
);

CREATE POLICY ttl_app_runtime_public_verification_snapshot_select
ON public.ucs_claim_snapshots
AS PERMISSIVE
FOR SELECT
TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
    AND claim_id = NULLIF(current_setting('ttl.public_verification_claim_id', true), '')::bigint
    AND version_number = NULLIF(current_setting('ttl.public_verification_version_number', true), '')::integer
    AND bundle_json #>> '{verification,certificate_id}' =
        NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
    AND public_claim_directory_projection_json ->> 'certificate_id' =
        NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
    AND public_claim_directory_projection_json #>> '{verification,certificate_id}' =
        NULLIF(current_setting('ttl.public_verification_certificate_id', true), '')
    AND EXISTS (
        SELECT 1
        FROM public.ucs_claims AS c
        WHERE c.workspace_id = ucs_claim_snapshots.workspace_id
          AND c.id = ucs_claim_snapshots.claim_id
          AND c.version_number = ucs_claim_snapshots.version_number
          AND upper(coalesce(c.lifecycle, '')) = 'LOCKED'
          AND upper(coalesce(c.visibility, '')) = 'PUBLIC'
    )
);

CREATE POLICY ttl_app_runtime_public_verification_governance_select
ON public.ucs_claim_governance_records
AS PERMISSIVE
FOR SELECT
TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.public_verification_workspace_id', true), '')::integer
    AND claim_id = NULLIF(current_setting('ttl.public_verification_claim_id', true), '')::bigint
    AND version_number = NULLIF(current_setting('ttl.public_verification_version_number', true), '')::integer
    AND EXISTS (
        SELECT 1
        FROM public.ucs_claims AS c
        WHERE c.workspace_id = ucs_claim_governance_records.workspace_id
          AND c.id = ucs_claim_governance_records.claim_id
          AND c.version_number = ucs_claim_governance_records.version_number
          AND upper(coalesce(c.lifecycle, '')) = 'LOCKED'
          AND upper(coalesce(c.visibility, '')) = 'PUBLIC'
    )
);

COMMIT;
