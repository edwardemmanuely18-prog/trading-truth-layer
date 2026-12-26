-- FC-P06 / 026 — PRODUCT IMPROVEMENT LINKS AND CUSTOMER SATISFACTION
-- Reuses the existing feedback link store. Adds one immutable, one-response survey table.
-- No platform grants, attachment controls or customer-reported feedback fields are modified.
BEGIN;

LOCK TABLE public.ttl_feedback_items_v1,
  public.ttl_feedback_links_v1,
  public.ttl_feedback_events_v1
  IN SHARE ROW EXCLUSIVE MODE;

DO $fc_p06_apply_guard$
DECLARE
  v_table text;
  v_rls boolean;
  v_forced boolean;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P06_APPLY_ABORTED: ttl_app_runtime role missing';
  END IF;
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1','ttl_feedback_links_v1','ttl_feedback_events_v1'
  ] LOOP
    SELECT relrowsecurity,relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class WHERE oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P06_APPLY_ABORTED: forced RLS must remain enabled on %',v_table;
    END IF;
  END LOOP;
END;
$fc_p06_apply_guard$;

CREATE TABLE public.ttl_feedback_satisfaction_v1 (
  satisfaction_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  feedback_id uuid NOT NULL,
  workspace_id integer NOT NULL,
  submitter_user_id integer NOT NULL REFERENCES public.users(id),
  rating integer NOT NULL CHECK (rating BETWEEN 1 AND 5),
  is_helpful boolean NULL,
  comment text NULL,
  idempotency_key varchar(128) NOT NULL,
  submitted_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ttl_feedback_satisfaction_item_v1
    FOREIGN KEY (feedback_id,workspace_id)
    REFERENCES public.ttl_feedback_items_v1(feedback_id,workspace_id),
  CONSTRAINT ck_ttl_feedback_satisfaction_comment_v1
    CHECK (comment IS NULL OR length(btrim(comment)) BETWEEN 1 AND 2000),
  CONSTRAINT ck_ttl_feedback_satisfaction_idempotency_v1
    CHECK (length(btrim(idempotency_key)) BETWEEN 16 AND 128 AND idempotency_key !~ '[^A-Za-z0-9._:-]'),
  CONSTRAINT uq_ttl_feedback_satisfaction_item_v1 UNIQUE(feedback_id),
  CONSTRAINT uq_ttl_feedback_satisfaction_idempotency_v1
    UNIQUE(workspace_id,submitter_user_id,idempotency_key)
);

CREATE INDEX ix_ttl_feedback_satisfaction_workspace_submitted_v1
  ON public.ttl_feedback_satisfaction_v1(workspace_id,submitted_at DESC);

ALTER TABLE public.ttl_feedback_satisfaction_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_feedback_satisfaction_v1 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_feedback_satisfaction_customer_select_v1
  ON public.ttl_feedback_satisfaction_v1
  FOR SELECT TO ttl_app_runtime
  USING (
    workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_satisfaction_v1.feedback_id
        AND i.workspace_id=ttl_feedback_satisfaction_v1.workspace_id
        AND i.submitter_user_id=ttl_feedback_satisfaction_v1.submitter_user_id
        AND i.feedback_type_code <> 'security_privacy'
    )
  );

CREATE POLICY ttl_feedback_satisfaction_customer_insert_v1
  ON public.ttl_feedback_satisfaction_v1
  FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
    AND submitter_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_satisfaction_v1.feedback_id
        AND i.workspace_id=ttl_feedback_satisfaction_v1.workspace_id
        AND i.submitter_user_id=ttl_feedback_satisfaction_v1.submitter_user_id
        AND i.feedback_type_code <> 'security_privacy'
        AND i.workflow_status IN ('RESOLVED','CLOSED')
        AND i.resolved_at IS NOT NULL
    )
  );

-- Existing generic policy was intentionally too broad. Link reads require investigator scope.
DROP POLICY IF EXISTS ttl_feedback_links_platform_v1
  ON public.ttl_feedback_links_v1;

CREATE UNIQUE INDEX uq_ttl_feedback_link_active_target_v1
  ON public.ttl_feedback_links_v1(
    feedback_id,workspace_id,link_kind,target_system,target_reference
  )
  WHERE link_status='ACTIVE';

ALTER TABLE public.ttl_feedback_links_v1
  ADD CONSTRAINT ck_ttl_feedback_link_target_system_v1
  CHECK (target_system IN ('github','linear','jira','azure_devops','internal','other'));
ALTER TABLE public.ttl_feedback_links_v1
  ADD CONSTRAINT ck_ttl_feedback_link_target_reference_v1
  CHECK (length(btrim(target_reference)) BETWEEN 1 AND 256);
ALTER TABLE public.ttl_feedback_links_v1
  ADD CONSTRAINT ck_ttl_feedback_link_target_uri_v1
  CHECK (target_uri IS NULL OR (left(target_uri,8)='https://' AND target_uri !~ '[[:space:]]'));

CREATE POLICY ttl_feedback_links_investigator_select_v1
  ON public.ttl_feedback_links_v1
  FOR SELECT TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
        AND i.workspace_id=ttl_feedback_links_v1.workspace_id
        AND i.feedback_type_code <> 'security_privacy'
    )
  );

CREATE POLICY ttl_feedback_links_manager_insert_v1
  ON public.ttl_feedback_links_v1
  FOR INSERT TO ttl_app_runtime
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND created_by_user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
    AND link_status='ACTIVE' AND retired_at IS NULL
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
        AND i.workspace_id=ttl_feedback_links_v1.workspace_id
        AND i.feedback_type_code <> 'security_privacy'
    )
  );

CREATE POLICY ttl_feedback_links_manager_retire_v1
  ON public.ttl_feedback_links_v1
  FOR UPDATE TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND link_status='ACTIVE' AND retired_at IS NULL
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
        AND i.workspace_id=ttl_feedback_links_v1.workspace_id
        AND i.feedback_type_code <> 'security_privacy'
    )
  )
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_investigate_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND link_status='RETIRED' AND retired_at IS NOT NULL
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
        AND i.workspace_id=ttl_feedback_links_v1.workspace_id
        AND i.feedback_type_code <> 'security_privacy'
    )
  );

REVOKE ALL PRIVILEGES ON public.ttl_feedback_satisfaction_v1 FROM PUBLIC,ttl_app_runtime;
GRANT SELECT (
  satisfaction_id,feedback_id,workspace_id,submitter_user_id,
  rating,is_helpful,comment,idempotency_key,submitted_at
) ON public.ttl_feedback_satisfaction_v1 TO ttl_app_runtime;
GRANT INSERT (
  satisfaction_id,feedback_id,workspace_id,submitter_user_id,rating,is_helpful,comment,idempotency_key
) ON public.ttl_feedback_satisfaction_v1 TO ttl_app_runtime;
REVOKE UPDATE,DELETE ON public.ttl_feedback_satisfaction_v1 FROM PUBLIC,ttl_app_runtime;

REVOKE ALL PRIVILEGES ON public.ttl_feedback_links_v1 FROM PUBLIC,ttl_app_runtime;
GRANT SELECT,INSERT ON public.ttl_feedback_links_v1 TO ttl_app_runtime;
GRANT UPDATE (link_status,retired_at) ON public.ttl_feedback_links_v1 TO ttl_app_runtime;
REVOKE DELETE ON public.ttl_feedback_links_v1 FROM PUBLIC,ttl_app_runtime;

COMMIT;
