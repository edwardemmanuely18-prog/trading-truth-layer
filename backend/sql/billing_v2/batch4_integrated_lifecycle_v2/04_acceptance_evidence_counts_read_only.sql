SELECT 'checkout_attempts' AS object, checkout_status AS state, count(*)::bigint AS rows FROM public.ttl_checkout_attempts_v2 GROUP BY checkout_status
UNION ALL SELECT 'subscriptions', subscription_status, count(*) FROM public.ttl_subscriptions_v2 GROUP BY subscription_status
UNION ALL SELECT 'webhook_events', processing_status, count(*) FROM public.ttl_paddle_webhook_events_v2 GROUP BY processing_status
UNION ALL SELECT 'transactions', transaction_status, count(*) FROM public.ttl_billing_transactions_v2 GROUP BY transaction_status
UNION ALL SELECT 'invoices', invoice_status, count(*) FROM public.ttl_billing_invoices_v2 GROUP BY invoice_status
UNION ALL SELECT 'entitlement_grants', grant_status, count(*) FROM public.ttl_entitlement_grants_v2 GROUP BY grant_status
UNION ALL SELECT 'entitlement_snapshots', calculation_version, count(*) FROM public.ttl_entitlement_snapshots_v2 GROUP BY calculation_version
ORDER BY object,state;
