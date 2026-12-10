-- TTL Batch 2.4.4 | B2B2A | Shared billing-account workspace provisioning
-- Version: 1.0.1 — recreated acceptance branch guard only; logic otherwise unchanged.
-- Apply ONLY to branch br-silent-frog-al7t2dse, database ttl244_acceptance, as neondb_owner.
-- Adds a controlled SECURITY DEFINER workspace helper and a transaction-private
-- trigger context. A standalone workspace account is promoted in-place to an
-- organization account only when the current validated quota permits another
-- workspace. It does not create quota definitions, plan values, grants,
-- snapshots, subscriptions, publish catalogue rows, or enable feature flags.
-- The application route/service ships in the same controlled B2B2 source package.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
SET LOCAL search_path TO pg_catalog, public;

DO $b2b2a_guard$
DECLARE
  v_role record;
BEGIN
  IF current_database() <> 'ttl244_acceptance' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'B2B2A requires isolated database ttl244_acceptance and executing role neondb_owner';
  END IF;

  IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-silent-frog-al7t2dse' THEN
    RAISE EXCEPTION 'B2B2A requires recreated acceptance branch br-silent-frog-al7t2dse; found %',
      current_setting('neon.branch_id', true);
  END IF;

  SELECT rolcanlogin, rolsuper, rolbypassrls, rolinherit
    INTO v_role
  FROM pg_roles
  WHERE rolname = 'ttl_app_runtime';
  IF NOT FOUND OR NOT v_role.rolcanlogin OR v_role.rolsuper
     OR v_role.rolbypassrls OR v_role.rolinherit THEN
    RAISE EXCEPTION 'ttl_app_runtime role posture is missing or unsafe';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname = 'neondb_owner' AND rolcanlogin AND NOT rolsuper AND rolbypassrls
  ) THEN
    RAISE EXCEPTION 'neondb_owner must remain the controlled BYPASSRLS owner for SECURITY DEFINER objects';
  END IF;

  IF to_regclass('public.workspaces') IS NULL
     OR to_regclass('public.workspace_memberships') IS NULL
     OR to_regclass('public.users') IS NULL
     OR to_regclass('public.ttl_billing_accounts_v2') IS NULL
     OR to_regclass('public.ttl_billing_account_workspaces_v2') IS NULL
     OR to_regclass('public.ttl_billing_audit_events_v2') IS NULL
     OR to_regclass('public.ttl_usage_reservations_v2') IS NULL
     OR to_regclass('public.ttl_entitlement_definitions_v2') IS NULL
     OR to_regclass('public.ttl_entitlement_grants_v2') IS NULL
     OR to_regclass('public.ttl_entitlement_resource_mappings_v2') IS NULL
     OR to_regclass('public.workspace_member_access_assignments') IS NULL
     OR to_regclass('public.workspace_domain_access_grants') IS NULL
     OR to_regclass('public.workspace_access_scope_assignments') IS NULL
     OR to_regclass('public.workspace_elevated_permission_grants') IS NULL
     OR to_regclass('public.workspace_founder_bootstraps_v2') IS NULL THEN
    RAISE EXCEPTION 'One or more required workspace, billing, reservation, or Authorization V2 tables are missing';
  END IF;

  IF to_regprocedure('public.ttl_create_workspace_with_owner(text,integer)') IS NULL
     OR to_regprocedure('public.ttl_billing_v2_create_workspace_account()') IS NULL
     OR to_regprocedure('public.ttl_entitlements_v22_count_account_workspaces()') IS NULL
     OR to_regprocedure('public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid)') IS NULL THEN
    RAISE EXCEPTION 'Required existing workspace or account-quota helper functions are missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid = 'public.workspaces'::regclass
      AND tgname = 'trg_ttl_billing_v2_workspace_account'
      AND NOT tgisinternal
      AND tgfoid = to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
  ) THEN
    RAISE EXCEPTION 'Expected workspace billing-account trigger is missing or has drifted';
  END IF;

  IF position('workspace_insert_trigger' IN pg_get_functiondef(
       to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
     )) = 0 THEN
    RAISE EXCEPTION 'Existing billing-account trigger definition does not match the reviewed Batch 2.0 baseline';
  END IF;

  IF position('workspace owner context mismatch' IN pg_get_functiondef(
       to_regprocedure('public.ttl_create_workspace_with_owner(text,integer)')
     )) = 0 THEN
    RAISE EXCEPTION 'Existing actor-bound workspace/owner helper does not match the reviewed baseline';
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'workspace_elevated_permission_grants'
      AND column_name IN ('founder_bootstrap_id','decision_reason','approved_by_user_id','granted_by_user_id','decided_by_user_id','decided_at','effective_at','expires_at','revoked_at')
    GROUP BY table_name
    HAVING count(*) <> 9
  ) OR (
    SELECT count(*) FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'workspace_elevated_permission_grants'
      AND column_name IN ('founder_bootstrap_id','decision_reason','approved_by_user_id','granted_by_user_id','decided_by_user_id','decided_at','effective_at','expires_at','revoked_at')
  ) <> 9 THEN
    RAISE EXCEPTION 'Authorization V2 elevated-permission provenance columns are incomplete';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='users'
      AND column_name='email_verified' AND data_type='boolean'
  ) THEN
    RAISE EXCEPTION 'users.email_verified is missing or has an incompatible type';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE schemaname='public'
      AND indexname='uq_ttl_one_active_billing_account_per_workspace_v2'
  ) THEN
    RAISE EXCEPTION 'Unique active billing-account mapping index is missing';
  END IF;

  IF to_regclass('public.ttl_workspace_billing_context_v2') IS NOT NULL
     OR to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)') IS NOT NULL THEN
    RAISE EXCEPTION 'B2B2A objects already exist; do not rerun this installer without a reconciliation review';
  END IF;
