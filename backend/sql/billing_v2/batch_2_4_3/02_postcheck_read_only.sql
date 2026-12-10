-- TTL Batch 2.4.3.1 — READ-ONLY postcheck. Run as neondb_owner against production neondb.
BEGIN READ ONLY;
SET LOCAL search_path TO public;

SELECT current_database() AS database_name, current_user AS execution_role,
       CASE WHEN current_database()='neondb' AND current_user='neondb_owner' THEN 'PASS' ELSE 'FAIL' END AS expected_execution_context;

SELECT entitlement_key, lifecycle_status, entitlement_type, value_type, enforcement_class
FROM public.ttl_entitlement_definitions_v2
WHERE entitlement_key='feature.claim_operations.access';

SELECT p.plan_key, p.version_number, p.lifecycle_status AS plan_status,
       v.entitlement_value, v.proposal_status
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_plan_entitlement_values_v2 v ON v.plan_version_id=p.plan_version_id
JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=v.entitlement_id
WHERE d.entitlement_key='feature.claim_operations.access'
ORDER BY p.plan_key;

SELECT m.resource_type, m.resource_key, m.mapping_status, m.source_reference
FROM public.ttl_entitlement_resource_mappings_v2 m
JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=m.entitlement_id
WHERE d.entitlement_key='feature.claim_operations.access';

SELECT count(*) AS total_plan_entitlement_values,
       count(*) FILTER (WHERE proposal_status='proposed') AS proposed_values,
       count(*) FILTER (WHERE proposal_status='approved') AS approved_values
FROM public.ttl_plan_entitlement_values_v2;

SELECT count(*) AS total_resource_mappings,
       count(*) FILTER (WHERE mapping_status='unverified') AS unverified_mappings,
       count(*) FILTER (WHERE mapping_status='validated') AS validated_mappings
FROM public.ttl_entitlement_resource_mappings_v2;

SELECT count(*) AS active_parent_definitions
FROM public.ttl_entitlement_definitions_v2
WHERE entitlement_key='feature.claim_operations.access' AND lifecycle_status='active';

SELECT count(*) AS parent_entitlement_grants
FROM public.ttl_entitlement_grants_v2
WHERE entitlement_key='feature.claim_operations.access';

SELECT tablename, rowsecurity AS rls_enabled,
       (SELECT c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname=pg_tables.tablename) AS force_rls
FROM pg_tables
WHERE schemaname='public'
  AND tablename IN ('ttl_entitlement_definitions_v2','ttl_plan_entitlement_values_v2','ttl_entitlement_resource_mappings_v2')
ORDER BY tablename;

ROLLBACK;
