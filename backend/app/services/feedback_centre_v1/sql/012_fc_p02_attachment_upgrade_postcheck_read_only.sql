-- FC-P02 / 012 — READ-ONLY ATTACHMENT UPGRADE POSTCHECK
DO $fc_p02_attachment_postcheck$
DECLARE
  v_columns integer;
  v_rows bigint;
  v_policy_count integer;
  v_rls boolean;
  v_forced boolean;
  v_trigger boolean;
BEGIN
  SELECT count(*) INTO v_columns
  FROM information_schema.columns
  WHERE table_schema='public' AND table_name='ttl_feedback_attachments_v1'
    AND column_name IN (
      'upload_expires_at','uploaded_at','storage_version_id',
      'retention_policy_code','retention_duration_days',
      'retention_expires_at','retention_state'
    );
  IF v_columns <> 7 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: lifecycle columns found %, expected 7',v_columns;
  END IF;

  SELECT count(*) INTO v_rows FROM public.ttl_feedback_attachments_v1;
  IF v_rows <> 0 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: attachment rows changed during schema-only upgrade; observed %',v_rows;
  END IF;

  SELECT c.relrowsecurity,c.relforcerowsecurity
    INTO v_rls,v_forced
  FROM pg_class c WHERE c.oid='public.ttl_feedback_attachments_v1'::regclass;
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: RLS or FORCE RLS missing';
  END IF;

  SELECT count(*) INTO v_policy_count
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1';
  IF v_policy_count <> 4 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: policy count %, expected 4',v_policy_count;
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_customer_read_v1'
      AND qual ILIKE '%ttl.user_id%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_customer_insert_v1'
      AND with_check ILIKE '%ttl.workspace_id%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_controlled_update_v1'
      AND qual ILIKE '%ttl.feedback_attachment_scan_access%'
      AND qual ILIKE '%ttl.feedback_attachment_purge_access%'
      AND with_check ILIKE '%ttl.feedback_attachment_purge_access%'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_policies WHERE schemaname='public'
      AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_platform_read_v1'
      AND qual ILIKE '%ttl.feedback_security_access%'
  ) THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: customer, platform, scan or purge RLS policy mismatch';
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_feedback_attachments_v1'::regclass
      AND t.tgname='trg_ttl_feedback_attachment_guard_v1'
      AND NOT t.tgisinternal
  ) INTO v_trigger;
  IF NOT v_trigger OR to_regprocedure('public.ttl_feedback_attachment_guard_v1()') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: attachment lifecycle guard missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_feedback_items_v1'::regclass
      AND t.tgname='trg_ttl_feedback_start_attachment_retention_on_close_v1'
      AND NOT t.tgisinternal
  ) OR to_regprocedure('public.ttl_feedback_start_attachment_retention_on_close_v1()') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: closure retention trigger missing';
  END IF;

  IF to_regclass('public.ix_ttl_feedback_attachment_item_created_v1') IS NULL
     OR to_regclass('public.ix_ttl_feedback_attachment_retention_v1') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: lifecycle indexes missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_feedback_attachments_v1'::regclass
      AND conname='ck_ttl_feedback_attachment_upload_expiry_v1'
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_feedback_attachments_v1'::regclass
      AND conname='ck_ttl_feedback_attachment_clean_retention_v1'
  ) THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: lifecycle constraints missing';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','INSERT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_POSTCHECK_FAIL: runtime privileges are not SELECT/INSERT/UPDATE only';
  END IF;

  RAISE NOTICE 'FC_P02_ATTACHMENT_POSTCHECK=PASS; rows=%; lifecycle_columns=7; policies=4; rls=enabled_forced; guard=installed; runtime=select_insert_update; delete=denied',
    v_rows;
END;
$fc_p02_attachment_postcheck$;
