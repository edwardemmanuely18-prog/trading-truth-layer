-- Elevated permission UPDATE state-machine guard v1.
-- Prevent ttl_app_runtime from promoting/rejecting/revoking grants by direct
-- UPDATE without the canonical decision authority and separation-of-duties checks.
-- Preserve legitimate Roles V2 decisions and Membership V2 lifecycle transitions.
-- Historical rows are not rewritten; this migration only adds a BEFORE UPDATE trigger.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

DO $elevated_update_guard_preflight$
DECLARE
  v_rls_enabled boolean;
  v_update_policy_count integer;
  v_decision_columns integer;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'ELEVATED_UPDATE_GUARD_WRONG_DATABASE: expected neondb';
  END IF;
  IF to_regclass('public.workspace_elevated_permission_grants') IS NULL
     OR to_regclass('public.workspace_member_access_assignments') IS NULL
     OR to_regclass('public.workspace_memberships') IS NULL
     OR to_regclass('public.workspace_access_scope_assignments') IS NULL
     OR to_regclass('public.workspace_domain_access_grants') IS NULL
     OR to_regclass('public.workspace_access_profile_versions') IS NULL
     OR to_regclass('public.workspace_access_profiles') IS NULL
     OR to_regclass('public.workspace_access_profile_domain_grants') IS NULL
     OR to_regclass('public.workspace_founder_bootstraps_v2') IS NULL THEN
    RAISE EXCEPTION 'ELEVATED_UPDATE_GUARD_REQUIRED_TABLE_MISSING';
  END IF;

  SELECT relrowsecurity INTO v_rls_enabled
  FROM pg_class
  WHERE oid = 'public.workspace_elevated_permission_grants'::regclass;
  IF v_rls_enabled IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'ELEVATED_UPDATE_GUARD_RLS_NOT_ENABLED';
  END IF;

  SELECT count(*) INTO v_update_policy_count
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='workspace_elevated_permission_grants'
    AND cmd='UPDATE'
    AND roles @> ARRAY['ttl_app_runtime']::name[];
  IF v_update_policy_count = 0 THEN
    RAISE EXCEPTION 'ELEVATED_UPDATE_GUARD_EXISTING_UPDATE_POLICY_MISSING';
  END IF;

  SELECT count(*) INTO v_decision_columns
  FROM information_schema.columns
  WHERE table_schema='public'
    AND table_name='workspace_elevated_permission_grants'
    AND column_name IN ('approved_by_user_id','granted_by_user_id','decided_by_user_id',
                        'decided_at','decision_reason','founder_bootstrap_id',
                        'revoked_at','revocation_reason');
  IF v_decision_columns <> 8 THEN
    RAISE EXCEPTION 'ELEVATED_UPDATE_GUARD_DECISION_COLUMNS_MISSING';
  END IF;
END
$elevated_update_guard_preflight$;

CREATE OR REPLACE FUNCTION public.ttl_guard_workspace_elevated_permission_update_v1()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $elevated_update_guard$
DECLARE
  v_actor_id integer;
  v_beneficiary_user_id integer;
  v_assignment_status text;
  v_membership_status text;
  v_beneficiary_assignment_starts_at timestamptz;
  v_beneficiary_assignment_expires_at timestamptz;
  v_actor_assignment_id bigint;
  v_actor_membership_id integer;
  v_actor_active_assignment_count integer;
  v_admin_profile_authorized boolean := false;
  v_administer_authorized boolean := false;
  v_access_row_count integer := 0;
  v_access_level_count integer := 0;
  v_access_level text;
