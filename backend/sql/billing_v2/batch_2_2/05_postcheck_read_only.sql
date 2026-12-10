-- TTL V2 | Batch 2.2 Entitlements & Usage Enforcement
-- READ ONLY. Run after 04_schema_and_privileges.sql on production/neondb as neondb_owner.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO public;

-- RESULT 1: Execution identity and flags are intentionally not altered by SQL.
SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version;

-- RESULT 2: Corrected draft pricing. Expected 8 rows and all statuses draft/Paddle IDs NULL.
SELECT p.plan_key, pr.billing_interval, pr.currency, pr.amount_minor,
       (pr.amount_minor::numeric / 100)::numeric(12,2) AS amount_usd,
       pr.lifecycle_status AS price_status, pr.paddle_price_id,
       p.lifecycle_status AS plan_status, prod.lifecycle_status AS product_status,
       CASE
         WHEN p.plan_key='sandbox' AND pr.amount_minor=0 THEN 'PASS'
         WHEN p.plan_key='professional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END THEN 'PASS'
         WHEN p.plan_key='firm' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END THEN 'PASS'
         WHEN p.plan_key='institutional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END THEN 'PASS'
         ELSE 'FAIL'
       END AS requested_price_check
FROM public.ttl_products_v2 prod
JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
WHERE prod.product_key='ttl_platform' AND p.version_number=1
  AND p.plan_key IN ('sandbox','professional','firm','institutional')
ORDER BY CASE p.plan_key WHEN 'sandbox' THEN 1 WHEN 'professional' THEN 2 WHEN 'firm' THEN 3 ELSE 4 END,
         CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END;

-- RESULT 3: Every quota definition has an explicit window; non-quota definitions remain NULL.
SELECT entitlement_key, entitlement_type, value_type, enforcement_class,
       lifecycle_status, quota_window
FROM public.ttl_entitlement_definitions_v2
WHERE entitlement_type='quota'
ORDER BY entitlement_key;

SELECT count(*) FILTER (WHERE entitlement_type='quota' AND quota_window IS NOT NULL) AS quota_definitions_with_window,
       count(*) FILTER (WHERE entitlement_type<>'quota' AND quota_window IS NULL) AS non_quota_definitions_without_window,
       count(*) FILTER (WHERE entitlement_type='quota' AND quota_window='unsupported') AS explicitly_unsupported_windows
FROM public.ttl_entitlement_definitions_v2;

-- RESULT 4: Reservation provenance and ledger linkage fields.
SELECT table_name, column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema='public' AND (
  (table_name='ttl_entitlement_definitions_v2' AND column_name='quota_window')
  OR (table_name='ttl_usage_reservations_v2' AND column_name IN (
    'billing_account_id','operation_key','operation_reference','reservation_metadata','committed_event_id'
  ))
)
ORDER BY table_name, ordinal_position;

-- RESULT 5: Metering indexes.
SELECT indexname, tablename, indexdef
FROM pg_indexes
WHERE schemaname='public'
  AND indexname IN ('ix_ttl_entitlement_quota_window_v22','ix_ttl_usage_events_meter_v22','ix_ttl_usage_reservations_meter_v22','ix_ttl_usage_reservations_account_meter_v22')
ORDER BY indexname;

-- RESULT 6: RLS must remain enabled and forced for all entitlement/usage tables.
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
    'ttl_usage_reservations_v2','ttl_usage_aggregates_v2'
  )
ORDER BY c.relname;

