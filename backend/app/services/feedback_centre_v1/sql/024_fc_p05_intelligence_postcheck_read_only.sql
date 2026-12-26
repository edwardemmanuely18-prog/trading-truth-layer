-- FC-P05 / 024 — READ-ONLY AI ASSESSMENT RLS POSTCHECK
DO $fc_p05_ai_postcheck$
DECLARE
  v_rls boolean;
  v_forced boolean;
  v_qual text;
  v_check text;
BEGIN
  SELECT relrowsecurity,relforcerowsecurity INTO v_rls,v_forced
  FROM pg_class WHERE oid=to_regclass('public.ttl_feedback_ai_assessments_v1');
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: assessment RLS is not enabled and forced';
  END IF;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_ai_assessments_v1'
    AND policyname='ttl_feedback_ai_investigator_select_v1' AND cmd='SELECT';
  IF v_qual IS NULL
     OR v_qual NOT ILIKE '%feedback_platform_access%'
     OR v_qual NOT ILIKE '%feedback_investigate_access%'
     OR v_qual NOT ILIKE '%feedback_security_access%' THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: investigator SELECT policy is not scoped';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_ai_assessments_v1'
    AND policyname='ttl_feedback_ai_investigator_insert_v1' AND cmd='INSERT';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%feedback_investigate_access%'
     OR v_check NOT ILIKE '%feedback_security_access%' THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: investigator INSERT policy is not scoped';
  END IF;

  SELECT qual,with_check INTO v_qual,v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_ai_assessments_v1'
    AND policyname='ttl_feedback_ai_investigator_update_v1' AND cmd='UPDATE';
  IF v_qual IS NULL OR v_check IS NULL
     OR v_qual NOT ILIKE '%feedback_investigate_access%'
     OR v_check NOT ILIKE '%feedback_investigate_access%'
     OR v_qual NOT ILIKE '%feedback_record_manage%'
     OR v_check NOT ILIKE '%feedback_record_manage%' THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: review UPDATE policy is not manager-scoped';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','DELETE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','review_state','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','reviewed_by_user_id','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','reviewed_at','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','assessment_payload_json','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','similar_feedback_ids','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','created_by_user_id','UPDATE') THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: AI assessment runtime column privileges are invalid';
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_feedback_ai_assessments_v1'
      AND policyname='ttl_feedback_ai_platform_v1'
  ) THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: broad legacy platform policy remains';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_feedback_ai_assessments_v1'
      AND column_name='created_by_user_id'
  ) THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: creator attribution column missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE schemaname='public' AND tablename='ttl_feedback_ai_assessments_v1'
      AND indexname='uq_ttl_feedback_ai_item_model_prompt_v1'
  ) THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: unique idempotency index missing';
  END IF;

  IF NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','review_state','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','assessment_payload_json','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P05_AI_POSTCHECK_FAIL: runtime assessment update privileges are too broad';
  END IF;

  RAISE NOTICE 'FC_P05_AI_POSTCHECK=PASS; RLS=enabled_forced; investigator_read_insert=granted; review_update=manager_scoped; delete=denied';
END;
$fc_p05_ai_postcheck$;
