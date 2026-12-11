-- TTL Batch 2.1 | Billing Processor + Entitlement Materialization
-- READ ONLY. Execute as neondb_owner on production/neondb before migration.

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version,
       current_setting('server_version_num')::integer AS postgres_version_num;

SELECT t.table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS table_owner
FROM (VALUES
  ('ttl_billing_accounts_v2'),
  ('ttl_billing_account_workspaces_v2'),
  ('ttl_paddle_customers_v2'),
  ('ttl_checkout_attempts_v2'),
  ('ttl_subscriptions_v2'),
  ('ttl_billing_transactions_v2'),
  ('ttl_billing_invoices_v2'),
  ('ttl_billing_commands_v2'),
  ('ttl_paddle_webhook_events_v2'),
  ('ttl_paddle_webhook_attempts_v2'),
  ('ttl_billing_audit_events_v2'),
  ('ttl_entitlement_definitions_v2'),
  ('ttl_plan_entitlement_values_v2'),
  ('ttl_entitlement_resource_mappings_v2'),
  ('ttl_entitlement_grants_v2'),
  ('ttl_entitlement_snapshots_v2')
) AS t(table_name)
LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || t.table_name)
ORDER BY t.table_name;

SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolinherit, rolreplication, rolbypassrls, rolconnlimit
FROM pg_roles
WHERE rolname IN (
  'neondb_owner','ttl_app_runtime','ttl_billing_processor',
  'ttl_billing_processor_worker'
)
ORDER BY rolname;

SELECT
  (SELECT count(*) FROM public.workspaces) AS workspace_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2) AS account_workspace_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2
   WHERE mapping_status='active' AND effective_from <= now()
     AND (effective_until IS NULL OR effective_until > now())) AS effective_active_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2
   WHERE mapping_status='active' AND effective_until IS NOT NULL AND effective_until <= now()) AS expired_active_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2
   WHERE mapping_status='active' AND effective_from > now()) AS future_active_mapping_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 m
   JOIN public.ttl_billing_accounts_v2 a USING (billing_account_id)
   WHERE m.mapping_status='active' AND m.effective_from <= now()
     AND (m.effective_until IS NULL OR m.effective_until > now())
     AND a.account_status <> 'active') AS active_mapping_to_nonactive_account_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2 a
   WHERE NOT EXISTS (SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
                     WHERE m.billing_account_id=a.billing_account_id)) AS orphan_billing_account_count,
  (SELECT count(*) FROM (
     SELECT m.workspace_id
     FROM public.ttl_billing_account_workspaces_v2 m
     WHERE m.mapping_status='active' AND m.effective_from <= now()
       AND (m.effective_until IS NULL OR m.effective_until > now())
     GROUP BY m.workspace_id HAVING count(*) > 1
   ) duplicate_groups) AS duplicate_active_workspace_groups,
  (SELECT count(*) FROM public.workspaces w
   WHERE NOT EXISTS (
     SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
     JOIN public.ttl_billing_accounts_v2 a USING (billing_account_id)
     WHERE m.workspace_id=w.id AND m.mapping_status='active'
       AND m.effective_from <= now()
       AND (m.effective_until IS NULL OR m.effective_until > now())
       AND a.account_status='active'
   )) AS workspaces_without_effective_active_billing_account;

SELECT
  processor_member.rolname AS member_role,
  processor_parent.rolname AS granted_role,
  am.admin_option,
  am.inherit_option,
  am.set_option
FROM pg_auth_members am
JOIN pg_roles processor_parent ON processor_parent.oid = am.roleid
JOIN pg_roles processor_member ON processor_member.oid = am.member
WHERE processor_parent.rolname = 'ttl_billing_processor'
   OR processor_member.rolname = 'ttl_billing_processor'
   OR processor_parent.rolname = 'ttl_billing_processor_worker'
   OR processor_member.rolname = 'ttl_billing_processor_worker'
ORDER BY granted_role, member_role;

SELECT table_name, column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name IN ('ttl_checkout_attempts_v2','ttl_billing_commands_v2')
  AND column_name LIKE 'processor_%'
ORDER BY table_name, ordinal_position;

SELECT workspace_id, entitlement_key, grant_source, source_reference, count(*) AS duplicate_count
FROM public.ttl_entitlement_grants_v2
WHERE grant_source='plan_subscription' AND source_reference IS NOT NULL
GROUP BY workspace_id, entitlement_key, grant_source, source_reference
HAVING count(*) > 1
ORDER BY duplicate_count DESC, workspace_id, entitlement_key;

SELECT
  (SELECT count(*) FROM public.ttl_products_v2 WHERE lifecycle_status='published') AS published_products,
  (SELECT count(*) FROM public.ttl_plan_versions_v2 WHERE lifecycle_status='published') AS published_plan_versions,
  (SELECT count(*) FROM public.ttl_price_versions_v2 WHERE lifecycle_status='published') AS published_prices,
  (SELECT count(*) FROM public.ttl_price_versions_v2 WHERE lifecycle_status='published' AND paddle_price_id IS NOT NULL) AS published_prices_with_paddle_id,
  (SELECT count(*) FROM public.ttl_plan_entitlement_values_v2 WHERE proposal_status='proposed') AS proposed_plan_entitlement_values,
  (SELECT count(*) FROM public.ttl_plan_entitlement_values_v2 WHERE proposal_status='approved') AS approved_plan_entitlement_values;

SELECT to_regprocedure('public.ttl_billing_v2_create_workspace_account()') AS workspace_billing_trigger_function,
       EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='public.workspaces'::regclass
               AND tgname='trg_ttl_billing_v2_workspace_account' AND NOT tgisinternal) AS workspace_billing_trigger_exists;

SELECT
  has_table_privilege('ttl_app_runtime','public.ttl_billing_accounts_v2','UPDATE') AS runtime_can_update_billing_accounts,
  has_table_privilege('ttl_app_runtime','public.ttl_paddle_customers_v2','INSERT') AS runtime_can_insert_paddle_customers,
  has_table_privilege('ttl_app_runtime','public.ttl_subscriptions_v2','INSERT') AS runtime_can_insert_subscriptions,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','INSERT') AS runtime_can_insert_entitlement_grants,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_snapshots_v2','INSERT') AS runtime_can_insert_entitlement_snapshots;
