-- TTL Workspace Lifecycle WLC-01 Batch 1 — read-only postcheck.
-- Execute only after the apply script reports COMMIT success.
SELECT jsonb_pretty(jsonb_build_object(
    'report','TTL_WLC01_BATCH1_DATABASE_POSTCHECK',
    'mode','READ_ONLY_CATALOG_METADATA_AND_COUNT_ONLY',
    'database',current_database(),
    'sql_editor_role',current_user,
    'workspace_count',(SELECT count(*) FROM public.workspaces),
    'state_table_exists',to_regclass('public.ttl_workspace_lifecycle_states_v2') IS NOT NULL,
    'event_table_exists',to_regclass('public.ttl_workspace_lifecycle_events_v2') IS NOT NULL,
    'state_count',(SELECT count(*) FROM public.ttl_workspace_lifecycle_states_v2),
    'event_count',(SELECT count(*) FROM public.ttl_workspace_lifecycle_events_v2),
    'state_counts',COALESCE((
        SELECT jsonb_object_agg(operational_state,n)
        FROM (SELECT operational_state,count(*) n FROM public.ttl_workspace_lifecycle_states_v2 GROUP BY operational_state) q
    ),'{}'::jsonb),
    'workspaces_without_state',(SELECT count(*) FROM public.workspaces w LEFT JOIN public.ttl_workspace_lifecycle_states_v2 s ON s.workspace_id=w.id WHERE s.workspace_id IS NULL),
    'state_rows_without_workspace',(SELECT count(*) FROM public.ttl_workspace_lifecycle_states_v2 s LEFT JOIN public.workspaces w ON w.id=s.workspace_id WHERE w.id IS NULL),
    'initialization_event_coverage',(SELECT count(*) FROM public.ttl_workspace_lifecycle_events_v2 WHERE state_version=1 AND event_type IN ('WORKSPACE_BASELINED','WORKSPACE_CREATED')),
    'duplicate_state_version_groups',(SELECT count(*) FROM (SELECT workspace_id,state_version,count(*) n FROM public.ttl_workspace_lifecycle_events_v2 GROUP BY workspace_id,state_version HAVING count(*)>1) q),
    'rls',(
        SELECT jsonb_agg(jsonb_build_object('table_name',c.relname,'rls_enabled',c.relrowsecurity,'rls_forced',c.relforcerowsecurity) ORDER BY c.relname)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname IN ('ttl_workspace_lifecycle_states_v2','ttl_workspace_lifecycle_events_v2')
    ),
    'policies',COALESCE((
        SELECT jsonb_agg(jsonb_build_object('table',tablename,'policy',policyname,'command',cmd,'roles',roles,'using',qual) ORDER BY tablename,policyname)
        FROM pg_policies WHERE schemaname='public' AND tablename IN ('ttl_workspace_lifecycle_states_v2','ttl_workspace_lifecycle_events_v2')
    ),'[]'::jsonb),
    'runtime_privileges',jsonb_build_object(
        'state_select',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_states_v2','SELECT'),
        'state_insert',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_states_v2','INSERT'),
        'state_update',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_states_v2','UPDATE'),
        'state_delete',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_states_v2','DELETE'),
        'state_truncate',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_states_v2','TRUNCATE'),
        'events_select',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_events_v2','SELECT'),
        'events_insert',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_events_v2','INSERT'),
        'events_update',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_events_v2','UPDATE'),
        'events_delete',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_events_v2','DELETE'),
        'events_truncate',has_table_privilege('ttl_app_runtime','public.ttl_workspace_lifecycle_events_v2','TRUNCATE'),
        'workspace_delete',has_table_privilege('ttl_app_runtime','public.workspaces','DELETE')
    ),
    'workspace_trigger',(
        SELECT jsonb_agg(jsonb_build_object('name',t.tgname,'enabled',t.tgenabled) ORDER BY t.tgname)
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='workspaces' AND t.tgname='trg_ttl_workspace_lifecycle_initialize_v2' AND NOT t.tgisinternal
    ),
    'immutable_event_triggers',(
        SELECT jsonb_agg(jsonb_build_object('name',t.tgname,'enabled',t.tgenabled,'definition',pg_get_triggerdef(t.oid)) ORDER BY t.tgname)
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='ttl_workspace_lifecycle_events_v2' AND NOT t.tgisinternal
    ),
    'workspace_fk_delete_action',(
        SELECT confdeltype FROM pg_constraint WHERE conrelid='public.ttl_workspace_lifecycle_states_v2'::regclass AND contype='f'
        LIMIT 1
    )
)) AS jsonb_pretty;
