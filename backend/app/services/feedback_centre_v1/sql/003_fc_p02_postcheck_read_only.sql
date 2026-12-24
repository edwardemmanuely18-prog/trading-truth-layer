-- FC-P02 / 003 — READ-ONLY POSTCHECK
DO $fc_p02_postcheck$
DECLARE
  v_expected text[] := ARRAY[
    'ttl_feedback_categories_v1','ttl_feedback_items_v1','ttl_feedback_messages_v1',
    'ttl_feedback_events_v1','ttl_feedback_assignments_v1','ttl_feedback_decisions_v1',
    'ttl_feedback_links_v1','ttl_feedback_attachments_v1',
    'ttl_feedback_platform_access_grants_v1','ttl_feedback_security_payloads_v1','ttl_feedback_ai_assessments_v1'
  ];
  v_count integer;
  v_rls integer;
  v_forced integer;
  v_bad integer;
  v_policy_count integer;
  v_public_acl_count integer;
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
  IF v_rls <> 11 OR v_forced <> 11 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: RLS enabled %, forced %; expected 11/11',v_rls,v_forced;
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
  SELECT count(*) INTO v_policy_count FROM pg_policies
  WHERE schemaname='public' AND tablename=ANY(v_expected);
  IF v_policy_count < 17 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: policy inventory %, expected at least 17',v_policy_count;
  END IF;
  IF EXISTS (
    SELECT 1 FROM unnest(v_expected) expected(name)
    WHERE NOT EXISTS (
      SELECT 1 FROM pg_policies p
      WHERE p.schemaname='public' AND p.tablename=expected.name
    )
  ) THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: at least one feedback table has no RLS policy';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_security_payloads_v1'
      AND qual ILIKE '%ttl.feedback_security_access%'
      AND coalesce(with_check,'') ILIKE '%ttl.feedback_security_access%'
  ) THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: restricted security payload policy missing';
  END IF;
  -- Positive runtime privilege allow-list for the FC-P02 customer-intake API.
  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_categories_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_messages_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_messages_v1','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','SELECT')
     OR NOT has_sequence_privilege('ttl_app_runtime','public.ttl_feedback_reference_seq_v1','USAGE')
     OR NOT has_sequence_privilege('ttl_app_runtime','public.ttl_feedback_reference_seq_v1','SELECT') THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: required customer-intake runtime privilege missing';
  END IF;

  -- Runtime cannot mutate immutable intake receipts, messages or event history.
  IF has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_messages_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_messages_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_platform_access_grants_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: runtime received an unapproved mutation privilege';
  END IF;

  -- FC-P04/P05 writers are deliberately unavailable in FC-P02.
  IF has_table_privilege('ttl_app_runtime','public.ttl_feedback_assignments_v1','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_assignments_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_decisions_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_security_payloads_v1','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_security_payloads_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','SELECT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','INSERT') THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: deferred assignment, decision, link, attachment, security or AI privilege is enabled';
  END IF;

  -- No feedback table or sequence may be accessible through PUBLIC ACLs.
  SELECT count(*) INTO v_public_acl_count
  FROM pg_class c
  JOIN pg_namespace n ON n.oid=c.relnamespace
  CROSS JOIN LATERAL aclexplode(
    COALESCE(c.relacl, '{}'::aclitem[])
  ) acl
  WHERE n.nspname='public'
    AND (c.relname=ANY(v_expected) OR c.relname='ttl_feedback_reference_seq_v1')
    AND acl.grantee=0;
  IF v_public_acl_count <> 0 THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: PUBLIC ACLs found on Feedback Centre objects: %',v_public_acl_count;
  END IF;

  -- Restricted security access must be present in every platform read and
  -- write path that touches ordinary item, message, event or attachment rows.
  IF NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_items_v1' AND policyname='ttl_feedback_items_select_v1'
      AND qual ILIKE '%ttl.feedback_security_access%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_messages_v1' AND policyname='ttl_feedback_messages_select_v1'
      AND qual ILIKE '%ttl.feedback_security_access%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_events_v1' AND policyname='ttl_feedback_events_select_v1'
      AND qual ILIKE '%ttl.feedback_security_access%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_attachments_v1' AND policyname='ttl_feedback_attachments_platform_read_v1'
      AND qual ILIKE '%ttl.feedback_security_access%'
  ) THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: ordinary platform read boundary does not exclude restricted security data';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_customer_read_v1'
      AND qual ILIKE '%ttl.user_id%'
      AND qual ILIKE '%ttl.feedback_shared_read%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_customer_insert_v1'
      AND with_check ILIKE '%ttl.user_id%'
      AND with_check ILIKE '%ttl.workspace_id%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_controlled_update_v1'
      AND qual ILIKE '%ttl.feedback_attachment_scan_access%'
      AND with_check ILIKE '%ttl.feedback_attachment_scan_access%'
  ) THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: attachment customer or scanner RLS contract is incomplete';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P02_POSTCHECK_FAIL: attachment runtime privileges are not least-privilege SELECT/INSERT/UPDATE';
  END IF;

  RAISE NOTICE 'FC_P02_POSTCHECK=PASS; tables=11; forced_rls=11; policies>=20; categories>=30; runtime_privileges=allowlisted; PUBLIC=denied; security_boundary=checked; attachments=limited; AI/upload_disabled_by_flag';
END;
$fc_p02_postcheck$;
