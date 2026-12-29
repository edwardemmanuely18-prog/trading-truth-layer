-- Product-wide founder-bootstrap catalog reconciliation v3.
-- Additive to application behavior: replaces only two RLS INSERT policy
-- predicates so they pin the exact current application catalog (22 pairs).
-- It does not modify bootstrap records, elevated grants, assignments or users.
-- Run first on claim-lifecycle-founder-bootstrap-acceptance-20261229.

BEGIN;

DO $founder_catalog_guard$
DECLARE
  v_founder_rls boolean;
  v_elevated_rls boolean;
  v_founder_policy text;
  v_elevated_policy text;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'FOUNDER_CATALOG_WRONG_DATABASE: expected neondb';
  END IF;
  IF to_regclass('public.workspace_founder_bootstraps_v2') IS NULL
     OR to_regclass('public.workspace_elevated_permission_grants') IS NULL THEN
    RAISE EXCEPTION 'FOUNDER_CATALOG_REQUIRED_TABLE_MISSING';
  END IF;

  SELECT relrowsecurity INTO v_founder_rls
  FROM pg_class WHERE oid='public.workspace_founder_bootstraps_v2'::regclass;
  SELECT relrowsecurity INTO v_elevated_rls
  FROM pg_class WHERE oid='public.workspace_elevated_permission_grants'::regclass;
  IF v_founder_rls IS DISTINCT FROM true OR v_elevated_rls IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'FOUNDER_CATALOG_RLS_NOT_ENABLED';
  END IF;

  SELECT with_check INTO v_founder_policy
  FROM pg_policies
  WHERE schemaname='public' AND tablename='workspace_founder_bootstraps_v2'
    AND policyname='ttl_phase1ab_founder_bootstrap_insert_v2' AND cmd='INSERT'
    AND roles @> ARRAY['ttl_app_runtime']::name[];
  SELECT with_check INTO v_elevated_policy
  FROM pg_policies
  WHERE schemaname='public' AND tablename='workspace_elevated_permission_grants'
    AND policyname='ttl_c28_workspace_elevated_permission_grants_i' AND cmd='INSERT'
    AND roles @> ARRAY['ttl_app_runtime']::name[];

  IF v_founder_policy IS NULL OR v_elevated_policy IS NULL THEN
    RAISE EXCEPTION 'FOUNDER_CATALOG_EXPECTED_INSERT_POLICY_MISSING';
  END IF;

  IF position('177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0' IN v_founder_policy)=0
     AND position('088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab' IN v_founder_policy)=0 THEN
    RAISE EXCEPTION 'FOUNDER_BOOTSTRAP_POLICY_HAS_UNRECOGNIZED_MANIFEST';
  END IF;
  IF position('177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0' IN v_elevated_policy)=0
     AND position('088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab' IN v_elevated_policy)=0 THEN
    RAISE EXCEPTION 'ELEVATED_GRANT_POLICY_HAS_UNRECOGNIZED_MANIFEST';
  END IF;
END
$founder_catalog_guard$;

DROP POLICY IF EXISTS ttl_phase1ab_founder_bootstrap_insert_v2
  ON public.workspace_founder_bootstraps_v2;

CREATE POLICY ttl_phase1ab_founder_bootstrap_insert_v2
ON public.workspace_founder_bootstraps_v2
FOR INSERT TO ttl_app_runtime
WITH CHECK (
  workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
  AND founder_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
  AND created_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
  AND permission_manifest_json = '[{"action":"administer","domain":"administration"},{"action":"approve","domain":"administration"},{"action":"export","domain":"administration"},{"action":"approve","domain":"claim_operations"},{"action":"export","domain":"claim_operations"},{"action":"lock","domain":"claim_operations"},{"action":"publish","domain":"claim_operations"},{"action":"export","domain":"dashboard"},{"action":"administer","domain":"evidence_acquisition"},{"action":"export","domain":"evidence_acquisition"},{"action":"administer","domain":"evidence_registry"},{"action":"export","domain":"evidence_registry"},{"action":"administer","domain":"iis"},{"action":"approve","domain":"iis"},{"action":"export","domain":"iis"},{"action":"administer","domain":"market_environment"},{"action":"export","domain":"market_environment"},{"action":"administer","domain":"public_trust_layer"},{"action":"approve","domain":"public_trust_layer"},{"action":"export","domain":"public_trust_layer"},{"action":"publish","domain":"public_trust_layer"},{"action":"export","domain":"trust_intelligence"}]'
  AND permission_manifest_sha256 = '088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab'
  AND EXISTS (
    SELECT 1
    FROM public.workspace_memberships wm
    JOIN public.workspace_member_access_assignments a
      ON a.membership_id=wm.id AND a.workspace_id=wm.workspace_id
    WHERE wm.id=workspace_founder_bootstraps_v2.membership_id
      AND wm.user_id=workspace_founder_bootstraps_v2.founder_user_id
      AND wm.workspace_id=workspace_founder_bootstraps_v2.workspace_id
      AND wm.membership_status='active'
      AND wm.role='owner'
      AND a.id=workspace_founder_bootstraps_v2.assignment_id
      AND a.assignment_version=workspace_founder_bootstraps_v2.assignment_version
      AND a.status='active'
      AND a.baseline_code='workspace_owner_v2'
      AND (a.starts_at IS NULL OR a.starts_at <= now())
      AND (a.expires_at IS NULL OR a.expires_at > now())
      AND (
        SELECT count(*)=9 AND count(DISTINCT g.domain_key)=9
        FROM public.workspace_domain_access_grants g
        JOIN public.workspace_access_scope_assignments s
          ON s.id=g.scope_assignment_id
         AND s.assignment_id=g.assignment_id
         AND s.workspace_id=g.workspace_id
         AND s.domain_key=g.domain_key
        WHERE g.assignment_id=a.id AND g.workspace_id=a.workspace_id
          AND g.status='active' AND g.access_level='operating'
          AND s.scope_kind='workspace'
          AND (g.expires_at IS NULL OR g.expires_at > now())
          AND (s.effective_at IS NULL OR s.effective_at <= now())
          AND (s.expires_at IS NULL OR s.expires_at > now())
      )
      AND (
        SELECT count(*)=9 AND count(DISTINCT s.domain_key)=9
        FROM public.workspace_access_scope_assignments s
        WHERE s.assignment_id=a.id AND s.workspace_id=a.workspace_id
          AND s.scope_kind='workspace'
          AND s.domain_key IN (
            'dashboard','evidence_acquisition','evidence_registry',
            'claim_operations','market_environment','trust_intelligence',
            'iis','public_trust_layer','administration'
          )
          AND (s.effective_at IS NULL OR s.effective_at <= now())
          AND (s.expires_at IS NULL OR s.expires_at > now())
      )
  )
);

