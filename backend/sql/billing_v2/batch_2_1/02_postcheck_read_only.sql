-- TTL Batch 2.1 | READ ONLY postcheck. Execute as neondb_owner after 01.

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version;

SELECT table_name, column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema='public'
  AND ((table_name='ttl_billing_accounts_v2' AND column_name='paddle_customer_create_started_at')
    OR (table_name='ttl_checkout_attempts_v2' AND column_name LIKE 'processor_%')
    OR (table_name='ttl_checkout_attempts_v2' AND column_name IN ('customer_create_started_at','provider_request_started_at','last_processor_error_code'))
    OR (table_name='ttl_billing_commands_v2' AND column_name LIKE 'processor_%')
    OR (table_name='ttl_billing_commands_v2' AND column_name='last_processor_error_code'))
ORDER BY table_name, ordinal_position;

SELECT indexname, tablename, indexdef
FROM pg_indexes
WHERE schemaname='public'
  AND indexname IN (
    'ix_ttl_checkout_processor_queue_v21',
    'ix_ttl_checkout_processor_lease_v21',
    'ix_ttl_commands_processor_queue_v21',
    'ix_ttl_commands_processor_lease_v21',
    'uq_ttl_plan_subscription_entitlement_grant_v21'
  )
ORDER BY indexname;

SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolinherit, rolreplication, rolbypassrls, rolconnlimit
FROM pg_roles
WHERE rolname IN ('ttl_app_runtime','ttl_billing_processor','ttl_billing_processor_worker')
ORDER BY rolname;

SELECT member_role.rolname AS member_role,
       granted_role.rolname AS granted_role,
       am.admin_option, am.inherit_option, am.set_option
FROM pg_auth_members am
JOIN pg_roles granted_role ON granted_role.oid=am.roleid
JOIN pg_roles member_role ON member_role.oid=am.member
WHERE granted_role.rolname='ttl_billing_processor'
   OR member_role.rolname='ttl_billing_processor'
   OR granted_role.rolname='ttl_billing_processor_worker'
   OR member_role.rolname='ttl_billing_processor_worker'
ORDER BY granted_role, member_role;

SELECT table_name, relrowsecurity AS rls_enabled,
       relforcerowsecurity AS force_rls,
       pg_get_userbyid(relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
    'ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2',
    'ttl_paddle_customers_v2','ttl_checkout_attempts_v2',
    'ttl_subscriptions_v2','ttl_billing_transactions_v2',
    'ttl_billing_invoices_v2','ttl_billing_commands_v2',
    'ttl_paddle_webhook_events_v2','ttl_paddle_webhook_attempts_v2',
    'ttl_billing_audit_events_v2','ttl_entitlement_definitions_v2',
    'ttl_plan_entitlement_values_v2','ttl_entitlement_resource_mappings_v2',
    'ttl_entitlement_grants_v2','ttl_entitlement_snapshots_v2'
  )
ORDER BY table_name;

SELECT
  (SELECT count(*) FROM public.workspaces) AS workspace_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2
   WHERE mapping_status='active' AND effective_from <= now()
     AND (effective_until IS NULL OR effective_until > now())) AS effective_active_mapping_count,
  (SELECT count(*) FROM public.ttl_checkout_attempts_v2 WHERE processor_status='queued') AS queued_checkout_count,
  (SELECT count(*) FROM public.ttl_billing_commands_v2 WHERE processor_status='queued') AS queued_command_count,
  (SELECT count(*) FROM public.ttl_paddle_webhook_events_v2 WHERE processing_status IN ('received','retry')) AS pending_webhook_count,
  (SELECT count(*) FROM public.ttl_entitlement_grants_v2 WHERE grant_source='plan_subscription' AND grant_status='active') AS active_subscription_grant_count,
  (SELECT count(*) FROM public.ttl_entitlement_snapshots_v2) AS entitlement_snapshot_count;

SELECT workspace_id, entitlement_key, grant_source, source_reference, count(*) AS duplicate_count
FROM public.ttl_entitlement_grants_v2
WHERE grant_source='plan_subscription' AND source_reference IS NOT NULL
GROUP BY workspace_id, entitlement_key, grant_source, source_reference
HAVING count(*) > 1;
