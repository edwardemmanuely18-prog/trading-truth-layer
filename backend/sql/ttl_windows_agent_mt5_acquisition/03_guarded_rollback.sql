-- TTL Windows Agent MT5 Native Acquisition — GUARDED ROLLBACK
-- Use only after disabling MT5 Agent operations and confirming no pending command.
BEGIN;
SET LOCAL search_path TO pg_catalog,public;
SET LOCAL statement_timeout='30s';

DO $rollback_guard$
BEGIN
  IF current_user <> 'neondb_owner' THEN RAISE EXCEPTION 'MT5 acquisition rollback requires neondb_owner'; END IF;
  IF to_regclass('public.ttl_windows_agent_commands_v2') IS NULL THEN RAISE EXCEPTION 'MT5 Agent command table is already absent'; END IF;
  IF EXISTS(SELECT 1 FROM public.ttl_windows_agent_commands_v2 WHERE command_status IN ('pending','claimed')) THEN
    RAISE EXCEPTION 'MT5 Agent command queue contains pending/claimed work; drain or expire it before rollback';
  END IF;
END;
$rollback_guard$;

DROP FUNCTION public.ttl_windows_agent_get_command_status_v1(integer,integer,uuid,uuid);
DROP FUNCTION public.ttl_windows_agent_complete_command_v1(char(64),uuid,uuid,boolean,jsonb,char(64),text);
DROP FUNCTION public.ttl_windows_agent_claim_command_v1(char(64),uuid);
DROP FUNCTION public.ttl_windows_agent_get_claimed_command_v1(char(64),uuid,uuid);
DROP FUNCTION public.ttl_windows_agent_enqueue_command_v1(integer,uuid,text,text,jsonb,timestamptz);
DROP TABLE public.ttl_windows_agent_commands_v2;
COMMIT;
