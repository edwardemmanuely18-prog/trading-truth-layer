-- Claim Operations legacy Approve INSERT guard — forward-only and additive.
-- Historical claim_operations/approve grant rows remain readable and effective
-- as Verify aliases. New requests must use claim_operations/verify.
-- Other domains retain their existing approve action semantics.
-- RLS remains enabled; this policy adds a restrictive INSERT check only.
-- This adds a restrictive RLS policy; it does not replace the existing
-- permissive request policy, mutate rows, change grants, or toggle RLS.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

LOCK TABLE public.workspace_elevated_permission_grants IN SHARE ROW EXCLUSIVE MODE;

DO $claim_approve_legacy_guard$
DECLARE
  v_rls_enabled boolean;
  v_base_insert_policy text;
  v_guard_check text;
  v_guard_permissive text;
  v_guard_command text;
  v_guard_roles name[];
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'CLAIM_APPROVE_GUARD_WRONG_DATABASE: expected neondb';
  END IF;

  SELECT relrowsecurity INTO v_rls_enabled
  FROM pg_class
  WHERE oid = 'public.workspace_elevated_permission_grants'::regclass;

  IF v_rls_enabled IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'CLAIM_APPROVE_GUARD_RLS_NOT_ENABLED';
  END IF;

  SELECT with_check INTO v_base_insert_policy
  FROM pg_policies
  WHERE schemaname = 'public'
    AND tablename = 'workspace_elevated_permission_grants'
    AND policyname = 'ttl_c28_workspace_elevated_permission_grants_i'
    AND cmd = 'INSERT'
    AND permissive = 'PERMISSIVE'
    AND roles @> ARRAY['ttl_app_runtime']::name[];

  IF v_base_insert_policy IS NULL THEN
    RAISE EXCEPTION 'CLAIM_APPROVE_GUARD_BASE_INSERT_POLICY_MISSING';
  END IF;

  SELECT with_check, permissive, cmd, roles
    INTO v_guard_check, v_guard_permissive, v_guard_command, v_guard_roles
  FROM pg_policies
  WHERE schemaname = 'public'
    AND tablename = 'workspace_elevated_permission_grants'
    AND policyname = 'ttl_claim_verify_legacy_approve_insert_guard_v1';

  IF v_guard_check IS NULL THEN
    CREATE POLICY ttl_claim_verify_legacy_approve_insert_guard_v1
    ON public.workspace_elevated_permission_grants
    AS RESTRICTIVE
    FOR INSERT TO ttl_app_runtime
    WITH CHECK (
      NOT (
        domain_key = 'claim_operations'
        AND action_key = 'approve'
      )
    );
  ELSE
    IF v_guard_permissive <> 'RESTRICTIVE'
       OR v_guard_command <> 'INSERT'
       OR NOT (v_guard_roles @> ARRAY['ttl_app_runtime']::name[])
       OR position('claim_operations' IN lower(v_guard_check)) = 0
       OR position('approve' IN lower(v_guard_check)) = 0
       OR position('NOT' IN upper(v_guard_check)) = 0 THEN
      RAISE EXCEPTION 'CLAIM_APPROVE_GUARD_EXISTING_POLICY_UNRECOGNIZED';
    END IF;
  END IF;
END
$claim_approve_legacy_guard$;

COMMIT;