END
$b2b2a_guard$;

-- Private, transaction-bound context. Runtime receives no privileges or RLS
-- policy on this table. Only the SECURITY DEFINER helper/trigger (owned by
-- neondb_owner, which is BYPASSRLS) can create, inspect, and consume a row.
CREATE TABLE public.ttl_workspace_billing_context_v2 (
  backend_pid integer NOT NULL,
  transaction_id xid8 NOT NULL,
  source_workspace_id integer NOT NULL
    REFERENCES public.workspaces(id) ON DELETE RESTRICT,
  billing_account_id uuid NOT NULL
    REFERENCES public.ttl_billing_accounts_v2(billing_account_id) ON DELETE RESTRICT,
  actor_user_id integer NOT NULL
    REFERENCES public.users(id) ON DELETE RESTRICT,
  reservation_id uuid NOT NULL UNIQUE
    REFERENCES public.ttl_usage_reservations_v2(usage_reservation_id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (backend_pid, transaction_id)
);
ALTER TABLE public.ttl_workspace_billing_context_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_workspace_billing_context_v2 FORCE ROW LEVEL SECURITY;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_workspace_billing_context_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_workspace_billing_context_v2 FROM ttl_app_runtime;

COMMENT ON TABLE public.ttl_workspace_billing_context_v2 IS
  'Private one-transaction handoff from the validated shared-account workspace helper to the workspace billing trigger. No runtime table privileges.';

-- Replace the existing trigger implementation while preserving the original
-- standalone-workspace behavior semantically in its no-context branch.
CREATE OR REPLACE FUNCTION public.ttl_billing_v2_create_workspace_account()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
AS $ttl_workspace_account_trigger$
DECLARE
  v_context public.ttl_workspace_billing_context_v2%ROWTYPE;
  v_billing_account_id uuid;
  v_account_type text;
  v_account_status text;
  v_mapping_count integer;
  v_reservation public.ttl_usage_reservations_v2%ROWTYPE;
BEGIN
  -- A context row can only be written by the controlled helper. Its composite
  -- backend/xact key prevents a caller-supplied GUC from impersonating it.
  SELECT * INTO v_context
  FROM public.ttl_workspace_billing_context_v2 c
  WHERE c.backend_pid = pg_backend_pid()
    AND c.transaction_id = pg_current_xact_id()
  FOR UPDATE;

  IF FOUND THEN
    IF NULLIF(current_setting('ttl.user_id', true), '')::integer IS DISTINCT FROM v_context.actor_user_id
       OR NULLIF(current_setting('ttl.workspace_id', true), '')::integer IS DISTINCT FROM v_context.source_workspace_id THEN
      RAISE EXCEPTION 'shared-account workspace source context mismatch' USING ERRCODE='42501';
    END IF;

    IF NOT EXISTS (
      SELECT 1 FROM public.workspace_memberships wm
      WHERE wm.workspace_id = v_context.source_workspace_id
        AND wm.user_id = v_context.actor_user_id
        AND wm.membership_status = 'active'
    ) THEN
      RAISE EXCEPTION 'active source workspace membership is required' USING ERRCODE='42501';
    END IF;

    SELECT count(*)::integer INTO v_mapping_count
    FROM public.ttl_billing_account_workspaces_v2 m
    WHERE m.workspace_id = v_context.source_workspace_id
      AND m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now());
    IF v_mapping_count <> 1 THEN
      RAISE EXCEPTION 'exactly one effective source billing-account mapping is required' USING ERRCODE='42501';
    END IF;

    SELECT m.billing_account_id, a.account_type, a.account_status
      INTO v_billing_account_id, v_account_type, v_account_status
    FROM public.ttl_billing_account_workspaces_v2 m
    JOIN public.ttl_billing_accounts_v2 a
      ON a.billing_account_id = m.billing_account_id
    WHERE m.workspace_id = v_context.source_workspace_id
      AND m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
    FOR SHARE OF m, a;

    IF v_billing_account_id IS DISTINCT FROM v_context.billing_account_id
       OR v_account_status <> 'active'
       OR v_account_type NOT IN ('organization', 'contract') THEN
      RAISE EXCEPTION 'source workspace is not mapped to an active organization or contract billing account' USING ERRCODE='42501';
    END IF;

    IF EXISTS (
      SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
      WHERE m.workspace_id = NEW.id
        AND m.mapping_status = 'active'
        AND m.effective_from <= now()
        AND (m.effective_until IS NULL OR m.effective_until > now())
    ) THEN
      RAISE EXCEPTION 'new workspace already has an active billing-account mapping';
    END IF;

    SELECT * INTO v_reservation
    FROM public.ttl_usage_reservations_v2 r
    WHERE r.usage_reservation_id = v_context.reservation_id
      AND r.workspace_id = v_context.source_workspace_id
    FOR UPDATE;

    IF NOT FOUND
       OR v_reservation.quota_key <> 'quota.workspaces'
       OR v_reservation.operation_key <> 'workspace.create_under_billing_account'
       OR v_reservation.operation_reference IS DISTINCT FROM btrim(COALESCE(NEW.name, ''))
       OR v_reservation.billing_account_id IS DISTINCT FROM v_context.billing_account_id
       OR v_reservation.reservation_status <> 'reserved'
       OR v_reservation.expires_at <= now()
       OR v_reservation.requested_quantity <> 1
       OR v_reservation.committed_quantity <> 0
       OR v_reservation.reservation_metadata->>'actor_user_id' IS DISTINCT FROM v_context.actor_user_id::text
       OR v_reservation.reservation_metadata->>'billing_account_id' IS DISTINCT FROM v_context.billing_account_id::text
       OR v_reservation.reservation_metadata->>'reservation_version' IS DISTINCT FROM 'ttl-usage-v2.2' THEN
      RAISE EXCEPTION 'active matching quota.workspaces reservation is required for billing-account association' USING ERRCODE='42501';
    END IF;

    INSERT INTO public.ttl_billing_account_workspaces_v2 (
      billing_account_id, workspace_id, mapping_status, effective_from
    ) VALUES (
      v_context.billing_account_id, NEW.id, 'active', now()
    );

    INSERT INTO public.ttl_billing_audit_events_v2 (
      billing_account_id, workspace_id, actor_user_id, event_key, event_source, event_details
    ) VALUES (
      v_context.billing_account_id, NEW.id, v_context.actor_user_id,
      'workspace_billing_account_associated', 'system',
      jsonb_build_object(
        'provisioning_source', 'workspace_scoped_shared_account_helper',
        'source_workspace_id', v_context.source_workspace_id,
        'account_type', v_account_type,
        'reservation_id', v_context.reservation_id::text
      )
    );

    DELETE FROM public.ttl_workspace_billing_context_v2
    WHERE backend_pid = v_context.backend_pid
      AND transaction_id = v_context.transaction_id;

    RETURN NEW;
  END IF;

  -- Original Batch 2.0 standalone path: idempotent for a retried caller
  -- transaction and unchanged for initial self-service workspace creation.
  SELECT m.billing_account_id INTO v_billing_account_id
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id = NEW.id
    AND m.mapping_status = 'active'
    AND m.effective_from <= now()
    AND (m.effective_until IS NULL OR m.effective_until > now())
  ORDER BY m.effective_from DESC
  LIMIT 1;

  IF v_billing_account_id IS NOT NULL THEN
    RETURN NEW;
  END IF;

  INSERT INTO public.ttl_billing_accounts_v2 (account_type, account_label, account_status)
  VALUES ('workspace', COALESCE(NULLIF(btrim(NEW.name), ''), 'Workspace ' || NEW.id::text), 'active')
  RETURNING billing_account_id INTO v_billing_account_id;

  INSERT INTO public.ttl_billing_account_workspaces_v2 (
    billing_account_id, workspace_id, mapping_status, effective_from
  ) VALUES (v_billing_account_id, NEW.id, 'active', now());

  INSERT INTO public.ttl_billing_audit_events_v2 (
    billing_account_id, workspace_id, actor_user_id, event_key, event_source, event_details
  ) VALUES (
    v_billing_account_id, NEW.id, NULL, 'workspace_billing_account_created', 'system',
    jsonb_build_object('provisioning_source', 'workspace_insert_trigger', 'account_type', 'workspace')
  );

  RETURN NEW;
