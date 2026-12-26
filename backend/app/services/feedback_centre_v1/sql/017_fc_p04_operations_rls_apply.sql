-- FC-P04 / 017 — UPGRADE OPERATIONS RECORD RLS AND MINIMUM PRIVILEGES
-- Safe, transactional, least-privilege upgrade. No deletes or table-shape changes.
BEGIN;
LOCK TABLE public.ttl_feedback_items_v1,
  public.ttl_feedback_assignments_v1,
  public.ttl_feedback_decisions_v1,
  public.ttl_feedback_links_v1
  IN SHARE ROW EXCLUSIVE MODE;

DO $fc_p04_ops_apply_guard$
DECLARE
  v_table text;
  v_rls boolean;
  v_forced boolean;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'FC_P04_OPS_APPLY_ABORTED: ttl_app_runtime role missing';
  END IF;
  FOREACH v_table IN ARRAY ARRAY[
    'ttl_feedback_items_v1',
    'ttl_feedback_assignments_v1',
    'ttl_feedback_decisions_v1',
    'ttl_feedback_links_v1'
  ] LOOP
    SELECT c.relrowsecurity,c.relforcerowsecurity INTO v_rls,v_forced
    FROM pg_class c WHERE c.oid=to_regclass('public.' || v_table);
    IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
      RAISE EXCEPTION 'FC_P04_OPS_APPLY_ABORTED: RLS must be enabled and forced on %',v_table;
    END IF;
  END LOOP;
END;
$fc_p04_ops_apply_guard$;

DROP POLICY IF EXISTS ttl_feedback_assignment_platform_v1 ON public.ttl_feedback_assignments_v1;
CREATE POLICY ttl_feedback_assignment_platform_v1 ON public.ttl_feedback_assignments_v1
  FOR ALL TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  )
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_assignments_v1.feedback_id
        AND i.workspace_id=ttl_feedback_assignments_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

DROP POLICY IF EXISTS ttl_feedback_decision_platform_v1 ON public.ttl_feedback_decisions_v1;
CREATE POLICY ttl_feedback_decision_platform_v1 ON public.ttl_feedback_decisions_v1
  FOR ALL TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_decisions_v1.feedback_id
        AND i.workspace_id=ttl_feedback_decisions_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  )
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_decisions_v1.feedback_id
        AND i.workspace_id=ttl_feedback_decisions_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );

DROP POLICY IF EXISTS ttl_feedback_links_platform_v1 ON public.ttl_feedback_links_v1;
CREATE POLICY ttl_feedback_links_platform_v1 ON public.ttl_feedback_links_v1
  FOR ALL TO ttl_app_runtime
  USING (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
        AND i.workspace_id=ttl_feedback_links_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  )
  WITH CHECK (
    COALESCE(NULLIF(current_setting('ttl.feedback_platform_access',true),''),'false')='true'
    AND COALESCE(NULLIF(current_setting('ttl.feedback_record_manage',true),''),'false')='true'
    AND EXISTS (
      SELECT 1 FROM public.ttl_feedback_items_v1 i
      WHERE i.feedback_id=ttl_feedback_links_v1.feedback_id
        AND i.workspace_id=ttl_feedback_links_v1.workspace_id
        AND (i.feedback_type_code <> 'security_privacy'
          OR COALESCE(NULLIF(current_setting('ttl.feedback_security_access',true),''),'false')='true')
    )
  );


GRANT UPDATE ON public.ttl_feedback_items_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_assignments_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_decisions_v1 TO ttl_app_runtime;
GRANT SELECT,INSERT,UPDATE ON public.ttl_feedback_links_v1 TO ttl_app_runtime;

REVOKE DELETE ON TABLE
  public.ttl_feedback_items_v1,
  public.ttl_feedback_assignments_v1,
  public.ttl_feedback_decisions_v1,
  public.ttl_feedback_links_v1
FROM PUBLIC, ttl_app_runtime;

COMMIT;
