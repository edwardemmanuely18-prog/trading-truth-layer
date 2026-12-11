-- TTL Billing V2 | Batch 2.0 | Read-only workspace billing account postcheck
SELECT current_database() AS database_name, current_user AS execution_role;

SELECT
  (SELECT count(*) FROM public.workspaces) AS workspace_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2 WHERE account_type='workspace' AND account_status='active') AS active_workspace_accounts,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 WHERE mapping_status='active'
      AND effective_from <= now() AND (effective_until IS NULL OR effective_until > now())) AS effective_active_mappings,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 WHERE mapping_status='active' AND effective_from > now()) AS future_active_mappings,
  (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 m JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id WHERE m.mapping_status='active' AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now()) AND ba.account_status <> 'active') AS active_mappings_to_nonactive_accounts,
  (SELECT count(*) FROM public.workspaces w WHERE NOT EXISTS (
      SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
      JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id
      WHERE m.workspace_id=w.id AND m.mapping_status='active' AND ba.account_status='active'
        AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now())
  )) AS workspaces_without_active_billing_account,
  (SELECT count(*) FROM (
      SELECT workspace_id FROM public.ttl_billing_account_workspaces_v2
      WHERE mapping_status='active' GROUP BY workspace_id HAVING count(*) > 1
  ) d) AS duplicate_active_workspace_mappings,
  (SELECT count(*) FROM public.ttl_billing_accounts_v2 ba WHERE NOT EXISTS (
      SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m WHERE m.billing_account_id=ba.billing_account_id
  )) AS orphan_billing_accounts;

SELECT w.id AS workspace_id, w.name AS workspace_name,
       ba.billing_account_id, ba.account_type, ba.account_status,
       m.mapping_status, m.effective_from, m.effective_until
FROM public.workspaces w
LEFT JOIN public.ttl_billing_account_workspaces_v2 m
  ON m.workspace_id=w.id AND m.mapping_status='active'
 AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now())
LEFT JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id
ORDER BY w.id;

SELECT event_key, event_source, count(*) AS event_count
FROM public.ttl_billing_audit_events_v2
WHERE event_key IN ('workspace_billing_account_created','workspace_billing_account_bootstrapped')
GROUP BY event_key, event_source ORDER BY event_key, event_source;

SELECT tgname AS trigger_name, tgenabled AS enabled, tgfoid::regprocedure::text AS trigger_function
FROM pg_trigger
WHERE tgrelid='public.workspaces'::regclass AND NOT tgisinternal
  AND tgname='trg_ttl_billing_v2_workspace_account';

SELECT schemaname, tablename, policyname, roles, cmd
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_billing_audit_events_v2')
  AND policyname='ttl_neondb_owner_insert_v2'
ORDER BY tablename;

-- The following counts should remain zero after account bootstrap.
SELECT
  (SELECT count(*) FROM public.ttl_paddle_customers_v2) AS paddle_customers,
  (SELECT count(*) FROM public.ttl_subscriptions_v2) AS subscriptions,
  (SELECT count(*) FROM public.ttl_billing_transactions_v2) AS transactions,
  (SELECT count(*) FROM public.ttl_billing_invoices_v2) AS invoices,
  (SELECT count(*) FROM public.ttl_entitlement_grants_v2) AS entitlement_grants,
  (SELECT count(*) FROM public.ttl_entitlement_snapshots_v2) AS entitlement_snapshots;
