-- TTL PTL Public Verification Capability Verification 1.0.0
-- READ ONLY. Run on Primary / neondb / neondb_owner after install.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT p.oid::regprocedure AS function_identity,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.provolatile AS volatility,
       p.proconfig AS function_settings,
       has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_execute,
       has_function_privilege('neondb_owner', p.oid, 'EXECUTE') AS owner_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'ttl_resolve_public_ucs_certificate';

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls_enabled,
       count(p.policyname) FILTER (WHERE p.policyname LIKE 'ttl_app_runtime_public_verification_%') AS public_verification_policy_count,
       bool_or(p.policyname = 'ttl_app_runtime_workspace_select') AS original_workspace_select_policy_present
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_policies p ON p.schemaname = n.nspname AND p.tablename = c.relname
WHERE n.nspname = 'public'
  AND c.relname IN ('ucs_claims', 'ucs_claim_snapshots', 'ucs_claim_governance_records')
GROUP BY c.relname, c.relrowsecurity, c.relforcerowsecurity
ORDER BY c.relname;

SELECT schemaname, tablename, policyname, cmd, roles, qual
FROM pg_policies
WHERE schemaname = 'public'
  AND policyname IN (
    'ttl_app_runtime_public_verification_claim_select',
    'ttl_app_runtime_public_verification_snapshot_select',
    'ttl_app_runtime_public_verification_governance_select'
  )
ORDER BY tablename, policyname;

SELECT *
FROM public.ttl_resolve_public_ucs_certificate('TVS2-c7c08ef4cd494f6daf6d2d436b187ffa');

SELECT r.rolname, r.rolsuper, r.rolbypassrls
FROM pg_roles r
WHERE r.rolname IN ('ttl_app_runtime', 'neondb_owner')
ORDER BY r.rolname;

ROLLBACK;
