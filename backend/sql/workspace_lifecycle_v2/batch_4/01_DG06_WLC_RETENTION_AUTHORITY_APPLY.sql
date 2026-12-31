-- Rebuilt from the exact installed production function definition. Only the
-- retention-authority count and its explanatory note differ from the deployed
-- function body; all other WLC03B checks, counts, lock/security behavior and
-- explicit source-coverage gaps are preserved.
BEGIN;

DO $dg06_wlc_guard$
DECLARE
  v_function_oid oid;
  v_owner text;
  v_security_definer boolean;
  v_config text[];
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'DG-06 WLC retention-authority integration requires neondb / neondb_owner';
  END IF;
  IF to_regclass('public.ttl_dg_record_catalogue_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policies_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_versions_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_submissions_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_decisions_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_activation_events_v2') IS NULL
     OR to_regclass('public.ttl_dg_retention_policy_current_v2') IS NULL THEN
    RAISE EXCEPTION 'DG-06 stopped: required DG-05 authority relations are missing';
  END IF;
  IF EXISTS (
    SELECT 1
    FROM pg_class c
    WHERE c.oid IN (
      'public.ttl_dg_record_catalogue_v2'::regclass,
      'public.ttl_dg_retention_policies_v2'::regclass,
      'public.ttl_dg_retention_policy_versions_v2'::regclass,
      'public.ttl_dg_retention_policy_submissions_v2'::regclass,
      'public.ttl_dg_retention_policy_decisions_v2'::regclass,
      'public.ttl_dg_retention_policy_activation_events_v2'::regclass,
      'public.ttl_dg_retention_policy_current_v2'::regclass
    )
      AND NOT c.relrowsecurity
  ) THEN
    RAISE EXCEPTION 'DG-06 stopped: an authoritative DG relation has RLS disabled';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
      AND conname='ck_ttl_dg_retention_status'
      AND pg_get_expr(conbin,conrelid) = '((status)::text = ''DRAFT''::text)'
      AND convalidated
  ) THEN
    RAISE EXCEPTION 'DG-06 stopped: expected immutable DRAFT-only version status constraint was not found';
  END IF;
  SELECT p.oid,pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig
    INTO v_function_oid,v_owner,v_security_definer,v_config
  FROM pg_proc p
  WHERE p.oid='public.ttl_wlc_collect_disposition_evidence_v2(integer)'::regprocedure;
  IF NOT FOUND OR v_owner <> 'neondb_owner' OR NOT v_security_definer
     OR NOT ('search_path=pg_catalog, public' = ANY(v_config))
     OR NOT ('statement_timeout=5s' = ANY(v_config))
     OR NOT has_function_privilege('ttl_app_runtime',v_function_oid,'EXECUTE') THEN
    RAISE EXCEPTION 'DG-06 stopped: WLC collector owner/security/search_path/timeout/runtime grant differs from the approved contract';
  END IF;
  IF EXISTS (
    SELECT 1
    FROM aclexplode(COALESCE((SELECT proacl FROM pg_proc WHERE oid=v_function_oid),acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=v_function_oid)))) acl
    WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
  ) THEN
    RAISE EXCEPTION 'DG-06 stopped: WLC collector has an unexpected PUBLIC execute grant';
  END IF;
END;
$dg06_wlc_guard$;

CREATE OR REPLACE FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(p_workspace_id integer)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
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

  -- DG-05 policy versions are immutable DRAFT records. Approved retention
  -- authority comes from the independent decision ledger and the exact current
  -- activation projection, not from a mutable policy-version status.
  SELECT count(DISTINCT rc.record_type_code) INTO v_approved_retention_count
  FROM public.ttl_dg_record_catalogue_v2 rc
  JOIN public.ttl_dg_retention_policy_current_v2 current_policy
    ON current_policy.workspace_id = p_workspace_id
   AND current_policy.record_type_code = rc.record_type_code
  JOIN public.ttl_dg_retention_policies_v2 p
    ON p.workspace_id = current_policy.workspace_id
   AND p.policy_id = current_policy.policy_id
   AND p.record_type_code = current_policy.record_type_code
  JOIN public.ttl_dg_retention_policy_activation_events_v2 activation
    ON activation.workspace_id = current_policy.workspace_id
   AND activation.record_type_code = current_policy.record_type_code
   AND activation.policy_id = current_policy.policy_id
   AND activation.activation_event_id = current_policy.activation_event_id
   AND activation.policy_version_id = current_policy.policy_version_id
   AND activation.version_number = current_policy.version_number
   AND activation.activated_by_user_id = current_policy.activated_by_user_id
   AND activation.activated_at = current_policy.activated_at
  JOIN public.ttl_dg_retention_policy_submissions_v2 submission
    ON submission.workspace_id = activation.workspace_id
   AND submission.policy_id = activation.policy_id
   AND submission.submission_id = activation.submission_id
   AND submission.policy_version_id = activation.policy_version_id
   AND submission.version_number = activation.version_number
   AND submission.policy_author_user_id = activation.policy_author_user_id
   AND submission.submitted_by_user_id = activation.submitted_by_user_id
  JOIN public.ttl_dg_retention_policy_decisions_v2 decision
    ON decision.workspace_id = activation.workspace_id
   AND decision.policy_id = activation.policy_id
   AND decision.submission_id = activation.submission_id
   AND decision.decision_id = activation.decision_id
   AND decision.decided_by_user_id = activation.decided_by_user_id
   AND decision.decision_code = 'APPROVED'
  JOIN public.ttl_dg_retention_policy_versions_v2 v
    ON v.workspace_id = current_policy.workspace_id
   AND v.policy_id = current_policy.policy_id
   AND v.policy_version_id = current_policy.policy_version_id
   AND v.version_number = current_policy.version_number
  WHERE rc.scope_kind='WORKSPACE' AND rc.is_active IS TRUE
    AND rc.effective_from <= statement_timestamp()
    AND (rc.effective_until IS NULL OR rc.effective_until > statement_timestamp())
    AND activation.decision_code = 'APPROVED'
    AND submission.submitted_at <= decision.decided_at
    AND decision.decided_at <= activation.activated_at
    AND activation.activated_at <= statement_timestamp()
    AND v.effective_from IS NOT NULL
    AND v.effective_from <= statement_timestamp()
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
  FROM public.integrity_alerts WHERE workspace_id=p_workspace_id;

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
      'note','DG-05 policy versions remain immutable DRAFT records. Approved authority is recognized only through the exact immutable submission, independent APPROVED decision, activation event and current policy projection.'));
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


COMMENT ON FUNCTION public.ttl_wlc_collect_disposition_evidence_v2(integer) IS
  'WLC DG-06: read-only, workspace-scoped disposition dependency collector. Retention authority is recognized only through the exact DG-05 current projection, activation event, immutable submission and independent APPROVED decision. No retention-version status mutation or record disposition is performed.';

COMMIT;