DROP POLICY IF EXISTS ttl_c28_workspace_elevated_permission_grants_i
  ON public.workspace_elevated_permission_grants;

CREATE POLICY ttl_c28_workspace_elevated_permission_grants_i
ON public.workspace_elevated_permission_grants
FOR INSERT TO ttl_app_runtime
WITH CHECK (
  workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
  AND (
    (
      status='pending_approval'
      AND founder_bootstrap_id IS NULL
      AND requested_by_user_id IS NOT NULL
      AND granted_by_user_id IS NULL
      AND approved_by_user_id IS NULL
      AND decided_by_user_id IS NULL
      AND decided_at IS NULL
      AND effective_at IS NULL
      AND revoked_at IS NULL
      AND decision_reason IS NULL
      AND length(btrim(reason)) >= 10
    )
    OR
    (
      status='active'
      AND founder_bootstrap_id IS NOT NULL
      AND requested_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
      AND granted_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
      AND decided_by_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
      AND approved_by_user_id IS NULL
      AND decided_at IS NOT NULL AND decided_at <= now()
      AND effective_at IS NOT NULL AND effective_at <= now()
      AND expires_at IS NULL
      AND revoked_at IS NULL
      AND length(btrim(reason)) >= 10
      AND EXISTS (
        SELECT 1
        FROM public.workspace_founder_bootstraps_v2 b
        JOIN public.workspace_memberships wm
          ON wm.id=b.membership_id
         AND wm.workspace_id=b.workspace_id
         AND wm.user_id=b.founder_user_id
        JOIN public.workspace_member_access_assignments a
          ON a.id=b.assignment_id
         AND a.workspace_id=b.workspace_id
         AND a.membership_id=b.membership_id
        WHERE b.id=workspace_elevated_permission_grants.founder_bootstrap_id
          AND b.workspace_id=workspace_elevated_permission_grants.workspace_id
          AND b.assignment_id=workspace_elevated_permission_grants.assignment_id
          AND b.founder_user_id=NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND b.created_by_user_id=NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND b.permission_manifest_sha256='088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab'
          AND b.permission_manifest_json='[{"action":"administer","domain":"administration"},{"action":"approve","domain":"administration"},{"action":"export","domain":"administration"},{"action":"approve","domain":"claim_operations"},{"action":"export","domain":"claim_operations"},{"action":"lock","domain":"claim_operations"},{"action":"publish","domain":"claim_operations"},{"action":"export","domain":"dashboard"},{"action":"administer","domain":"evidence_acquisition"},{"action":"export","domain":"evidence_acquisition"},{"action":"administer","domain":"evidence_registry"},{"action":"export","domain":"evidence_registry"},{"action":"administer","domain":"iis"},{"action":"approve","domain":"iis"},{"action":"export","domain":"iis"},{"action":"administer","domain":"market_environment"},{"action":"export","domain":"market_environment"},{"action":"administer","domain":"public_trust_layer"},{"action":"approve","domain":"public_trust_layer"},{"action":"export","domain":"public_trust_layer"},{"action":"publish","domain":"public_trust_layer"},{"action":"export","domain":"trust_intelligence"}]'
          AND b.reason=workspace_elevated_permission_grants.reason
          AND wm.membership_status='active'
          AND wm.role='owner'
          AND a.status='active'
          AND a.assignment_version=b.assignment_version
          AND a.baseline_code='workspace_owner_v2'
          AND (a.starts_at IS NULL OR a.starts_at <= now())
          AND (a.expires_at IS NULL OR a.expires_at > now())
          AND workspace_elevated_permission_grants.decision_reason =
              ('founder_bootstrap_v1:' || b.bootstrap_key || ':one-time founder authority bootstrap')
          AND b.permission_manifest_json::jsonb @> jsonb_build_array(
            jsonb_build_object(
              'domain',workspace_elevated_permission_grants.domain_key,
              'action',workspace_elevated_permission_grants.action_key
            )
          )
      )
    )
  )
  AND EXISTS (
    SELECT 1
    FROM public.workspace_access_scope_assignments s
    WHERE s.id=workspace_elevated_permission_grants.scope_assignment_id
      AND s.assignment_id=workspace_elevated_permission_grants.assignment_id
      AND s.workspace_id=workspace_elevated_permission_grants.workspace_id
      AND s.domain_key=workspace_elevated_permission_grants.domain_key
      AND s.scope_kind='workspace'
      AND (s.effective_at IS NULL OR s.effective_at <= now())
      AND (s.expires_at IS NULL OR s.expires_at > now())
  )
);

COMMIT;
