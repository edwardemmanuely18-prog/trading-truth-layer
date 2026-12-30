-- Founder-bootstrap retirement/reconciliation preflight — READ ONLY.
-- Recognizes both legacy installations and installations already retired.
-- Run before migration 04 or 06; no workspace-specific IDs are embedded.

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('server_version') AS postgres_version;

SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('workspace_founder_bootstraps_v2','workspace_elevated_permission_grants')
ORDER BY c.relname;

SELECT tablename,policyname,cmd,roles,
       CASE
         WHEN tablename='workspace_founder_bootstraps_v2' AND with_check IS NULL THEN 'UNEXPECTED'
         WHEN tablename='workspace_elevated_permission_grants'
           AND position('pending_approval' IN COALESCE(with_check,''))>0
           AND position('founder_bootstrap_id' IN COALESCE(with_check,''))>0
           AND position('founder_bootstrap_v1' IN COALESCE(with_check,''))=0 THEN 'RETIREMENT_POLICY'
         WHEN position('177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0' IN COALESCE(with_check,''))>0 THEN 'LEGACY_20_PAIR_POLICY'
         WHEN position('9581e3e2965e7fd0d8cacd4cbd810ee9cdfba262ffd743a01c93fb2bf975ba42' IN COALESCE(with_check,''))>0 THEN 'CURRENT_22_PAIR_POLICY_VERIFY'
         WHEN position('088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab' IN COALESCE(with_check,''))>0 THEN 'HISTORICAL_22_PAIR_POLICY_LEGACY_APPROVE'
         ELSE 'UNRECOGNIZED_POLICY — REVIEW'
       END AS policy_state
FROM pg_policies
WHERE schemaname='public'
  AND (
    (tablename='workspace_founder_bootstraps_v2' AND cmd='INSERT')
    OR
    (tablename='workspace_elevated_permission_grants'
      AND policyname='ttl_c28_workspace_elevated_permission_grants_i' AND cmd='INSERT')
  )
ORDER BY tablename,policyname;

SELECT COUNT(*) AS existing_bootstrap_records,
       COUNT(DISTINCT workspace_id) AS bootstrapped_workspaces
FROM public.workspace_founder_bootstraps_v2;

SELECT grantee,table_name,privilege_type
FROM information_schema.role_table_grants
WHERE table_schema='public'
  AND table_name IN ('workspace_founder_bootstraps_v2','workspace_elevated_permission_grants')
  AND grantee='ttl_app_runtime'
ORDER BY table_name,privilege_type;

-- Read-only inspection only. A retired state is valid when the founder
-- bootstrap INSERT policy and runtime INSERT privilege are absent, while the
-- elevated-grant INSERT policy is pending-only and founder_bootstrap_id IS NULL.
