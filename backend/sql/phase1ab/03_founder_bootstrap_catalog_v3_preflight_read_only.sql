-- Product-wide founder-bootstrap catalog reconciliation — READ ONLY.
-- Run against the isolated Neon acceptance branch before applying 04_apply.
-- This migration aligns both runtime INSERT policies to the current 22-pair
-- ELEVATED_PERMISSION_DOMAIN_ACTIONS catalog. No workspace/user IDs are embedded.

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('server_version') AS postgres_version;

SELECT c.relname,
       c.relrowsecurity,
       c.relforcerowsecurity
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
    'workspace_founder_bootstraps_v2',
    'workspace_elevated_permission_grants'
  )
ORDER BY c.relname;

SELECT policyname, tablename, cmd, roles,
       CASE
         WHEN position('177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0' IN COALESCE(with_check,'')) > 0 THEN 'LEGACY_20_PAIR_POLICY'
         WHEN position('088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab' IN COALESCE(with_check,'')) > 0 THEN 'CURRENT_22_PAIR_POLICY'
         ELSE 'UNRECOGNIZED_POLICY — STOP'
       END AS manifest_policy_state
FROM pg_policies
WHERE schemaname='public'
  AND (
    (tablename='workspace_founder_bootstraps_v2'
      AND policyname='ttl_phase1ab_founder_bootstrap_insert_v2')
    OR
    (tablename='workspace_elevated_permission_grants'
      AND policyname='ttl_c28_workspace_elevated_permission_grants_i')
  )
ORDER BY tablename,policyname;

SELECT COUNT(*) AS existing_bootstrap_records,
       COUNT(DISTINCT workspace_id) AS bootstrapped_workspaces
FROM public.workspace_founder_bootstraps_v2;

-- Required: both policies exist, both tables have RLS enabled, and each
-- policy is either the known 20-pair legacy policy or already the exact
-- current 22-pair policy. Any other state must be reviewed before apply.
