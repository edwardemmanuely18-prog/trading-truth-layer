-- TTL Windows Agent Stage 3 completion guarded rollback. Refuses if a device has been approved or inventory stored.
BEGIN;
SET LOCAL search_path TO pg_catalog,public;
DO $guard$
BEGIN
 IF current_user<>'neondb_owner' THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_WRONG_DDL_ROLE';END IF;
 IF EXISTS(SELECT 1 FROM public.ttl_windows_agent_device_authorizations_v2)
  OR EXISTS(SELECT 1 FROM public.ttl_windows_agent_device_auth_attempts_v2)
  OR EXISTS(SELECT 1 FROM public.ttl_windows_agent_device_start_attempts_v2)
  OR EXISTS(SELECT 1 FROM public.ttl_windows_agent_inventory_v2) THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_ROLLBACK_BLOCKED_DATA_PRESENT';
 END IF;
END;
$guard$;
DROP FUNCTION public.ttl_windows_agent_record_inventory_v1(char(64),uuid,uuid,bigint,timestamptz,char(64),jsonb);
DROP FUNCTION public.ttl_windows_agent_poll_device_authorization_v1(char(64));
DROP FUNCTION public.ttl_windows_agent_approve_device_authorization_v1(integer,integer,char(64));
DROP FUNCTION public.ttl_windows_agent_lookup_device_authorization_v1(integer,integer,char(64));
DROP FUNCTION public.ttl_windows_agent_begin_device_authorization_v1(char(64),char(64),char(64),text,char(64),text,text,text,text,timestamptz);
DROP TABLE public.ttl_windows_agent_inventory_v2;
DROP TABLE public.ttl_windows_agent_device_start_attempts_v2;
DROP TABLE public.ttl_windows_agent_device_auth_attempts_v2;
DROP TABLE public.ttl_windows_agent_device_authorizations_v2;
ALTER TABLE public.ttl_windows_agent_events_v2 DROP CONSTRAINT ck_ttl_windows_agent_event_type;
ALTER TABLE public.ttl_windows_agent_events_v2 ADD CONSTRAINT ck_ttl_windows_agent_event_type
 CHECK(event_type IN('pairing_code_created','agent_paired','challenge_issued','stream_authenticated','heartbeat','agent_revoked'));
COMMIT;
