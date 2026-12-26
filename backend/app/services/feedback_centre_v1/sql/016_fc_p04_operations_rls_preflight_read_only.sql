-- FC-P04 / 016 — READ-ONLY OPERATIONS RLS/PRIVILEGE PREFLIGHT
-- No schema, policy, privilege or row is modified.
DO $fc_p04_ops_preflight$
DECLARE
  v_table text;
  v_policy text;
  v_rls boolean;
  v_forced boolean;
  v_qual text;
  v_check text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P04_OPS_PREFLIGHT_FAIL: ttl_app_runtime role missing';
  END IF;
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1',
    'ttl_feedback_assignments_v1',
    'ttl_feedback_decisions_v1',
    'ttl_feedback_links_v1'
  ] LOOP
    IF to_regclass('public.' || v_table) IS NULL THEN
      RAISE EXCEPTION 'FC_P04_OPS_PREFLIGHT_FAIL: required table % missing',v_table;
    END IF;
    SELECT c.relrowsecurity,c.relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class c WHERE c.oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P04_OPS_PREFLIGHT_FAIL: RLS not enabled and forced on %',v_table;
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
       OR v_check NOT ILIKE '%feedback_platform_access%' THEN
      RAISE EXCEPTION 'FC_P04_OPS_PREFLIGHT_FAIL: unexpected or missing baseline policy %',v_policy;
    END IF;
  END LOOP;
  RAISE NOTICE 'FC_P04_OPS_PREFLIGHT=PASS; item/assignment/decision/link RLS=enabled_forced; baseline policies=present';
END;
$fc_p04_ops_preflight$;
