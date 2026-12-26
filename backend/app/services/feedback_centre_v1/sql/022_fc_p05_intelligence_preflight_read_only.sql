-- FC-P05 / 022 — READ-ONLY AI ASSESSMENT RLS PREFLIGHT
-- No schema, policy, privilege or data writes are performed.
DO $fc_p05_ai_preflight$
DECLARE
  v_rls boolean;
  v_forced boolean;
  v_qual text;
  v_check text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P05_AI_PREFLIGHT_FAIL: ttl_app_runtime role missing';
  END IF;
  IF to_regclass('public.ttl_feedback_ai_assessments_v1') IS NULL
     OR to_regclass('public.ttl_feedback_items_v1') IS NULL THEN
    RAISE EXCEPTION 'FC_P05_AI_PREFLIGHT_FAIL: canonical feedback tables missing';
  END IF;

  SELECT relrowsecurity,relforcerowsecurity INTO v_rls,v_forced
  FROM pg_class WHERE oid=to_regclass('public.ttl_feedback_ai_assessments_v1');
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P05_AI_PREFLIGHT_FAIL: assessment RLS must be enabled and forced';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_feedback_ai_assessments_v1'
      AND column_name='review_state'
  ) OR NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_feedback_ai_assessments_v1'
      AND column_name='similar_feedback_ids'
  ) THEN
    RAISE EXCEPTION 'FC_P05_AI_PREFLIGHT_FAIL: existing assessment schema is incomplete';
  END IF;

  SELECT qual,with_check INTO v_qual,v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_ai_assessments_v1'
    AND policyname='ttl_feedback_ai_platform_v1' AND cmd='ALL';
  IF v_qual IS NULL OR v_check IS NULL
     OR v_qual NOT ILIKE '%feedback_platform_access%'
     OR v_check NOT ILIKE '%feedback_platform_access%' THEN
    RAISE EXCEPTION 'FC_P05_AI_PREFLIGHT_FAIL: expected prior AI policy missing or changed; manual review required';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM public.ttl_feedback_ai_assessments_v1
    GROUP BY workspace_id,feedback_id,model_identifier,prompt_version
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'FC_P05_AI_PREFLIGHT_FAIL: duplicate assessments prevent unique idempotency index';
  END IF;

  RAISE NOTICE 'FC_P05_AI_PREFLIGHT=PASS; existing assessment table retained; duplicate check passed; RLS enabled and forced; no writes performed';
END;
$fc_p05_ai_preflight$;
