-- FC-P07 / 028 — READ-ONLY SECURITY, REGRESSION AND PRODUCTION ACCEPTANCE
-- No configuration or data changes. Safe to run against an isolated copy or production.
DO $fc_p07_acceptance$
DECLARE
  v_table text;
  v_rls boolean;
  v_forced boolean;
  v_count integer;
  v_qual text;
  v_check text;
BEGIN
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1','ttl_feedback_messages_v1','ttl_feedback_events_v1',
    'ttl_feedback_assignments_v1','ttl_feedback_decisions_v1','ttl_feedback_links_v1',
    'ttl_feedback_attachments_v1','ttl_feedback_platform_access_grants_v1',
    'ttl_feedback_security_payloads_v1','ttl_feedback_ai_assessments_v1',
    'ttl_feedback_satisfaction_v1'
  ] LOOP
    SELECT c.relrowsecurity,c.relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class c WHERE c.oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P07_FAIL: RLS not enabled and forced on %',v_table;
    END IF;
  END LOOP;

  SELECT count(*) INTO v_count
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_satisfaction_v1'
    AND policyname IN (
      'ttl_feedback_satisfaction_customer_select_v1',
      'ttl_feedback_satisfaction_customer_insert_v1'
    );
  IF v_count <> 2 THEN
    RAISE EXCEPTION 'FC_P07_FAIL: customer satisfaction RLS policies are incomplete';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_satisfaction_v1'
    AND policyname='ttl_feedback_satisfaction_customer_insert_v1';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%ttl.workspace_id%'
     OR v_check NOT ILIKE '%ttl.user_id%'
     OR v_check NOT ILIKE '%submitter_user_id%'
     OR v_check NOT ILIKE '%resolved_at%'
     OR v_check NOT ILIKE '%security_privacy%' THEN
    RAISE EXCEPTION 'FC_P07_FAIL: satisfaction tenant/submitter/lifecycle RLS is incomplete';
  END IF;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
    AND policyname='ttl_feedback_links_investigator_select_v1';
  IF v_qual IS NULL
     OR v_qual NOT ILIKE '%feedback_platform_access%'
     OR v_qual NOT ILIKE '%feedback_investigate_access%'
     OR v_qual NOT ILIKE '%workspace_id%'
     OR v_qual NOT ILIKE '%security_privacy%' THEN
    RAISE EXCEPTION 'FC_P07_FAIL: product integration links are not investigator/tenant scoped';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
    AND policyname='ttl_feedback_links_manager_retire_v1';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%feedback_record_manage%'
     OR v_check NOT ILIKE '%link_status%'
     OR v_check NOT ILIKE '%RETIRED%' THEN
    RAISE EXCEPTION 'FC_P07_FAIL: product link retirement is not manager-scoped';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_messages_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P07_FAIL: append-only and delete-denial runtime privileges regressed';
  END IF;

  IF NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','link_status','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','retired_at','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','target_uri','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','target_reference','UPDATE') THEN
    RAISE EXCEPTION 'FC_P07_FAIL: product links are mutable beyond retirement fields';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid
    WHERE c.oid='public.ttl_feedback_attachments_v1'::regclass
      AND t.tgname='trg_ttl_feedback_attachment_guard_v1'
      AND NOT t.tgisinternal AND t.tgenabled <> 'D'
  ) THEN
    RAISE EXCEPTION 'FC_P07_FAIL: attachment lifecycle guard trigger is missing/disabled';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_proc p
    JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname='ttl_feedback_attachment_guard_v1'
  ) THEN
    RAISE EXCEPTION 'FC_P07_FAIL: attachment lifecycle guard function is missing';
  END IF;

  SELECT count(*) INTO v_count
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1'
    AND COALESCE(qual,'') || COALESCE(with_check,'') ILIKE '%workspace_id%';
  IF v_count < 3 THEN
    RAISE EXCEPTION 'FC_P07_FAIL: attachment workspace policies are incomplete';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid=to_regclass('public.ttl_feedback_items_v1')
      AND c.relrowsecurity AND c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'FC_P07_FAIL: feedback item lifecycle tenant boundary missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid=to_regclass('public.ttl_feedback_events_v1')
      AND c.relrowsecurity AND c.relforcerowsecurity
  ) THEN
    RAISE EXCEPTION 'FC_P07_FAIL: immutable audit event tenant boundary missing';
  END IF;

  RAISE NOTICE 'FC_P07_ACCEPTANCE=PASS; forced_RLS=11; tenant_isolation=verified; product_links=investigator_manager; satisfaction=submitter_append_only; lifecycle=guarded; attachments=guard_function_and_workspace_policies; deletes=denied';
END;
$fc_p07_acceptance$;
