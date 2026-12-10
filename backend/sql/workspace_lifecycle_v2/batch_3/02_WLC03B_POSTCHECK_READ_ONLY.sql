-- TTL WLC-03B | POSTCHECK | READ ONLY
-- Confirms the WLC-03B functions and approval evidence binding after the apply script.
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT jsonb_pretty(jsonb_build_object(
  'database_name',current_database(),
  'execution_role',current_user,
  'transaction_read_only',current_setting('transaction_read_only'),
  'schema',jsonb_build_object(
    'approval_rls_enabled',(SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_workspace_lifecycle_approvals_v2'::regclass),
    'approval_rls_forced',(SELECT relforcerowsecurity FROM pg_class WHERE oid='public.ttl_workspace_lifecycle_approvals_v2'::regclass),
    'runtime_select',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','SELECT'),
    'runtime_insert',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','INSERT'),
    'runtime_update',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','UPDATE'),
    'runtime_delete',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','DELETE'),
    'runtime_truncate',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','TRUNCATE'),
    'one_approval_per_request_retained',EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_workspace_lifecycle_approvals_v2'::regclass AND conname='uq_ttl_wlc_one_approval_per_request' AND contype='u'),
    'approval_append_only_update_delete_trigger',EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.ttl_workspace_lifecycle_approvals_v2'::regclass AND tgname='trg_ttl_wlc_approvals_no_update_delete_v2' AND tgenabled<>'D'),
    'approval_append_only_truncate_trigger',EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='public.ttl_workspace_lifecycle_approvals_v2'::regclass AND tgname='trg_ttl_wlc_approvals_no_truncate_v2' AND tgenabled<>'D'),
    'approval_evidence_columns',(
      SELECT jsonb_object_agg(column_name,jsonb_build_object('data_type',data_type,'is_nullable',is_nullable))
      FROM information_schema.columns
      WHERE table_schema='public' AND table_name='ttl_workspace_lifecycle_approvals_v2'
        AND column_name IN ('dependency_assessment_id','dependency_snapshot_sha256','approved_state_version')
    )
  ),
  'functions',(
    SELECT jsonb_object_agg(p.proname,jsonb_build_object(
      'present',true,'owner',pg_get_userbyid(p.proowner),'security_definer',p.prosecdef,
      'settings',p.proconfig,'runtime_execute',has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE'),
      'body_has_sha256',position('dependency_snapshot_sha256' in p.prosrc)>0
    ))
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname IN (
      'ttl_wlc_collect_disposition_evidence_v2','ttl_wlc_assess_disposition_request_v2',
      'ttl_wlc_approve_disposition_request_v2','ttl_wlc_execute_disposition_request_v2'
    )
  ),
  'existing_wlc_tables',(
    SELECT jsonb_object_agg(c.relname,jsonb_build_object('rls_enabled',c.relrowsecurity,'rls_forced',c.relforcerowsecurity))
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname IN (
      'ttl_workspace_lifecycle_states_v2','ttl_workspace_lifecycle_events_v2',
      'ttl_workspace_lifecycle_requests_v2','ttl_workspace_lifecycle_assessments_v2',
      'ttl_workspace_lifecycle_approvals_v2'
    )
  ),
  'target_workspace_2',(
    SELECT jsonb_build_object('workspace_id',w.id,'workspace_name',w.name,
      'operational_state',s.operational_state,'state_version',s.state_version)
    FROM public.workspaces w JOIN public.ttl_workspace_lifecycle_states_v2 s ON s.workspace_id=w.id
    WHERE w.id=2
  ),
  'new_parallel_lifecycle_tables_created',(
    SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind='r'
      AND c.relname LIKE 'ttl_workspace_lifecycle_%_wlc03b%'
  )
)) AS wlc03b_postcheck;

ROLLBACK;