BEGIN
  v_actor_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  IF v_actor_id IS NULL THEN
    RAISE EXCEPTION 'ELEVATED_PERMISSION_UPDATE_ACTOR_REQUIRED'
      USING ERRCODE='42501';
  END IF;

  -- Grant identity, beneficiary, request content and expiry are immutable.
  IF NEW.id IS DISTINCT FROM OLD.id
     OR NEW.grant_key IS DISTINCT FROM OLD.grant_key
     OR NEW.assignment_id IS DISTINCT FROM OLD.assignment_id
     OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
     OR NEW.domain_key IS DISTINCT FROM OLD.domain_key
     OR NEW.action_key IS DISTINCT FROM OLD.action_key
     OR NEW.scope_assignment_id IS DISTINCT FROM OLD.scope_assignment_id
     OR NEW.founder_bootstrap_id IS DISTINCT FROM OLD.founder_bootstrap_id
     OR NEW.requested_by_user_id IS DISTINCT FROM OLD.requested_by_user_id
     OR NEW.reason IS DISTINCT FROM OLD.reason
     OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
    RAISE EXCEPTION 'ELEVATED_PERMISSION_GRANT_IDENTITY_IMMUTABLE'
      USING ERRCODE='42501';
  END IF;

  SELECT a.status, wm.membership_status, wm.user_id, a.starts_at, a.expires_at
    INTO v_assignment_status, v_membership_status, v_beneficiary_user_id,
         v_beneficiary_assignment_starts_at, v_beneficiary_assignment_expires_at
  FROM public.workspace_member_access_assignments a
  JOIN public.workspace_memberships wm
    ON wm.id=a.membership_id AND wm.workspace_id=a.workspace_id
  WHERE a.id=OLD.assignment_id
    AND a.workspace_id=OLD.workspace_id;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'ELEVATED_PERMISSION_UPDATE_MEMBER_SCOPE_MISSING'
      USING ERRCODE='42501';
  END IF;

  -- Resolve exactly one current actor assignment, matching the V2 fail-closed
  -- behavior for ambiguous active assignments.
  SELECT count(*), min(a.id), min(wm.id)
    INTO v_actor_active_assignment_count, v_actor_assignment_id, v_actor_membership_id
  FROM public.workspace_memberships wm
  JOIN public.workspace_member_access_assignments a
    ON a.membership_id=wm.id AND a.workspace_id=wm.workspace_id
  WHERE wm.workspace_id=OLD.workspace_id
    AND wm.user_id=v_actor_id
    AND wm.membership_status='active'
    AND a.workspace_id=OLD.workspace_id
    AND a.status='active'
    AND (a.starts_at IS NULL OR a.starts_at <= now())
    AND (a.expires_at IS NULL OR a.expires_at > now());

  -- Evaluate the actor's currently effective workspace-wide Administration
  -- base access. Conflicting levels fail closed, exactly as the API helper does.
  IF v_actor_active_assignment_count = 1 THEN
    SELECT count(*), count(DISTINCT dg.access_level), min(dg.access_level)
      INTO v_access_row_count, v_access_level_count, v_access_level
    FROM public.workspace_domain_access_grants dg
    JOIN public.workspace_access_scope_assignments s
      ON s.id=dg.scope_assignment_id
     AND s.assignment_id=dg.assignment_id
     AND s.workspace_id=dg.workspace_id
     AND s.domain_key=dg.domain_key
    WHERE dg.assignment_id=v_actor_assignment_id
      AND dg.workspace_id=OLD.workspace_id
      AND dg.domain_key='administration'
      AND dg.status='active'
      AND (dg.expires_at IS NULL OR dg.expires_at > now())
      AND s.scope_kind='workspace'
      AND s.domain_key='administration'
      AND (s.effective_at IS NULL OR s.effective_at <= now())
      AND (s.expires_at IS NULL OR s.expires_at > now());

    IF v_access_row_count > 0
       AND v_access_level_count = 1
       AND v_access_level = 'operating' THEN
      -- The decision endpoint is deliberately narrower than ordinary role
      -- administration: only the published canonical Workspace Administrator
      -- system profile, with workspace-wide Administration Operating, can
      -- approve or reject another member's request.
      SELECT EXISTS (
        SELECT 1
        FROM public.workspace_memberships wm
        JOIN public.workspace_member_access_assignments a
          ON a.membership_id=wm.id AND a.workspace_id=wm.workspace_id
        JOIN public.workspace_access_profile_versions pv
          ON pv.id=a.profile_version_id
        JOIN public.workspace_access_profiles p
          ON p.id=pv.profile_id
        JOIN public.workspace_access_profile_domain_grants pg
          ON pg.profile_version_id=pv.id
         AND pg.domain_key='administration'
         AND pg.access_level='operating'
        WHERE a.id=v_actor_assignment_id
          AND wm.workspace_id=OLD.workspace_id
          AND wm.user_id=v_actor_id
          AND wm.membership_status='active'
          AND a.status='active'
          AND (a.starts_at IS NULL OR a.starts_at <= now())
          AND (a.expires_at IS NULL OR a.expires_at > now())
          AND p.profile_type='system'
          AND p.profile_code='workspace_administrator'
          AND p.workspace_id IS NULL
          AND p.status='active'
          AND pv.status IN ('published','retired')
      ) INTO v_admin_profile_authorized;

      -- Generic Administration role administration/revocation requires an
      -- independently effective administration/administer grant in the same
      -- workspace, plus the same Operating base access.
      SELECT EXISTS (
        SELECT 1
        FROM public.workspace_elevated_permission_grants eg
        JOIN public.workspace_access_scope_assignments es
          ON es.id=eg.scope_assignment_id
         AND es.assignment_id=eg.assignment_id
         AND es.workspace_id=eg.workspace_id
         AND es.domain_key=eg.domain_key
        WHERE eg.assignment_id=v_actor_assignment_id
          AND eg.workspace_id=OLD.workspace_id
          AND eg.domain_key='administration'
          AND eg.action_key='administer'
          AND eg.status='active'
          AND (eg.effective_at IS NULL OR eg.effective_at <= now())
          AND (eg.expires_at IS NULL OR eg.expires_at > now())
          AND es.scope_kind='workspace'
          AND (es.effective_at IS NULL OR es.effective_at <= now())
          AND (es.expires_at IS NULL OR es.expires_at > now())
          AND (
            (
              eg.founder_bootstrap_id IS NULL
              AND eg.requested_by_user_id IS NOT NULL
              AND eg.approved_by_user_id IS NOT NULL
              AND eg.approved_by_user_id <> eg.requested_by_user_id
              AND eg.granted_by_user_id=eg.approved_by_user_id
              AND eg.decided_by_user_id=eg.approved_by_user_id
              AND eg.decided_at IS NOT NULL
              AND length(btrim(COALESCE(eg.decision_reason,''))) >= 10
            )
            OR
            (
              eg.founder_bootstrap_id IS NOT NULL
              AND EXISTS (
                SELECT 1
                FROM public.workspace_founder_bootstraps_v2 b
                JOIN public.workspace_memberships bm
                  ON bm.id=b.membership_id AND bm.workspace_id=b.workspace_id
                JOIN public.workspace_member_access_assignments ba
                  ON ba.id=b.assignment_id AND ba.workspace_id=b.workspace_id
                 AND ba.membership_id=b.membership_id
                WHERE b.id=eg.founder_bootstrap_id
                  AND b.workspace_id=eg.workspace_id
                  AND b.membership_id=v_actor_membership_id
                  AND b.founder_user_id=v_actor_id
                  AND b.created_by_user_id=v_actor_id
                  AND b.assignment_id=v_actor_assignment_id
                  AND b.assignment_version=ba.assignment_version
                  AND bm.membership_status='active'
                  AND bm.role='owner'
                  AND ba.status='active'
                  AND ba.baseline_code='workspace_owner_v2'
                  AND b.reason=eg.reason
                  AND eg.requested_by_user_id=v_actor_id
                  AND eg.granted_by_user_id=v_actor_id
                  AND eg.decided_by_user_id=v_actor_id
                  AND eg.approved_by_user_id IS NULL
                  AND eg.decided_at IS NOT NULL
                  AND eg.decision_reason = 'founder_bootstrap_v1:' || b.bootstrap_key || ':one-time founder authority bootstrap'
                  AND b.permission_manifest_json::jsonb @>
                      jsonb_build_array(jsonb_build_object('domain','administration','action','administer'))
              )
            )
          )
      ) INTO v_administer_authorized;
    END IF;
  END IF;

  -- Only explicit, enumerated state transitions are permitted. All non-transition
  -- updates fail closed, preventing direct decision metadata spoofing.
  IF OLD.status='pending_approval' AND NEW.status='active' THEN
    IF NOT v_admin_profile_authorized
       OR v_assignment_status <> 'active'
       OR v_membership_status <> 'active'
       OR (v_beneficiary_assignment_starts_at IS NOT NULL AND v_beneficiary_assignment_starts_at > now())
       OR (v_beneficiary_assignment_expires_at IS NOT NULL AND v_beneficiary_assignment_expires_at <= now())
       OR v_actor_id=OLD.requested_by_user_id
       OR v_actor_id=v_beneficiary_user_id
       OR NEW.approved_by_user_id IS DISTINCT FROM v_actor_id
       OR NEW.granted_by_user_id IS DISTINCT FROM v_actor_id
       OR NEW.decided_by_user_id IS DISTINCT FROM v_actor_id
       OR NEW.decided_at IS NULL OR NEW.decided_at > now()
       OR NEW.effective_at IS NULL OR NEW.effective_at > now()
       OR length(btrim(COALESCE(NEW.decision_reason,''))) < 10
       OR NEW.revoked_at IS NOT NULL
       OR NEW.revocation_reason IS NOT NULL
       OR NEW.expires_at IS NOT NULL AND NEW.expires_at <= now()
       OR NOT EXISTS (
         SELECT 1
         FROM public.workspace_domain_access_grants bg
         JOIN public.workspace_access_scope_assignments bs
           ON bs.id=bg.scope_assignment_id
          AND bs.assignment_id=bg.assignment_id
          AND bs.workspace_id=bg.workspace_id
          AND bs.domain_key=bg.domain_key
         WHERE bg.assignment_id=OLD.assignment_id
           AND bg.workspace_id=OLD.workspace_id
           AND bg.domain_key=OLD.domain_key
           AND bg.scope_assignment_id=OLD.scope_assignment_id
           AND bg.status='active'
           AND bg.access_level IN ('read_only','operating')
           AND (bg.expires_at IS NULL OR bg.expires_at > now())
           AND (bs.effective_at IS NULL OR bs.effective_at <= now())
           AND (bs.expires_at IS NULL OR bs.expires_at > now())
       ) THEN
      RAISE EXCEPTION 'ELEVATED_PERMISSION_APPROVAL_NOT_AUTHORIZED_OR_NOT_INDEPENDENT'
        USING ERRCODE='42501';
    END IF;
    RETURN NEW;

  ELSIF OLD.status='pending_approval' AND NEW.status='rejected' THEN
    IF NOT v_admin_profile_authorized
       OR v_assignment_status <> 'active'
       OR v_membership_status <> 'active'
       OR (v_beneficiary_assignment_starts_at IS NOT NULL AND v_beneficiary_assignment_starts_at > now())
       OR (v_beneficiary_assignment_expires_at IS NOT NULL AND v_beneficiary_assignment_expires_at <= now())
       OR v_actor_id=OLD.requested_by_user_id
       OR v_actor_id=v_beneficiary_user_id
       OR NEW.approved_by_user_id IS NOT NULL
       OR NEW.granted_by_user_id IS NOT NULL
       OR NEW.effective_at IS NOT NULL
       OR NEW.decided_by_user_id IS DISTINCT FROM v_actor_id
       OR NEW.decided_at IS NULL OR NEW.decided_at > now()
       OR length(btrim(COALESCE(NEW.decision_reason,''))) < 10
       OR NEW.revoked_at IS DISTINCT FROM OLD.revoked_at
       OR NEW.revocation_reason IS DISTINCT FROM OLD.revocation_reason
       OR NEW.effective_at IS DISTINCT FROM OLD.effective_at THEN
      RAISE EXCEPTION 'ELEVATED_PERMISSION_REJECTION_NOT_AUTHORIZED_OR_NOT_INDEPENDENT'
        USING ERRCODE='42501';
    END IF;
    RETURN NEW;

  ELSIF OLD.status='active' AND NEW.status='suspended' THEN
    IF v_assignment_status <> 'suspended'
       OR v_membership_status <> 'suspended'
       OR NEW.approved_by_user_id IS DISTINCT FROM OLD.approved_by_user_id
       OR NEW.granted_by_user_id IS DISTINCT FROM OLD.granted_by_user_id
       OR NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
       OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
       OR NEW.decision_reason IS DISTINCT FROM OLD.decision_reason
       OR NEW.effective_at IS DISTINCT FROM OLD.effective_at
       OR NEW.revoked_at IS DISTINCT FROM OLD.revoked_at
       OR NEW.revocation_reason IS DISTINCT FROM OLD.revocation_reason
       OR NOT v_administer_authorized THEN
      RAISE EXCEPTION 'ELEVATED_PERMISSION_SUSPENSION_REQUIRES_GOVERNED_MEMBERSHIP_LIFECYCLE'
        USING ERRCODE='42501';
    END IF;
    RETURN NEW;

  ELSIF OLD.status='suspended' AND NEW.status IN ('active','pending_approval') THEN
    IF v_assignment_status <> 'active'
       OR v_membership_status <> 'active'
       OR NEW.approved_by_user_id IS DISTINCT FROM OLD.approved_by_user_id
       OR NEW.granted_by_user_id IS DISTINCT FROM OLD.granted_by_user_id
       OR NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
       OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
       OR NEW.decision_reason IS DISTINCT FROM OLD.decision_reason
       OR NEW.effective_at IS DISTINCT FROM OLD.effective_at
       OR NEW.revoked_at IS DISTINCT FROM OLD.revoked_at
       OR NEW.revocation_reason IS DISTINCT FROM OLD.revocation_reason
       OR (
            ((OLD.founder_bootstrap_id IS NOT NULL
               OR (OLD.approved_by_user_id IS NOT NULL AND OLD.granted_by_user_id IS NOT NULL))
             AND NEW.status <> 'active')
            OR
            ((OLD.founder_bootstrap_id IS NULL
              AND (OLD.approved_by_user_id IS NULL OR OLD.granted_by_user_id IS NULL))
             AND NEW.status <> 'pending_approval')
          )
       OR NOT v_administer_authorized THEN
      RAISE EXCEPTION 'ELEVATED_PERMISSION_REACTIVATION_REQUIRES_GOVERNED_MEMBERSHIP_LIFECYCLE'
        USING ERRCODE='42501';
    END IF;
    RETURN NEW;

  ELSIF OLD.status IN ('pending_approval','active','suspended') AND NEW.status='revoked' THEN
    IF v_assignment_status='revoked' OR v_membership_status='revoked' THEN
      -- Assignment/member retirement revokes all child grants in the same
      -- Membership V2 transaction. It does not overwrite the original decision.
      IF NOT v_administer_authorized
         OR NEW.revoked_at IS NULL OR NEW.revoked_at > now()
         OR length(btrim(COALESCE(NEW.revocation_reason,''))) < 10
         OR NEW.approved_by_user_id IS DISTINCT FROM OLD.approved_by_user_id
         OR NEW.granted_by_user_id IS DISTINCT FROM OLD.granted_by_user_id
         OR NEW.decided_by_user_id IS DISTINCT FROM OLD.decided_by_user_id
         OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
         OR NEW.decision_reason IS DISTINCT FROM OLD.decision_reason
         OR NEW.effective_at IS DISTINCT FROM OLD.effective_at THEN
        RAISE EXCEPTION 'ELEVATED_PERMISSION_RETIREMENT_MUST_PRESERVE_DECISION_HISTORY'
          USING ERRCODE='42501';
      END IF;
      RETURN NEW;
    END IF;

    -- Standalone revocation is the Roles V2 revoke endpoint and requires the
    -- actor's effective Administration Operating + Administer permission.
    IF OLD.status <> 'active'
       OR NOT v_administer_authorized
       OR NEW.revoked_at IS NULL OR NEW.revoked_at > now()
       OR length(btrim(COALESCE(NEW.revocation_reason,''))) < 10
       OR NEW.approved_by_user_id IS DISTINCT FROM OLD.approved_by_user_id
       OR NEW.granted_by_user_id IS DISTINCT FROM OLD.granted_by_user_id
       OR NEW.effective_at IS DISTINCT FROM OLD.effective_at
       OR NEW.decided_by_user_id IS DISTINCT FROM v_actor_id
       OR NEW.decided_at IS NULL OR NEW.decided_at > now()
       OR length(btrim(COALESCE(NEW.decision_reason,''))) < 10 THEN
      RAISE EXCEPTION 'ELEVATED_PERMISSION_REVOCATION_NOT_AUTHORIZED'
        USING ERRCODE='42501';
    END IF;
    RETURN NEW;
  END IF;

  RAISE EXCEPTION 'ELEVATED_PERMISSION_STATUS_TRANSITION_NOT_SUPPORTED: % -> %',
    OLD.status, NEW.status
    USING ERRCODE='42501';
