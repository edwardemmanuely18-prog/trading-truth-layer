-- TTL Workspace Lifecycle & Controlled Deletion | WLC-03B
-- Independent approval, dependency revalidation and LOGICAL decommission only.
-- Extends existing WLC tables/functions. Does not create a parallel lifecycle system.
-- Does not delete/archive data or modify memberships, Billing V2 or Entitlements V2.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '30s';

DO $wlc03b_preflight$
DECLARE
  v_role oid;
  v_name text;
  v_rel text;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'WLC03B requires database neondb; found %', current_database();
  END IF;
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'WLC03B requires neondb_owner; found %', current_user;
  END IF;
  SELECT oid INTO v_role FROM pg_roles WHERE rolname='ttl_app_runtime';
  IF v_role IS NULL OR (SELECT rolsuper OR rolbypassrls OR NOT rolcanlogin FROM pg_roles WHERE oid=v_role) THEN
    RAISE EXCEPTION 'WLC03B runtime role is missing or unsafe';
  END IF;
  IF to_regclass('public.ttl_workspace_lifecycle_states_v2') IS NULL
     OR to_regclass('public.ttl_workspace_lifecycle_events_v2') IS NULL
     OR to_regclass('public.ttl_workspace_lifecycle_requests_v2') IS NULL
     OR to_regclass('public.ttl_workspace_lifecycle_assessments_v2') IS NULL
     OR to_regclass('public.ttl_workspace_lifecycle_approvals_v2') IS NULL THEN
    RAISE EXCEPTION 'WLC03B requires the complete WLC-01/WLC-02 canonical schema';
  END IF;
  IF to_regprocedure('public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer)') IS NULL
     OR to_regprocedure('public.ttl_wlc_assess_request_v2(integer,uuid,text)') IS NULL
     OR to_regprocedure('public.ttl_wlc_decide_request_v2(integer,uuid,text,text)') IS NULL
     OR to_regprocedure('public.ttl_wlc_execute_request_v2(integer,uuid,text)') IS NULL THEN
    RAISE EXCEPTION 'WLC03B requires the four existing WLC-02 controlled functions';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_workspace_lifecycle_approvals_v2'::regclass
      AND conname='uq_ttl_wlc_one_approval_per_request' AND contype='u'
  ) THEN
    RAISE EXCEPTION 'WLC03B expected the existing one-approval-per-request uniqueness control';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE schemaname='public' AND tablename='ttl_workspace_lifecycle_requests_v2'
      AND indexname='uq_ttl_wlc_one_disposition_review_per_workspace'
  ) THEN
    RAISE EXCEPTION 'WLC03B expected the existing disposition review concurrency index';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_workspace_lifecycle_states_v2'::regclass
      AND conname='ck_ttl_workspace_lifecycle_state_v2'
      AND pg_get_constraintdef(oid) ILIKE '%DECOMMISSIONED%'
  ) THEN
    RAISE EXCEPTION 'WLC03B requires the canonical DECOMMISSIONED state to exist already';
  END IF;
  IF to_regprocedure('pg_catalog.sha256(bytea)') IS NULL THEN
    RAISE EXCEPTION 'WLC03B requires PostgreSQL built-in SHA-256 support';
  END IF;

  FOREACH v_rel IN ARRAY ARRAY[
    'workspace_memberships','provider_connections','integrity_alerts',
    'ttl_dg_record_catalogue_v2','ttl_dg_classification_assignments_v2',
    'ttl_dg_retention_policies_v2','ttl_dg_retention_policy_versions_v2',
    'ttl_investigation_cases_v2','ttl_investigation_findings_v2',
    'ttl_investigation_remediations_v2','ttl_iis_actions_v2',
    'ttl_iis_preservation_records_v2','ttl_iis_referrals_v2',
    'ttl_iis_evidence_links_v2','ttl_iis_case_final_snapshots_v2',
    'ttl_billing_accounts_v2','ttl_billing_account_workspaces_v2','ttl_subscriptions_v2'
  ] LOOP
    IF to_regclass('public.' || v_rel) IS NULL THEN
      RAISE EXCEPTION 'WLC03B dependency relation public.% is missing; fail closed', v_rel;
    END IF;
  END LOOP;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_workspace_lifecycle_approvals_v2'
      AND column_name IN ('dependency_assessment_id','dependency_snapshot_sha256','approved_state_version')
  ) THEN
    RAISE EXCEPTION 'WLC03B approval evidence columns already exist; stop for explicit partial-install reconciliation';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE connamespace='public'::regnamespace
      AND conname IN ('uq_ttl_wlc_assessment_scope_binding','fk_ttl_wlc_approval_dependency_assessment','ck_ttl_wlc_approval_dependency_binding')
  ) THEN
    RAISE EXCEPTION 'WLC03B constraint name collision detected; stop for explicit reconciliation';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.ttl_workspace_lifecycle_assessments_v2'::regclass
      AND tgname='trg_ttl_wlc_assessments_no_update_delete_v2' AND tgenabled<>'D'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_trigger
    WHERE tgrelid='public.ttl_workspace_lifecycle_approvals_v2'::regclass
      AND tgname='trg_ttl_wlc_approvals_no_update_delete_v2' AND tgenabled<>'D'
  ) THEN
    RAISE EXCEPTION 'WLC03B requires append-only assessment and approval triggers';
  END IF;
  IF has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','TRUNCATE') THEN
    RAISE EXCEPTION 'WLC03B requires runtime direct-DML privileges to remain withheld';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname IN (
      'ttl_wlc_collect_disposition_evidence_v2',
      'ttl_wlc_assess_disposition_request_v2',
      'ttl_wlc_approve_disposition_request_v2',
      'ttl_wlc_execute_disposition_request_v2'
    )
  ) THEN
    RAISE EXCEPTION 'WLC03B function-name collision detected; stop for explicit reconciliation';
  END IF;
  IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_workspace_lifecycle_approvals_v2'::regclass) THEN
    RAISE EXCEPTION 'WLC03B approval table RLS must remain enabled';
  END IF;
