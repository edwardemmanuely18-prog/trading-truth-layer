-- FC-P05 / 023 — INVESTIGATOR-SCOPED AI ASSESSMENT POLICIES
-- Additive policy/privilege hardening with nullable creator attribution and a unique idempotency index.
BEGIN;

LOCK TABLE public.ttl_feedback_ai_assessments_v1 IN SHARE ROW EXCLUSIVE MODE;

DO $fc_p05_ai_apply_guard$
DECLARE
  v_rls boolean;
  v_forced boolean;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P05_AI_APPLY_ABORTED: ttl_app_runtime role missing';
  END IF;
  SELECT relrowsecurity,relforcerowsecurity INTO v_rls,v_forced
  FROM pg_class WHERE oid=to_regclass('public.ttl_feedback_ai_assessments_v1');
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P05_AI_APPLY_ABORTED: assessment RLS must remain enabled and forced';
  END IF;
END;
$fc_p05_ai_apply_guard$;

-- Preserve actor provenance and prevent duplicate assessments if concurrent
-- retrying workers overlap. Preflight rejects pre-existing duplicates.
ALTER TABLE public.ttl_feedback_ai_assessments_v1
  ADD COLUMN IF NOT EXISTS created_by_user_id integer NULL;

DO $fc_p05_ai_creator_fk$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_feedback_ai_assessments_v1'::regclass
      AND conname='fk_ttl_feedback_ai_created_by_v1'
  ) THEN
    ALTER TABLE public.ttl_feedback_ai_assessments_v1
      ADD CONSTRAINT fk_ttl_feedback_ai_created_by_v1
      FOREIGN KEY (created_by_user_id) REFERENCES public.users(id);
  END IF;
END;
$fc_p05_ai_creator_fk$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_feedback_ai_item_model_prompt_v1
  ON public.ttl_feedback_ai_assessments_v1
  (workspace_id,feedback_id,model_identifier,prompt_version);


-- Replace the broad legacy platform policy. Analytics-read grants alone cannot
-- read individual assessment rows or any similar-feedback identifier arrays.
DROP POLICY IF EXISTS ttl_feedback_ai_platform_v1
  ON public.ttl_feedback_ai_assessments_v1;
DROP POLICY IF EXISTS ttl_feedback_ai_investigator_select_v1
  ON public.ttl_feedback_ai_assessments_v1;
DROP POLICY IF EXISTS ttl_feedback_ai_investigator_insert_v1
  ON public.ttl_feedback_ai_assessments_v1;
DROP POLICY IF EXISTS ttl_feedback_ai_investigator_update_v1
  ON public.ttl_feedback_ai_assessments_v1;

CREATE POLICY ttl_feedback_ai_investigator_select_v1
  ON public.ttl_feedback_ai_assessments_v1
  FOR SELECT TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_ai_assessments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_ai_assessments_v1.workspace_id
        AND (
          i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
        )
    )
  );

CREATE POLICY ttl_feedback_ai_investigator_insert_v1
  ON public.ttl_feedback_ai_assessments_v1
  FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_ai_assessments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_ai_assessments_v1.workspace_id
        AND (
          i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
        )
    )
  );

CREATE POLICY ttl_feedback_ai_investigator_update_v1
  ON public.ttl_feedback_ai_assessments_v1
  FOR UPDATE TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_ai_assessments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_ai_assessments_v1.workspace_id
        AND (
          i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
        )
    )
  )
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_ai_assessments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_ai_assessments_v1.workspace_id
        AND (
          i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
        )
    )
  );

-- Least privilege: no DELETE, ownership changes, or table DDL are granted.
REVOKE ALL PRIVILEGES ON TABLE public.ttl_feedback_ai_assessments_v1
  FROM PUBLIC,ttl_app_runtime;
GRANT SELECT,INSERT ON TABLE public.ttl_feedback_ai_assessments_v1
  TO ttl_app_runtime;
GRANT UPDATE (review_state,reviewed_by_user_id,reviewed_at)
  ON TABLE public.ttl_feedback_ai_assessments_v1 TO ttl_app_runtime;
REVOKE DELETE ON TABLE public.ttl_feedback_ai_assessments_v1
  FROM PUBLIC,ttl_app_runtime;

COMMIT;
