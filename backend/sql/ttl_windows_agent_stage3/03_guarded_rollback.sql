-- TTL Windows Agent Stage 3 | guarded rollback
-- This rollback is allowed only before pairing codes/devices/audit records exist.
BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
DECLARE
    v_rows bigint;
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_WRONG_DDL_ROLE';
    END IF;
    IF to_regclass('public.ttl_windows_agents_v2') IS NULL
       OR to_regclass('public.ttl_windows_agent_pairing_codes_v2') IS NULL
       OR to_regclass('public.ttl_windows_agent_challenges_v2') IS NULL
       OR to_regclass('public.ttl_windows_agent_events_v2') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_SCHEMA_INCOMPLETE';
    END IF;
    SELECT (SELECT count(*) FROM public.ttl_windows_agents_v2)
         + (SELECT count(*) FROM public.ttl_windows_agent_pairing_codes_v2)
         + (SELECT count(*) FROM public.ttl_windows_agent_challenges_v2)
         + (SELECT count(*) FROM public.ttl_windows_agent_events_v2)
      INTO v_rows;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_ROLLBACK_BLOCKED_DATA_EXISTS';
    END IF;
END;
$guard$;

DROP FUNCTION public.ttl_windows_agent_revoke_v1(integer,uuid,integer,text);
DROP FUNCTION public.ttl_windows_agent_record_heartbeat_v1(character,uuid,bigint,timestamp with time zone,text,text,smallint,smallint,smallint,timestamp with time zone);
DROP FUNCTION public.ttl_windows_agent_consume_challenge_v1(character,uuid,uuid,character);
DROP FUNCTION public.ttl_windows_agent_get_challenge_v1(character,uuid,uuid,character);
DROP FUNCTION public.ttl_windows_agent_issue_challenge_v1(character,uuid,character);
DROP FUNCTION public.ttl_windows_agent_redeem_pairing_code_v1(character,text,text,text,text,text,character);
DROP FUNCTION public.ttl_windows_agent_create_pairing_code_v1(integer,character,text,text,timestamp with time zone);

DROP TABLE public.ttl_windows_agent_events_v2;
DROP TABLE public.ttl_windows_agent_challenges_v2;
DROP TABLE public.ttl_windows_agent_pairing_codes_v2;
DROP TABLE public.ttl_windows_agents_v2;

COMMIT;
