-- FC-P06 / 027 — READ-ONLY PRODUCT IMPROVEMENT POSTCHECK
DO $fc_p06_postcheck$
DECLARE
  v_rls boolean;
  v_forced boolean;
  v_qual text;
  v_check text;
BEGIN
  SELECT relrowsecurity,relforcerowsecurity INTO v_rls,v_forced
  FROM pg_class WHERE oid='public.ttl_feedback_satisfaction_v1'::regclass;
  IF NOT COALESCE(v_rls,false) OR NOT COALESCE(v_forced,false) THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: satisfaction RLS is not enabled and forced';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_satisfaction_v1'
    AND policyname='ttl_feedback_satisfaction_customer_insert_v1' AND cmd='INSERT';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%ttl.workspace_id%'
     OR v_check NOT ILIKE '%ttl.user_id%'
     OR v_check NOT ILIKE '%RESOLVED%'
     OR v_check NOT ILIKE '%security_privacy%' THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: customer satisfaction INSERT is not submitter/resolution scoped';
  END IF;

  SELECT qual INTO v_qual
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
    AND policyname='ttl_feedback_links_investigator_select_v1' AND cmd='SELECT';
  IF v_qual IS NULL
     OR v_qual NOT ILIKE '%feedback_investigate_access%'
     OR v_qual NOT ILIKE '%security_privacy%' THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: product link SELECT is not investigator scoped';
  END IF;

  SELECT with_check INTO v_check
  FROM pg_policies
  WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
    AND policyname='ttl_feedback_links_manager_insert_v1' AND cmd='INSERT';
  IF v_check IS NULL
     OR v_check NOT ILIKE '%feedback_investigate_access%'
     OR v_check NOT ILIKE '%feedback_record_manage%' THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: product link INSERT is not investigator/manager scoped';
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_indexes
    WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
      AND indexname='uq_ttl_feedback_link_active_target_v1'
  ) THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: active product link uniqueness missing';
  END IF;

  IF EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_feedback_links_v1'
      AND policyname='ttl_feedback_links_platform_v1'
  ) THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: broad legacy link policy remains';
  END IF;

  IF NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','feedback_id','SELECT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','comment','SELECT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','satisfaction_id','INSERT')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','rating','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_satisfaction_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: satisfaction must be column-scoped and append-only';
  END IF;

  IF NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','SELECT')
     OR NOT has_table_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','DELETE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','target_uri','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','target_reference','UPDATE')
     OR has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','created_by_user_id','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','link_status','UPDATE')
     OR NOT has_column_privilege('ttl_app_runtime','public.ttl_feedback_links_v1','retired_at','UPDATE') THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: product link privileges are invalid';
  END IF;

  IF has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_events_v1','DELETE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_feedback_items_v1','DELETE') THEN
    RAISE EXCEPTION 'FC_P06_POSTCHECK_FAIL: pre-existing deletion protections changed';
  END IF;

  RAISE NOTICE 'FC_P06_POSTCHECK=PASS; satisfaction=submitter_scoped_append_only; links=investigator_read_manager_create_retire; target_metadata_immutable; attachment_runtime=unchanged';
END;
$fc_p06_postcheck$;
