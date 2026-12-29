-- Product-wide founder-bootstrap catalog reconciliation v3 — read-only postcheck.
SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('workspace_founder_bootstraps_v2','workspace_elevated_permission_grants')
ORDER BY c.relname;

SELECT policyname,tablename,cmd,roles,
       position('088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab' IN COALESCE(with_check,''))>0 AS current_manifest_digest_present,
       position('177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0' IN COALESCE(with_check,''))>0 AS legacy_manifest_digest_present
FROM pg_policies
WHERE schemaname='public'
  AND (
    (tablename='workspace_founder_bootstraps_v2' AND policyname='ttl_phase1ab_founder_bootstrap_insert_v2')
    OR
    (tablename='workspace_elevated_permission_grants' AND policyname='ttl_c28_workspace_elevated_permission_grants_i')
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

-- Required: both INSERT policies must carry the current digest and not the
-- legacy digest; RLS and table grants must remain as recorded in preflight.
