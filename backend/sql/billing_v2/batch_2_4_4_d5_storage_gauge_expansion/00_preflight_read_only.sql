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
  to_regclass('public.v2_evidence_registry') IS NOT NULL AS evidence_registry_present,
  to_regclass('public.ucs_claims') IS NOT NULL AS canonical_claims_present,
  to_regclass('public.ucs_claim_snapshot_revisions') IS NOT NULL AS claim_revisions_present,
  to_regclass('public.ucs_claim_snapshots') IS NOT NULL AS legacy_claim_snapshots_present,
  to_regclass('public.claim_schemas') IS NOT NULL AS legacy_claim_schemas_present,
  to_regclass('public.claim_disputes') IS NOT NULL AS claim_disputes_present,
  to_regclass('public.ucs_claim_governance_records') IS NOT NULL AS claim_governance_present,
  EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public'
      AND p.proname='ttl_entitlements_v22_feedback_retained_storage_bytes'
      AND p.pronargs=1 AND p.proargtypes[0]='integer'::regtype
      AND p.prosecdef
      AND 'search_path=pg_catalog, public' = ANY(p.proconfig)
      AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
      AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
        WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
  ) AS feedback_aggregate_security_contract_present;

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
    'ttl_usage_reservations_v2',
    'v2_evidence_registry',
    'ucs_claims',
    'ucs_claim_snapshot_revisions',
    'ucs_claim_snapshots',
    'claim_schemas',
    'claim_disputes',
    'ucs_claim_governance_records'
  )
ORDER BY c.relname;

SELECT r.rolname,r.rolsuper,r.rolbypassrls
FROM pg_roles r
WHERE r.rolname IN ('neondb_owner','ttl_app_runtime')
ORDER BY r.rolname;

SELECT workspace_id, count(*) AS report_registry_rows,
       COALESCE(sum(file_size),0) AS report_registry_bytes
FROM public.report_registry
WHERE NULLIF(BTRIM(storage_key),'') IS NOT NULL
  AND COALESCE(file_size,0)>0
GROUP BY workspace_id
ORDER BY workspace_id;

SELECT workspace_id, 'iis' AS source,
       count(*) AS total_rows,
       count(*) FILTER (WHERE integrity_artifact_id IS NULL) AS unlinked_legacy_rows,
       COALESCE(sum(byte_length) FILTER (WHERE integrity_artifact_id IS NULL),0) AS unlinked_legacy_bytes
FROM public.ttl_iis_report_artifacts_v2
GROUP BY workspace_id
UNION ALL
SELECT workspace_id, 'ptl',
       count(*),
       count(*) FILTER (WHERE integrity_artifact_id IS NULL),
       COALESCE(sum(byte_length) FILTER (WHERE integrity_artifact_id IS NULL),0)
FROM public.ttl_ptl_artifacts_v2
GROUP BY workspace_id
ORDER BY workspace_id, source;

WITH counted_snapshots AS (
  SELECT workspace_id, claim_id, version_number, bundle_json
  FROM public.ucs_claim_snapshot_revisions
  UNION ALL
  SELECT legacy.workspace_id, legacy.claim_id, legacy.version_number, legacy.bundle_json
  FROM public.ucs_claim_snapshots legacy
  WHERE NOT EXISTS (
    SELECT 1 FROM public.ucs_claim_snapshot_revisions revision
    WHERE revision.workspace_id=legacy.workspace_id
      AND revision.claim_id=legacy.claim_id
      AND revision.version_number=legacy.version_number
  )
),
unembedded_governance AS (
  SELECT g.*
  FROM public.ucs_claim_governance_records g
  WHERE NOT EXISTS (
    SELECT 1 FROM counted_snapshots s
    WHERE s.workspace_id=g.workspace_id
      AND s.claim_id=g.claim_id
      AND s.version_number=g.version_number
      AND COALESCE(s.bundle_json #> ARRAY['governance_history', CASE g.record_type
        WHEN 'AUDIT' THEN 'audit_timeline'
        WHEN 'REVIEW' THEN 'reviews'
        WHEN 'DISPUTE' THEN 'disputes'
        WHEN 'CHALLENGE' THEN 'challenges'
        WHEN 'APPROVAL' THEN 'approvals'
        ELSE 'unknown' END], '[]'::jsonb)
        @> jsonb_build_array(jsonb_build_object('id',g.id))
  )
)
SELECT workspace_id, 'evidence_registry' AS source, count(*) AS records,
       COALESCE(sum(COALESCE(pg_column_size(canonical_payload),0)
         + COALESCE(pg_column_size(provenance_payload),0)
         + COALESCE(pg_column_size(metadata),0)),0) AS measured_bytes
