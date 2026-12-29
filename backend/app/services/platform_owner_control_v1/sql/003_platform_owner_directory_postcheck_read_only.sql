-- Read-only postcheck for the platform owner directory policies.
SELECT tablename, policyname, cmd, roles, qual
FROM pg_policies
WHERE schemaname = 'public'
  AND (
    policyname LIKE 'ttl_platform_owner_directory_%_select_v1'
    OR policyname = 'ttl_platform_owner_directory_audit_select_v1'
  )
ORDER BY tablename, policyname;

SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'workspace_memberships', 'workspaces', 'workspace_member_access_assignments',
    'workspace_access_profiles', 'workspace_access_profile_versions',
    'workspace_founder_bootstraps_v2', 'ttl_billing_account_workspaces_v2',
    'ttl_billing_accounts_v2', 'ttl_subscriptions_v2',
    'ttl_plan_versions_v2', 'ttl_price_versions_v2', 'audit_events'
  )
ORDER BY c.relname;
