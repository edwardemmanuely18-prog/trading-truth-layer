-- FC-P02 / 010 — READ-ONLY ATTACHMENT UPGRADE PREFLIGHT
-- Intended target: feedback-centre-fcp02-acceptance-20261224 only.
-- This checks compatibility and deliberately performs no writes.
DO $fc_p02_attachment_preflight$
DECLARE
  v_pg integer;
  v_rows bigint;
  v_rls boolean;
  v_forced boolean;
  v_old_constraint boolean;
  v_runtime_role boolean;
  v_columns integer;
  v_trigger boolean;
BEGIN
  SELECT current_setting('server_version_num')::integer INTO v_pg;
  IF v_pg < 150000 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: PostgreSQL 15+ required; observed %',v_pg;
  END IF;

  IF to_regclass('public.ttl_feedback_attachments_v1') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: required Feedback Centre tables are missing';
  END IF;

  SELECT c.relrowsecurity,c.relforcerowsecurity
    INTO v_rls,v_forced
  FROM pg_class c
  WHERE c.oid='public.ttl_feedback_attachments_v1'::regclass;
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: attachment RLS must already be enabled and forced';
  END IF;

  SELECT count(*) INTO v_rows FROM public.ttl_feedback_attachments_v1;
  IF v_rows <> 0 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: legacy attachment rows=%; manual reconciliation required, no rows were altered',v_rows;
  END IF;

  SELECT count(*) INTO v_columns
  FROM information_schema.columns
  WHERE table_schema='public' AND table_name='ttl_feedback_attachments_v1'
    AND column_name IN (
      'attachment_id','feedback_id','workspace_id','uploaded_by_user_id',
      'opaque_storage_key','original_filename','media_type','byte_length',
      'sha256_hex','scan_status','visibility_class','created_at','scanned_at'
    );
  IF v_columns <> 13 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: expected legacy metadata shape 13 columns, found %',v_columns;
  END IF;

  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_feedback_attachments_v1'
      AND column_name IN (
        'upload_expires_at','uploaded_at','storage_version_id',
        'retention_policy_code','retention_duration_days',
        'retention_expires_at','retention_state'
      )
  ) THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: partial prior attachment lifecycle upgrade found; reconcile before apply';
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_feedback_attachments_v1'::regclass
      AND conname='ck_ttl_feedback_attachment_scan_v1'
      AND pg_get_constraintdef(oid) ILIKE '%PENDING%'
      AND pg_get_constraintdef(oid) ILIKE '%CLEAN%'
      AND pg_get_constraintdef(oid) ILIKE '%REJECTED%'
      AND pg_get_constraintdef(oid) ILIKE '%ERROR%'
  ) INTO v_old_constraint;
  IF NOT v_old_constraint THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: expected legacy scan-state constraint not found';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1'
      AND policyname='ttl_feedback_attachments_platform_read_v1'
      AND cmd='SELECT'
  ) THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: current platform-read RLS policy missing';
  END IF;

  IF (SELECT count(*) FROM pg_policies
      WHERE schemaname='public' AND tablename='ttl_feedback_attachments_v1') <> 1 THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: unexpected existing attachment policy inventory';
  END IF;

  SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
    INTO v_runtime_role;
  IF NOT v_runtime_role THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: ttl_app_runtime role missing';
  END IF;

  SELECT EXISTS (
    SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_feedback_attachments_v1'::regclass
      AND t.tgname='trg_ttl_feedback_attachment_guard_v1'
      AND NOT t.tgisinternal
  ) INTO v_trigger;
  IF v_trigger OR to_regprocedure('public.ttl_feedback_attachment_guard_v1()') IS NOT NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: partial attachment guard already exists';
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_feedback_items_v1'::regclass
      AND t.tgname='trg_ttl_feedback_start_attachment_retention_on_close_v1'
      AND NOT t.tgisinternal
  ) OR to_regprocedure('public.ttl_feedback_start_attachment_retention_on_close_v1()') IS NOT NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: closure retention trigger partially exists';
  END IF;

  IF to_regclass('public.ix_ttl_feedback_attachment_item_created_v1') IS NOT NULL
     OR to_regclass('public.ix_ttl_feedback_attachment_retention_v1') IS NOT NULL THEN
    RAISE EXCEPTION 'FC_P02_ATTACHMENT_PREFLIGHT_FAIL: partial lifecycle indexes already exist';
  END IF;

  RAISE NOTICE 'FC_P02_ATTACHMENT_PREFLIGHT=PASS; postgres=%; legacy_rows=%; rls=enabled_forced; legacy_platform_policy=present; runtime_role=present; lifecycle_upgrade=absent',
    v_pg,v_rows;
END;
$fc_p02_attachment_preflight$;
