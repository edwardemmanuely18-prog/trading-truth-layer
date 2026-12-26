-- FC-P04 / 018 — READ-ONLY OPERATIONS RLS/PRIVILEGE POSTCHECK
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
    'ttl_feedback_assignments_v1',
    'ttl_feedback_decisions_v1',
    'ttl_feedback_links_v1'
  ] LOOP
    SELECT c.relrowsecurity,c.relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class c WHERE c.oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: RLS missing on %',v_table;
    END IF;
  END LOOP;
  FOREACH v_table IN ARRAY ARRAY['ttl_feedback_assignments_v1','ttl_feedback_decisions_v1','ttl_feedback_links_v1'] LOOP
    v_policy := CASE v_table
      WHEN 'ttl_feedback_assignments_v1' THEN 'ttl_feedback_assignment_platform_v1'
      WHEN 'ttl_feedback_decisions_v1' THEN 'ttl_feedback_decision_platform_v1'
      ELSE 'ttl_feedback_links_platform_v1'
    END;
    SELECT qual,with_check INTO v_qual,v_check
    FROM pg_policies WHERE schemaname='public' AND tablename=v_table AND policyname=v_policy;
    IF v_qual IS NULL OR v_check IS NULL
       OR v_qual NOT ILIKE '%feedback_platform_access%'
       OR v_qual NOT ILIKE '%feedback_record_manage%'
       OR v_qual NOT ILIKE '%feedback_security_access%'
       OR v_check NOT ILIKE '%feedback_platform_access%'
       OR v_check NOT ILIKE '%feedback_record_manage%'
       OR v_check NOT ILIKE '%feedback_security_access%' THEN
      RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: parent-aware manage policy missing on %',v_table;
    END IF;
  END LOOP;
  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','UPDATE') THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: item UPDATE privilege missing';
  END IF;
  FOREACH v_table IN ARRAY ARRAY['ttl_feedback_assignments_v1','ttl_feedback_decisions_v1','ttl_feedback_links_v1'] LOOP
    IF NOT has_table_privilege('ttl_app_runtime','public.' || v_table,'SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.' || v_table,'INSERT')
       OR NOT has_table_privilege('ttl_app_runtime','public.' || v_table,'UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.' || v_table,'DELETE') THEN
      RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: invalid runtime privileges on %',v_table;
    END IF;
  END LOOP;
  IF has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P04_OPS_POSTCHECK_FAIL: item DELETE must remain denied';
  END IF;
  RAISE NOTICE 'FC_P04_OPS_POSTCHECK=PASS; RLS=enabled_forced; privileges=select_insert_update; delete=denied';
END;
$fc_p04_ops_postcheck$;