END;
$wlc03b_preflight$;

-- Extend the existing immutable approval record. The original one-approval-per-request
-- UNIQUE constraint is intentionally retained. Legacy approvals keep NULL evidence fields.
ALTER TABLE public.ttl_workspace_lifecycle_approvals_v2
  ADD COLUMN dependency_assessment_id uuid NULL,
  ADD COLUMN dependency_snapshot_sha256 varchar(64) NULL,
  ADD COLUMN approved_state_version integer NULL;

ALTER TABLE public.ttl_workspace_lifecycle_assessments_v2
  ADD CONSTRAINT uq_ttl_wlc_assessment_scope_binding
    UNIQUE (workspace_id,request_id,assessment_id);

ALTER TABLE public.ttl_workspace_lifecycle_approvals_v2
  ADD CONSTRAINT fk_ttl_wlc_approval_dependency_assessment
    FOREIGN KEY (workspace_id,request_id,dependency_assessment_id)
    REFERENCES public.ttl_workspace_lifecycle_assessments_v2(workspace_id,request_id,assessment_id) ON DELETE RESTRICT,
  ADD CONSTRAINT ck_ttl_wlc_approval_dependency_binding
    CHECK (
      (dependency_assessment_id IS NULL AND dependency_snapshot_sha256 IS NULL AND approved_state_version IS NULL)
      OR
      (dependency_assessment_id IS NOT NULL
       AND dependency_snapshot_sha256 IS NOT NULL
       AND dependency_snapshot_sha256 ~ '^[0-9a-f]{64}$'
       AND approved_state_version IS NOT NULL
       AND approved_state_version >= 1)
    );

CREATE INDEX ix_ttl_wlc_approval_dependency_assessment
  ON public.ttl_workspace_lifecycle_approvals_v2(workspace_id,request_id,dependency_assessment_id);

COMMENT ON COLUMN public.ttl_workspace_lifecycle_approvals_v2.dependency_assessment_id IS
  'WLC-03B: immutable reference to the exact append-only disposition assessment accepted at approval.';
COMMENT ON COLUMN public.ttl_workspace_lifecycle_approvals_v2.dependency_snapshot_sha256 IS
  'WLC-03B: SHA-256 of canonical PostgreSQL JSONB dependency snapshot revalidated at approval.';
COMMENT ON COLUMN public.ttl_workspace_lifecycle_approvals_v2.approved_state_version IS
  'WLC-03B: lifecycle state version observed and approved; execution must match exactly.';

-- Evidence collector. Every query uses an explicit workspace predicate because the
-- SECURITY DEFINER owner bypasses RLS. Missing Security Containment, Forensic Evidence,
-- Legal Hold and non-provider resource adapters are represented as coverage gaps.
CREATE FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(p_workspace_id integer)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_user_id integer;
  v_scope_id integer;
  v_workspace_name text;
  v_state text;
  v_state_version integer;
  v_active_catalogue_count bigint := 0;
  v_classified_catalogue_count bigint := 0;
  v_approved_retention_count bigint := 0;
  v_active_mapping_count bigint := 0;
  v_linked_subscription_count bigint := 0;
  v_active_membership_count bigint := 0;
  v_membership_count bigint := 0;
  v_case_count bigint := 0;
  v_finding_count bigint := 0;
  v_remediation_count bigint := 0;
  v_action_count bigint := 0;
  v_referral_count bigint := 0;
  v_evidence_link_count bigint := 0;
  v_preservation_count bigint := 0;
  v_final_snapshot_count bigint := 0;
  v_integrity_alert_count bigint := 0;
  v_unresolved_alert_count bigint := 0;
  v_provider_connection_count bigint := 0;
  v_connected_provider_count bigint := 0;
  v_review_items jsonb := '[]'::jsonb;
  v_coverage_gaps jsonb := '[]'::jsonb;
  v_counts jsonb;
  v_snapshot jsonb;
  v_hash text;
