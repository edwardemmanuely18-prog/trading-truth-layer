-- Batch 2.4.4-D5 / additive retained-storage gauge expansion.
-- This function exposes only a byte aggregate for the authenticated workspace.
-- It does not expose attachment metadata, weaken RLS, or change table grants.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
SET LOCAL search_path TO 'pg_catalog','public';

DO $ttl_d5_storage_guard$
DECLARE
  v_mapping_count integer;
  v_runtime_superuser boolean;
  v_runtime_bypassrls boolean;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 storage expansion requires neondb / neondb_owner';
  END IF;
  IF to_regclass('public.ttl_entitlement_definitions_v2') IS NULL
     OR to_regclass('public.ttl_entitlement_resource_mappings_v2') IS NULL
     OR to_regclass('public.ttl_usage_reservations_v2') IS NULL
     OR to_regclass('public.ttl_feedback_attachments_v1') IS NULL
     OR to_regclass('public.ttl_artifact_integrity_records_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL
     OR to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
     OR to_regclass('public.report_registry') IS NULL
     OR to_regclass('public.v2_evidence_registry') IS NULL
     OR to_regclass('public.ucs_claims') IS NULL
     OR to_regclass('public.ucs_claim_snapshot_revisions') IS NULL
     OR to_regclass('public.ucs_claim_snapshots') IS NULL
     OR to_regclass('public.claim_schemas') IS NULL
     OR to_regclass('public.claim_disputes') IS NULL
     OR to_regclass('public.ucs_claim_governance_records') IS NULL THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: one or more retained-storage source tables are missing';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid IN (
      'public.v2_evidence_registry'::regclass,
      'public.ucs_claims'::regclass,
      'public.ucs_claim_snapshot_revisions'::regclass,
      'public.ucs_claim_snapshots'::regclass,
      'public.claim_schemas'::regclass,
      'public.claim_disputes'::regclass,
      'public.ucs_claim_governance_records'::regclass
    ) AND NOT c.relrowsecurity
  ) THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: every new retained-content source must have RLS enabled';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid='public.ttl_feedback_attachments_v1'::regclass
      AND c.relrowsecurity AND c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: Feedback Centre attachments must retain FORCE RLS';
  END IF;
  SELECT count(*)::integer
  INTO v_mapping_count
  FROM public.ttl_entitlement_resource_mappings_v2 m
  JOIN public.ttl_entitlement_definitions_v2 d
    ON d.entitlement_id=m.entitlement_id
  WHERE d.entitlement_key='quota.storage.bytes'
    AND m.resource_type='operation'
    AND m.resource_key='ttl_artifact_integrity_records_v2.retained_workspace_bytes'
    AND m.mapping_status='validated';
  IF v_mapping_count <> 1 THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: expected exactly one validated storage-byte resource mapping; found %', v_mapping_count;
  END IF;
  IF to_regprocedure('public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)') IS NOT NULL THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: feedback retained-storage aggregate already exists; inspect before applying';
  END IF;
  SELECT rolsuper,rolbypassrls
  INTO v_runtime_superuser,v_runtime_bypassrls
  FROM pg_roles
  WHERE rolname='ttl_app_runtime';
  IF NOT FOUND OR v_runtime_superuser OR v_runtime_bypassrls THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: ttl_app_runtime must exist without SUPERUSER or BYPASSRLS';
  END IF;
END
$ttl_d5_storage_guard$;

CREATE OR REPLACE FUNCTION public.ttl_entitlements_v22_feedback_retained_storage_bytes(
  p_workspace_id integer
)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_context_workspace_id integer;
  v_context_user_id integer;
  v_membership_count integer;
  v_retained_bytes bigint;
