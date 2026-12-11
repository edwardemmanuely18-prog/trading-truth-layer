-- TTL Billing 13 / Batch 3 production-promotion preflight
-- READ ONLY. Run only through the approved TTL Database Target Router.
-- This file does not approve commercial terms or authorize publication/activation.

BEGIN TRANSACTION READ ONLY;

-- 1. Database identity. Confirm the branch/target alias separately in the
-- Database Target Router report; PostgreSQL does not expose the Neon branch name.
SELECT
    current_database() AS database_name,
    current_user AS execution_role,
    current_setting('server_version') AS postgres_server_version,
    current_setting('transaction_read_only')::boolean AS transaction_is_read_only;

-- 2. Commercial lifecycle state. Published rows are necessary but not sufficient:
-- Paddle IDs, approved entitlement values, mappings and release approval are
-- separately checked below and in the external release record.
SELECT 'products' AS entity, lifecycle_status::text AS lifecycle_state, COUNT(*)::bigint AS row_count
FROM public.ttl_products_v2
GROUP BY lifecycle_status
UNION ALL
SELECT 'plan_versions', lifecycle_status::text, COUNT(*)::bigint
FROM public.ttl_plan_versions_v2
GROUP BY lifecycle_status
UNION ALL
SELECT 'price_versions', lifecycle_status::text, COUNT(*)::bigint
FROM public.ttl_price_versions_v2
GROUP BY lifecycle_status
UNION ALL
SELECT 'plan_entitlement_values', proposal_status::text, COUNT(*)::bigint
FROM public.ttl_plan_entitlement_values_v2
GROUP BY proposal_status
ORDER BY entity, lifecycle_state;

-- 3. Paid catalogue bindings. A row is eligible only when product, plan and
-- price are all currently published, effective, Paddle-linked and refer to a
-- paid commercial tier. This query is diagnostic, not a publication command.
SELECT
    p.plan_key,
    p.version_number,
    p.plan_version_id,
    p.lifecycle_status AS plan_status,
    p.paddle_product_id,
    pr.billing_interval,
    pr.price_version_id,
    pr.lifecycle_status AS price_status,
    pr.amount_minor,
    pr.currency,
    pr.paddle_price_id,
    (
      product.lifecycle_status = 'published'
      AND p.lifecycle_status = 'published'
      AND pr.lifecycle_status = 'published'
      AND (p.effective_from IS NULL OR p.effective_from <= now())
      AND (p.effective_until IS NULL OR p.effective_until > now())
      AND p.paddle_product_id IS NOT NULL
      AND pr.amount_minor IS NOT NULL
      AND pr.amount_minor > 0
      AND pr.paddle_price_id IS NOT NULL
      AND NOT EXISTS (
        SELECT 1
        FROM public.ttl_plan_entitlement_values_v2 pev
        WHERE pev.plan_version_id = p.plan_version_id
          AND pev.proposal_status <> 'approved'
      )
    ) AS currently_publishable_record
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_products_v2 product ON product.product_key = p.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id = p.plan_version_id
WHERE p.plan_key IN ('professional', 'firm', 'institutional')
ORDER BY p.plan_key, pr.billing_interval, p.version_number DESC;

-- 4. Entitlement definitions and resource mapping state.
SELECT lifecycle_status, enforcement_class, COUNT(*)::bigint AS definition_count
FROM public.ttl_entitlement_definitions_v2
GROUP BY lifecycle_status, enforcement_class
ORDER BY lifecycle_status, enforcement_class;

SELECT mapping_status, resource_type, COUNT(*)::bigint AS mapping_count
FROM public.ttl_entitlement_resource_mappings_v2
GROUP BY mapping_status, resource_type
ORDER BY mapping_status, resource_type;

-- Exact Billing-page mapping; a different validated mapping is not sufficient.
SELECT
    d.entitlement_key,
    d.lifecycle_status AS definition_status,
    d.enforcement_class,
    m.resource_type,
    m.resource_key,
    m.mapping_status
FROM public.ttl_entitlement_definitions_v2 d
LEFT JOIN public.ttl_entitlement_resource_mappings_v2 m
  ON m.entitlement_id = d.entitlement_id
WHERE d.entitlement_key = 'feature.administration.page.billings.access';

-- Quota crosswalk. Missing or unverified mappings remain release blockers.
SELECT
    d.entitlement_key,
    d.lifecycle_status AS definition_status,
    m.resource_type,
    m.resource_key,
    COALESCE(m.mapping_status, 'no_mapping') AS mapping_status,
    COUNT(pev.plan_version_id)::bigint AS plan_value_rows,
    COUNT(pev.plan_version_id) FILTER (WHERE pev.proposal_status = 'approved')::bigint AS approved_plan_values,
    COUNT(pev.plan_version_id) FILTER (WHERE pev.proposal_status = 'proposed')::bigint AS proposed_plan_values
FROM public.ttl_entitlement_definitions_v2 d
LEFT JOIN public.ttl_entitlement_resource_mappings_v2 m
  ON m.entitlement_id = d.entitlement_id
LEFT JOIN public.ttl_plan_entitlement_values_v2 pev
  ON pev.entitlement_id = d.entitlement_id
WHERE d.enforcement_class = 'quota'
GROUP BY d.entitlement_key, d.lifecycle_status, m.resource_type, m.resource_key, m.mapping_status
ORDER BY d.entitlement_key;

