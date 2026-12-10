-- TTL V2 Billing & Entitlements | Batch 2.4.4-B1 | Read-only preflight
-- Execute in production neondb as neondb_owner. No writes.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='60s';
SET LOCAL lock_timeout='3s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT md5(pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure))
         AS current_invite_function_md5,
       (SELECT r.rolname FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner
         WHERE p.oid='public.ttl_accept_workspace_invite(text,boolean)'::regprocedure) AS function_owner,
       has_function_privilege('ttl_app_runtime','public.ttl_accept_workspace_invite(text,boolean)','EXECUTE') AS runtime_can_execute,
       to_regprocedure('public.ttl_prepare_workspace_invite_acceptance(text)') IS NULL AS helper_absent;

SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema='public'
  AND (
    (table_name='workspace_memberships' AND column_name IN ('workspace_id','user_id','membership_status'))
    OR (table_name='workspace_invites' AND column_name IN ('id','workspace_id','email','status','token_hash','expires_at'))
    OR (table_name='workspaces' AND column_name IN ('id','member_limit'))
    OR (table_name='ttl_usage_reservations_v2' AND column_name IN (
      'workspace_id','quota_key','operation_key','operation_reference','requested_quantity','reservation_status','expires_at'
    ))
  )
ORDER BY table_name,column_name;

SELECT c.relname AS table_name,c.relrowsecurity AS rls_enabled,c.relforcerowsecurity AS force_rls
FROM pg_class c
WHERE c.relnamespace='public'::regnamespace
  AND c.relname IN ('workspace_invites','workspace_memberships','workspaces','ttl_usage_reservations_v2')
ORDER BY c.relname;

SELECT tablename,policyname,cmd,roles,qual,with_check
FROM pg_policies
WHERE schemaname='public'
  AND (
    (tablename='workspace_memberships' AND policyname='ttl_app_runtime_workspace_memberships_select')
    OR (tablename='ttl_usage_reservations_v2' AND policyname IN (
      'ttl_app_runtime_usage_reservations_select_v2',
      'ttl_app_runtime_usage_reservations_insert_v2',
      'ttl_app_runtime_usage_reservations_update_v2'
    ))
  )
ORDER BY tablename,policyname;

COMMIT;
