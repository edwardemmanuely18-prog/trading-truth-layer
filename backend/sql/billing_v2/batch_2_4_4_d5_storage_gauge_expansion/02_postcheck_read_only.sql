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
  AND p.pronargs=1
  AND p.proargtypes[0]='integer'::regtype;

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
       COALESCE(sum(GREATEST(0, COALESCE(pg_column_size(bundle_json),0)
         - COALESCE(pg_column_size(bundle_json->'governance_history'),0))
         + COALESCE(pg_column_size(data_governance_context_json),0)),0)
FROM public.ucs_claim_snapshot_revisions GROUP BY workspace_id
UNION ALL
SELECT s.workspace_id, 'legacy_claim_snapshots', count(*),
       COALESCE(sum(GREATEST(0, COALESCE(pg_column_size(s.bundle_json),0)
         - COALESCE(pg_column_size(s.bundle_json->'governance_history'),0))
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
SELECT workspace_id, 'claim_governance', count(*),
       COALESCE(sum(COALESCE(pg_column_size(title),0)
         + COALESCE(pg_column_size(summary),0)
         + COALESCE(pg_column_size(reason),0)
         + COALESCE(pg_column_size(outcome),0)
         + COALESCE(pg_column_size(payload_json),0)),0)
FROM public.ucs_claim_governance_records GROUP BY workspace_id;

COMMIT;
