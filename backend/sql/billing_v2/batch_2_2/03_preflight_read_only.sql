-- TTL V2 | Batch 2.2 Entitlements & Usage Enforcement
-- READ ONLY. Run on production/neondb as neondb_owner after price correction postcheck.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO public;

-- RESULT 1: Database identity and Batch 2.0 bootstrap completion.
SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version,
       pg_has_role(current_user, 'neon_superuser', 'MEMBER') AS executor_is_neon_superuser_member,
       to_regprocedure('public.ttl_billing_v2_create_workspace_account()') IS NOT NULL AS workspace_account_function_exists,
       EXISTS (
         SELECT 1 FROM pg_trigger
         WHERE tgrelid = 'public.workspaces'::regclass
           AND NOT tgisinternal
           AND tgname = 'trg_ttl_billing_v2_workspace_account'
           AND tgfoid = to_regprocedure('public.ttl_billing_v2_create_workspace_account()')
       ) AS workspace_account_trigger_installed;

-- RESULT 2: Workspace/account mapping invariant. Expected one effective active mapping per workspace.
SELECT (SELECT count(*) FROM public.workspaces) AS workspace_count,
       (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
       (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2) AS mapping_count,
       (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 m
         WHERE m.mapping_status='active' AND m.effective_from<=now()
           AND (m.effective_until IS NULL OR m.effective_until>now())) AS effective_active_mapping_rows,
       (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2 m
         JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
         WHERE m.mapping_status='active' AND m.effective_from <= now()
           AND (m.effective_until IS NULL OR m.effective_until > now())
           AND a.account_status='active') AS effective_active_mapping_count,
       (SELECT count(*) FROM public.workspaces w WHERE NOT EXISTS (
         SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
         JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
         WHERE m.workspace_id=w.id AND m.mapping_status='active'
           AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now())
           AND a.account_status='active'
       )) AS workspaces_without_effective_active_mapping,
       (SELECT count(*) FROM (
         SELECT m.workspace_id FROM public.ttl_billing_account_workspaces_v2 m
         WHERE m.mapping_status='active' AND m.effective_from<=now()
           AND (m.effective_until IS NULL OR m.effective_until>now())
         GROUP BY m.workspace_id HAVING count(*)<>1
       ) ambiguous) AS workspaces_with_nonunique_effective_mapping,
       (SELECT count(*) FROM public.ttl_billing_accounts_v2 a WHERE a.account_status='active' AND NOT EXISTS (
         SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
         WHERE m.billing_account_id=a.billing_account_id AND m.mapping_status='active'
           AND m.effective_from<=now() AND (m.effective_until IS NULL OR m.effective_until>now())
       )) AS billing_accounts_without_active_mapping;

-- RESULT 3: Required processor identities and memberships.
SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
       r.rolinherit, r.rolreplication, r.rolbypassrls, r.rolconnlimit,
       COALESCE(m.memberships, '[]'::jsonb) AS memberships
FROM pg_roles r
LEFT JOIN LATERAL (
  SELECT jsonb_agg(jsonb_build_object(
    'granted_role', parent.rolname,
    'admin_option', am.admin_option,
    'inherit_option', am.inherit_option,
    'set_option', am.set_option
  ) ORDER BY parent.rolname) AS memberships
  FROM pg_auth_members am
  JOIN pg_roles parent ON parent.oid=am.roleid
  WHERE am.member=r.oid
) m ON true
WHERE r.rolname IN ('ttl_app_runtime','ttl_billing_processor','ttl_billing_processor_worker')
ORDER BY r.rolname;

-- RESULT 4: Membership edges for the processor capability.
SELECT member.rolname AS member_role,
       granted.rolname AS granted_role,
       am.admin_option, am.inherit_option, am.set_option
FROM pg_auth_members am
JOIN pg_roles granted ON granted.oid=am.roleid
JOIN pg_roles member ON member.oid=am.member
WHERE granted.rolname='ttl_billing_processor'
   OR member.rolname='ttl_billing_processor'
ORDER BY granted.rolname, member.rolname;

-- RESULT 5: Baseline forced-RLS state on entitlement and usage tables.
SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relkind IN ('r','p')
  AND c.relname IN (
    'ttl_entitlement_definitions_v2','ttl_plan_entitlement_values_v2',
    'ttl_entitlement_resource_mappings_v2','ttl_entitlement_grants_v2',
    'ttl_entitlement_snapshots_v2','ttl_usage_events_v2',
    'ttl_usage_reservations_v2','ttl_usage_aggregates_v2',
    'ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2'
  )
