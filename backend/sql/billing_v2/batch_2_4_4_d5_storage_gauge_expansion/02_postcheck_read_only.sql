-- TTL V2 Billing & Entitlements | Batch 2.4.4-D5 | Read-only postcheck
-- Run after the guarded additive apply script in production neondb.
-- This script performs no writes.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='3s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT p.proname,
       owner_role.rolname AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_can_execute,
       EXISTS (
         SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
         WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_can_execute,
       md5(pg_get_functiondef(p.oid)) AS function_definition_md5
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
JOIN pg_roles owner_role ON owner_role.oid=p.proowner
WHERE n.nspname='public'
  AND p.proname='ttl_entitlements_v22_feedback_retained_storage_bytes'
  AND pg_get_function_identity_arguments(p.oid)='p_workspace_id integer';

SELECT
  position('current_setting(''ttl.workspace_id''' in pg_get_functiondef(
    'public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)'::regprocedure
  )) > 0 AS function_checks_workspace_context,
  position('current_setting(''ttl.user_id''' in pg_get_functiondef(
    'public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)'::regprocedure
  )) > 0 AS function_checks_actor_context,
  position('membership_status' in pg_get_functiondef(
    'public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)'::regprocedure
  )) > 0 AS function_checks_active_workspace_membership,
  position('ttl_feedback_attachments_v1' in pg_get_functiondef(
    'public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)'::regprocedure
  )) > 0 AS function_aggregates_feedback_attachments,
  position('ttl_usage_reservations_v2' in pg_get_functiondef(
    'public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)'::regprocedure
  )) > 0 AS function_avoids_pending_intent_reservation_double_count;

SELECT d.entitlement_key,d.quota_window,m.resource_type,m.resource_key,
       m.mapping_status,m.source_reference,
       count(*) OVER () AS matching_mapping_count
FROM public.ttl_entitlement_definitions_v2 d
JOIN public.ttl_entitlement_resource_mappings_v2 m
  ON m.entitlement_id=d.entitlement_id
WHERE d.entitlement_key='quota.storage.bytes'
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

COMMIT;
