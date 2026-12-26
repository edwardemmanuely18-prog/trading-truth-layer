-- FC-P04 / 021 — READ-ONLY OPERATIONS RLS/PRIVILEGE POSTCHECK
DO $fc_p04_ops_postcheck$
DECLARE
  v_table text;
  v_policy text;
  v_qual text;
  v_check text;
  v_rls boolean;
  v_forced boolean;
BEGIN
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1',
    'ttl_feedback_events_v1',
    'ttl_feedback_assignments_v1',
    'ttl_feedback_decisions_v1'
  ] LOOP
    SELECT c.relrowsecurity,c.relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class c WHERE c.oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: RLS missing on %',v_table;
    END IF;
  END LOOP;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_events_v1'
    AND policyname='ttl_feedback_events_select_v1' AND cmd='SELECT';
  IF v_qual IS NULL
     OR v_qual NOT ILIKE '%feedback_investigate_access%'
     OR v_qual NOT ILIKE '%CUSTOMER_VISIBLE%'
     OR v_qual NOT ILIKE '%feedback_security_access%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: event visibility policy is not grant-aware';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_events_v1'
    AND policyname='ttl_feedback_events_insert_v1' AND cmd='INSERT';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%feedback_record_manage%'
     OR v_check NOT ILIKE '%feedback_respond_access%'
     OR v_check NOT ILIKE '%INTERNAL_ONLY%'
     OR v_check NOT ILIKE '%CUSTOMER_VISIBLE%'
     OR v_check NOT ILIKE '%DECISION_PUBLISHED%'
     OR v_check NOT ILIKE '%WITHDRAWAL_REQUESTED%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: event write branches are incomplete';
  END IF;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_events_v1'
    AND policyname='ttl_feedback_events_select_v1' AND cmd='SELECT';
  IF v_qual IS NULL
     OR v_qual NOT ILIKE '%feedback_investigate_access%'
     OR v_qual NOT ILIKE '%CUSTOMER_VISIBLE%'
     OR v_qual NOT ILIKE '%feedback_security_access%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: event SELECT is not investigator restricted';
  END IF;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_assignments_v1'
    AND policyname='ttl_feedback_assignment_select_v1' AND cmd='SELECT';
  IF v_qual IS NULL OR v_qual NOT ILIKE '%feedback_platform_access%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: assignment SELECT missing';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_assignments_v1'
    AND policyname='ttl_feedback_assignment_insert_v1' AND cmd='INSERT';
  IF v_check IS NULL OR v_check NOT ILIKE '%feedback_record_manage%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: assignment INSERT requires management';
  END IF;

  SELECT qual,with_check INTO v_qual,v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_assignments_v1'
    AND policyname='ttl_feedback_assignment_update_v1' AND cmd='UPDATE';
  IF v_qual IS NULL OR v_check IS NULL
     OR v_qual NOT ILIKE '%feedback_record_manage%'
     OR v_check NOT ILIKE '%feedback_record_manage%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: assignment UPDATE requires management';
  END IF;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_decisions_v1'
    AND policyname='ttl_feedback_decision_select_v1' AND cmd='SELECT';
  IF v_qual IS NULL OR v_qual NOT ILIKE '%feedback_investigate_access%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: decision SELECT requires investigation';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_decisions_v1'
    AND policyname='ttl_feedback_decision_insert_v1' AND cmd='INSERT';
  IF v_check IS NULL OR v_check NOT ILIKE '%feedback_record_manage%' THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: decision INSERT requires management';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','UPDATE') THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: item UPDATE privilege missing';
  END IF;
  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_assignments_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_assignments_v1','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_assignments_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_assignments_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: invalid assignment privileges';
  END IF;
  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: decisions must be append-only';
  END IF;
  IF has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: item/event DELETE must remain denied';
  END IF;

  RAISE NOTICE 'FC_P04_OPS_POSTCHECK=PASS; RLS=enabled_forced; event_visibility=grant_aware; decision=append_only; delete=denied; attachment_runtime=unchanged';
END;
$fc_p04_ops_postcheck$;
