-- Read-only postcheck for elevated-grant UPDATE state-machine enforcement.
SELECT
  t.tgname,
  t.tgenabled,
  pg_get_triggerdef(t.oid) AS trigger_definition,
  p.prosecdef AS security_definer,
  p.proconfig AS function_settings,
  has_function_privilege('ttl_app_runtime',
    'public.ttl_guard_workspace_elevated_permission_update_v1()', 'EXECUTE') AS runtime_can_call_trigger_function_directly
FROM pg_trigger t
JOIN pg_proc p ON p.oid=t.tgfoid
WHERE t.tgrelid='public.workspace_elevated_permission_grants'::regclass
  AND t.tgname='trg_ttl_elevated_permission_update_guard_v1'
  AND NOT t.tgisinternal;

SELECT
  c.relrowsecurity AS rls_enabled,
  c.relforcerowsecurity AS rls_forced,
  (SELECT count(*) FROM public.workspace_founder_bootstraps_v2) AS bootstrap_history_rows,
  (SELECT count(*) FROM public.workspace_elevated_permission_grants
    WHERE domain_key='claim_operations' AND action_key='approve') AS historical_claim_approve_rows,
  (SELECT count(*) FROM public.workspace_elevated_permission_grants
    WHERE domain_key='claim_operations' AND action_key='verify') AS verify_rows
FROM pg_class c
WHERE c.oid='public.workspace_elevated_permission_grants'::regclass;

-- Expected: trigger enabled, SECURITY DEFINER, runtime cannot execute function
-- directly, RLS/force state and existing grant/bootstrap counts remain unchanged.
