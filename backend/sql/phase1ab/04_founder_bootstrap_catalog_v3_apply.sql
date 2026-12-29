-- Founder-bootstrap retirement v1 — canonical idempotent reconciliation.
-- Preserve the provenance table, all historical bootstrap/grant rows, owner
-- assignments, scopes and audit events. Retire only new bootstrap creation.
-- Normal pending elevated-permission requests and independent decisions stay live.
--
-- Apply after the prior Phase 1A/1B SQL migrations, first on an isolated Neon
-- acceptance branch, then in production after the acceptance checks pass.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';

DO $founder_retirement_guard$
DECLARE
  v_bootstrap_rls boolean;
  v_elevated_rls boolean;
  v_elevated_insert_policy text;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'FOUNDER_RETIREMENT_WRONG_DATABASE: expected neondb';
  END IF;
  IF to_regclass('public.workspace_founder_bootstraps_v2') IS NULL
     OR to_regclass('public.workspace_elevated_permission_grants') IS NULL
     OR to_regclass('public.workspace_member_access_assignments') IS NULL
     OR to_regclass('public.workspace_memberships') IS NULL
     OR to_regclass('public.workspace_access_scope_assignments') IS NULL
     OR to_regclass('public.workspace_domain_access_grants') IS NULL THEN
    RAISE EXCEPTION 'FOUNDER_RETIREMENT_REQUIRED_TABLE_MISSING';
  END IF;

  SELECT relrowsecurity INTO v_bootstrap_rls
  FROM pg_class WHERE oid='public.workspace_founder_bootstraps_v2'::regclass;
  SELECT relrowsecurity INTO v_elevated_rls
  FROM pg_class WHERE oid='public.workspace_elevated_permission_grants'::regclass;
  IF v_bootstrap_rls IS DISTINCT FROM true OR v_elevated_rls IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'FOUNDER_RETIREMENT_RLS_NOT_ENABLED';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls
  ) THEN
    RAISE EXCEPTION 'FOUNDER_RETIREMENT_RUNTIME_ROLE_UNSAFE_OR_MISSING';
  END IF;

  SELECT with_check INTO v_elevated_insert_policy
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='workspace_elevated_permission_grants'
    AND policyname='ttl_c28_workspace_elevated_permission_grants_i'
    AND cmd='INSERT'
    AND roles @> ARRAY['ttl_app_runtime']::name[];
  IF v_elevated_insert_policy IS NULL
     OR position('pending_approval' IN v_elevated_insert_policy)=0
     OR position('founder_bootstrap_id' IN v_elevated_insert_policy)=0 THEN
    RAISE EXCEPTION 'FOUNDER_RETIREMENT_ELEVATED_INSERT_POLICY_UNRECOGNIZED';
  END IF;
END
$founder_retirement_guard$;

-- Historical provenance is retained and workspace-readable. Runtime cannot
-- create or mutate bootstrap records after this point.
DROP POLICY IF EXISTS ttl_phase1ab_founder_bootstrap_insert_v2
  ON public.workspace_founder_bootstraps_v2;
REVOKE INSERT, UPDATE, DELETE ON TABLE public.workspace_founder_bootstraps_v2 FROM PUBLIC;
REVOKE INSERT, UPDATE, DELETE ON TABLE public.workspace_founder_bootstraps_v2 FROM ttl_app_runtime;
GRANT SELECT ON TABLE public.workspace_founder_bootstraps_v2 TO ttl_app_runtime;
REVOKE ALL PRIVILEGES ON SEQUENCE public.workspace_founder_bootstraps_v2_id_seq FROM PUBLIC;
REVOKE ALL PRIVILEGES ON SEQUENCE public.workspace_founder_bootstraps_v2_id_seq FROM ttl_app_runtime;

-- Replace the former dual-purpose INSERT policy. Only an ordinary, pending
-- permission request may be inserted. Activation is handled by the separate
-- Roles V2 approval endpoint, with distinct approver and beneficiary checks.
DROP POLICY IF EXISTS ttl_c28_workspace_elevated_permission_grants_i
  ON public.workspace_elevated_permission_grants;

CREATE POLICY ttl_c28_workspace_elevated_permission_grants_i
ON public.workspace_elevated_permission_grants
FOR INSERT TO ttl_app_runtime
WITH CHECK (
  workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
  AND status = 'pending_approval'
  AND founder_bootstrap_id IS NULL
  AND requested_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
  AND granted_by_user_id IS NULL
  AND approved_by_user_id IS NULL
  AND decided_by_user_id IS NULL
  AND decided_at IS NULL
  AND decision_reason IS NULL
  AND effective_at IS NULL
  AND revoked_at IS NULL
  AND length(btrim(reason)) >= 10
  AND (expires_at IS NULL OR expires_at > now())
  AND EXISTS (
    SELECT 1
    FROM public.workspace_member_access_assignments a
    JOIN public.workspace_memberships wm
      ON wm.id = a.membership_id
     AND wm.workspace_id = a.workspace_id
    JOIN public.workspace_access_scope_assignments s
      ON s.id = workspace_elevated_permission_grants.scope_assignment_id
     AND s.assignment_id = a.id
     AND s.workspace_id = a.workspace_id
     AND s.domain_key = workspace_elevated_permission_grants.domain_key
    JOIN public.workspace_domain_access_grants g
      ON g.scope_assignment_id = s.id
     AND g.assignment_id = a.id
     AND g.workspace_id = a.workspace_id
     AND g.domain_key = s.domain_key
    WHERE a.id = workspace_elevated_permission_grants.assignment_id
      AND a.workspace_id = workspace_elevated_permission_grants.workspace_id
      AND a.status = 'active'
      AND wm.membership_status = 'active'
      AND (a.starts_at IS NULL OR a.starts_at <= now())
      AND (a.expires_at IS NULL OR a.expires_at > now())
      AND g.status = 'active'
      AND g.access_level IN ('read_only','operating')
      AND (g.expires_at IS NULL OR g.expires_at > now())
      AND (s.effective_at IS NULL OR s.effective_at <= now())
      AND (s.expires_at IS NULL OR s.expires_at > now())
  )
);

-- No existing data rows are updated or deleted. Existing SELECT/UPDATE
-- policies and normal table privileges on elevated grants remain unchanged.
COMMIT;
