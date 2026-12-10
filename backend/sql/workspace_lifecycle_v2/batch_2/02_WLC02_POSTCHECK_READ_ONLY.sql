-- WLC Batch 2 — read-only postcheck. Run after a committed apply on the approved acceptance branch.
SELECT jsonb_pretty(jsonb_build_object(
 'mode','READ_ONLY_CATALOG_METADATA_AND_COUNT_ONLY',
 'report','TTL_WLC02_BATCH2_DATABASE_POSTCHECK',
 'database',current_database(),
 'sql_editor_role',current_user,
 'runtime_role',(
   SELECT jsonb_build_object('exists',true,'rolsuper',rolsuper,'rolbypassrls',rolbypassrls,
     'rolcanlogin',rolcanlogin,'memberships',(SELECT count(*) FROM pg_auth_members WHERE member=oid))
   FROM pg_roles WHERE rolname='ttl_app_runtime'
 ),
 'table_counts',jsonb_build_object(
   'requests',(SELECT count(*) FROM public.ttl_workspace_lifecycle_requests_v2),
   'assessments',(SELECT count(*) FROM public.ttl_workspace_lifecycle_assessments_v2),
   'approvals',(SELECT count(*) FROM public.ttl_workspace_lifecycle_approvals_v2)
 ),
 'rls',(SELECT jsonb_agg(jsonb_build_object('table',c.relname,'enabled',c.relrowsecurity,'forced',c.relforcerowsecurity) ORDER BY c.relname)
   FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relname IN ('ttl_workspace_lifecycle_requests_v2','ttl_workspace_lifecycle_assessments_v2','ttl_workspace_lifecycle_approvals_v2')),
 'policies',(SELECT jsonb_agg(jsonb_build_object('table',tablename,'policy',policyname,'command',cmd,'roles',roles,'using',qual,'with_check',with_check) ORDER BY tablename,policyname)
   FROM pg_policies WHERE schemaname='public' AND tablename IN ('ttl_workspace_lifecycle_requests_v2','ttl_workspace_lifecycle_assessments_v2','ttl_workspace_lifecycle_approvals_v2')),
 'runtime_privileges',jsonb_build_object(
   'requests_select',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_requests_v2','SELECT'),
   'requests_insert',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_requests_v2','INSERT'),
   'requests_update',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_requests_v2','UPDATE'),
   'requests_delete',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_requests_v2','DELETE'),
   'requests_truncate',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_requests_v2','TRUNCATE'),
   'assessments_select',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_assessments_v2','SELECT'),
   'assessments_insert',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_assessments_v2','INSERT'),
   'assessments_update',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_assessments_v2','UPDATE'),
   'assessments_delete',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_assessments_v2','DELETE'),
   'assessments_truncate',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_assessments_v2','TRUNCATE'),
   'approvals_select',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','SELECT'),
   'approvals_insert',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','INSERT'),
   'approvals_update',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','UPDATE'),
   'approvals_delete',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','DELETE'),
   'approvals_truncate',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_approvals_v2','TRUNCATE'),
   'workspace_delete',has_table_privilege('ttl_app_runtime','public.workspaces','DELETE')
 ),
 'function_execute',jsonb_build_object(
   'create_request',has_function_privilege('ttl_app_runtime','public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer)','EXECUTE'),
   'assess',has_function_privilege('ttl_app_runtime','public.ttl_wlc_assess_request_v2(integer,uuid,text)','EXECUTE'),
   'decide',has_function_privilege('ttl_app_runtime','public.ttl_wlc_decide_request_v2(integer,uuid,text,text)','EXECUTE'),
   'execute',has_function_privilege('ttl_app_runtime','public.ttl_wlc_execute_request_v2(integer,uuid,text)','EXECUTE')
 ),
 'functions',(SELECT jsonb_agg(jsonb_build_object(
     'name',p.proname,'owner',pg_get_userbyid(p.proowner),'security_definer',p.prosecdef,'configuration',p.proconfig
   ) ORDER BY p.proname)
   FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE n.nspname='public' AND p.proname IN (
     'ttl_wlc_create_request_v2','ttl_wlc_assess_request_v2','ttl_wlc_decide_request_v2','ttl_wlc_execute_request_v2'
   )),
 'foreign_keys',(SELECT jsonb_agg(jsonb_build_object(
     'table',c.conrelid::regclass::text,'constraint',c.conname,
     'delete_action',CASE c.confdeltype WHEN 'a' THEN 'NO ACTION' WHEN 'r' THEN 'RESTRICT' WHEN 'c' THEN 'CASCADE' WHEN 'n' THEN 'SET NULL' WHEN 'd' THEN 'SET DEFAULT' ELSE 'UNKNOWN' END,
     'validated',c.convalidated
   ) ORDER BY c.conrelid::regclass::text,c.conname)
   FROM pg_constraint c
   WHERE c.contype='f' AND c.conrelid IN (
     'public.ttl_workspace_lifecycle_requests_v2'::regclass,
     'public.ttl_workspace_lifecycle_assessments_v2'::regclass,
     'public.ttl_workspace_lifecycle_approvals_v2'::regclass
   )),
 'trigger_count',(SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relname IN ('ttl_workspace_lifecycle_requests_v2','ttl_workspace_lifecycle_assessments_v2','ttl_workspace_lifecycle_approvals_v2') AND NOT t.tgisinternal AND t.tgenabled<>'D'),
 'workspace_lifecycle_state_preserved',(SELECT count(*) FROM public.ttl_workspace_lifecycle_states_v2)= (SELECT count(*) FROM public.workspaces),
 'workspace_lifecycle_event_ledger_preserved',(SELECT count(*) FROM public.ttl_workspace_lifecycle_events_v2)>= (SELECT count(*) FROM public.workspaces),
 'workspace_initialize_trigger_preserved',EXISTS(
   SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND c.relname='workspaces' AND t.tgname='trg_ttl_workspace_lifecycle_initialize_v2' AND t.tgenabled<>'D'
 ),
 'workspace_root_delete_denied',NOT has_table_privilege('ttl_app_runtime','public.workspaces','DELETE'),
 'no_workspace_root_delete_function',to_regprocedure('public.ttl_wlc_delete_workspace_v2(integer)') IS NULL
)) AS jsonb_pretty;
