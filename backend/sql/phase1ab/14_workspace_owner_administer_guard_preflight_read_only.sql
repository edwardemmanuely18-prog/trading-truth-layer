-- Read-only preflight for canonical Workspace Owner Administration governance.
-- Confirms the existing state-machine trigger and required canonical assignment
-- relations before applying the additive owner-baseline authorization branch.
DO $owner_administer_preflight$
DECLARE
  v_rls_enabled boolean;
  v_trigger_enabled boolean;
  v_function_definition text;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_PREFLIGHT_WRONG_DATABASE: expected neondb';
  END IF;

  IF to_regclass('public.workspace_elevated_permission_grants') IS NULL
     OR to_regclass('public.workspace_memberships') IS NULL
     OR to_regclass('public.workspace_member_access_assignments') IS NULL
     OR to_regclass('public.workspace_domain_access_grants') IS NULL
     OR to_regclass('public.workspace_access_scope_assignments') IS NULL THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_PREFLIGHT_REQUIRED_TABLE_MISSING';
  END IF;

  SELECT relrowsecurity INTO v_rls_enabled
  FROM pg_class
  WHERE oid='public.workspace_elevated_permission_grants'::regclass;
  IF v_rls_enabled IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_PREFLIGHT_RLS_NOT_ENABLED';
  END IF;

  SELECT t.tgenabled <> 'D', pg_get_functiondef(t.tgfoid)
    INTO v_trigger_enabled, v_function_definition
  FROM pg_trigger t
  WHERE t.tgrelid='public.workspace_elevated_permission_grants'::regclass
    AND t.tgname='trg_ttl_elevated_permission_update_guard_v1'
    AND NOT t.tgisinternal;

  IF v_trigger_enabled IS DISTINCT FROM true OR v_function_definition IS NULL THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_PREFLIGHT_EXISTING_STATE_MACHINE_TRIGGER_MISSING_OR_DISABLED';
  END IF;

  IF position('v_administer_authorized' IN v_function_definition) = 0
     OR position('ELEVATED_PERMISSION_APPROVAL_NOT_AUTHORIZED_OR_NOT_INDEPENDENT' IN v_function_definition) = 0
     OR position('ELEVATED_PERMISSION_REVOCATION_NOT_AUTHORIZED' IN v_function_definition) = 0 THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_PREFLIGHT_UNRECOGNIZED_TRIGGER_FUNCTION';
  END IF;
END
$owner_administer_preflight$;

SELECT
  'PREFLIGHT=PASS' AS result,
  current_database() AS database_name,
  (SELECT relrowsecurity
     FROM pg_class WHERE oid='public.workspace_elevated_permission_grants'::regclass) AS elevated_grants_rls_enabled,
  (SELECT t.tgenabled
     FROM pg_trigger t
    WHERE t.tgrelid='public.workspace_elevated_permission_grants'::regclass
      AND t.tgname='trg_ttl_elevated_permission_update_guard_v1'
      AND NOT t.tgisinternal) AS state_machine_trigger_enabled;