BEGIN
  v_user_id := NULLIF(current_setting('ttl.user_id',true),'')::integer;
  v_scope_id := NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN
    RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.workspace_memberships m
    WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active'
  ) THEN
    RAISE EXCEPTION 'active membership required' USING ERRCODE='42501';
  END IF;

  SELECT w.name,s.operational_state,s.state_version
    INTO v_workspace_name,v_state,v_state_version
  FROM public.workspaces w
  JOIN public.ttl_workspace_lifecycle_states_v2 s ON s.workspace_id=w.id
  WHERE w.id=p_workspace_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'workspace lifecycle state not found' USING ERRCODE='P0002';
  END IF;

  SELECT count(*) INTO v_active_catalogue_count
  FROM public.ttl_dg_record_catalogue_v2 rc
  WHERE rc.scope_kind='WORKSPACE' AND rc.is_active IS TRUE
    AND rc.effective_from <= now() AND (rc.effective_until IS NULL OR rc.effective_until > now());

  SELECT count(DISTINCT a.record_type_code) INTO v_classified_catalogue_count
  FROM public.ttl_dg_classification_assignments_v2 a
  JOIN public.ttl_dg_record_catalogue_v2 rc
    ON rc.record_type_code=a.record_type_code AND rc.scope_kind='WORKSPACE'
  WHERE a.workspace_id=p_workspace_id AND a.scope_kind='WORKSPACE'
    AND rc.is_active IS TRUE AND rc.effective_from <= now()
    AND (rc.effective_until IS NULL OR rc.effective_until > now());

  SELECT count(DISTINCT rc.record_type_code) INTO v_approved_retention_count
  FROM public.ttl_dg_record_catalogue_v2 rc
  JOIN public.ttl_dg_retention_policies_v2 p
    ON p.workspace_id=p_workspace_id AND p.record_type_code=rc.record_type_code
  JOIN public.ttl_dg_retention_policy_versions_v2 v
    ON v.workspace_id=p.workspace_id AND v.policy_id=p.policy_id
  WHERE rc.scope_kind='WORKSPACE' AND rc.is_active IS TRUE
    AND rc.effective_from <= now() AND (rc.effective_until IS NULL OR rc.effective_until > now())
    AND v.status='APPROVED' AND v.effective_from IS NOT NULL AND v.effective_from <= now()
    AND btrim(v.basis_reference) <> ''
    AND v.basis_reference !~* '(test|synthetic|placeholder|unapproved)';

  SELECT count(*) INTO v_active_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id=m.billing_account_id
  WHERE m.workspace_id=p_workspace_id AND lower(m.mapping_status)='active'
    AND m.effective_from <= now() AND (m.effective_until IS NULL OR m.effective_until > now());

  SELECT count(*) INTO v_linked_subscription_count
  FROM public.ttl_subscriptions_v2 s
  WHERE EXISTS (
    SELECT 1 FROM public.ttl_billing_account_workspaces_v2 m
    WHERE m.workspace_id=p_workspace_id AND m.billing_account_id=s.billing_account_id
  );

  SELECT count(*),count(*) FILTER (WHERE membership_status='active')
    INTO v_membership_count,v_active_membership_count
  FROM public.workspace_memberships WHERE workspace_id=p_workspace_id;

  SELECT count(*) INTO v_case_count
  FROM public.ttl_investigation_cases_v2 WHERE workspace_id=p_workspace_id;
  SELECT count(*) INTO v_finding_count
  FROM public.ttl_investigation_findings_v2 f
  JOIN public.ttl_investigation_cases_v2 c ON c.investigation_id=f.investigation_id
  WHERE c.workspace_id=p_workspace_id;
  SELECT count(*) INTO v_remediation_count
  FROM public.ttl_investigation_remediations_v2 r
  JOIN public.ttl_investigation_cases_v2 c ON c.investigation_id=r.investigation_id
  WHERE c.workspace_id=p_workspace_id;
  SELECT count(*) INTO v_action_count
  FROM public.ttl_iis_actions_v2 WHERE workspace_id=p_workspace_id;
  SELECT count(*) INTO v_referral_count
  FROM public.ttl_iis_referrals_v2 WHERE workspace_id=p_workspace_id;
  SELECT count(*) INTO v_evidence_link_count
  FROM public.ttl_iis_evidence_links_v2 WHERE workspace_id=p_workspace_id;
  SELECT count(*) INTO v_preservation_count
  FROM public.ttl_iis_preservation_records_v2 WHERE workspace_id=p_workspace_id;
  SELECT count(*) INTO v_final_snapshot_count
  FROM public.ttl_iis_case_final_snapshots_v2 WHERE workspace_id=p_workspace_id;

  SELECT count(*),count(*) FILTER (WHERE lower(status) NOT IN ('resolved','closed'))
    INTO v_integrity_alert_count,v_unresolved_alert_count
  FROM public.ttl_integrity_alert_effective_v2 WHERE workspace_id=p_workspace_id;

  SELECT count(*),count(*) FILTER (WHERE connected IS TRUE)
    INTO v_provider_connection_count,v_connected_provider_count
  FROM public.provider_connections WHERE workspace_id=p_workspace_id;

  IF v_active_catalogue_count=0 OR v_classified_catalogue_count < v_active_catalogue_count THEN
    v_review_items := v_review_items || jsonb_build_array(jsonb_build_object(
      'code','WORKSPACE_CLASSIFICATION_COVERAGE_INCOMPLETE',
      'active_record_types',v_active_catalogue_count,
      'classified_record_types',v_classified_catalogue_count));
  END IF;
  IF v_active_catalogue_count=0 OR v_approved_retention_count < v_active_catalogue_count THEN
    v_review_items := v_review_items || jsonb_build_array(jsonb_build_object(
      'code','APPROVED_RETENTION_AUTHORITY_INCOMPLETE',
      'active_record_types',v_active_catalogue_count,
      'record_types_with_approved_effective_retention',v_approved_retention_count,
      'note','The captured DG retention schema constrains policy-version status to DRAFT; no DRAFT record is treated as approved authority.'));
  END IF;
  IF v_active_mapping_count > 0 THEN
    v_review_items := v_review_items || jsonb_build_array(jsonb_build_object(
      'code','ACTIVE_BILLING_ACCOUNT_ASSOCIATION_REQUIRES_EXTERNAL_OWNER_RESOLUTION',
      'active_mapping_count',v_active_mapping_count,
      'linked_subscription_count',v_linked_subscription_count,
      'note','WLC inventories Billing V2 only; it does not cancel subscriptions, close accounts or unmap workspace associations.'));
  END IF;
  IF (v_case_count+v_finding_count+v_remediation_count+v_action_count+v_referral_count+v_evidence_link_count+v_preservation_count+v_final_snapshot_count) > 0 THEN
    v_review_items := v_review_items || jsonb_build_array(jsonb_build_object(
      'code','IIS_RECORDS_REQUIRE_PRESERVATION_OWNER_REVIEW',
      'cases',v_case_count,'findings',v_finding_count,'remediations',v_remediation_count,
      'actions',v_action_count,'referrals',v_referral_count,'evidence_links',v_evidence_link_count,
      'preservation_records',v_preservation_count,'final_snapshots',v_final_snapshot_count));
  END IF;
  IF v_unresolved_alert_count > 0 THEN
    v_review_items := v_review_items || jsonb_build_array(jsonb_build_object(
      'code','UNRESOLVED_INTEGRITY_ALERTS',
      'unresolved_alert_count',v_unresolved_alert_count));
  END IF;
  IF v_provider_connection_count > 0 THEN
    v_review_items := v_review_items || jsonb_build_array(jsonb_build_object(
      'code','PROVIDER_CONNECTION_LINEAGE_REQUIRES_OWNER_REVIEW',
      'provider_connection_count',v_provider_connection_count,
      'connected_provider_count',v_connected_provider_count));
  END IF;

  -- These are explicit source-coverage limitations from the WLC-03 source capture.
  -- They intentionally prevent READY until authoritative integrations are present
  -- and verified in a later controlled WLC upgrade.
  v_coverage_gaps := v_coverage_gaps || jsonb_build_array(jsonb_build_object(
    'code','SECURITY_CONTAINMENT_SOURCE_COVERAGE_UNAVAILABLE',
    'evidence','security_containment_v2 service and SQL roots were not present in the reviewed source capture'));
  v_coverage_gaps := v_coverage_gaps || jsonb_build_array(jsonb_build_object(
    'code','FORENSIC_EVIDENCE_SOURCE_COVERAGE_UNAVAILABLE',
    'evidence','forensic_evidence_v2 service and SQL roots were not present in the reviewed source capture'));
  v_coverage_gaps := v_coverage_gaps || jsonb_build_array(jsonb_build_object(
    'code','LEGAL_HOLD_MANAGEMENT_COVERAGE_UNAVAILABLE',
    'evidence','No authoritative legal-hold management/enforcement source was established in the reviewed source capture'));
  v_coverage_gaps := v_coverage_gaps || jsonb_build_array(jsonb_build_object(
    'code','NON_PROVIDER_RESOURCE_ADAPTER_INVENTORY_INCOMPLETE',
    'evidence','The scoped WLC snapshot confirms provider connections but does not provide authoritative instance inventories for every active Data Governance record adapter'));

  v_counts := jsonb_build_object(
    'active_catalogue_record_types',v_active_catalogue_count,
    'classified_catalogue_record_types',v_classified_catalogue_count,
    'record_types_with_approved_effective_retention',v_approved_retention_count,
    'active_billing_account_mappings',v_active_mapping_count,
    'linked_subscription_rows',v_linked_subscription_count,
    'membership_rows',v_membership_count,
    'active_memberships',v_active_membership_count,
    'iis_cases',v_case_count,'iis_findings',v_finding_count,'iis_remediations',v_remediation_count,
    'iis_actions',v_action_count,'iis_referrals',v_referral_count,'iis_evidence_links',v_evidence_link_count,
    'iis_preservation_records',v_preservation_count,'iis_final_snapshots',v_final_snapshot_count,
    'integrity_alerts',v_integrity_alert_count,'unresolved_integrity_alerts',v_unresolved_alert_count,
    'provider_connections',v_provider_connection_count,'connected_provider_connections',v_connected_provider_count);

  v_snapshot := jsonb_build_object(
    'snapshot_schema','TTL_WLC_DISPOSITION_DEPENDENCY_SNAPSHOT',
    'snapshot_schema_version','1.0.0',
    'workspace_id',p_workspace_id,
    'workspace_name',v_workspace_name,
    'observed_operational_state',v_state,
    'observed_state_version',v_state_version,
    'counts',v_counts,
    'review_items',v_review_items,
    'coverage_gaps',v_coverage_gaps,
    'limitations',jsonb_build_array(
      'Logical decommission only; no physical deletion, cascade, archival transfer or storage mutation is performed.',
      'Artifact filesystem WORM/retention-lock guarantees were not established; WLC does not represent existing storage as an immutable archive.',
      'Membership, audit, claims, evidence, IIS and provider records remain preserved in place.',
      'Billing V2 and Entitlements V2 objects are read-only dependencies and are never changed by WLC.'
    ));
  v_hash := encode(pg_catalog.sha256(pg_catalog.convert_to(v_snapshot::text,'UTF8')),'hex');

  RETURN jsonb_build_object(
    'ready',jsonb_array_length(v_review_items)=0 AND jsonb_array_length(v_coverage_gaps)=0,
    'dependency_snapshot_sha256',v_hash,
    'snapshot',v_snapshot);
