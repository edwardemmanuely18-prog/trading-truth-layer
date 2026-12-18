-- TTL Windows Agent MT5 Native Acquisition — READ-ONLY POSTCHECK
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog,public;
SET LOCAL statement_timeout='30s';

DO $postcheck$
BEGIN
  IF current_user <> 'neondb_owner' THEN RAISE EXCEPTION 'MT5 acquisition postcheck requires neondb_owner'; END IF;
  IF to_regclass('public.ttl_windows_agent_commands_v2') IS NULL THEN RAISE EXCEPTION 'MT5 Agent command table is missing'; END IF;
  IF to_regprocedure('public.ttl_windows_agent_enqueue_command_v1(integer,uuid,text,text,jsonb,timestamp with time zone)') IS NULL
     OR to_regprocedure('public.ttl_windows_agent_claim_command_v1(character,uuid)') IS NULL
     OR to_regprocedure('public.ttl_windows_agent_get_claimed_command_v1(character,uuid,uuid)') IS NULL
     OR to_regprocedure('public.ttl_windows_agent_complete_command_v1(character,uuid,uuid,boolean,jsonb,character,text)') IS NULL
     OR to_regprocedure('public.ttl_windows_agent_get_command_status_v1(integer,integer,uuid,uuid)') IS NULL THEN
    RAISE EXCEPTION 'One or more MT5 Agent command functions are missing';
  END IF;
  IF pg_get_function_result(
       to_regprocedure('public.ttl_windows_agent_get_command_status_v1(integer,integer,uuid,uuid)')
     ) NOT ILIKE '%provider_connection_id text%' THEN
    RAISE EXCEPTION 'MT5 Agent command status contract is missing provider_connection_id';
  END IF;
END;
$postcheck$;

SELECT current_database() AS database_name,current_user AS executing_role,
       c.relname AS table_name,c.relrowsecurity AS rls_enabled,c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS owner,
       has_table_privilege('ttl_app_runtime',c.oid,'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime',c.oid,'INSERT') AS runtime_insert
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname='ttl_windows_agent_commands_v2';

SELECT p.oid::regprocedure AS function_signature,pg_get_userbyid(p.proowner) AS owner,p.prosecdef AS security_definer,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_execute,
       EXISTS(SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE') AS public_execute
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname LIKE 'ttl_windows_agent_%command%'
ORDER BY p.proname;

SELECT command_status,command_type,count(*) AS command_count
FROM public.ttl_windows_agent_commands_v2
GROUP BY command_status,command_type ORDER BY command_status,command_type;

ROLLBACK;