END
$ttl_workspace_account_trigger$;
ALTER FUNCTION public.ttl_billing_v2_create_workspace_account() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_billing_v2_create_workspace_account() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_billing_v2_create_workspace_account() FROM ttl_app_runtime;

-- Additional workspace creation is actor- and source-workspace-bound. It
-- reuses the existing owner/membership helper, which fires the modified
-- trigger. It stores the created workspace ID in the reservation metadata so
-- a retry with the same Idempotency-Key resolves to the same workspace.
CREATE FUNCTION public.ttl_create_workspace_with_owner_in_billing_account(
  p_workspace_name text,
  p_user_id integer,
  p_reservation_id uuid
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $ttl_shared_account_workspace_create$
DECLARE
  v_user_id integer;
  v_source_workspace_id integer;
  v_workspace_name text;
  v_membership_id integer;
  v_assignment_id bigint;
  v_assignment_count integer;
  v_admin_level_count integer;
  v_admin_level text;
  v_has_administer boolean;
  v_billing_account_id uuid;
  v_locked_billing_account_id uuid;
  v_account_type text;
  v_account_status text;
  v_mapping_count integer;
  v_reservation public.ttl_usage_reservations_v2%ROWTYPE;
  v_created_workspace_id integer;
  v_lock_key text;
  v_quota_grant_count integer;
  v_quota_value numeric;
  v_quota_value_type text;
  v_quota_window text;
  v_quota_entitlement_type text;
  v_quota_enforcement_class text;
  v_quota_lifecycle_status text;
  v_quota_source_reference text;
  v_quota_billing_account_id uuid;
  v_used_count numeric;
  v_other_reserved numeric;
BEGIN
  v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  v_source_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  IF p_user_id IS NULL OR v_user_id IS DISTINCT FROM p_user_id
     OR v_source_workspace_id IS NULL THEN
    RAISE EXCEPTION 'verified source workspace and actor context are required' USING ERRCODE='42501';
  END IF;

  v_workspace_name := btrim(COALESCE(p_workspace_name, ''));
  IF char_length(v_workspace_name) < 3 OR char_length(v_workspace_name) > 200 THEN
    RAISE EXCEPTION 'workspace name length invalid' USING ERRCODE='22023';
  END IF;
  IF p_reservation_id IS NULL THEN
    RAISE EXCEPTION 'workspace quota reservation is required' USING ERRCODE='42501';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM public.users u
    WHERE u.id = v_user_id AND u.email_verified IS TRUE
  ) THEN
    RAISE EXCEPTION 'verified user is required' USING ERRCODE='42501';
  END IF;

  SELECT wm.id INTO v_membership_id
  FROM public.workspace_memberships wm
  WHERE wm.workspace_id = v_source_workspace_id
    AND wm.user_id = v_user_id
    AND wm.membership_status = 'active';
  IF v_membership_id IS NULL THEN
    RAISE EXCEPTION 'active source workspace membership is required' USING ERRCODE='42501';
  END IF;

  SELECT count(*)::integer, min(a.id)
    INTO v_assignment_count, v_assignment_id
  FROM public.workspace_member_access_assignments a
  WHERE a.workspace_id = v_source_workspace_id
    AND a.membership_id = v_membership_id
    AND a.status = 'active'
    AND (a.starts_at IS NULL OR a.starts_at <= now())
    AND (a.expires_at IS NULL OR a.expires_at > now());
  IF v_assignment_count <> 1 THEN
    RAISE EXCEPTION 'exactly one active effective Administration V2 assignment is required' USING ERRCODE='42501';
  END IF;

  -- Mirror the canonical resolver: base Administration Operating must come
  -- from effective workspace-scoped grants on the single active assignment.
  SELECT count(DISTINCT g.access_level)::integer, max(g.access_level)
    INTO v_admin_level_count, v_admin_level
  FROM public.workspace_domain_access_grants g
  JOIN public.workspace_access_scope_assignments s
    ON s.id = g.scope_assignment_id
   AND s.assignment_id = g.assignment_id
   AND s.workspace_id = g.workspace_id
  WHERE g.assignment_id = v_assignment_id
    AND g.workspace_id = v_source_workspace_id
    AND g.domain_key = 'administration'
    AND g.status = 'active'
    AND (g.expires_at IS NULL OR g.expires_at > now())
    AND s.scope_kind = 'workspace'
    AND (s.domain_key IS NULL OR btrim(s.domain_key) IN ('', 'administration'))
    AND (s.effective_at IS NULL OR s.effective_at <= now())
    AND (s.expires_at IS NULL OR s.expires_at > now());
  IF v_admin_level_count <> 1 OR v_admin_level <> 'operating' THEN
    RAISE EXCEPTION 'Administration Operating access is required' USING ERRCODE='42501';
  END IF;

  -- Elevated administer must be separately approved, effective and
  -- workspace-scoped. Both the ordinary two-person approval path and the
  -- exact reviewed one-time founder bootstrap path are recognized.
  SELECT EXISTS (
    SELECT 1
    FROM public.workspace_elevated_permission_grants g
    JOIN public.workspace_access_scope_assignments s
      ON s.id = g.scope_assignment_id
     AND s.assignment_id = g.assignment_id
     AND s.workspace_id = g.workspace_id
    WHERE g.assignment_id = v_assignment_id
      AND g.workspace_id = v_source_workspace_id
      AND g.domain_key = 'administration'
      AND g.action_key = 'administer'
      AND g.status = 'active'
      AND g.revoked_at IS NULL
      AND (g.effective_at IS NULL OR g.effective_at <= now())
      AND (g.expires_at IS NULL OR g.expires_at > now())
      AND s.scope_kind = 'workspace'
      AND (s.domain_key IS NULL OR btrim(s.domain_key) IN ('', 'administration'))
      AND (s.effective_at IS NULL OR s.effective_at <= now())
      AND (s.expires_at IS NULL OR s.expires_at > now())
      AND (
        (
          g.founder_bootstrap_id IS NULL
          AND g.requested_by_user_id IS NOT NULL
          AND g.approved_by_user_id IS NOT NULL
          AND g.approved_by_user_id <> g.requested_by_user_id
          AND g.granted_by_user_id = g.approved_by_user_id
          AND g.decided_by_user_id = g.approved_by_user_id
          AND g.decided_at IS NOT NULL
          AND length(btrim(COALESCE(g.decision_reason, ''))) >= 10
        )
        OR EXISTS (
          SELECT 1
          FROM public.workspace_founder_bootstraps_v2 b
          JOIN public.workspace_memberships fwm
            ON fwm.id = b.membership_id
           AND fwm.workspace_id = b.workspace_id
           AND fwm.user_id = b.founder_user_id
          JOIN public.workspace_member_access_assignments fa
            ON fa.id = b.assignment_id
           AND fa.workspace_id = b.workspace_id
           AND fa.membership_id = b.membership_id
          WHERE b.id = g.founder_bootstrap_id
            AND b.workspace_id = v_source_workspace_id
            AND b.membership_id = v_membership_id
            AND b.founder_user_id = v_user_id
            AND b.created_by_user_id = v_user_id
            AND b.assignment_id = v_assignment_id
            AND b.assignment_version = fa.assignment_version
            AND fwm.membership_status = 'active'
            AND fwm.role = 'owner'
            AND fa.status = 'active'
            AND fa.baseline_code = 'workspace_owner_v2'
            AND (fa.starts_at IS NULL OR fa.starts_at <= now())
            AND (fa.expires_at IS NULL OR fa.expires_at > now())
            AND b.permission_manifest_sha256 = '177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0'
            AND b.permission_manifest_json = '[{"action":"administer","domain":"administration"},{"action":"approve","domain":"administration"},{"action":"export","domain":"administration"},{"action":"approve","domain":"claim_operations"},{"action":"export","domain":"claim_operations"},{"action":"lock","domain":"claim_operations"},{"action":"publish","domain":"claim_operations"},{"action":"export","domain":"dashboard"},{"action":"administer","domain":"evidence_acquisition"},{"action":"export","domain":"evidence_acquisition"},{"action":"administer","domain":"evidence_registry"},{"action":"export","domain":"evidence_registry"},{"action":"administer","domain":"iis"},{"action":"approve","domain":"iis"},{"action":"export","domain":"iis"},{"action":"administer","domain":"market_environment"},{"action":"export","domain":"market_environment"},{"action":"export","domain":"public_trust_layer"},{"action":"publish","domain":"public_trust_layer"},{"action":"export","domain":"trust_intelligence"}]'
            AND b.reason = g.reason
            AND g.requested_by_user_id = v_user_id
            AND g.granted_by_user_id = v_user_id
            AND g.decided_by_user_id = v_user_id
            AND g.approved_by_user_id IS NULL
            AND g.decided_at IS NOT NULL
            AND g.decided_at <= now()
            AND g.effective_at IS NOT NULL
            AND g.effective_at <= now()
            AND g.expires_at IS NULL
            AND g.revoked_at IS NULL
            AND length(btrim(g.reason)) >= 10
            AND g.decision_reason = 'founder_bootstrap_v1:' || b.bootstrap_key || ':one-time founder authority bootstrap'
        )
      )
  ) INTO v_has_administer;

  IF NOT v_has_administer THEN
    RAISE EXCEPTION 'separately approved Administration administer permission is required' USING ERRCODE='42501';
  END IF;

  -- Resolve and lock the source account. Account IDs are derived only from
  -- the verified source workspace; they are never accepted from the client.
  SELECT count(*)::integer INTO v_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id = v_source_workspace_id
    AND m.mapping_status = 'active'
    AND m.effective_from <= now()
    AND (m.effective_until IS NULL OR m.effective_until > now());
  IF v_mapping_count <> 1 THEN
    RAISE EXCEPTION 'exactly one effective source billing-account mapping is required' USING ERRCODE='42501';
  END IF;

  -- Read the account identity first without row locks so the advisory lock
  -- is always acquired before billing-account/mapping row locks. reserve_quota()
  -- uses this same ordering; keeping it consistent prevents a lock-order cycle
  -- between normal API requests and direct helper retries.
  SELECT m.billing_account_id, a.account_type, a.account_status
    INTO v_billing_account_id, v_account_type, v_account_status
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a
    ON a.billing_account_id = m.billing_account_id
  WHERE m.workspace_id = v_source_workspace_id
    AND m.mapping_status = 'active'
    AND m.effective_from <= now()
    AND (m.effective_until IS NULL OR m.effective_until > now());

  IF v_billing_account_id IS NULL OR v_account_status <> 'active'
     OR v_account_type NOT IN ('workspace', 'organization', 'contract') THEN
    RAISE EXCEPTION 'source workspace must belong to an active workspace, organization, or contract billing account' USING ERRCODE='42501';
  END IF;

  v_lock_key := 'ttl-quota-account-v2:' || v_billing_account_id::text
    || ':quota.workspaces:1970-01-01T00:00:00+00:00';
  PERFORM pg_advisory_xact_lock(hashtextextended(v_lock_key, 0));

  -- Re-read and lock the exact source mapping/account after serialization.
  -- A billing-account reassociation or closure that raced the initial lookup
  -- is rejected rather than silently charging a different account.
  SELECT count(*)::integer INTO v_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id = v_source_workspace_id
    AND m.mapping_status = 'active'
    AND m.effective_from <= now()
    AND (m.effective_until IS NULL OR m.effective_until > now());
  IF v_mapping_count <> 1 THEN
    RAISE EXCEPTION 'exactly one effective source billing-account mapping is required after quota serialization' USING ERRCODE='40001';
  END IF;

  SELECT m.billing_account_id, a.account_type, a.account_status
    INTO v_locked_billing_account_id, v_account_type, v_account_status
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a
    ON a.billing_account_id = m.billing_account_id
  WHERE m.workspace_id = v_source_workspace_id
    AND m.mapping_status = 'active'
    AND m.effective_from <= now()
    AND (m.effective_until IS NULL OR m.effective_until > now())
  FOR UPDATE OF m, a;

  IF v_locked_billing_account_id IS DISTINCT FROM v_billing_account_id
     OR v_account_status <> 'active'
     OR v_account_type NOT IN ('workspace', 'organization', 'contract') THEN
    RAISE EXCEPTION 'source billing-account mapping changed during quota serialization' USING ERRCODE='40001';
  END IF;
  v_billing_account_id := v_locked_billing_account_id;

  -- The source mapping and account are now row-locked under the reservation's
  -- account-scoped advisory lock.
  SELECT * INTO v_reservation
  FROM public.ttl_usage_reservations_v2 r
  WHERE r.usage_reservation_id = p_reservation_id
    AND r.workspace_id = v_source_workspace_id
  FOR UPDATE;
  IF NOT FOUND
     OR v_reservation.quota_key <> 'quota.workspaces'
     OR v_reservation.operation_key <> 'workspace.create_under_billing_account'
     OR v_reservation.operation_reference IS DISTINCT FROM v_workspace_name
     OR v_reservation.billing_account_id IS DISTINCT FROM v_billing_account_id
     OR v_reservation.requested_quantity <> 1
     OR v_reservation.window_start <> timestamptz '1970-01-01 00:00:00+00'
     OR v_reservation.window_end <> timestamptz '9999-12-31 23:59:59+00'
     OR v_reservation.reservation_metadata->>'actor_user_id' IS DISTINCT FROM v_user_id::text
     OR v_reservation.reservation_metadata->>'billing_account_id' IS DISTINCT FROM v_billing_account_id::text
     OR v_reservation.reservation_metadata->>'reservation_version' IS DISTINCT FROM 'ttl-usage-v2.2' THEN
    RAISE EXCEPTION 'workspace quota reservation provenance does not match this operation' USING ERRCODE='42501';
  END IF;

  -- Revalidate the current effective quota definition, grant and generic
  -- validated resource mapping independently of the application reservation.
  SELECT count(*)::integer
    INTO v_quota_grant_count
  FROM public.ttl_entitlement_grants_v2 g
  JOIN public.ttl_entitlement_definitions_v2 d
    ON d.entitlement_key = g.entitlement_key
  WHERE g.workspace_id = v_source_workspace_id
    AND g.entitlement_key = 'quota.workspaces'
    AND g.grant_status = 'active'
    AND g.effective_from <= now()
    AND (g.effective_until IS NULL OR g.effective_until > now());

  IF v_quota_grant_count <> 1 THEN
    RAISE EXCEPTION 'exactly one effective quota.workspaces grant is required' USING ERRCODE='42501';
  END IF;

  SELECT
    d.entitlement_type, d.value_type, d.enforcement_class,
    d.lifecycle_status, d.quota_window,
    g.source_reference, g.billing_account_id,
    CASE WHEN jsonb_typeof(g.entitlement_value) = 'number'
         THEN (g.entitlement_value #>> '{}')::numeric
         ELSE NULL END
  INTO
    v_quota_entitlement_type, v_quota_value_type, v_quota_enforcement_class,
    v_quota_lifecycle_status, v_quota_window,
    v_quota_source_reference, v_quota_billing_account_id, v_quota_value
  FROM public.ttl_entitlement_grants_v2 g
  JOIN public.ttl_entitlement_definitions_v2 d
    ON d.entitlement_key = g.entitlement_key
  WHERE g.workspace_id = v_source_workspace_id
    AND g.entitlement_key = 'quota.workspaces'
    AND g.grant_status = 'active'
    AND g.effective_from <= now()
    AND (g.effective_until IS NULL OR g.effective_until > now())
    AND EXISTS (
      SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
      WHERE rm.entitlement_id = d.entitlement_id
        AND rm.mapping_status = 'validated'
    );

  IF v_quota_entitlement_type IS DISTINCT FROM 'quota'
     OR v_quota_value_type NOT IN ('integer', 'numeric')
     OR v_quota_enforcement_class IS DISTINCT FROM 'quota'
     OR v_quota_lifecycle_status IS DISTINCT FROM 'active'
     OR v_quota_window IS DISTINCT FROM 'capacity'
     OR v_quota_value IS NULL OR v_quota_value < 1
     OR (v_quota_value_type = 'integer' AND v_quota_value <> trunc(v_quota_value))
     OR v_quota_billing_account_id IS DISTINCT FROM v_billing_account_id
     OR v_reservation.reservation_metadata->>'grant_source_reference' IS DISTINCT FROM v_quota_source_reference THEN
    RAISE EXCEPTION 'effective quota.workspaces catalogue, validated mapping, and reservation provenance must agree' USING ERRCODE='42501';
  END IF;

  -- Idempotent replay: the original transaction wrote the workspace ID into
  -- reservation metadata and committed it atomically with the business rows.
  IF v_reservation.reservation_metadata ? 'created_workspace_id' THEN
    BEGIN
      v_created_workspace_id := (v_reservation.reservation_metadata->>'created_workspace_id')::integer;
    EXCEPTION WHEN invalid_text_representation THEN
      RAISE EXCEPTION 'workspace reservation replay metadata is invalid';
    END;
    IF v_reservation.reservation_status NOT IN ('reserved', 'committed')
       OR (v_reservation.reservation_status = 'reserved' AND v_reservation.expires_at <= now())
       OR (v_reservation.reservation_status = 'reserved' AND v_reservation.committed_quantity <> 0)
       OR (v_reservation.reservation_status = 'committed' AND v_reservation.committed_quantity <> 1)
       OR v_reservation.reservation_metadata->>'source_workspace_id' IS DISTINCT FROM v_source_workspace_id::text
       OR v_reservation.reservation_metadata->>'shared_account_association' IS DISTINCT FROM 'true' THEN
      RAISE EXCEPTION 'workspace reservation replay is no longer active' USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
      SELECT 1
      FROM public.workspaces w
      JOIN public.ttl_billing_account_workspaces_v2 m
        ON m.workspace_id = w.id
       AND m.billing_account_id = v_billing_account_id
       AND m.mapping_status = 'active'
       AND m.effective_from <= now()
       AND (m.effective_until IS NULL OR m.effective_until > now())
      JOIN public.workspace_memberships wm
        ON wm.workspace_id = w.id
       AND wm.user_id = v_user_id
       AND wm.role = 'owner'
       AND wm.membership_status = 'active'
      WHERE w.id = v_created_workspace_id
        AND btrim(w.name) = v_workspace_name
    ) THEN
      RAISE EXCEPTION 'workspace reservation replay does not resolve to its original active workspace' USING ERRCODE='42501';
    END IF;
    RETURN v_created_workspace_id;
  END IF;

  IF v_reservation.reservation_status <> 'reserved'
     OR v_reservation.expires_at <= now()
     OR v_reservation.committed_quantity <> 0 THEN
    RAISE EXCEPTION 'an open unexpired workspace quota reservation is required' USING ERRCODE='42501';
  END IF;

  -- Repeat the account-level capacity calculation while holding the same
  -- transaction advisory lock used by reserve_quota(). This is a database-side
  -- guard; commit_quota_reservation performs the post-insert capacity check.
  v_used_count := public.ttl_entitlements_v22_count_account_workspaces()::numeric;
  v_other_reserved := public.ttl_entitlements_v22_sum_account_workspace_reservations(p_reservation_id);
  IF v_used_count + v_other_reserved + 1 > v_quota_value THEN
    RAISE EXCEPTION 'quota_exceeded:quota.workspaces' USING ERRCODE='23514';
  END IF;

  -- When the first additional workspace is allowed under a standalone
  -- workspace account, promote that same account to organization. The account
  -- UUID and all subscription/customer references remain unchanged.
  IF v_account_type = 'workspace' THEN
    UPDATE public.ttl_billing_accounts_v2
    SET account_type = 'organization', updated_at = now()
    WHERE billing_account_id = v_billing_account_id
      AND account_type = 'workspace'
      AND account_status = 'active';
    IF NOT FOUND THEN
      RAISE EXCEPTION 'workspace billing account could not be promoted atomically' USING ERRCODE='40001';
    END IF;

    INSERT INTO public.ttl_billing_audit_events_v2 (
      billing_account_id, workspace_id, actor_user_id, event_key, event_source, event_details
    ) VALUES (
      v_billing_account_id, v_source_workspace_id, v_user_id,
      'billing_account_promoted_to_organization', 'system',
      jsonb_build_object(
        'provisioning_source', 'workspace_quota_shared_account_creation',
        'previous_account_type', 'workspace',
        'new_account_type', 'organization',
        'quota_key', 'quota.workspaces',
        'quota_limit', v_quota_value,
        'reservation_id', p_reservation_id::text
      )
    );
    v_account_type := 'organization';
  END IF;

  INSERT INTO public.ttl_workspace_billing_context_v2 (
    backend_pid, transaction_id, source_workspace_id,
    billing_account_id, actor_user_id, reservation_id
  ) VALUES (
    pg_backend_pid(), pg_current_xact_id(), v_source_workspace_id,
    v_billing_account_id, v_user_id, p_reservation_id
  );

  -- Reuse the established actor-bound SECURITY DEFINER root+owner helper.
  -- The existing AFTER INSERT trigger consumes the private context and maps
  -- the new workspace to the verified organization/contract account.
  v_created_workspace_id := public.ttl_create_workspace_with_owner(v_workspace_name, v_user_id);

  IF EXISTS (
    SELECT 1 FROM public.ttl_workspace_billing_context_v2 c
    WHERE c.backend_pid = pg_backend_pid()
      AND c.transaction_id = pg_current_xact_id()
  ) THEN
    RAISE EXCEPTION 'shared-account billing trigger did not consume its transaction context';
  END IF;

  IF NOT EXISTS (
    SELECT 1
    FROM public.ttl_billing_account_workspaces_v2 m
    WHERE m.workspace_id = v_created_workspace_id
      AND m.billing_account_id = v_billing_account_id
      AND m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
  ) THEN
    RAISE EXCEPTION 'new workspace was not associated with the verified billing account';
  END IF;

  UPDATE public.ttl_usage_reservations_v2
  SET reservation_metadata = reservation_metadata || jsonb_build_object(
    'created_workspace_id', v_created_workspace_id,
    'source_workspace_id', v_source_workspace_id,
    'shared_account_association', true
  )
  WHERE usage_reservation_id = p_reservation_id
    AND workspace_id = v_source_workspace_id
    AND reservation_status = 'reserved';

  IF NOT FOUND THEN
    RAISE EXCEPTION 'workspace reservation provenance could not be finalized';
  END IF;

  RETURN v_created_workspace_id;
END
$ttl_shared_account_workspace_create$;
ALTER FUNCTION public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid) TO ttl_app_runtime;

COMMIT;

-- End B2B2A. Run the companion read-only postcheck only after this transaction
-- commits successfully. No workspace rows, reservations, quotas, grants, or
-- subscriptions are seeded by this script.
