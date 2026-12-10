-- TTL Batch 4 read-only preflight. Target: br-tiny-night-aln5l5c9 only.
SELECT current_database() AS database_name, current_user AS role_name, current_setting('server_version') AS postgres_version;
SELECT lifecycle_status, count(*) AS rows FROM public.ttl_products_v2 GROUP BY lifecycle_status ORDER BY lifecycle_status;
SELECT lifecycle_status, count(*) AS rows FROM public.ttl_plan_versions_v2 GROUP BY lifecycle_status ORDER BY lifecycle_status;
SELECT lifecycle_status, count(*) AS rows FROM public.ttl_price_versions_v2 GROUP BY lifecycle_status ORDER BY lifecycle_status;
SELECT proposal_status, count(*) AS rows FROM public.ttl_plan_entitlement_values_v2 GROUP BY proposal_status ORDER BY proposal_status;
SELECT 'billing_accounts' AS object, count(*)::bigint AS rows FROM public.ttl_billing_accounts_v2
UNION ALL SELECT 'billing_account_workspaces', count(*) FROM public.ttl_billing_account_workspaces_v2
UNION ALL SELECT 'subscriptions', count(*) FROM public.ttl_subscriptions_v2
UNION ALL SELECT 'checkout_attempts', count(*) FROM public.ttl_checkout_attempts_v2
UNION ALL SELECT 'webhook_events', count(*) FROM public.ttl_paddle_webhook_events_v2
UNION ALL SELECT 'webhook_attempts', count(*) FROM public.ttl_paddle_webhook_attempts_v2
UNION ALL SELECT 'transactions', count(*) FROM public.ttl_billing_transactions_v2
UNION ALL SELECT 'invoices', count(*) FROM public.ttl_billing_invoices_v2
UNION ALL SELECT 'entitlement_grants', count(*) FROM public.ttl_entitlement_grants_v2
UNION ALL SELECT 'entitlement_snapshots', count(*) FROM public.ttl_entitlement_snapshots_v2
UNION ALL SELECT 'usage_reservations', count(*) FROM public.ttl_usage_reservations_v2
ORDER BY object;
