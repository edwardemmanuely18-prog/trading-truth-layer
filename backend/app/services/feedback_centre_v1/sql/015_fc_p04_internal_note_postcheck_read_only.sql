-- FC-P04 / 015 — READ-ONLY INTERNAL-NOTE RLS POSTCHECK
DO $fc_p04_internal_note_postcheck$
DECLARE
  v_rls boolean;
  v_forced boolean;
  v_check text;
BEGIN
  SELECT c.relrowsecurity,c.relforcerowsecurity
    INTO v_rls,v_forced
  FROM pg_class c
  WHERE c.oid='public.ttl_feedback_messages_v1'::regclass;
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_POSTCHECK_FAIL: message RLS missing';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public'
    AND tablename='ttl_feedback_messages_v1'
    AND policyname='ttl_feedback_messages_insert_v1'
    AND cmd='INSERT';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%feedback_record_manage%'
     OR v_check NOT ILIKE '%feedback_platform_access%'
     OR v_check NOT ILIKE '%INTERNAL_ONLY%'
     OR v_check NOT ILIKE '%author_kind%'
     OR v_check NOT ILIKE '%feedback_security_access%'
     OR v_check NOT ILIKE '%feedback_respond_access%'
     OR v_check NOT ILIKE '%CUSTOMER_VISIBLE%'
     OR v_check NOT ILIKE '%ttl.workspace_id%' THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_POSTCHECK_FAIL: internal note, response or customer RLS branches are missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename='ttl_feedback_messages_v1'
      AND policyname='ttl_feedback_messages_select_v1'
      AND cmd='SELECT'
      AND qual ILIKE '%feedback_record_manage%'
  ) THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_POSTCHECK_FAIL: platform message reads must require record_manage';
  END IF;

  IF (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND tablename='ttl_feedback_messages_v1') <> 2 THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_POSTCHECK_FAIL: unexpected message policy count';
  END IF;

  RAISE NOTICE 'FC_P04_INTERNAL_NOTE_POSTCHECK=PASS; rls=enabled_forced; policies=2; internal_notes=record_manage_and_platform_only; customer_and_response_branches=preserved';
END;
$fc_p04_internal_note_postcheck$;
