-- TTL Windows Agent Stage 3 completion preflight (READ ONLY)
BEGIN READ ONLY;
DO $preflight$
BEGIN
 IF current_user<>'neondb_owner' THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_WRONG_DDL_ROLE'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
    OR to_regclass('public.workspace_memberships') IS NULL
    OR to_regclass('public.ttl_windows_agents_v2') IS NULL
    OR to_regclass('public.ttl_windows_agent_events_v2') IS NULL THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_BASE_SCHEMA_MISSING';
 END IF;
 IF to_regclass('public.ttl_windows_agent_device_authorizations_v2') IS NOT NULL
    OR to_regclass('public.ttl_windows_agent_device_auth_attempts_v2') IS NOT NULL
    OR to_regclass('public.ttl_windows_agent_device_start_attempts_v2') IS NOT NULL
    OR to_regclass('public.ttl_windows_agent_inventory_v2') IS NOT NULL THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_OBJECT_EXISTS_REVIEW';
 END IF;
 IF to_regprocedure('public.ttl_windows_agent_begin_device_authorization_v1(character,character,character,text,character,text,text,text,text,timestamp with time zone)') IS NOT NULL
    OR to_regprocedure('public.ttl_windows_agent_lookup_device_authorization_v1(integer,integer,character)') IS NOT NULL
    OR to_regprocedure('public.ttl_windows_agent_approve_device_authorization_v1(integer,integer,character)') IS NOT NULL
    OR to_regprocedure('public.ttl_windows_agent_poll_device_authorization_v1(character)') IS NOT NULL
    OR to_regprocedure('public.ttl_windows_agent_record_inventory_v1(character,uuid,uuid,bigint,timestamp with time zone,character,jsonb)') IS NOT NULL THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_FUNCTION_EXISTS_REVIEW';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_windows_agent_events_v2'::regclass AND conname='ck_ttl_windows_agent_event_type') THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_EVENT_CONSTRAINT_MISSING';
 END IF;
END;
$preflight$;
SELECT current_database() AS database_name,current_user AS ddl_role,current_setting('server_version') AS postgres_version,
       to_regclass('public.ttl_windows_agents_v2') IS NOT NULL AS stage3_agents_present,
       to_regclass('public.ttl_windows_agent_events_v2') IS NOT NULL AS stage3_events_present,
       to_regclass('public.ttl_windows_agent_device_authorizations_v2') IS NULL AS authorization_table_absent,
       to_regclass('public.ttl_windows_agent_inventory_v2') IS NULL AS inventory_table_absent;
COMMIT;
