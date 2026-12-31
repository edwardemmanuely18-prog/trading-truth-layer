-- Add canonical Workspace Owner V1/V2 Administration: Administer recognition
-- to the existing elevated-permission lifecycle state machine.
--
-- This changes only the SECURITY DEFINER trigger function body. It does not
-- modify RLS policies, table privileges, triggers, grant rows, workspace rows,
-- decision metadata, or the independent Workspace Administrator approval path.
BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

DO $owner_administer_apply_preflight$
DECLARE
  v_trigger_enabled boolean;
  v_rls_enabled boolean;
  v_old_function text;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_APPLY_WRONG_DATABASE: expected neondb';
  END IF;

  SELECT relrowsecurity INTO v_rls_enabled
  FROM pg_class
  WHERE oid='public.workspace_elevated_permission_grants'::regclass;
  IF v_rls_enabled IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_APPLY_RLS_NOT_ENABLED';
  END IF;

  SELECT t.tgenabled <> 'D', pg_get_functiondef(t.tgfoid)
    INTO v_trigger_enabled, v_old_function
  FROM pg_trigger t
  WHERE t.tgrelid='public.workspace_elevated_permission_grants'::regclass
    AND t.tgname='trg_ttl_elevated_permission_update_guard_v1'
    AND NOT t.tgisinternal;
  IF v_trigger_enabled IS DISTINCT FROM true OR v_old_function IS NULL THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_APPLY_EXISTING_STATE_MACHINE_TRIGGER_MISSING_OR_DISABLED';
  END IF;
END
$owner_administer_apply_preflight$;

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
  v_membership_administer_authorized boolean := false;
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

      SELECT EXISTS (
        -- Canonical Workspace Owner V1/V2 assignments receive Membership Administer:
        -- Administer from their immutable assignment marker. Membership.role is
        -- compatibility metadata, not an authorization source. Administration
        -- Operating alone and delegated administrator profiles are insufficient.
        SELECT 1
        FROM public.workspace_memberships owner_membership
        JOIN public.workspace_member_access_assignments owner_assignment
          ON owner_assignment.membership_id=owner_membership.id
         AND owner_assignment.workspace_id=owner_membership.workspace_id
        WHERE owner_assignment.id=v_actor_assignment_id
          AND owner_membership.id=v_actor_membership_id
          AND owner_membership.workspace_id=OLD.workspace_id
          AND owner_membership.user_id=v_actor_id
          AND owner_membership.membership_status='active'
          AND owner_assignment.status='active'
          AND owner_assignment.baseline_code IN ('workspace_owner_v1','workspace_owner_v2')
          AND owner_assignment.assignment_source IN ('manual','profile')
          AND (owner_assignment.starts_at IS NULL OR owner_assignment.starts_at <= now())
          AND (owner_assignment.expires_at IS NULL OR owner_assignment.expires_at > now())
          -- The canonical owner matrix must still resolve to exactly one
          -- workspace-wide Administration Operating level. Conflicting grants
          -- fail closed, matching build_effective_member_access().
          AND EXISTS (
            SELECT 1
            FROM public.workspace_domain_access_grants owner_admin_base
            JOIN public.workspace_access_scope_assignments owner_admin_scope
              ON owner_admin_scope.id=owner_admin_base.scope_assignment_id
             AND owner_admin_scope.assignment_id=owner_admin_base.assignment_id
             AND owner_admin_scope.workspace_id=owner_admin_base.workspace_id
             AND owner_admin_scope.domain_key=owner_admin_base.domain_key
            WHERE owner_admin_base.assignment_id=owner_assignment.id
              AND owner_admin_base.workspace_id=OLD.workspace_id
              AND owner_admin_base.domain_key='administration'
              AND owner_admin_base.status='active'
              AND (owner_admin_base.expires_at IS NULL OR owner_admin_base.expires_at > now())
              AND owner_admin_scope.scope_kind='workspace'
              AND owner_admin_scope.domain_key='administration'
              AND (owner_admin_scope.effective_at IS NULL OR owner_admin_scope.effective_at <= now())
              AND (owner_admin_scope.expires_at IS NULL OR owner_admin_scope.expires_at > now())
            GROUP BY owner_admin_base.assignment_id
            HAVING count(DISTINCT owner_admin_base.access_level)=1
               AND min(owner_admin_base.access_level)='operating'
          )
          -- Match the API resolver's fail-closed rule: any active, effective
          -- resource-scoped Administration grant suppresses workspace authority.
          AND NOT EXISTS (
            SELECT 1
            FROM public.workspace_domain_access_grants resource_admin_grant
            JOIN public.workspace_access_scope_assignments resource_admin_scope
              ON resource_admin_scope.id=resource_admin_grant.scope_assignment_id
             AND resource_admin_scope.assignment_id=resource_admin_grant.assignment_id
             AND resource_admin_scope.workspace_id=resource_admin_grant.workspace_id
             AND resource_admin_scope.domain_key=resource_admin_grant.domain_key
            WHERE resource_admin_grant.assignment_id=owner_assignment.id
              AND resource_admin_grant.workspace_id=OLD.workspace_id
              AND resource_admin_grant.domain_key='administration'
              AND resource_admin_grant.status='active'
              AND (resource_admin_grant.expires_at IS NULL OR resource_admin_grant.expires_at > now())
              AND resource_admin_scope.scope_kind <> 'workspace'
              AND (resource_admin_scope.effective_at IS NULL OR resource_admin_scope.effective_at <= now())
              AND (resource_admin_scope.expires_at IS NULL OR resource_admin_scope.expires_at > now())
          )
      ) INTO v_membership_administer_authorized;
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
       OR NOT (v_administer_authorized OR v_membership_administer_authorized) THEN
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
       OR NOT (v_administer_authorized OR v_membership_administer_authorized) THEN
      RAISE EXCEPTION 'ELEVATED_PERMISSION_REACTIVATION_REQUIRES_GOVERNED_MEMBERSHIP_LIFECYCLE'
        USING ERRCODE='42501';
    END IF;
    RETURN NEW;

  ELSIF OLD.status IN ('pending_approval','active','suspended') AND NEW.status='revoked' THEN
    IF v_assignment_status='revoked' OR v_membership_status='revoked' THEN
      -- Assignment/member retirement revokes all child grants in the same
      -- Membership V2 transaction. It does not overwrite the original decision.
      IF NOT (v_administer_authorized OR v_membership_administer_authorized)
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

COMMIT;

SELECT 'OWNER_ADMINISTER_GOVERNANCE_GUARD=APPLIED' AS result;
