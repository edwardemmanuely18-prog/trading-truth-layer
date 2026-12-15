-- TTL V2 Billing & Entitlements | Batch 3.1 | Workspace entitlement reconciliation
-- READ-ONLY PREFLIGHT. Run in production neondb as neondb_owner.
-- Do not run the apply file unless every result is reviewed and accepted.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='60s';
SET LOCAL lock_timeout='3s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_setting('server_version') AS postgres_version;

SELECT
  to_regclass('public.ttl_entitlement_grants_v2') IS NOT NULL AS grants_table_present,
  to_regclass('public.ttl_entitlement_definitions_v2') IS NOT NULL AS definitions_table_present,
  to_regclass('public.ttl_entitlement_resource_mappings_v2') IS NOT NULL AS mappings_table_present,
  to_regclass('public.ttl_plan_versions_v2') IS NOT NULL AS plans_table_present,
  to_regclass('public.ttl_plan_entitlement_values_v2') IS NOT NULL AS plan_values_table_present,
  to_regclass('public.ttl_price_versions_v2') IS NOT NULL AS prices_table_present,
  to_regclass('public.ttl_products_v2') IS NOT NULL AS products_table_present,
  to_regclass('public.ttl_subscriptions_v2') IS NOT NULL AS subscriptions_table_present,
  to_regclass('public.ttl_billing_account_workspaces_v2') IS NOT NULL AS workspace_billing_map_present,
  to_regclass('public.ttl_billing_accounts_v2') IS NOT NULL AS billing_accounts_present,
  to_regclass('public.ttl_billing_audit_events_v2') IS NOT NULL AS billing_audit_present,
  to_regclass('public.workspace_memberships') IS NOT NULL AS membership_table_present,
  to_regclass('public.workspace_member_access_assignments') IS NOT NULL AS access_assignments_present;

SELECT
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','SELECT') AS api_can_read_grants,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','INSERT') AS api_can_insert_grants,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','UPDATE') AS api_can_update_grants,
  has_table_privilege('ttl_billing_processor_worker','public.ttl_entitlement_grants_v2','SELECT') AS processor_can_read_grants,
  has_table_privilege('ttl_billing_processor_worker','public.ttl_entitlement_grants_v2','INSERT') AS processor_can_insert_grants,
  has_table_privilege('ttl_billing_processor_worker','public.ttl_entitlement_grants_v2','UPDATE') AS processor_can_update_grants,
  pg_has_role('ttl_billing_processor_worker','ttl_billing_processor','member') AS processor_has_group_role,
  to_regprocedure('public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer)') IS NULL AS materializer_function_absent,
  to_regclass('public.uq_ttl_contract_entitlement_grant_workspace_v2') IS NULL AS contract_grant_unique_index_absent;

SELECT c.relname AS table_name,c.relrowsecurity AS rls_enabled,c.relforcerowsecurity AS force_rls
FROM pg_class c
WHERE c.relnamespace='public'::regnamespace
  AND c.relname IN (
    'ttl_entitlement_grants_v2',
    'ttl_entitlement_snapshots_v2',
    'ttl_billing_account_workspaces_v2'
  )
ORDER BY c.relname;

SELECT count(*) AS duplicate_contract_source_groups
FROM (
  SELECT workspace_id,entitlement_key,source_reference
  FROM public.ttl_entitlement_grants_v2
  WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%'
  GROUP BY workspace_id,entitlement_key,source_reference
  HAVING count(*)>1
) duplicate_groups;

SELECT p.plan_version_id::text,p.product_key,p.plan_key,p.version_number,
       p.lifecycle_status AS plan_status,product.lifecycle_status AS product_status,
       count(DISTINCT price.price_version_id) AS published_zero_price_versions,
       count(DISTINCT pev.entitlement_id) AS plan_entitlement_value_count,
       count(DISTINCT pev.entitlement_id) FILTER(WHERE pev.proposal_status='approved') AS approved_value_count,
       count(DISTINCT pev.entitlement_id) FILTER(WHERE pev.proposal_status='approved'
         AND d.lifecycle_status='active'
         AND (d.enforcement_class NOT IN ('page_access','operation','quota')
           OR EXISTS (
             SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
             WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
           ))) AS eligible_value_count,
       bool_or(
         d.entitlement_key='feature.dashboard.access'
         AND pev.proposal_status='approved'
         AND d.lifecycle_status='active'
         AND pev.entitlement_value='true'::jsonb
       ) AS dashboard_root_included,
       bool_or(
         d.entitlement_key='feature.dashboard.analytics.core'
         AND pev.proposal_status='approved'
         AND d.lifecycle_status='active'
         AND pev.entitlement_value='true'::jsonb
       ) AS dashboard_core_analytics_included
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_products_v2 product ON product.product_key=p.product_key
JOIN public.ttl_price_versions_v2 price ON price.plan_version_id=p.plan_version_id
  AND price.lifecycle_status='published'
  AND price.amount_minor=0
  AND price.currency='USD'
JOIN public.ttl_plan_entitlement_values_v2 pev ON pev.plan_version_id=p.plan_version_id
JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
WHERE p.product_key='ttl_platform' AND p.plan_key='sandbox'
  AND p.lifecycle_status='published' AND product.lifecycle_status='published'
GROUP BY p.plan_version_id,p.product_key,p.plan_key,p.version_number,p.lifecycle_status,product.lifecycle_status
ORDER BY p.version_number DESC;

SELECT m.workspace_id,w.plan_code,w.billing_status,w.is_internal_workspace,
       m.billing_account_id::text,m.mapping_status,m.effective_from,m.effective_until,
       a.account_status,
       count(DISTINCT s.subscription_id) FILTER(WHERE s.subscription_status IN ('active','trialing')) AS active_or_trialing_subscriptions,
       count(DISTINCT s.subscription_id) FILTER(WHERE s.subscription_status='past_due'
         AND s.grace_period_ends_at>now()) AS in_grace_subscriptions,
       count(DISTINCT g.entitlement_grant_id) FILTER(WHERE g.grant_status='active') AS active_entitlement_grants,
       count(DISTINCT g.entitlement_grant_id) FILTER(WHERE g.grant_source='contract'
         AND g.source_reference LIKE 'ttl-sandbox-v2:%'
         AND g.grant_status='active') AS active_sandbox_contract_grants
FROM public.ttl_billing_account_workspaces_v2 m
JOIN public.workspaces w ON w.id=m.workspace_id
JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
LEFT JOIN public.ttl_subscriptions_v2 s ON s.billing_account_id=m.billing_account_id
LEFT JOIN public.ttl_entitlement_grants_v2 g ON g.workspace_id=m.workspace_id
WHERE m.workspace_id IN (1,2)
GROUP BY m.workspace_id,w.plan_code,w.billing_status,w.is_internal_workspace,
         m.billing_account_id,m.mapping_status,m.effective_from,m.effective_until,a.account_status
ORDER BY m.workspace_id;

SELECT count(*) AS sandbox_dashboard_entitlement_value_rows,
       count(*) FILTER(WHERE pev.entitlement_value='true'::jsonb) AS true_value_rows
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_plan_entitlement_values_v2 pev ON pev.plan_version_id=p.plan_version_id
JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
WHERE p.product_key='ttl_platform' AND p.plan_key='sandbox'
  AND d.entitlement_key IN (
    'feature.dashboard.access',
    'feature.dashboard.analytics.core',
    'feature.dashboard.analytics.advanced'
  );

COMMIT;
