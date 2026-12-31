-- Read-only postcheck for the canonical Workspace Owner Administration guard.
DO $owner_administer_postcheck$
DECLARE
  v_rls_enabled boolean;
  v_trigger_enabled boolean;
  v_function_definition text;
  v_runtime_execute boolean;
BEGIN
  SELECT relrowsecurity INTO v_rls_enabled
  FROM pg_class
  WHERE oid='public.workspace_elevated_permission_grants'::regclass;

  SELECT t.tgenabled <> 'D', pg_get_functiondef(t.tgfoid)
    INTO v_trigger_enabled, v_function_definition
  FROM pg_trigger t
  WHERE t.tgrelid='public.workspace_elevated_permission_grants'::regclass
    AND t.tgname='trg_ttl_elevated_permission_update_guard_v1'
    AND NOT t.tgisinternal;

  SELECT has_function_privilege(
    'ttl_app_runtime',
    'public.ttl_guard_workspace_elevated_permission_update_v1()',
    'EXECUTE'
  ) INTO v_runtime_execute;

  IF v_rls_enabled IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_POSTCHECK_RLS_NOT_ENABLED';
  END IF;
  IF v_trigger_enabled IS DISTINCT FROM true OR v_function_definition IS NULL THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_POSTCHECK_TRIGGER_MISSING_OR_DISABLED';
  END IF;
  IF position('workspace_owner_v1' IN v_function_definition) = 0
     OR position('workspace_owner_v2' IN v_function_definition) = 0
     OR position('customer_pre_subscription_v2' IN v_function_definition) = 0
     OR position('owner_membership.role=''owner''' IN v_function_definition) = 0
     OR position('resource_admin_scope.scope_kind <> ''workspace''' IN v_function_definition) = 0 THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_POSTCHECK_CANONICAL_OWNER_GUARD_MISSING';
  END IF;
  IF v_runtime_execute IS DISTINCT FROM false THEN
    RAISE EXCEPTION 'OWNER_ADMINISTER_POSTCHECK_RUNTIME_CAN_CALL_TRIGGER_FUNCTION_DIRECTLY';
  END IF;
END
$owner_administer_postcheck$;

SELECT
  'POSTCHECK=PASS' AS result,
  (SELECT relrowsecurity
     FROM pg_class WHERE oid='public.workspace_elevated_permission_grants'::regclass) AS elevated_grants_rls_enabled,
  t.tgenabled AS state_machine_trigger_enabled,
  p.prosecdef AS trigger_function_security_definer,
  has_function_privilege(
    'ttl_app_runtime',
    'public.ttl_guard_workspace_elevated_permission_update_v1()',
    'EXECUTE'
  ) AS runtime_can_call_trigger_function_directly,
  position('workspace_owner_v1' IN pg_get_functiondef(t.tgfoid)) > 0
    AND position('workspace_owner_v2' IN pg_get_functiondef(t.tgfoid)) > 0
    AND position('customer_pre_subscription_v2' IN pg_get_functiondef(t.tgfoid)) > 0
    AS canonical_owner_baselines_supported
FROM pg_trigger t
JOIN pg_proc p ON p.oid=t.tgfoid
WHERE t.tgrelid='public.workspace_elevated_permission_grants'::regclass
  AND t.tgname='trg_ttl_elevated_permission_update_guard_v1'
  AND NOT t.tgisinternal;
