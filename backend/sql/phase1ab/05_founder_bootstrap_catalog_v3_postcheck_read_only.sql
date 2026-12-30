-- Founder-bootstrap retirement v1 — read-only postcheck.
SELECT current_database() AS database_name,
       current_user AS executing_role;

SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('workspace_founder_bootstraps_v2','workspace_elevated_permission_grants')
ORDER BY c.relname;

SELECT policyname,tablename,cmd,roles,
       with_check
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

SELECT grantee,table_name,privilege_type
FROM information_schema.role_table_grants
WHERE table_schema='public'
  AND table_name IN ('workspace_founder_bootstraps_v2','workspace_elevated_permission_grants')
  AND grantee='ttl_app_runtime'
ORDER BY table_name,privilege_type;

SELECT id,workspace_id,membership_id,founder_user_id,assignment_id,assignment_version,
       permission_manifest_sha256,created_at
FROM public.workspace_founder_bootstraps_v2
ORDER BY workspace_id;

-- Required state:
-- * No founder-bootstrap INSERT policy and no runtime INSERT/UPDATE/DELETE.
-- * Historical bootstrap rows remain present and unchanged.
-- * Elevated-grant INSERT WITH CHECK permits pending_approval only and
--   requires founder_bootstrap_id IS NULL.
-- * RLS remains enabled with the pre-existing FORCE setting unchanged.