END;
$function$;

-- Append-only dependency assessment. DISPOSITION may be reassessed while its request
-- remains REVIEW_REQUIRED; other request types continue through the untouched WLC-02 function.
CREATE FUNCTION public.ttl_wlc_assess_disposition_request_v2(
  p_workspace_id integer,p_request_id uuid,p_reason_text text
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_user_id integer;
  v_scope_id integer;
  v_state public.ttl_workspace_lifecycle_states_v2%ROWTYPE;
  v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE;
  v_evidence jsonb;
  v_details jsonb;
  v_outcome text;
  v_num integer;
  v_assessment_id uuid;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN
    RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN
    RAISE EXCEPTION 'active membership required' USING ERRCODE='42501';
  END IF;
  -- Preserve the canonical global lock order: state first, request second.
  SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle state missing' USING ERRCODE='P0002'; END IF;
  SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2
   WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle request not found' USING ERRCODE='P0002'; END IF;
  IF v_request.request_type<>'DISPOSITION' THEN
    RAISE EXCEPTION 'WLC03B disposition assessor only accepts DISPOSITION requests' USING ERRCODE='22023';
  END IF;
  IF v_request.status NOT IN ('REQUESTED','REVIEW_REQUIRED') THEN
    RAISE EXCEPTION 'disposition request is not awaiting or eligible for reassessment' USING ERRCODE='55000';
  END IF;
  IF length(btrim(coalesce(p_reason_text,'')))<8 THEN
    RAISE EXCEPTION 'assessment reason is required' USING ERRCODE='22023';
  END IF;

  IF v_state.operational_state<>'SUSPENDED' OR v_state.state_version<>v_request.expected_state_version THEN
    v_outcome:='BLOCKED';
    v_details:=jsonb_build_object(
      'assessment_type','DISPOSITION_DEPENDENCY_REVIEW',
      'blocker','WORKSPACE_STATE_NOT_SUSPENDED_OR_VERSION_STALE',
      'observed_state',v_state.operational_state,
      'observed_state_version',v_state.state_version,
      'expected_state_version',v_request.expected_state_version,
      'assessment_reason',btrim(p_reason_text));
  ELSE
    v_evidence:=public.ttl_wlc_collect_disposition_evidence_v2(p_workspace_id);
    v_outcome:=CASE WHEN (v_evidence->>'ready')::boolean THEN 'READY' ELSE 'REVIEW_REQUIRED' END;
    v_details:=jsonb_build_object(
      'assessment_type','DISPOSITION_DEPENDENCY_REVIEW',
      'observed_state',v_state.operational_state,
      'observed_state_version',v_state.state_version,
      'expected_state_version',v_request.expected_state_version,
      'dependency_evidence',v_evidence,
      'assessment_reason',btrim(p_reason_text),
      'disposition_execution_enabled',false);
  END IF;

  SELECT COALESCE(max(a.assessment_number),0)+1 INTO v_num
  FROM public.ttl_workspace_lifecycle_assessments_v2 a
  WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id;
  INSERT INTO public.ttl_workspace_lifecycle_assessments_v2(
    workspace_id,request_id,assessment_number,outcome,details_json,assessed_by_user_id
  ) VALUES(p_workspace_id,p_request_id,v_num,v_outcome,v_details,v_user_id)
  RETURNING assessment_id INTO v_assessment_id;
  UPDATE public.ttl_workspace_lifecycle_requests_v2
  SET status=CASE WHEN v_outcome='READY' THEN 'ASSESSED'
                  WHEN v_outcome='BLOCKED' THEN 'BLOCKED'
                  ELSE 'REVIEW_REQUIRED' END,
      assessed_at=now(),updated_at=now()
  WHERE workspace_id=p_workspace_id AND request_id=p_request_id;

  RETURN jsonb_build_object(
    'request_id',p_request_id,'workspace_id',p_workspace_id,
    'assessment_id',v_assessment_id,'assessment_number',v_num,
    'outcome',v_outcome,
    'status',CASE WHEN v_outcome='READY' THEN 'ASSESSED' WHEN v_outcome='BLOCKED' THEN 'BLOCKED' ELSE 'REVIEW_REQUIRED' END,
    'details',v_details);
END;
$function$;

-- Approval revalidates the exact snapshot. A changed or unresolved snapshot produces
-- a new append-only assessment and no approval row. The one-approval-per-request UNIQUE
-- constraint remains in force and therefore makes an approval single-use.
CREATE FUNCTION public.ttl_wlc_approve_disposition_request_v2(
  p_workspace_id integer,p_request_id uuid,p_decision text,p_reason_text text
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_user_id integer;
  v_scope_id integer;
  v_state public.ttl_workspace_lifecycle_states_v2%ROWTYPE;
  v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE;
  v_assessment public.ttl_workspace_lifecycle_assessments_v2%ROWTYPE;
  v_evidence jsonb;
  v_current_hash text;
  v_prior_hash text;
  v_details jsonb;
  v_outcome text;
  v_num integer;
  v_new_assessment_id uuid;
  v_approval_id uuid;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN
    RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN
    RAISE EXCEPTION 'active membership required' USING ERRCODE='42501';
  END IF;
  IF p_decision IS NULL OR p_decision NOT IN ('APPROVED','REJECTED') OR length(btrim(coalesce(p_reason_text,'')))<12 THEN
    RAISE EXCEPTION 'invalid lifecycle decision' USING ERRCODE='22023';
  END IF;
  -- Preserve state -> request lock order for all WLC mutations.
  SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle state missing' USING ERRCODE='P0002'; END IF;
  SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2
   WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle request not found' USING ERRCODE='P0002'; END IF;
  IF v_request.request_type<>'DISPOSITION' THEN
    RAISE EXCEPTION 'WLC03B approver only accepts DISPOSITION requests' USING ERRCODE='22023';
  END IF;
  IF v_request.requested_by_user_id=v_user_id THEN
    RAISE EXCEPTION 'requester cannot approve or reject own request' USING ERRCODE='42501';
  END IF;
  IF EXISTS(SELECT 1 FROM public.ttl_workspace_lifecycle_approvals_v2 a WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id) THEN
    RAISE EXCEPTION 'a disposition decision has already been recorded for this request' USING ERRCODE='55000';
  END IF;

  IF p_decision='REJECTED' THEN
    IF v_request.status NOT IN ('REQUESTED','ASSESSED','REVIEW_REQUIRED') THEN
      RAISE EXCEPTION 'disposition request is not eligible for rejection' USING ERRCODE='55000';
    END IF;
    INSERT INTO public.ttl_workspace_lifecycle_approvals_v2(
      workspace_id,request_id,approver_user_id,decision,reason_text
    ) VALUES(p_workspace_id,p_request_id,v_user_id,'REJECTED',btrim(p_reason_text))
    RETURNING approval_id INTO v_approval_id;
    UPDATE public.ttl_workspace_lifecycle_requests_v2
      SET status='REJECTED',approved_at=now(),updated_at=now()
      WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
    RETURN jsonb_build_object('approval_id',v_approval_id,'approval_created',true,
      'request_id',p_request_id,'workspace_id',p_workspace_id,'decision','REJECTED','status','REJECTED');
  END IF;

  IF v_request.status<>'ASSESSED' THEN
    RAISE EXCEPTION 'disposition request must have a current READY assessment before approval' USING ERRCODE='55000';
  END IF;
  IF v_state.operational_state<>'SUSPENDED'
     OR v_state.state_version<>v_request.expected_state_version THEN
    v_outcome:='BLOCKED';
    v_details:=jsonb_build_object(
      'assessment_type','DISPOSITION_APPROVAL_REVALIDATION',
      'blocker','WORKSPACE_STATE_STALE_OR_NOT_SUSPENDED',
      'observed_state',v_state.operational_state,
      'observed_state_version',v_state.state_version,
      'expected_state_version',v_request.expected_state_version,
      'approval_created',false);
  ELSE
    SELECT * INTO v_assessment
    FROM public.ttl_workspace_lifecycle_assessments_v2 a
    WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id
    ORDER BY a.assessment_number DESC LIMIT 1;
    IF NOT FOUND OR v_assessment.outcome<>'READY' THEN
      RAISE EXCEPTION 'latest disposition assessment is not READY' USING ERRCODE='55000';
    END IF;
    v_evidence:=public.ttl_wlc_collect_disposition_evidence_v2(p_workspace_id);
    v_current_hash:=v_evidence->>'dependency_snapshot_sha256';
    v_prior_hash:=v_assessment.details_json->'dependency_evidence'->>'dependency_snapshot_sha256';
    IF NOT COALESCE((v_evidence->>'ready')::boolean,false)
       OR v_current_hash IS NULL OR v_current_hash IS DISTINCT FROM v_prior_hash THEN
      v_outcome:='REVIEW_REQUIRED';
      v_details:=jsonb_build_object(
        'assessment_type','DISPOSITION_APPROVAL_REVALIDATION',
        'blocker',CASE WHEN NOT (v_evidence->>'ready')::boolean
                       THEN 'DEPENDENCY_EVIDENCE_NOT_READY'
                       ELSE 'DEPENDENCY_SNAPSHOT_CHANGED_SINCE_ASSESSMENT' END,
        'prior_dependency_snapshot_sha256',v_prior_hash,
        'current_dependency_evidence',v_evidence,
        'observed_state',v_state.operational_state,
        'observed_state_version',v_state.state_version,
        'expected_state_version',v_request.expected_state_version,
        'approval_created',false);
    ELSE
      INSERT INTO public.ttl_workspace_lifecycle_approvals_v2(
        workspace_id,request_id,approver_user_id,decision,reason_text,
        dependency_assessment_id,dependency_snapshot_sha256,approved_state_version
      ) VALUES(
        p_workspace_id,p_request_id,v_user_id,'APPROVED',btrim(p_reason_text),
        v_assessment.assessment_id,v_current_hash,v_state.state_version
      ) RETURNING approval_id INTO v_approval_id;
      UPDATE public.ttl_workspace_lifecycle_requests_v2
        SET status='APPROVED',approved_at=now(),updated_at=now()
        WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
      RETURN jsonb_build_object(
        'approval_id',v_approval_id,'approval_created',true,
        'request_id',p_request_id,'workspace_id',p_workspace_id,'decision','APPROVED','status','APPROVED',
        'dependency_assessment_id',v_assessment.assessment_id,
        'dependency_snapshot_sha256',v_current_hash,
        'approved_state_version',v_state.state_version);
    END IF;
  END IF;

  SELECT COALESCE(max(a.assessment_number),0)+1 INTO v_num
  FROM public.ttl_workspace_lifecycle_assessments_v2 a
  WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id;
  INSERT INTO public.ttl_workspace_lifecycle_assessments_v2(
    workspace_id,request_id,assessment_number,outcome,details_json,assessed_by_user_id
  ) VALUES(p_workspace_id,p_request_id,v_num,v_outcome,v_details,v_user_id)
  RETURNING assessment_id INTO v_new_assessment_id;
  UPDATE public.ttl_workspace_lifecycle_requests_v2
    SET status=CASE WHEN v_outcome='BLOCKED' THEN 'BLOCKED' ELSE 'REVIEW_REQUIRED' END,
        assessed_at=now(),updated_at=now()
    WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
  RETURN jsonb_build_object(
    'approval_created',false,'request_id',p_request_id,'workspace_id',p_workspace_id,
    'decision','APPROVAL_NOT_RECORDED','status',CASE WHEN v_outcome='BLOCKED' THEN 'BLOCKED' ELSE 'REVIEW_REQUIRED' END,
    'revalidation_assessment_id',v_new_assessment_id,'revalidation_assessment_number',v_num,
    'outcome',v_outcome,'details',v_details);
END;
$function$;

-- Execution performs a final fresh dependency collection and requires exact equality
-- with the approval-bound hash and lifecycle version. Failure appends evidence and marks
-- the request BLOCKED without changing lifecycle state or any dependent resource.
CREATE FUNCTION public.ttl_wlc_execute_disposition_request_v2(
  p_workspace_id integer,p_request_id uuid,p_reason_text text
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_user_id integer;
  v_scope_id integer;
  v_state public.ttl_workspace_lifecycle_states_v2%ROWTYPE;
  v_request public.ttl_workspace_lifecycle_requests_v2%ROWTYPE;
  v_approval public.ttl_workspace_lifecycle_approvals_v2%ROWTYPE;
  v_assessment public.ttl_workspace_lifecycle_assessments_v2%ROWTYPE;
  v_evidence jsonb;
  v_current_hash text;
  v_details jsonb;
  v_num integer;
  v_block_assessment_id uuid;
  v_now timestamptz;
BEGIN
  v_user_id:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
  v_scope_id:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
  IF v_user_id IS NULL OR v_scope_id IS DISTINCT FROM p_workspace_id THEN
    RAISE EXCEPTION 'workspace/user context mismatch' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=p_workspace_id AND m.user_id=v_user_id AND m.membership_status='active') THEN
    RAISE EXCEPTION 'active membership required' USING ERRCODE='42501';
  END IF;
  IF length(btrim(coalesce(p_reason_text,'')))<12 THEN
    RAISE EXCEPTION 'execution reason is required' USING ERRCODE='22023';
  END IF;

  -- Canonical lock order: workspace state -> request -> approval.
  SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle state missing' USING ERRCODE='P0002'; END IF;
  SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2
   WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'lifecycle request not found' USING ERRCODE='P0002'; END IF;
  IF v_request.request_type<>'DISPOSITION' OR v_request.status<>'APPROVED' THEN
    RAISE EXCEPTION 'approved disposition request is required for execution' USING ERRCODE='55000';
  END IF;
  IF v_user_id=v_request.requested_by_user_id THEN
    RAISE EXCEPTION 'requester cannot execute own request' USING ERRCODE='42501';
  END IF;
  SELECT * INTO v_approval FROM public.ttl_workspace_lifecycle_approvals_v2 a
   WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id FOR SHARE;
  IF NOT FOUND OR v_approval.decision<>'APPROVED'
     OR v_approval.approver_user_id=v_user_id
     OR v_approval.dependency_assessment_id IS NULL
     OR v_approval.dependency_snapshot_sha256 IS NULL
     OR v_approval.approved_state_version IS NULL THEN
    RAISE EXCEPTION 'independent evidence-bound approval is required; executor must differ from requester and approver' USING ERRCODE='42501';
  END IF;

  SELECT * INTO v_assessment FROM public.ttl_workspace_lifecycle_assessments_v2 a
   WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id
   ORDER BY a.assessment_number DESC LIMIT 1;
  IF NOT FOUND OR v_assessment.assessment_id IS DISTINCT FROM v_approval.dependency_assessment_id
     OR v_assessment.outcome<>'READY' THEN
    v_details:=jsonb_build_object(
      'assessment_type','DISPOSITION_EXECUTION_REVALIDATION',
      'blocker','APPROVAL_ASSESSMENT_REFERENCE_STALE',
      'approved_assessment_id',v_approval.dependency_assessment_id,
      'latest_assessment_id',v_assessment.assessment_id,
      'approval_created_at',v_approval.created_at);
  ELSIF v_state.operational_state<>'SUSPENDED'
     OR v_state.state_version<>v_request.expected_state_version
     OR v_state.state_version<>v_approval.approved_state_version THEN
    v_details:=jsonb_build_object(
      'assessment_type','DISPOSITION_EXECUTION_REVALIDATION',
      'blocker','WORKSPACE_STATE_CHANGED_AFTER_APPROVAL',
      'observed_state',v_state.operational_state,
      'observed_state_version',v_state.state_version,
      'request_expected_state_version',v_request.expected_state_version,
      'approval_state_version',v_approval.approved_state_version);
  ELSE
    v_evidence:=public.ttl_wlc_collect_disposition_evidence_v2(p_workspace_id);
    v_current_hash:=v_evidence->>'dependency_snapshot_sha256';
    IF NOT COALESCE((v_evidence->>'ready')::boolean,false)
       OR v_current_hash IS NULL
       OR v_current_hash IS DISTINCT FROM v_approval.dependency_snapshot_sha256 THEN
      v_details:=jsonb_build_object(
        'assessment_type','DISPOSITION_EXECUTION_REVALIDATION',
        'blocker',CASE WHEN NOT (v_evidence->>'ready')::boolean
                       THEN 'DEPENDENCY_EVIDENCE_NOT_READY_AT_EXECUTION'
                       ELSE 'DEPENDENCY_SNAPSHOT_CHANGED_AFTER_APPROVAL' END,
        'approved_dependency_snapshot_sha256',v_approval.dependency_snapshot_sha256,
        'current_dependency_evidence',v_evidence,
        'observed_state',v_state.operational_state,
        'observed_state_version',v_state.state_version);
    ELSE
      v_now:=now();
      UPDATE public.ttl_workspace_lifecycle_states_v2
      SET operational_state='DECOMMISSIONED',state_version=state_version+1,
          last_reason_code=v_request.reason_code,last_reason_text=btrim(p_reason_text),
          last_actor_user_id=v_user_id,updated_at=v_now
      WHERE workspace_id=p_workspace_id;
      INSERT INTO public.ttl_workspace_lifecycle_events_v2(
        workspace_id,state_version,event_type,from_state,to_state,actor_kind,actor_user_id,
        reason_code,reason_text,metadata_json
      ) VALUES(
        p_workspace_id,v_state.state_version+1,'STATE_TRANSITIONED','SUSPENDED','DECOMMISSIONED',
        'USER',v_user_id,v_request.reason_code,btrim(p_reason_text),
        jsonb_build_object(
          'request_id',p_request_id,'request_type','DISPOSITION',
          'approval_id',v_approval.approval_id,
          'approved_by_user_id',v_approval.approver_user_id,
          'executor_user_id',v_user_id,
          'dependency_assessment_id',v_approval.dependency_assessment_id,
          'dependency_snapshot_sha256',v_approval.dependency_snapshot_sha256,
          'old_state_version',v_state.state_version,
          'new_state_version',v_state.state_version+1,
          'decommission_method','LOGICAL_STATE_TRANSITION_ONLY',
          'physical_deletion_performed',false,
          'archive_execution_performed',false,
          'membership_records_modified',false,
          'billing_v2_objects_modified',false,
          'entitlements_v2_objects_modified',false,
          'evidence_and_iis_records_modified',false)
      );
      UPDATE public.ttl_workspace_lifecycle_requests_v2
      SET status='EXECUTED',executed_at=v_now,updated_at=v_now
      WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
      RETURN jsonb_build_object(
        'executed',true,'request_id',p_request_id,'workspace_id',p_workspace_id,
        'request_type','DISPOSITION','status','EXECUTED',
        'from_state','SUSPENDED','to_state','DECOMMISSIONED',
        'old_state_version',v_state.state_version,'new_state_version',v_state.state_version+1,
        'approval_id',v_approval.approval_id,
        'dependency_assessment_id',v_approval.dependency_assessment_id,
        'dependency_snapshot_sha256',v_approval.dependency_snapshot_sha256,
        'approved_by_user_id',v_approval.approver_user_id,'executed_by_user_id',v_user_id,
        'physical_deletion_performed',false,'archive_execution_performed',false);
    END IF;
  END IF;

  SELECT COALESCE(max(a.assessment_number),0)+1 INTO v_num
  FROM public.ttl_workspace_lifecycle_assessments_v2 a
  WHERE a.workspace_id=p_workspace_id AND a.request_id=p_request_id;
  INSERT INTO public.ttl_workspace_lifecycle_assessments_v2(
    workspace_id,request_id,assessment_number,outcome,details_json,assessed_by_user_id
  ) VALUES(p_workspace_id,p_request_id,v_num,'BLOCKED',v_details,v_user_id)
  RETURNING assessment_id INTO v_block_assessment_id;
  UPDATE public.ttl_workspace_lifecycle_requests_v2
  SET status='BLOCKED',assessed_at=now(),updated_at=now()
  WHERE workspace_id=p_workspace_id AND request_id=p_request_id;
  RETURN jsonb_build_object(
    'executed',false,'request_id',p_request_id,'workspace_id',p_workspace_id,
    'request_type','DISPOSITION','status','BLOCKED',
    'revalidation_assessment_id',v_block_assessment_id,
    'revalidation_assessment_number',v_num,'details',v_details,
    'workspace_state_changed',false);
END;
$function$;

-- Keep ownership and runtime EXECUTE bounded to the existing application role.
ALTER FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(integer) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_assess_disposition_request_v2(integer,uuid,text) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_approve_disposition_request_v2(integer,uuid,text,text) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_wlc_execute_disposition_request_v2(integer,uuid,text) OWNER TO neondb_owner;

REVOKE ALL ON FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_wlc_assess_disposition_request_v2(integer,uuid,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_wlc_approve_disposition_request_v2(integer,uuid,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_wlc_execute_disposition_request_v2(integer,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(integer) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_assess_disposition_request_v2(integer,uuid,text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_approve_disposition_request_v2(integer,uuid,text,text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_wlc_execute_disposition_request_v2(integer,uuid,text) TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(integer) IS
  'WLC-03B read-only, workspace-scoped disposition dependency collector. Coverage gaps always fail closed.';
COMMENT ON FUNCTION public.ttl_wlc_assess_disposition_request_v2(integer,uuid,text) IS
  'WLC-03B append-only DISPOSITION assessment. REVIEW_REQUIRED requests may be reassessed.';
COMMENT ON FUNCTION public.ttl_wlc_approve_disposition_request_v2(integer,uuid,text,text) IS
  'WLC-03B independent DISPOSITION decision with state and dependency snapshot revalidation.';
COMMENT ON FUNCTION public.ttl_wlc_execute_disposition_request_v2(integer,uuid,text) IS
  'WLC-03B logical SUSPENDED-to-DECOMMISSIONED transition only; never deletes or archives dependent data.';

COMMIT;
