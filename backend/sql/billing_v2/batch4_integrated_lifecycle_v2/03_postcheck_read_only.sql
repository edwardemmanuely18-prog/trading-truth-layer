-- Read-only postcheck: expected grace columns = 3, constraint = 1, index = 1, function = 1.
SELECT column_name, data_type FROM information_schema.columns
WHERE table_schema='public' AND table_name='ttl_subscriptions_v2'
  AND column_name IN ('past_due_since','grace_period_ends_at','grace_expiry_processed_at')
ORDER BY column_name;
SELECT conname, pg_get_constraintdef(oid) AS definition FROM pg_constraint
WHERE conrelid='public.ttl_subscriptions_v2'::regclass AND conname='ck_ttl_subscription_grace_window_v2';
SELECT indexname, indexdef FROM pg_indexes
WHERE schemaname='public' AND tablename='ttl_subscriptions_v2' AND indexname='ix_ttl_subscription_grace_expiry_v2';
SELECT p.proname, has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS app_runtime_can_execute
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname='ttl_billing_v2_webhook_duplicate_matches';
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS force_rls
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname IN (
 'ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_checkout_attempts_v2',
 'ttl_subscriptions_v2','ttl_paddle_customers_v2','ttl_paddle_webhook_events_v2',
 'ttl_paddle_webhook_attempts_v2','ttl_billing_transactions_v2','ttl_billing_invoices_v2',
 'ttl_entitlement_grants_v2','ttl_entitlement_snapshots_v2','ttl_billing_commands_v2',
 'ttl_billing_outbox_v2','ttl_billing_reconciliation_runs_v2')
ORDER BY c.relname;
