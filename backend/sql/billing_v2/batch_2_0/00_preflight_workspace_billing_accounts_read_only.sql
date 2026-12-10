-- TTL Billing V2 | Batch 2.0 | Read-only account bootstrap preflight
-- Run as neondb_owner on production/neondb. This script makes no changes.

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version;

SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolinherit, rolreplication, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner','ttl_app_runtime','ttl_billing_processor')
ORDER BY rolname;

SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'workspaces','ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2',
    'ttl_billing_audit_events_v2'
  )
ORDER BY c.relname;

SELECT
  (SELECT count(*) FROM public.workspaces) AS workspace_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2) AS account_workspace_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 WHERE mapping_status='active') AS active_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 WHERE mapping_status='active' AND effective_until IS NOT NULL AND effective_until <= now()) AS expired_active_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 WHERE mapping_status='active' AND effective_from > now()) AS future_active_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 m JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id WHERE m.mapping_status='active' AND (m.effective_until IS NULL OR m.effective_until > now()) AND ba.account_status <> 'active') AS active_mapping_to_nonactive_account_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2 ba WHERE NOT EXISTS (SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m WHERE m.billing_account_id=ba.billing_account_id)) AS orphan_billing_account_count,
  (SELECT count(*) FROM public.workspaces w WHERE NOT EXISTS (
      SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
      WHERE m.workspace_id=w.id AND m.mapping_status='active'
        AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now())
  )) AS workspaces_without_effective_active_mapping;

SELECT schemaname, tablename, policyname, roles, cmd
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_billing_audit_events_v2')
ORDER BY tablename, policyname;

SELECT tgname AS trigger_name, tgenabled AS enabled, tgfoid::regprocedure::text AS trigger_function
FROM pg_trigger
WHERE tgrelid='public.workspaces'::regclass AND NOT tgisinternal
  AND tgname='trg_ttl_billing_v2_workspace_account';

SELECT
  pg_has_role('ttl_app_runtime', 'ttl_billing_processor', 'MEMBER') AS runtime_is_processor_member,
  (SELECT count(*) FROM pg_auth_members am
    JOIN pg_roles processor ON processor.oid=am.roleid
    JOIN pg_roles member ON member.oid=am.member
    WHERE processor.rolname='ttl_billing_processor' AND member.rolname <> current_user) AS unexpected_processor_members,
  (SELECT count(*) FROM pg_auth_members am
    JOIN pg_roles processor ON processor.oid=am.member
    WHERE processor.rolname='ttl_billing_processor') AS processor_parent_memberships;
