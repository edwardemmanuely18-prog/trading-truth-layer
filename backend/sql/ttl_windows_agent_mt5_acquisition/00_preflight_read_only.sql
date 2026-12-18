-- TTL Windows Agent MT5 Native Acquisition — READ-ONLY PREFLIGHT
-- Run first in Neon SQL Editor against the intended production database.
-- This script performs no DDL/DML and does not apply the command queue.
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $preflight$
BEGIN
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'MT5 acquisition preflight requires neondb_owner; found %', current_user;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
    RAISE EXCEPTION 'ttl_app_runtime role is missing';
  END IF;
  IF to_regclass('public.ttl_windows_agents_v2') IS NULL
     OR to_regclass('public.ttl_windows_agent_inventory_v2') IS NULL THEN
    RAISE EXCEPTION 'Windows Agent Stage 3 and inventory contracts must be installed first';
  END IF;
  IF to_regclass('public.ttl_windows_agent_commands_v2') IS NOT NULL
     OR to_regprocedure('public.ttl_windows_agent_enqueue_command_v1(integer,uuid,text,text,jsonb,timestamp with time zone)') IS NOT NULL
     OR to_regprocedure('public.ttl_windows_agent_claim_command_v1(character,uuid)') IS NOT NULL
     OR to_regprocedure('public.ttl_windows_agent_get_claimed_command_v1(character,uuid,uuid)') IS NOT NULL
     OR to_regprocedure('public.ttl_windows_agent_complete_command_v1(character,uuid,uuid,boolean,jsonb,character,text)') IS NOT NULL
     OR to_regprocedure('public.ttl_windows_agent_get_command_status_v1(integer,integer,uuid,uuid)') IS NOT NULL THEN
    RAISE EXCEPTION 'One or more MT5 acquisition command objects already exist; inspect before applying';
  END IF;
END;
$preflight$;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       current_setting('server_version') AS postgres_version,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT to_regclass('public.ttl_windows_agents_v2') AS agent_table,
       to_regclass('public.ttl_windows_agent_inventory_v2') AS inventory_table,
       to_regclass('public.ttl_windows_agent_commands_v2') AS command_table;

SELECT rolname, rolsuper, rolbypassrls, rolcanlogin
FROM pg_roles
WHERE rolname IN ('neondb_owner','ttl_app_runtime')
ORDER BY rolname;

ROLLBACK;