FROM public.v2_evidence_registry GROUP BY workspace_id
UNION ALL
SELECT workspace_id, 'canonical_claims', count(*),
       COALESCE(sum(COALESCE(pg_column_size(canonical_json),0)
         + COALESCE(pg_column_size(authoring_contract_json),0)),0)
FROM public.ucs_claims GROUP BY workspace_id
UNION ALL
SELECT workspace_id, 'claim_revisions', count(*),
       COALESCE(sum(COALESCE(pg_column_size(bundle_json),0)
         + COALESCE(pg_column_size(data_governance_context_json),0)),0)
FROM public.ucs_claim_snapshot_revisions GROUP BY workspace_id
UNION ALL
SELECT s.workspace_id, 'legacy_claim_snapshots', count(*),
       COALESCE(sum(COALESCE(pg_column_size(s.bundle_json),0)
         + COALESCE(pg_column_size(s.data_governance_context_json),0)),0)
FROM public.ucs_claim_snapshots s
WHERE NOT EXISTS (SELECT 1 FROM public.ucs_claim_snapshot_revisions revision
  WHERE revision.workspace_id=s.workspace_id AND revision.claim_id=s.claim_id
    AND revision.version_number=s.version_number)
GROUP BY s.workspace_id
UNION ALL
SELECT workspace_id, 'legacy_claim_schemas', count(*),
       COALESCE(sum(COALESCE(pg_column_size(name),0)
         + COALESCE(pg_column_size(period_start),0) + COALESCE(pg_column_size(period_end),0)
         + COALESCE(pg_column_size(included_member_ids_json),0)
         + COALESCE(pg_column_size(included_symbols_json),0)
         + COALESCE(pg_column_size(excluded_trade_ids_json),0)
         + COALESCE(pg_column_size(methodology_notes),0)
         + COALESCE(pg_column_size(integrity_snapshot_json),0)
         + COALESCE(pg_column_size(locked_trade_ids_json),0)),0)
FROM public.claim_schemas GROUP BY workspace_id
UNION ALL
SELECT workspace_id, 'claim_disputes', count(*),
       COALESCE(sum(COALESCE(pg_column_size(summary),0)
         + COALESCE(pg_column_size(evidence_note),0)
         + COALESCE(pg_column_size(resolution_note),0)),0)
FROM public.claim_disputes GROUP BY workspace_id
UNION ALL
SELECT workspace_id, 'claim_governance_not_embedded', count(*),
       COALESCE(sum(COALESCE(pg_column_size(title),0)
         + COALESCE(pg_column_size(summary),0)
         + COALESCE(pg_column_size(reason),0)
         + COALESCE(pg_column_size(outcome),0)
         + COALESCE(pg_column_size(payload_json),0)),0)
FROM unembedded_governance GROUP BY workspace_id;
SELECT workspace_id, scan_status, retention_state,count(*) AS records,
       COALESCE(sum(byte_length),0) AS declared_bytes
FROM public.ttl_feedback_attachments_v1
GROUP BY workspace_id,scan_status,retention_state
ORDER BY workspace_id,scan_status,retention_state;

COMMIT;