BEGIN
  IF p_workspace_id IS NULL OR p_workspace_id < 1 THEN
    RAISE EXCEPTION 'workspace_id must be a positive integer'
      USING ERRCODE='22023';
  END IF;

  v_context_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  v_context_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  IF v_context_workspace_id IS DISTINCT FROM p_workspace_id OR v_context_user_id IS NULL THEN
    RAISE EXCEPTION 'verified workspace context is required'
      USING ERRCODE='42501';
  END IF;

  SELECT count(*)::integer
  INTO v_membership_count
  FROM public.workspace_memberships wm
  WHERE wm.workspace_id = p_workspace_id
    AND wm.user_id = v_context_user_id
    AND wm.membership_status = 'active';
  IF v_membership_count <> 1 THEN
    RAISE EXCEPTION 'one active workspace membership is required'
      USING ERRCODE='42501';
  END IF;

  -- Quarantined bytes still consume physical capacity while scanning.
  -- Rejected/expired/purged rows are excluded only after their object cleanup
  -- has completed. Clean files remain charged while under retention or legal hold.
  SELECT COALESCE(sum(a.byte_length), 0)::bigint
  INTO v_retained_bytes
  FROM public.ttl_feedback_attachments_v1 a
  WHERE a.workspace_id = p_workspace_id
    AND (
      (
        a.scan_status = 'QUARANTINED'
        AND NOT EXISTS (
          SELECT 1
          FROM public.ttl_usage_reservations_v2 r
          WHERE r.workspace_id = a.workspace_id
            AND r.quota_key = 'quota.storage.bytes'
            AND r.idempotency_key = 'feedback-attachment:' || a.attachment_id::text
            AND r.reservation_status = 'reserved'
            AND r.expires_at > clock_timestamp()
        )
      )
      -- A process may stop after the private object write but before the
      -- QUARANTINED state flush. Expired PENDING intents remain charged until
      -- the governed cleanup worker confirms deletion and marks them EXPIRED.
      OR (
        -- Legacy pending intents from before quota enforcement have no hold;
        -- count them immediately. New pending intents are covered by their
        -- active reservation until the row transitions to a retained state.
        a.scan_status = 'PENDING'
        AND NOT EXISTS (
          SELECT 1
          FROM public.ttl_usage_reservations_v2 r
          WHERE r.workspace_id = a.workspace_id
            AND r.quota_key = 'quota.storage.bytes'
            AND r.idempotency_key = 'feedback-attachment:' || a.attachment_id::text
            AND r.reservation_status = 'reserved'
            AND r.expires_at > clock_timestamp()
        )
      )
      OR (
        a.scan_status = 'CLEAN'
        AND a.retention_state IN ('ACTIVE','LEGAL_HOLD','PURGE_PENDING')
        AND NOT EXISTS (
          SELECT 1
          FROM public.ttl_usage_reservations_v2 r
          WHERE r.workspace_id = a.workspace_id
            AND r.quota_key = 'quota.storage.bytes'
            AND r.idempotency_key = 'feedback-attachment:' || a.attachment_id::text
            AND r.reservation_status = 'reserved'
            AND r.expires_at > clock_timestamp()
        )
      )
    );

  RETURN v_retained_bytes;
END
$function$;

REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)
  TO ttl_app_runtime;

UPDATE public.ttl_entitlement_resource_mappings_v2 m
SET source_reference =
  'TTL product-wide workspace retained-content gauge: unique shared AIV2 original CAS objects, unlinked legacy IIS/PTL artifacts, retained Report Registry PDFs, retained/quarantined Feedback Centre attachments, canonical Evidence Registry payloads, canonical UCS claim definitions, immutable claim revisions, non-duplicated legacy snapshots, legacy ClaimSchema content, and claim governance/dispute narratives. Each relational source is workspace-filtered and protected by existing RLS. Derived projections, operational logs, templates, indexes and relation bloat are excluded.'
FROM public.ttl_entitlement_definitions_v2 d
WHERE d.entitlement_id=m.entitlement_id
  AND d.entitlement_key='quota.storage.bytes'
  AND m.resource_type='operation'
  AND m.resource_key='ttl_artifact_integrity_records_v2.retained_workspace_bytes'
  AND m.mapping_status='validated';

COMMIT;
