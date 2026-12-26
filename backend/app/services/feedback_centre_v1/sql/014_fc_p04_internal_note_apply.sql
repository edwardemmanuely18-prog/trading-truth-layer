-- FC-P04 / 014 — INTERNAL-ONLY TTL MESSAGE RLS BRANCH
-- Additive policy replacement only; no table shape or data changes.
BEGIN;
LOCK TABLE public.ttl_feedback_messages_v1 IN SHARE ROW EXCLUSIVE MODE;

DO $fc_p04_internal_note_apply_guard$
DECLARE
  v_check text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_APPLY_ABORTED: ttl_app_runtime role missing';
  END IF;
  IF NOT COALESCE((
    SELECT c.relrowsecurity AND c.relforcerowsecurity
    FROM pg_class c WHERE c.oid='public.ttl_feedback_messages_v1'::regclass
  ),false) THEN
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_APPLY_ABORTED: message RLS must be enabled and forced';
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
    RAISE EXCEPTION 'FC_P04_INTERNAL_NOTE_APPLY_ABORTED: prior insert policy does not match expected FC-P02 definition';
  END IF;
END;
$fc_p04_internal_note_apply_guard$;

DROP POLICY IF EXISTS ttl_feedback_messages_select_v1
  ON public.ttl_feedback_messages_v1;
CREATE POLICY ttl_feedback_messages_select_v1
  ON public.ttl_feedback_messages_v1
  FOR SELECT TO ttl_app_runtime USING (
    EXISTS (SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
        AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
        AND (
          (
            COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
            AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
            AND (
              i.feedback_type_code <> 'security_privacy'
              OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
            )
          )
          OR (
            visibility_class='CUSTOMER_VISIBLE'
            AND (
              i.submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
              OR (
                i.feedback_type_code <> 'security_privacy'
                AND i.visibility='WORKSPACE_SHARED'
                AND COALESCE(NULLIF(current_setting('ttl.feedback_shared_read',true),''),'false')='true'
              )
            )
          )
        )
    )
  );

DROP POLICY IF EXISTS ttl_feedback_messages_insert_v1
  ON public.ttl_feedback_messages_v1;
CREATE POLICY ttl_feedback_messages_insert_v1
  ON public.ttl_feedback_messages_v1
  FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_respond_access',true),''),'false')='true'
      AND author_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND author_kind='TTL_STAFF'
      AND visibility_class='CUSTOMER_VISIBLE'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
          AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
          AND (
            i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
          )
          AND i.workflow_status NOT IN ('RESOLVED','CLOSED','DUPLICATE')
      )
    )
    OR (
      workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
      AND author_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND author_kind='CUSTOMER'
      AND visibility_class='CUSTOMER_VISIBLE'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
          AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
          AND i.submitter_user_id=author_user_id
          AND i.feedback_type_code <> 'security_privacy'
          AND i.workflow_status NOT IN ('RESOLVED','CLOSED','DUPLICATE')
      )
    )
    OR (
      COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
      AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
      AND author_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND author_kind='TTL_STAFF'
      AND visibility_class='INTERNAL_ONLY'
      AND EXISTS (
        SELECT 1 FROM public.ttl_feedback_items_v1 i
        WHERE i.feedback_id=ttl_feedback_messages_v1.feedback_id
          AND i.workspace_id=ttl_feedback_messages_v1.workspace_id
          AND (
            i.feedback_type_code <> 'security_privacy'
            OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true'
          )
      )
    )
  );

COMMIT;
