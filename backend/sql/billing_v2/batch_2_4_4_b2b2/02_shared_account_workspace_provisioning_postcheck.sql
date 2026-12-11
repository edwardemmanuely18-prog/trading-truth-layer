-- TTL Batch 2.4.4 | B2B2A | Read-only postcheck
-- Run only against ttl244_acceptance as neondb_owner after the apply script.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;

DO $b2b2a_postcheck_guard$
BEGIN
  IF current_database() <> 'ttl244_acceptance' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'B2B2A postcheck requires ttl244_acceptance as neondb_owner';
  END IF;
END
$b2b2a_postcheck_guard$;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('server_version') AS postgres_version;

SELECT c.relname AS table_name,
       r.rolname AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_roles r ON r.oid = c.relowner
WHERE n.nspname = 'public'
  AND c.relname = 'ttl_workspace_billing_context_v2';

SELECT p.oid::regprocedure AS function_signature,
       r.rolname AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_can_execute,
       EXISTS (
         SELECT 1
         FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
         WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
       ) AS public_can_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
JOIN pg_roles r ON r.oid = p.proowner
WHERE n.nspname = 'public'
  AND p.proname IN (
    'ttl_billing_v2_create_workspace_account',
    'ttl_create_workspace_with_owner_in_billing_account'
  )
ORDER BY p.proname;

SELECT tg.tgname AS trigger_name,
       pg_get_triggerdef(tg.oid, true) AS trigger_definition,
       p.oid::regprocedure AS trigger_function,
       r.rolname AS function_owner,
       p.prosecdef AS security_definer
FROM pg_trigger tg
JOIN pg_proc p ON p.oid = tg.tgfoid
JOIN pg_roles r ON r.oid = p.proowner
WHERE tg.tgrelid = 'public.workspaces'::regclass
  AND tg.tgname = 'trg_ttl_billing_v2_workspace_account'
  AND NOT tg.tgisinternal;

SELECT schemaname, tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'ttl_workspace_billing_context_v2'
ORDER BY policyname;

SELECT to_regprocedure('public.ttl_create_workspace_with_owner(text,integer)') IS NOT NULL
         AS original_workspace_helper_preserved,
       to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)') IS NOT NULL
         AS shared_account_workspace_helper_present,
       to_regprocedure('public.ttl_entitlements_v22_count_account_workspaces()') IS NOT NULL
         AS account_workspace_count_adapter_preserved,
       to_regprocedure('public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid)') IS NOT NULL
         AS account_reservation_aggregate_preserved;

SELECT
  position('billing_account_promoted_to_organization' IN pg_get_functiondef(
    to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)')
  )) > 0 AS quota_gated_account_promotion_present,
  position('ttl_entitlements_v22_count_account_workspaces' IN pg_get_functiondef(
    to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)')
  )) > 0 AS account_capacity_recheck_present,
  position('g.domain_key = ''administration''' IN pg_get_functiondef(
    to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)')
  )) > 0
  AND position('g.action_key = ''administer''' IN pg_get_functiondef(
    to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)')
  )) > 0 AS separate_administration_action_contract_present,
  position('workspace_insert_trigger' IN pg_get_functiondef(
    to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
  )) > 0 AS original_standalone_workspace_branch_preserved,
  position('workspace_billing_account_associated' IN pg_get_functiondef(
    to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
  )) > 0 AS shared_account_mapping_audit_present;

COMMIT;
