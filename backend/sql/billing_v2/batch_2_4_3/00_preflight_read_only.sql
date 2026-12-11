-- TTL Batch 2.4.3.1 — Claim Operations page entitlement alignment
-- READ ONLY. Run as neondb_owner against production neondb.
BEGIN READ ONLY;
SET LOCAL search_path TO public;

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version,
       CASE WHEN current_database()='neondb' AND current_user='neondb_owner'
            THEN 'PASS' ELSE 'FAIL' END AS expected_execution_context;

SELECT count(*) AS plan_count,
       count(*) FILTER (WHERE lifecycle_status='draft') AS draft_plan_count,
       count(*) FILTER (WHERE product_key='ttl_platform' AND plan_key='sandbox') AS sandbox_plan_count
FROM public.ttl_plan_versions_v2;

SELECT count(*) AS plan_entitlement_value_count,
       count(*) FILTER (WHERE proposal_status='proposed') AS proposed_value_count,
       count(*) FILTER (WHERE proposal_status='approved') AS approved_value_count
FROM public.ttl_plan_entitlement_values_v2;

SELECT count(*) AS resource_mapping_count,
       count(*) FILTER (WHERE mapping_status='unverified') AS unverified_mapping_count,
       count(*) FILTER (WHERE mapping_status='validated') AS validated_mapping_count
FROM public.ttl_entitlement_resource_mappings_v2;

SELECT entitlement_key, lifecycle_status,
       (SELECT count(*) FROM public.ttl_plan_entitlement_values_v2 v WHERE v.entitlement_id=d.entitlement_id) AS plan_value_count,
       (SELECT count(*) FROM public.ttl_entitlement_resource_mappings_v2 m WHERE m.entitlement_id=d.entitlement_id) AS resource_mapping_count
FROM public.ttl_entitlement_definitions_v2 d
WHERE entitlement_key IN (
  'feature.claim_operations.access',
  'feature.claim_operations.page.overview.access',
  'feature.claim_operations.page.evidence_review.access',
  'feature.claim_operations.page.claim_builder.access',
  'feature.claim_operations.page.schema_registry.access',
  'feature.claim_operations.page.claim_library.access',
  'feature.claim_operations.page.templates.access'
)
ORDER BY entitlement_key;

SELECT d.entitlement_key, p.plan_key, v.entitlement_value, v.proposal_status
FROM public.ttl_entitlement_definitions_v2 d
JOIN public.ttl_plan_entitlement_values_v2 v ON v.entitlement_id=d.entitlement_id
JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=v.plan_version_id
WHERE d.entitlement_key LIKE 'feature.claim_operations.page.%'
ORDER BY d.entitlement_key, p.plan_key;

SELECT tablename, rowsecurity AS rls_enabled,
       (SELECT c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname=pg_tables.tablename) AS force_rls
FROM pg_tables
WHERE schemaname='public'
  AND tablename IN ('ttl_entitlement_definitions_v2','ttl_plan_entitlement_values_v2','ttl_entitlement_resource_mappings_v2')
ORDER BY tablename;

SELECT tablename, policyname, cmd, roles
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_entitlement_definitions_v2','ttl_plan_entitlement_values_v2','ttl_entitlement_resource_mappings_v2')
  AND 'neondb_owner'=ANY(roles)
ORDER BY tablename, policyname;

SELECT count(*) AS parent_entitlement_grants
FROM public.ttl_entitlement_grants_v2
WHERE entitlement_key='feature.claim_operations.access';

ROLLBACK;
