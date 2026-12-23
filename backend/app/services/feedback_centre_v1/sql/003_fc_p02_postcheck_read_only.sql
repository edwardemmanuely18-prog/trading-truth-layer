-- FC-P02 / 003 — READ-ONLY POSTCHECK
DO $fc_p02_postcheck$
DECLARE
  v_expected text[] := ARRAY[
    'ttl_feedback_categories_v1','ttl_feedback_items_v1','ttl_feedback_messages_v1',
    'ttl_feedback_events_v1','ttl_feedback_assignments_v1','ttl_feedback_decisions_v1',
    'ttl_feedback_links_v1','ttl_feedback_attachments_v1',
    'ttl_feedback_platform_access_grants_v1','ttl_feedback_security_payloads_v1'
  ];
  v_count integer;
  v_rls integer;
  v_forced integer;
  v_bad integer;
BEGIN
  SELECT count(*) INTO v_count FROM unnest(v_expected) e(name)
  WHERE to_regclass('public.'||e.name) IS NOT NULL;
  IF v_count <> cardinality(v_expected) THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: tables %, expected %',v_count,cardinality(v_expected);
  END IF;
  SELECT count(*) INTO v_rls FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname='public' AND c.relname=ANY(v_expected) AND c.relrowsecurity;
  SELECT count(*) INTO v_forced FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname='public' AND c.relname=ANY(v_expected) AND c.relforcerowsecurity;
  IF v_rls <> 10 OR v_forced <> 10 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: RLS enabled %, forced %; expected 10/10',v_rls,v_forced;
  END IF;
  SELECT count(*) INTO v_bad FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname='public' AND c.relname=ANY(v_expected) AND EXISTS (
    SELECT 1 FROM pg_roles r WHERE r.rolname='ttl_app_runtime' AND (r.rolsuper OR r.rolbypassrls)
  );
  IF v_bad <> 0 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: runtime bypasses RLS';
  END IF;
  IF (SELECT count(*) FROM public.ttl_feedback_categories_v1 WHERE is_active) < 30 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: taxonomy seed incomplete';
  END IF;
  IF (SELECT count(*) FROM public.ttl_feedback_platform_access_grants_v1) <> 0 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: unexpected staff grant was seeded';
  END IF;
  IF EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename=ANY(v_expected)
      AND (qual IS NULL OR coalesce(with_check,'')='')
  ) THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: policy missing USING/WITH CHECK';
  END IF;
  RAISE NOTICE 'FC_P02_POSTCHECK=PASS; tables=10; forced_rls=10; categories>=30; initial_staff_grants=0';
END;
$fc_p02_postcheck$;