-- RESULT 7: Processor separation and precise runtime reservation update privileges.
SELECT has_table_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','UPDATE') AS runtime_has_table_level_update,
       has_function_privilege('ttl_app_runtime','public.ttl_entitlements_v22_count_account_workspaces()','EXECUTE') AS runtime_can_execute_workspace_count_adapter,
       has_function_privilege('ttl_app_runtime','public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid)','EXECUTE') AS runtime_can_execute_account_reservation_aggregate,
       EXISTS (SELECT 1 FROM pg_proc fp JOIN pg_namespace fn ON fn.oid=fp.pronamespace CROSS JOIN LATERAL aclexplode(COALESCE(fp.proacl, acldefault('f', fp.proowner))) acl WHERE fn.nspname='public' AND fp.proname='ttl_entitlements_v22_count_account_workspaces' AND acl.grantee=0 AND acl.privilege_type='EXECUTE') AS public_can_execute_workspace_count_adapter,
       EXISTS (SELECT 1 FROM pg_proc fp JOIN pg_namespace fn ON fn.oid=fp.pronamespace CROSS JOIN LATERAL aclexplode(COALESCE(fp.proacl, acldefault('f', fp.proowner))) acl WHERE fn.nspname='public' AND fp.proname='ttl_entitlements_v22_sum_account_workspace_reservations' AND acl.grantee=0 AND acl.privilege_type='EXECUTE') AS public_can_execute_account_reservation_aggregate,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','committed_quantity','UPDATE') AS runtime_can_update_committed_quantity,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','reservation_status','UPDATE') AS runtime_can_update_status,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','finalized_at','UPDATE') AS runtime_can_update_finalized_at,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','committed_event_id','UPDATE') AS runtime_can_update_committed_event_link,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','billing_account_id','UPDATE') AS runtime_can_update_billing_account_id,
       has_column_privilege('ttl_app_runtime','public.ttl_usage_reservations_v2','operation_key','UPDATE') AS runtime_can_update_operation_key,
       pg_has_role('ttl_app_runtime','ttl_billing_processor','MEMBER') AS runtime_is_processor_member,
       pg_has_role('ttl_billing_processor_worker','ttl_billing_processor','MEMBER') AS worker_is_processor_member;

-- RESULT 8: Full membership option details. Worker must have inherit/set true, admin false.
SELECT member.rolname AS member_role, granted.rolname AS granted_role,
       am.admin_option, am.inherit_option, am.set_option
FROM pg_auth_members am
JOIN pg_roles granted ON granted.oid=am.roleid
JOIN pg_roles member ON member.oid=am.member
WHERE granted.rolname='ttl_billing_processor'
   OR member.rolname='ttl_billing_processor'
ORDER BY granted.rolname, member.rolname;

-- RESULT 9: Narrow account aggregate functions must be security-definer, fixed-search-path and not public-executable.
SELECT p.oid::regprocedure AS function_signature,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       p.proacl AS function_acl
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN (
  'ttl_entitlements_v22_count_account_workspaces',
  'ttl_entitlements_v22_sum_account_workspace_reservations'
)
ORDER BY p.proname;

-- RESULT 10: Workspace/account invariant and runtime data baseline (expected zero until product traffic).
SELECT (SELECT count(*) FROM public.workspaces) AS workspace_count,
       (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
       (SELECT count(*) FROM public.workspaces w WHERE EXISTS (
         SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
         JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
         WHERE m.workspace_id=w.id AND m.mapping_status='active'
           AND m.effective_from<=now() AND (m.effective_until IS NULL OR m.effective_until>now())
           AND a.account_status='active'
       )) AS effectively_mapped_workspaces,
       (SELECT count(*) FROM (
         SELECT m.workspace_id FROM public.ttl_billing_account_workspaces_v2 m
         WHERE m.mapping_status='active' AND m.effective_from<=now()
           AND (m.effective_until IS NULL OR m.effective_until>now())
         GROUP BY m.workspace_id HAVING count(*)<>1
       ) ambiguous) AS workspaces_with_nonunique_mapping,
       (SELECT count(*) FROM public.ttl_billing_accounts_v2 a WHERE a.account_status='active' AND NOT EXISTS (
         SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
         WHERE m.billing_account_id=a.billing_account_id AND m.mapping_status='active'
           AND m.effective_from<=now() AND (m.effective_until IS NULL OR m.effective_until>now())
       )) AS orphan_billing_accounts,
       (SELECT count(*) FROM public.ttl_usage_reservations_v2 WHERE reservation_status='reserved' AND expires_at>now()) AS open_usage_reservations,
       (SELECT count(*) FROM public.ttl_usage_events_v2) AS usage_events,
       (SELECT count(*) FROM public.ttl_usage_aggregates_v2) AS usage_aggregates;

-- RESULT 11: Proposed plan values remain proposed; no grant is created by this migration.
SELECT proposal_status, count(*) AS plan_value_count
FROM public.ttl_plan_entitlement_values_v2
GROUP BY proposal_status
ORDER BY proposal_status;

SELECT grant_status, grant_source, count(*) AS entitlement_grant_count
FROM public.ttl_entitlement_grants_v2
GROUP BY grant_status, grant_source
ORDER BY grant_status, grant_source;

COMMIT;