-- Reserved/not-implemented definitions must not have mappings or plan values.
SELECT
    d.entitlement_key,
    d.lifecycle_status,
    COUNT(DISTINCT m.entitlement_id)::bigint AS mapping_rows,
    COUNT(DISTINCT pev.entitlement_id)::bigint AS plan_value_rows
FROM public.ttl_entitlement_definitions_v2 d
LEFT JOIN public.ttl_entitlement_resource_mappings_v2 m
  ON m.entitlement_id = d.entitlement_id
LEFT JOIN public.ttl_plan_entitlement_values_v2 pev
  ON pev.entitlement_id = d.entitlement_id
WHERE d.lifecycle_status = 'reserved_not_implemented'
GROUP BY d.entitlement_key, d.lifecycle_status
HAVING COUNT(DISTINCT m.entitlement_id) > 0
    OR COUNT(DISTINCT pev.entitlement_id) > 0
ORDER BY d.entitlement_key;

-- 5. Workspace billing-account mappings. Any workspace with more than one
-- currently effective active account mapping must be resolved before activation.
SELECT
    w.id AS workspace_id,
    COUNT(*) FILTER (
      WHERE m.mapping_status = 'active'
        AND m.effective_from <= now()
        AND (m.effective_until IS NULL OR m.effective_until > now())
        AND a.account_status = 'active'
    )::bigint AS effective_active_account_mappings
FROM public.workspaces w
LEFT JOIN public.ttl_billing_account_workspaces_v2 m
  ON m.workspace_id = w.id
LEFT JOIN public.ttl_billing_accounts_v2 a
  ON a.billing_account_id = m.billing_account_id
GROUP BY w.id
HAVING COUNT(*) FILTER (
      WHERE m.mapping_status = 'active'
        AND m.effective_from <= now()
        AND (m.effective_until IS NULL OR m.effective_until > now())
        AND a.account_status = 'active'
    ) <> 1
ORDER BY w.id;

-- 6. Effective-grant conflicts. The same workspace/key may not have
-- overlapping active or scheduled grants.
SELECT
    a.workspace_id,
    a.entitlement_key,
    a.entitlement_grant_id AS grant_a,
    b.entitlement_grant_id AS grant_b,
    a.grant_status AS status_a,
    b.grant_status AS status_b
FROM public.ttl_entitlement_grants_v2 a
JOIN public.ttl_entitlement_grants_v2 b
  ON b.workspace_id = a.workspace_id
 AND b.entitlement_key = a.entitlement_key
 AND b.entitlement_grant_id > a.entitlement_grant_id
WHERE a.grant_status IN ('active', 'scheduled')
  AND b.grant_status IN ('active', 'scheduled')
  AND a.effective_from < COALESCE(b.effective_until, 'infinity'::timestamptz)
  AND b.effective_from < COALESCE(a.effective_until, 'infinity'::timestamptz)
ORDER BY a.workspace_id, a.entitlement_key;

-- 7. Billing lifecycle inventory. Empty queues are valid; unexpected pending
-- records and live provider activity are not silently discarded by this preflight.
SELECT 'subscriptions' AS entity, COUNT(*)::bigint AS row_count FROM public.ttl_subscriptions_v2
UNION ALL SELECT 'paddle_customers', COUNT(*)::bigint FROM public.ttl_paddle_customers_v2
UNION ALL SELECT 'checkout_attempts', COUNT(*)::bigint FROM public.ttl_checkout_attempts_v2
UNION ALL SELECT 'paddle_webhook_events', COUNT(*)::bigint FROM public.ttl_paddle_webhook_events_v2
UNION ALL SELECT 'billing_commands', COUNT(*)::bigint FROM public.ttl_billing_commands_v2
UNION ALL SELECT 'billing_outbox', COUNT(*)::bigint FROM public.ttl_billing_outbox_v2
UNION ALL SELECT 'invoices', COUNT(*)::bigint FROM public.ttl_billing_invoices_v2
UNION ALL SELECT 'transactions', COUNT(*)::bigint FROM public.ttl_billing_transactions_v2
UNION ALL SELECT 'entitlement_grants', COUNT(*)::bigint FROM public.ttl_entitlement_grants_v2
UNION ALL SELECT 'entitlement_snapshots', COUNT(*)::bigint FROM public.ttl_entitlement_snapshots_v2
ORDER BY entity;

-- 8. RLS/FORCE RLS posture for the Billing V2 and Entitlements V2 trust boundary.
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind IN ('r', 'p')
  AND c.relname IN (
    'ttl_billing_accounts_v2',
    'ttl_billing_account_workspaces_v2',
    'ttl_billing_invoices_v2',
    'ttl_billing_transactions_v2',
    'ttl_subscriptions_v2',
    'ttl_checkout_attempts_v2',
    'ttl_paddle_customers_v2',
    'ttl_paddle_webhook_events_v2',
    'ttl_billing_commands_v2',
    'ttl_billing_outbox_v2',
    'ttl_entitlement_definitions_v2',
    'ttl_entitlement_grants_v2',
    'ttl_entitlement_resource_mappings_v2',
    'ttl_entitlement_snapshots_v2',
    'ttl_plan_entitlement_values_v2',
    'ttl_usage_events_v2',
    'ttl_usage_reservations_v2',
    'ttl_usage_aggregates_v2',
    'ttl_billing_reconciliation_runs_v2'
  )
ORDER BY c.relname;

COMMIT;