ORDER BY c.relname;

-- RESULT 6: Existing runtime reservation-column update boundary before Batch 2.2.
SELECT has_table_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','UPDATE') AS runtime_has_table_level_update,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','committed_quantity','UPDATE') AS runtime_can_update_committed_quantity,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','reservation_status','UPDATE') AS runtime_can_update_status,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','finalized_at','UPDATE') AS runtime_can_update_finalized_at;

-- RESULT 7: Draft catalogue prices must match the approved user-supplied price direction; no Paddle IDs yet.
SELECT p.plan_key, pr.billing_interval, pr.currency, pr.amount_minor,
       pr.lifecycle_status AS price_status, pr.paddle_price_id,
       p.lifecycle_status AS plan_status, prod.lifecycle_status AS product_status
FROM public.ttl_products_v2 prod
JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
WHERE prod.product_key='ttl_platform' AND p.version_number=1
  AND p.plan_key IN ('sandbox','professional','firm','institutional')
ORDER BY CASE p.plan_key WHEN 'sandbox' THEN 1 WHEN 'professional' THEN 2 WHEN 'firm' THEN 3 ELSE 4 END,
         CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END;

-- RESULT 8: Plan-value lifecycle and resource validation baseline. Proposed values must remain proposed here.
SELECT pev.proposal_status, d.entitlement_type, d.enforcement_class,
       count(*) AS value_count
FROM public.ttl_plan_entitlement_values_v2 pev
JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
GROUP BY pev.proposal_status, d.entitlement_type, d.enforcement_class
ORDER BY pev.proposal_status, d.entitlement_type, d.enforcement_class;

SELECT d.entitlement_key, d.lifecycle_status,
       count(*) FILTER (WHERE rm.mapping_status='validated') AS validated_resource_mappings,
       count(*) FILTER (WHERE rm.mapping_status='unverified') AS unverified_resource_mappings
FROM public.ttl_entitlement_definitions_v2 d
LEFT JOIN public.ttl_entitlement_resource_mappings_v2 rm ON rm.entitlement_id=d.entitlement_id
WHERE d.entitlement_type='quota'
GROUP BY d.entitlement_key,d.lifecycle_status
ORDER BY d.entitlement_key;

-- RESULT 9: Current use/ledger baseline. No rows are changed by this check.
SELECT (SELECT count(*) FROM public.ttl_usage_events_v2) AS usage_event_count,
       (SELECT count(*) FROM public.ttl_usage_reservations_v2) AS usage_reservation_count,
       (SELECT count(*) FROM public.ttl_usage_aggregates_v2) AS usage_aggregate_count,
       (SELECT count(*) FROM public.ttl_entitlement_grants_v2) AS entitlement_grant_count,
       (SELECT count(*) FROM public.ttl_entitlement_snapshots_v2) AS entitlement_snapshot_count;

-- RESULT 10: New Batch 2.2 schema names must be unused before applying the one-time extension.
SELECT
  EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_entitlement_definitions_v2' AND column_name='quota_window') AS quota_window_already_exists,
  EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_usage_reservations_v2' AND column_name='billing_account_id') AS reservation_billing_account_already_exists,
  EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_usage_reservations_v2' AND column_name='committed_event_id') AS reservation_event_link_already_exists,
  to_regprocedure('public.ttl_entitlements_v22_count_account_workspaces()') IS NOT NULL AS account_workspace_count_function_already_exists,
  to_regprocedure('public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid)') IS NOT NULL AS account_workspace_reservations_function_already_exists,
  to_regclass('public.ix_ttl_usage_events_meter_v22') IS NOT NULL AS usage_meter_index_already_exists,
  to_regclass('public.ix_ttl_usage_reservations_meter_v22') IS NOT NULL AS reservation_meter_index_already_exists;

-- RESULT: Batch 2.2 function names must be unused before migration.
SELECT p.oid::regprocedure AS existing_batch_2_2_function
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN (
  'ttl_entitlements_v22_count_account_workspaces',
  'ttl_entitlements_v22_sum_account_workspace_reservations'
);
COMMIT;