END
$elevated_update_guard$;

REVOKE ALL ON FUNCTION public.ttl_guard_workspace_elevated_permission_update_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_guard_workspace_elevated_permission_update_v1() FROM ttl_app_runtime;

-- Restrict the shared runtime role to decision/lifecycle columns only. Immutable
-- request identity, assignment, scope and provenance are not directly writable.
REVOKE UPDATE ON TABLE public.workspace_elevated_permission_grants FROM PUBLIC;
REVOKE UPDATE ON TABLE public.workspace_elevated_permission_grants FROM ttl_app_runtime;
GRANT UPDATE (
  status,
  approved_by_user_id,
  granted_by_user_id,
  decided_by_user_id,
  decided_at,
  decision_reason,
  effective_at,
  revoked_at,
  revocation_reason
) ON TABLE public.workspace_elevated_permission_grants TO ttl_app_runtime;

DROP TRIGGER IF EXISTS trg_ttl_elevated_permission_update_guard_v1
  ON public.workspace_elevated_permission_grants;
CREATE TRIGGER trg_ttl_elevated_permission_update_guard_v1
BEFORE UPDATE ON public.workspace_elevated_permission_grants
FOR EACH ROW
EXECUTE FUNCTION public.ttl_guard_workspace_elevated_permission_update_v1();

COMMIT;
