-- TTL V2 Billing & Entitlements | Batch 3.1 | Read-only postcheck
-- Run after 01_workspace_plan_entitlement_materialization.sql.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='60s';
SET LOCAL lock_timeout='3s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT p.proname,r.rolname AS function_owner,p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS api_can_execute,
       has_function_privilege('ttl_billing_processor_worker',p.oid,'EXECUTE') AS processor_worker_can_execute,
       EXISTS(
         SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
         WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_can_execute,
       md5(pg_get_functiondef(p.oid)) AS function_definition_md5
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
JOIN pg_roles r ON r.oid=p.proowner
WHERE n.nspname='public'
  AND p.oid='public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer)'::regprocedure;

SELECT indexname,indexdef
FROM pg_indexes
WHERE schemaname='public'
  AND indexname='uq_ttl_contract_entitlement_grant_workspace_v2';

SELECT
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','SELECT') AS api_can_read_grants,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','INSERT') AS api_can_insert_grants,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','UPDATE') AS api_can_update_grants,
  has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','DELETE') AS api_can_delete_grants,
  has_table_privilege('ttl_billing_processor_worker','public.ttl_entitlement_grants_v2','INSERT') AS processor_can_insert_grants,
  has_table_privilege('ttl_billing_processor_worker','public.ttl_entitlement_grants_v2','UPDATE') AS processor_can_update_grants;

SELECT m.workspace_id,w.plan_code,w.is_internal_workspace,
       count(DISTINCT g.entitlement_grant_id) FILTER(
         WHERE g.grant_source='contract'
           AND g.source_reference LIKE 'ttl-sandbox-v2:%'
           AND g.grant_status='active'
       ) AS active_sandbox_contract_grants,
       count(DISTINCT g.entitlement_grant_id) FILTER(
         WHERE g.grant_source='plan_subscription'
           AND g.grant_status='active'
       ) AS active_paid_subscription_grants,
       count(DISTINCT g.entitlement_grant_id) FILTER(
         WHERE g.entitlement_key='feature.dashboard.access'
           AND g.grant_status='active'
           AND g.effective_from<=now()
           AND (g.effective_until IS NULL OR g.effective_until>now())
       ) AS active_dashboard_root_grants
FROM public.ttl_billing_account_workspaces_v2 m
JOIN public.workspaces w ON w.id=m.workspace_id
LEFT JOIN public.ttl_entitlement_grants_v2 g ON g.workspace_id=m.workspace_id
WHERE m.workspace_id IN (1,2)
GROUP BY m.workspace_id,w.plan_code,w.is_internal_workspace
ORDER BY m.workspace_id;

SELECT count(*) AS duplicate_contract_source_groups
FROM (
  SELECT workspace_id,entitlement_key,source_reference
  FROM public.ttl_entitlement_grants_v2
  WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%'
  GROUP BY workspace_id,entitlement_key,source_reference
  HAVING count(*)>1
) duplicates;

COMMIT;
