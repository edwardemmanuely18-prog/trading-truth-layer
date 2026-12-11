-- WLC Batch 2 — read-only database preflight.
-- Run only in Neon branch ttl-02b04a-notifications-acceptance, database neondb.
SELECT jsonb_pretty(jsonb_build_object(
  'mode','READ_ONLY_CATALOG_METADATA_AND_COUNT_ONLY',
  'report','TTL_WLC02_BATCH2_DATABASE_PREFLIGHT',
  'database',current_database(),
  'sql_editor_role',current_user,
  'runtime_role',(
    SELECT jsonb_build_object('exists',true,'rolsuper',rolsuper,'rolbypassrls',rolbypassrls,
      'rolcanlogin',rolcanlogin,'memberships',(SELECT count(*) FROM pg_auth_members WHERE member=oid))
    FROM pg_roles WHERE rolname='ttl_app_runtime'
  ),
  'workspace_count',(SELECT count(*) FROM public.workspaces),
  'lifecycle_state_count',(SELECT count(*) FROM public.ttl_workspace_lifecycle_states_v2),
  'lifecycle_state_distribution',(
    SELECT COALESCE(jsonb_object_agg(operational_state,n), '{}'::jsonb)
    FROM (SELECT operational_state,count(*) n FROM public.ttl_workspace_lifecycle_states_v2 GROUP BY operational_state) s
  ),
  'integrity_alerts_table_exists',to_regclass('public.integrity_alerts') IS NOT NULL,
  'target_objects',jsonb_build_object(
    'requests',to_regclass('public.ttl_workspace_lifecycle_requests_v2') IS NOT NULL,
    'assessments',to_regclass('public.ttl_workspace_lifecycle_assessments_v2') IS NOT NULL,
    'approvals',to_regclass('public.ttl_workspace_lifecycle_approvals_v2') IS NOT NULL,
    'create_function',to_regprocedure('public.ttl_wlc_create_request_v2(integer,text,integer,text,text,uuid,integer)') IS NOT NULL
  ),
  'runtime_schema_privileges',jsonb_build_object(
    'public_usage',has_schema_privilege('ttl_app_runtime','public','USAGE'),
    'public_create',has_schema_privilege('ttl_app_runtime','public','CREATE')
  ),
  'workspace_delete_privilege',has_table_privilege('ttl_app_runtime','public.workspaces','DELETE'),
  'workspace_membership_count',(SELECT count(*) FROM public.workspace_memberships),
  'active_membership_count',(SELECT count(*) FROM public.workspace_memberships WHERE membership_status='active'),
  'workspace_trigger_preserved',EXISTS(
    SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname='workspaces'
      AND t.tgname='trg_ttl_workspace_lifecycle_initialize_v2' AND t.tgenabled<>'D'
  )
)) AS jsonb_pretty;
