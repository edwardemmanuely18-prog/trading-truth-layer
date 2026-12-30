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
  -- The Feedback Centre aggregate was installed by the earlier retained-file
  -- quota release. Preserve that function and its existing ACLs verbatim.
  -- This additive expansion only reuses it after validating its security contract.
  IF NOT EXISTS (
    SELECT 1
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public'
      AND p.proname='ttl_entitlements_v22_feedback_retained_storage_bytes'
      AND p.pronargs=1
      AND p.proargtypes[0]='integer'::regtype
      AND p.prosecdef
      AND 'search_path=pg_catalog, public' = ANY(p.proconfig)
      AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
      AND NOT EXISTS (
        SELECT 1
        FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
        WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
      )
      AND position('current_setting(''ttl.workspace_id''' in pg_get_functiondef(p.oid)) > 0
      AND position('current_setting(''ttl.user_id''' in pg_get_functiondef(p.oid)) > 0
      AND position('membership_status' in pg_get_functiondef(p.oid)) > 0
      AND position('ttl_feedback_attachments_v1' in pg_get_functiondef(p.oid)) > 0
      AND position('ttl_usage_reservations_v2' in pg_get_functiondef(p.oid)) > 0
  ) THEN
    RAISE EXCEPTION 'TTL Batch 2.4.4-D5 stopped: installed Feedback Centre aggregate is missing or fails its existing security contract';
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

-- Existing Feedback Centre helper deliberately remains unchanged.
-- Its security-definer body, owner, search_path and ACLs were validated above.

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
