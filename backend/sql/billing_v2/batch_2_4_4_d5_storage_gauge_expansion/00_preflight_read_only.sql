-- TTL V2 Billing & Entitlements | Batch 2.4.4-D5 | Read-only preflight
-- Execute in production neondb with a read-only inspection role or neondb_owner.
-- This script performs no writes and does not apply the storage aggregate function.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='3s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_setting('server_version') AS postgres_version;

SELECT
  to_regclass('public.ttl_entitlement_definitions_v2') IS NOT NULL AS entitlement_definitions_present,
  to_regclass('public.ttl_entitlement_resource_mappings_v2') IS NOT NULL AS entitlement_resource_mappings_present,
  to_regclass('public.ttl_usage_reservations_v2') IS NOT NULL AS usage_reservations_present,
  to_regclass('public.ttl_artifact_integrity_records_v2') IS NOT NULL AS aiv2_registry_present,
  to_regclass('public.ttl_iis_report_artifacts_v2') IS NOT NULL AS iis_registry_present,
  to_regclass('public.ttl_ptl_artifacts_v2') IS NOT NULL AS ptl_registry_present,
  to_regclass('public.report_registry') IS NOT NULL AS report_registry_present,
  to_regclass('public.ttl_feedback_attachments_v1') IS NOT NULL AS feedback_attachments_present,
  to_regprocedure('public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)') IS NULL
    AS feedback_aggregate_not_yet_installed;

SELECT d.entitlement_key,d.quota_window,d.enforcement_class,
       m.resource_type,m.resource_key,m.mapping_status,m.source_reference
FROM public.ttl_entitlement_definitions_v2 d
LEFT JOIN public.ttl_entitlement_resource_mappings_v2 m
  ON m.entitlement_id=d.entitlement_id
WHERE d.entitlement_key='quota.storage.bytes'
ORDER BY m.created_at DESC;

SELECT count(*)::integer AS exact_validated_storage_mapping_count
FROM public.ttl_entitlement_definitions_v2 d
JOIN public.ttl_entitlement_resource_mappings_v2 m
  ON m.entitlement_id=d.entitlement_id
WHERE d.entitlement_key='quota.storage.bytes'
  AND d.quota_window='gauge'
  AND m.resource_type='operation'
  AND m.resource_key='ttl_artifact_integrity_records_v2.retained_workspace_bytes'
  AND m.mapping_status='validated';

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls
FROM pg_class c
WHERE c.relnamespace='public'::regnamespace
  AND c.relname IN (
    'ttl_artifact_integrity_records_v2',
    'ttl_iis_report_artifacts_v2',
    'ttl_ptl_artifacts_v2',
    'ttl_feedback_attachments_v1',
    'report_registry',
    'ttl_usage_reservations_v2'
  )
ORDER BY c.relname;

SELECT r.rolname,r.rolsuper,r.rolbypassrls
FROM pg_roles r
WHERE r.rolname IN ('neondb_owner','ttl_app_runtime')
ORDER BY r.rolname;

SELECT count(*) AS workspace_report_registry_rows,
       COALESCE(sum(file_size),0) AS workspace_report_registry_bytes
FROM public.report_registry
WHERE workspace_id=1
  AND NULLIF(BTRIM(storage_key),'') IS NOT NULL
  AND COALESCE(file_size,0)>0;

SELECT 'iis' AS source,
       count(*) AS total_rows,
       count(*) FILTER (WHERE integrity_artifact_id IS NULL) AS unlinked_legacy_rows,
       COALESCE(sum(byte_length) FILTER (WHERE integrity_artifact_id IS NULL),0) AS unlinked_legacy_bytes
FROM public.ttl_iis_report_artifacts_v2
WHERE workspace_id=1
UNION ALL
SELECT 'ptl',
       count(*),
       count(*) FILTER (WHERE integrity_artifact_id IS NULL),
       COALESCE(sum(byte_length) FILTER (WHERE integrity_artifact_id IS NULL),0)
FROM public.ttl_ptl_artifacts_v2
WHERE workspace_id=1;

SELECT scan_status,retention_state,count(*) AS records,
       COALESCE(sum(byte_length),0) AS declared_bytes
FROM public.ttl_feedback_attachments_v1
WHERE workspace_id=1
GROUP BY scan_status,retention_state
ORDER BY scan_status,retention_state;

COMMIT;
