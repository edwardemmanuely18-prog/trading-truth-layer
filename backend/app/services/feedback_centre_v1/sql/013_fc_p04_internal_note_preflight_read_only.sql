-- FC-P04 / 013 — READ-ONLY INTERNAL-NOTE RLS PREFLIGHT
-- No data or schema is modified by this script.
DO $fc_p04_internal_note_preflight$
DECLARE
  v_rls boolean;
  v_forced boolean;
  v_runtime_role boolean;
  v_policy_count integer;
  v_check text;
BEGIN
  IF to_regclass('public.ttl_feedback_messages_v1') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL
     OR to_regclass('public.ttl_feedback_platform_access_grants_v1') IS NULL THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_PREFLIGHT_FAIL: required tables missing';
  END IF;

  SELECT c.relrowsecurity,c.relforcerowsecurity
    INTO v_rls,v_forced
  FROM pg_class c
  WHERE c.oid='public.ttl_feedback_messages_v1'::regclass;
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_PREFLIGHT_FAIL: message RLS must be enabled and forced';
  END IF;

  SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
    INTO v_runtime_role;
  IF NOT v_runtime_role THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_PREFLIGHT_FAIL: ttl_app_runtime role missing';
  END IF;

  SELECT count(*) INTO v_policy_count
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_messages_v1';
  IF v_policy_count <> 2 THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_PREFLIGHT_FAIL: expected exactly two message policies, observed %',v_policy_count;
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='ttl_feedback_messages_v1'
    AND policyname='ttl_feedback_messages_insert_v1'
    AND cmd='INSERT';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%feedback_respond_access%'
     OR v_check NOT ILIKE '%CUSTOMER_VISIBLE%'
     OR v_check ILIKE '%INTERNAL_ONLY%' THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_PREFLIGHT_FAIL: canonical pre-FC-P04 insert policy is unexpected or partially upgraded';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename='ttl_feedback_messages_v1'
      AND policyname='ttl_feedback_messages_select_v1'
      AND cmd='SELECT'
      AND qual ILIKE '%visibility_class%'
      AND qual NOT ILIKE '%feedback_record_manage%'
  ) THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_PREFLIGHT_FAIL: message read policy missing';
  END IF;

  RAISE NOTICE 'FC_P04_INTERNAL_NOTE_PREFLIGHT=PASS; rls=enabled_forced; policies=2; internal_note_branch=absent; runtime_role=present';
END;
$fc_p04_internal_note_preflight$;
