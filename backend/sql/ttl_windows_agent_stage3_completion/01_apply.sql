-- TTL Windows Agent Stage 3 completion: device-initiated enrollment + privacy-minimized inventory
-- Additive migration. Existing direct pairing/challenge/heartbeat/revocation contracts remain unchanged.
-- Apply only after 00_preflight_read_only.sql passes, via the approved Neon DDL procedure.
BEGIN;
SET LOCAL search_path TO pg_catalog,public;
SET LOCAL statement_timeout='30s';

DO $guard$
BEGIN
 IF current_user<>'neondb_owner' THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_WRONG_DDL_ROLE'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
    OR to_regclass('public.ttl_windows_agents_v2') IS NULL
    OR to_regclass('public.ttl_windows_agent_events_v2') IS NULL THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_BASE_SCHEMA_MISSING';
 END IF;
 IF to_regclass('public.ttl_windows_agent_device_authorizations_v2') IS NOT NULL
    OR to_regclass('public.ttl_windows_agent_device_auth_attempts_v2') IS NOT NULL
    OR to_regclass('public.ttl_windows_agent_device_start_attempts_v2') IS NOT NULL
    OR to_regclass('public.ttl_windows_agent_inventory_v2') IS NOT NULL THEN
  RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_OBJECT_EXISTS';
 END IF;
END;
$guard$;

CREATE TABLE public.ttl_windows_agent_device_authorizations_v2(
 authorization_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 device_code_hash char(64) NOT NULL,
 user_code_hash char(64) NOT NULL,
 token_prefix text NOT NULL,
 token_hash char(64) NOT NULL,
 public_key_hex char(64) NOT NULL,
 agent_label text NOT NULL,
 agent_version text NOT NULL,
 platform text NOT NULL,
 authorization_status text NOT NULL DEFAULT 'pending',
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL,
 workspace_id integer REFERENCES public.workspaces(id) ON DELETE RESTRICT,
 approved_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
 approved_at timestamptz,
 consumed_at timestamptz,
 agent_id uuid,
 CONSTRAINT uq_ttl_windows_agent_device_auth_device_hash UNIQUE(device_code_hash),
 CONSTRAINT uq_ttl_windows_agent_device_auth_user_hash UNIQUE(user_code_hash),
 CONSTRAINT ck_ttl_windows_agent_device_auth_device_hash CHECK(device_code_hash ~ '^[0-9a-f]{64}$'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_user_hash CHECK(user_code_hash ~ '^[0-9a-f]{64}$'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_token_hash CHECK(token_hash ~ '^[0-9a-f]{64}$'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_token_prefix CHECK(length(btrim(token_prefix)) BETWEEN 10 AND 32 AND left(btrim(token_prefix),10)='ttlwa_dev_'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_public_key CHECK(public_key_hex ~ '^[0-9a-f]{64}$'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_label CHECK(length(btrim(agent_label)) BETWEEN 1 AND 80),
 CONSTRAINT ck_ttl_windows_agent_device_auth_version CHECK(length(btrim(agent_version)) BETWEEN 1 AND 32),
 CONSTRAINT ck_ttl_windows_agent_device_auth_platform CHECK(platform='windows'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_status CHECK(authorization_status IN('pending','approved','consumed','expired')),
 CONSTRAINT ck_ttl_windows_agent_device_auth_expiry CHECK(expires_at>created_at AND expires_at<=created_at+interval '10 minutes'),
 CONSTRAINT ck_ttl_windows_agent_device_auth_approval CHECK(
  (approved_at IS NULL AND approved_by_user_id IS NULL AND workspace_id IS NULL AND agent_id IS NULL AND consumed_at IS NULL AND authorization_status IN('pending','expired'))
  OR (approved_at IS NOT NULL AND approved_by_user_id IS NOT NULL AND workspace_id IS NOT NULL AND agent_id IS NOT NULL AND authorization_status IN('approved','consumed'))
 ),
 CONSTRAINT ck_ttl_windows_agent_device_auth_consumption CHECK(
  (authorization_status='consumed' AND consumed_at IS NOT NULL)
  OR (authorization_status<>'consumed' AND consumed_at IS NULL)
 ),
 CONSTRAINT fk_ttl_windows_agent_device_auth_agent FOREIGN KEY(workspace_id,agent_id)
  REFERENCES public.ttl_windows_agents_v2(workspace_id,agent_id) ON DELETE RESTRICT
);
CREATE INDEX ix_ttl_windows_agent_device_auth_expiry
 ON public.ttl_windows_agent_device_authorizations_v2(authorization_status,expires_at);
CREATE INDEX ix_ttl_windows_agent_device_auth_workspace
 ON public.ttl_windows_agent_device_authorizations_v2(workspace_id,created_at DESC);

CREATE TABLE public.ttl_windows_agent_device_auth_attempts_v2(
 workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
 user_id integer NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
 window_started_at timestamptz NOT NULL,
 attempt_count integer NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(workspace_id,user_id),
 CONSTRAINT ck_ttl_windows_agent_device_auth_attempt_count CHECK(attempt_count BETWEEN 1 AND 1000)
);

CREATE TABLE public.ttl_windows_agent_device_start_attempts_v2(
 requester_hash char(64) PRIMARY KEY,
 window_started_at timestamptz NOT NULL,
 attempt_count integer NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CONSTRAINT ck_ttl_windows_agent_device_start_hash CHECK(requester_hash ~ '^[0-9a-f]{64}$'),
 CONSTRAINT ck_ttl_windows_agent_device_start_count CHECK(attempt_count BETWEEN 1 AND 1000)
);
CREATE INDEX ix_ttl_windows_agent_device_start_attempts_updated
ON public.ttl_windows_agent_device_start_attempts_v2(updated_at);

CREATE TABLE public.ttl_windows_agent_inventory_v2(
 agent_id uuid PRIMARY KEY,
 workspace_id integer NOT NULL,
 inventory_schema_version smallint NOT NULL DEFAULT 1,
 inventory_sha256 char(64) NOT NULL,
 collected_at timestamptz NOT NULL,
 received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 inventory_payload jsonb NOT NULL,
 CONSTRAINT fk_ttl_windows_agent_inventory_agent FOREIGN KEY(workspace_id,agent_id)
  REFERENCES public.ttl_windows_agents_v2(workspace_id,agent_id) ON DELETE CASCADE,
 CONSTRAINT ck_ttl_windows_agent_inventory_hash CHECK(inventory_sha256 ~ '^[0-9a-f]{64}$'),
 CONSTRAINT ck_ttl_windows_agent_inventory_schema CHECK(inventory_schema_version=1),
 CONSTRAINT ck_ttl_windows_agent_inventory_payload CHECK(
  jsonb_typeof(inventory_payload)='object'
  AND inventory_payload->>'platform'='windows'
  AND jsonb_typeof(inventory_payload->'providers')='array'
  AND jsonb_array_length(inventory_payload->'providers')=10
  AND pg_column_size(inventory_payload)<=32768
 )
);
CREATE INDEX ix_ttl_windows_agent_inventory_workspace
 ON public.ttl_windows_agent_inventory_v2(workspace_id,received_at DESC);

ALTER TABLE public.ttl_windows_agent_device_authorizations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_windows_agent_device_auth_attempts_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_windows_agent_device_start_attempts_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_windows_agent_inventory_v2 ENABLE ROW LEVEL SECURITY;

CREATE POLICY ttl_windows_agent_inventory_workspace_read_v2
 ON public.ttl_windows_agent_inventory_v2 FOR SELECT TO ttl_app_runtime
 USING(
  workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
  AND EXISTS(
   SELECT 1 FROM public.workspace_memberships wm
    WHERE wm.workspace_id=ttl_windows_agent_inventory_v2.workspace_id
      AND wm.user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer
      AND wm.membership_status='active'
  )
 );

REVOKE ALL ON public.ttl_windows_agent_device_authorizations_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON public.ttl_windows_agent_device_auth_attempts_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON public.ttl_windows_agent_device_start_attempts_v2 FROM PUBLIC,ttl_app_runtime;
REVOKE ALL ON public.ttl_windows_agent_inventory_v2 FROM PUBLIC,ttl_app_runtime;
GRANT SELECT ON public.ttl_windows_agent_inventory_v2 TO ttl_app_runtime;

ALTER TABLE public.ttl_windows_agent_events_v2 DROP CONSTRAINT ck_ttl_windows_agent_event_type;
ALTER TABLE public.ttl_windows_agent_events_v2 ADD CONSTRAINT ck_ttl_windows_agent_event_type CHECK(
 event_type IN('pairing_code_created','agent_paired','challenge_issued','stream_authenticated','heartbeat','agent_revoked',
               'device_authorization_approved','inventory_snapshot_received')
);

CREATE FUNCTION public.ttl_windows_agent_begin_device_authorization_v1(
 p_device_code_hash char(64),p_user_code_hash char(64),p_requester_hash char(64),
 p_token_prefix text,p_token_hash char(64),p_public_key_hex text,
 p_agent_label text,p_agent_version text,p_platform text,p_expires_at timestamptz
) RETURNS TABLE(authorization_id uuid,expires_at timestamptz,rate_limited boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_id uuid;v_now timestamptz:=clock_timestamp();v_attempts integer;
BEGIN
 IF session_user<>'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime'; END IF;
 IF p_device_code_hash !~ '^[0-9a-f]{64}$' OR p_user_code_hash !~ '^[0-9a-f]{64}$'
  OR p_requester_hash !~ '^[0-9a-f]{64}$' OR p_token_hash !~ '^[0-9a-f]{64}$'
  OR p_public_key_hex !~ '^[0-9a-f]{64}$' OR length(btrim(p_token_prefix)) NOT BETWEEN 10 AND 32
  OR left(btrim(p_token_prefix),10)<>'ttlwa_dev_'
  OR length(btrim(p_agent_label)) NOT BETWEEN 1 AND 80 OR length(btrim(p_agent_version)) NOT BETWEEN 1 AND 32
  OR p_platform<>'windows' OR p_expires_at<=v_now OR p_expires_at>v_now+interval '10 minutes' THEN
  RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent device authorization parameters invalid';
 END IF;
 INSERT INTO public.ttl_windows_agent_device_start_attempts_v2(requester_hash,window_started_at,attempt_count,updated_at)
 VALUES(p_requester_hash,v_now,1,v_now)
 ON CONFLICT(requester_hash) DO UPDATE SET
  window_started_at=CASE WHEN public.ttl_windows_agent_device_start_attempts_v2.window_started_at<v_now-interval '10 minutes' THEN v_now ELSE public.ttl_windows_agent_device_start_attempts_v2.window_started_at END,
  attempt_count=CASE WHEN public.ttl_windows_agent_device_start_attempts_v2.window_started_at<v_now-interval '10 minutes' THEN 1 ELSE LEAST(public.ttl_windows_agent_device_start_attempts_v2.attempt_count+1,1000) END,
  updated_at=v_now RETURNING attempt_count INTO v_attempts;
 IF v_attempts>=1000 THEN rate_limited:=true;RETURN NEXT;RETURN;END IF;
 DELETE FROM public.ttl_windows_agent_device_start_attempts_v2
  WHERE updated_at<v_now-interval '1 day';
 UPDATE public.ttl_windows_agent_device_authorizations_v2 SET authorization_status='expired'
  WHERE authorization_status='pending' AND expires_at<=v_now;
 INSERT INTO public.ttl_windows_agent_device_authorizations_v2(
  device_code_hash,user_code_hash,token_prefix,token_hash,public_key_hex,agent_label,agent_version,platform,expires_at
 ) VALUES(p_device_code_hash,p_user_code_hash,p_token_prefix,p_token_hash,p_public_key_hex,p_agent_label,p_agent_version,p_platform,p_expires_at)
 RETURNING ttl_windows_agent_device_authorizations_v2.authorization_id,ttl_windows_agent_device_authorizations_v2.expires_at
 INTO v_id,expires_at;
 authorization_id:=v_id;rate_limited:=false;RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_lookup_device_authorization_v1(
 p_workspace_id integer,p_user_id integer,p_user_code_hash char(64)
) RETURNS TABLE(rate_limited boolean,authorization_id uuid,agent_label text,agent_version text,platform text,
                public_key_fingerprint text,authorization_status text,expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_workspace integer;v_user integer;v_attempts integer;v_now timestamptz:=clock_timestamp();v_auth public.ttl_windows_agent_device_authorizations_v2%ROWTYPE;
BEGIN
 IF session_user<>'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime';END IF;
 v_workspace:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;v_user:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
 IF v_workspace IS DISTINCT FROM p_workspace_id OR v_user IS DISTINCT FROM p_user_id
  OR NOT EXISTS(SELECT 1 FROM public.workspace_memberships wm WHERE wm.workspace_id=p_workspace_id AND wm.user_id=p_user_id AND wm.membership_status='active') THEN
  RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent device authorization context mismatch';
 END IF;
 IF p_user_code_hash !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent user code invalid';END IF;
 INSERT INTO public.ttl_windows_agent_device_auth_attempts_v2(workspace_id,user_id,window_started_at,attempt_count,updated_at)
 VALUES(p_workspace_id,p_user_id,v_now,1,v_now)
 ON CONFLICT(workspace_id,user_id) DO UPDATE SET
  window_started_at=CASE WHEN public.ttl_windows_agent_device_auth_attempts_v2.window_started_at<v_now-interval '10 minutes' THEN v_now ELSE public.ttl_windows_agent_device_auth_attempts_v2.window_started_at END,
  attempt_count=CASE WHEN public.ttl_windows_agent_device_auth_attempts_v2.window_started_at<v_now-interval '10 minutes' THEN 1 ELSE LEAST(public.ttl_windows_agent_device_auth_attempts_v2.attempt_count+1,1000) END,
  updated_at=v_now RETURNING attempt_count INTO v_attempts;
 IF v_attempts>30 THEN rate_limited:=true;RETURN NEXT;RETURN;END IF;
 UPDATE public.ttl_windows_agent_device_authorizations_v2 SET authorization_status='expired'
  WHERE user_code_hash=p_user_code_hash AND authorization_status='pending' AND expires_at<=v_now;
 SELECT a.* INTO v_auth FROM public.ttl_windows_agent_device_authorizations_v2 a
  WHERE a.user_code_hash=p_user_code_hash AND a.authorization_status='pending' AND a.expires_at>v_now;
 rate_limited:=false;
 IF NOT FOUND THEN RETURN NEXT;RETURN;END IF;
 authorization_id:=v_auth.authorization_id;agent_label:=v_auth.agent_label;agent_version:=v_auth.agent_version;
 platform:=v_auth.platform;public_key_fingerprint:=left(encode(sha256(convert_to(v_auth.public_key_hex::text,'UTF8')),'hex'),16);
 authorization_status:=v_auth.authorization_status;expires_at:=v_auth.expires_at;RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_approve_device_authorization_v1(
 p_workspace_id integer,p_user_id integer,p_user_code_hash char(64)
) RETURNS TABLE(rate_limited boolean,changed boolean,agent_id uuid,agent_label text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_workspace integer;v_user integer;v_attempts integer;v_now timestamptz:=clock_timestamp();
 v_auth public.ttl_windows_agent_device_authorizations_v2%ROWTYPE;v_agent_id uuid;v_rows integer;
BEGIN
 IF session_user<>'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime';END IF;
 v_workspace:=NULLIF(current_setting('ttl.workspace_id',true),'')::integer;v_user:=NULLIF(current_setting('ttl.user_id',true),'')::integer;
 IF v_workspace IS DISTINCT FROM p_workspace_id OR v_user IS DISTINCT FROM p_user_id
  OR NOT EXISTS(SELECT 1 FROM public.workspace_memberships wm WHERE wm.workspace_id=p_workspace_id AND wm.user_id=p_user_id AND wm.membership_status='active') THEN
  RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent approval context mismatch';
 END IF;
 IF p_user_code_hash !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent user code invalid';END IF;
 INSERT INTO public.ttl_windows_agent_device_auth_attempts_v2(workspace_id,user_id,window_started_at,attempt_count,updated_at)
 VALUES(p_workspace_id,p_user_id,v_now,1,v_now)
 ON CONFLICT(workspace_id,user_id) DO UPDATE SET
  window_started_at=CASE WHEN public.ttl_windows_agent_device_auth_attempts_v2.window_started_at<v_now-interval '10 minutes' THEN v_now ELSE public.ttl_windows_agent_device_auth_attempts_v2.window_started_at END,
  attempt_count=CASE WHEN public.ttl_windows_agent_device_auth_attempts_v2.window_started_at<v_now-interval '10 minutes' THEN 1 ELSE LEAST(public.ttl_windows_agent_device_auth_attempts_v2.attempt_count+1,1000) END,
  updated_at=v_now RETURNING attempt_count INTO v_attempts;
 IF v_attempts>30 THEN rate_limited:=true;changed:=false;RETURN NEXT;RETURN;END IF;
 SELECT a.* INTO v_auth FROM public.ttl_windows_agent_device_authorizations_v2 a
  WHERE a.user_code_hash=p_user_code_hash
    AND a.authorization_status IN('approved','consumed')
    AND a.workspace_id=p_workspace_id
    AND a.approved_by_user_id=p_user_id;
 IF FOUND THEN
  rate_limited:=false;changed:=false;agent_id:=v_auth.agent_id;agent_label:=v_auth.agent_label;RETURN NEXT;RETURN;
 END IF;
 SELECT a.* INTO v_auth FROM public.ttl_windows_agent_device_authorizations_v2 a
  WHERE a.user_code_hash=p_user_code_hash AND a.authorization_status='pending' AND a.expires_at>v_now AND a.workspace_id IS NULL FOR UPDATE;
 IF NOT FOUND THEN
  SELECT a.* INTO v_auth FROM public.ttl_windows_agent_device_authorizations_v2 a
   WHERE a.user_code_hash=p_user_code_hash
     AND a.authorization_status IN('approved','consumed')
     AND a.workspace_id=p_workspace_id
     AND a.approved_by_user_id=p_user_id;
  IF FOUND THEN
   rate_limited:=false;changed:=false;agent_id:=v_auth.agent_id;agent_label:=v_auth.agent_label;RETURN NEXT;RETURN;
  END IF;
  rate_limited:=false;changed:=false;RETURN NEXT;RETURN;
 END IF;
 INSERT INTO public.ttl_windows_agents_v2(workspace_id,agent_label,platform,agent_version,public_key_hex,token_prefix,token_hash,created_by_user_id)
 VALUES(p_workspace_id,v_auth.agent_label,v_auth.platform,v_auth.agent_version,v_auth.public_key_hex,v_auth.token_prefix,v_auth.token_hash,p_user_id)
 RETURNING ttl_windows_agents_v2.agent_id INTO v_agent_id;
 UPDATE public.ttl_windows_agent_device_authorizations_v2
  SET authorization_status='approved',workspace_id=p_workspace_id,approved_by_user_id=p_user_id,
      approved_at=v_now,agent_id=v_agent_id
  WHERE authorization_id=v_auth.authorization_id AND authorization_status='pending';
 GET DIAGNOSTICS v_rows=ROW_COUNT;
 IF v_rows<>1 THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='TTL_WINDOWS_AGENT_AUTHORIZATION_RACE';END IF;
 INSERT INTO public.ttl_windows_agent_events_v2(workspace_id,agent_id,event_type,event_identity,actor_user_id,event_metadata)
 VALUES(p_workspace_id,v_agent_id,'device_authorization_approved','device-auth-approved:'||v_auth.authorization_id::text,p_user_id,
        jsonb_build_object('authorization_id',v_auth.authorization_id,'platform',v_auth.platform,'agent_version',v_auth.agent_version));
 INSERT INTO public.ttl_windows_agent_events_v2(workspace_id,agent_id,event_type,event_identity,actor_user_id,event_metadata)
 VALUES(p_workspace_id,v_agent_id,'agent_paired','device-auth-agent-paired:'||v_agent_id::text,p_user_id,
        jsonb_build_object('authorization_id',v_auth.authorization_id,'platform',v_auth.platform,'agent_version',v_auth.agent_version));
 rate_limited:=false;changed:=true;agent_id:=v_agent_id;agent_label:=v_auth.agent_label;RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_poll_device_authorization_v1(p_device_code_hash char(64))
RETURNS TABLE(authorization_status text,agent_id uuid,workspace_id integer,agent_label text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_auth public.ttl_windows_agent_device_authorizations_v2%ROWTYPE;
BEGIN
 IF session_user<>'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime';END IF;
 IF p_device_code_hash !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent device code invalid';END IF;
 SELECT a.* INTO v_auth FROM public.ttl_windows_agent_device_authorizations_v2 a WHERE a.device_code_hash=p_device_code_hash FOR UPDATE;
 IF NOT FOUND THEN authorization_status:='invalid';RETURN NEXT;RETURN;END IF;
 IF v_auth.authorization_status='pending' AND v_auth.expires_at<=clock_timestamp() THEN
  UPDATE public.ttl_windows_agent_device_authorizations_v2 SET authorization_status='expired' WHERE authorization_id=v_auth.authorization_id;
  v_auth.authorization_status:='expired';
 ELSIF v_auth.authorization_status='approved' THEN
  UPDATE public.ttl_windows_agent_device_authorizations_v2 SET authorization_status='consumed',consumed_at=clock_timestamp()
   WHERE authorization_id=v_auth.authorization_id AND authorization_status='approved';
  v_auth.authorization_status:='consumed';
 END IF;
 authorization_status:=v_auth.authorization_status;agent_id:=v_auth.agent_id;workspace_id:=v_auth.workspace_id;agent_label:=v_auth.agent_label;
 RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_record_inventory_v1(
 p_token_hash char(64),p_agent_id uuid,p_message_id uuid,p_sequence bigint,p_sent_at timestamptz,
 p_inventory_sha256 char(64),p_inventory_payload jsonb
) RETURNS TABLE(accepted boolean,agent_revoked boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_agent public.ttl_windows_agents_v2%ROWTYPE;v_now timestamptz:=clock_timestamp();v_collected_at timestamptz;
BEGIN
 IF session_user<>'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime';END IF;
 IF p_message_id IS NULL OR p_sequence<1 OR p_sent_at<v_now-interval '5 minutes' OR p_sent_at>v_now+interval '2 minutes'
  OR p_inventory_sha256 !~ '^[0-9a-f]{64}$' OR jsonb_typeof(p_inventory_payload)<>'object'
  OR p_inventory_payload->>'platform'<>'windows' OR jsonb_typeof(p_inventory_payload->'providers')<>'array'
  OR jsonb_array_length(p_inventory_payload->'providers')<>10 OR pg_column_size(p_inventory_payload)>32768 THEN
  RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent inventory parameters invalid';
 END IF;
 BEGIN v_collected_at:=NULLIF(p_inventory_payload->>'discovered_at','')::timestamptz;
 EXCEPTION WHEN OTHERS THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent inventory timestamp invalid';END;
 IF v_collected_at IS NULL OR v_collected_at<v_now-interval '10 minutes' OR v_collected_at>v_now+interval '2 minutes' THEN
  RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent inventory timestamp outside permitted clock skew';
 END IF;
 SELECT a.* INTO v_agent FROM public.ttl_windows_agents_v2 a WHERE a.agent_id=p_agent_id AND a.token_hash=p_token_hash FOR UPDATE;
 IF NOT FOUND THEN accepted:=false;agent_revoked:=false;RETURN NEXT;RETURN;END IF;
 IF v_agent.agent_status='revoked' THEN accepted:=false;agent_revoked:=true;RETURN NEXT;RETURN;END IF;
 IF p_sequence<=v_agent.last_sequence OR p_message_id IS NOT DISTINCT FROM v_agent.last_message_id THEN accepted:=false;agent_revoked:=false;RETURN NEXT;RETURN;END IF;
 UPDATE public.ttl_windows_agents_v2 SET last_sequence=p_sequence,last_message_id=p_message_id,last_message_at=p_sent_at,last_seen_at=v_now,updated_at=v_now WHERE agent_id=p_agent_id;
 INSERT INTO public.ttl_windows_agent_inventory_v2(agent_id,workspace_id,inventory_schema_version,inventory_sha256,collected_at,received_at,inventory_payload)
 VALUES(p_agent_id,v_agent.workspace_id,1,p_inventory_sha256,v_collected_at,v_now,p_inventory_payload)
 ON CONFLICT(agent_id) DO UPDATE SET inventory_schema_version=EXCLUDED.inventory_schema_version,inventory_sha256=EXCLUDED.inventory_sha256,
  collected_at=EXCLUDED.collected_at,received_at=EXCLUDED.received_at,inventory_payload=EXCLUDED.inventory_payload
 WHERE public.ttl_windows_agent_inventory_v2.received_at<EXCLUDED.received_at;
 INSERT INTO public.ttl_windows_agent_events_v2(workspace_id,agent_id,message_id,event_type,event_identity,event_metadata,occurred_at)
 VALUES(v_agent.workspace_id,p_agent_id,p_message_id,'inventory_snapshot_received',
        'inventory:'||p_agent_id::text||':'||p_inventory_sha256,
        jsonb_build_object('snapshot_sha256',p_inventory_sha256,'provider_count',10),v_now) ON CONFLICT DO NOTHING;
 accepted:=true;agent_revoked:=false;RETURN NEXT;
END;
$function$;

DO $permissions$
DECLARE v_signature regprocedure;
BEGIN
 FOREACH v_signature IN ARRAY ARRAY[
  to_regprocedure('public.ttl_windows_agent_begin_device_authorization_v1(character,character,character,text,character,text,text,text,text,timestamp with time zone)'),
  to_regprocedure('public.ttl_windows_agent_lookup_device_authorization_v1(integer,integer,character)'),
  to_regprocedure('public.ttl_windows_agent_approve_device_authorization_v1(integer,integer,character)'),
  to_regprocedure('public.ttl_windows_agent_poll_device_authorization_v1(character)'),
  to_regprocedure('public.ttl_windows_agent_record_inventory_v1(character,uuid,uuid,bigint,timestamp with time zone,character,jsonb)')
 ] LOOP
  IF v_signature IS NULL THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_FUNCTION_SIGNATURE_MISMATCH';END IF;
  EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC,ttl_app_runtime',v_signature);
  EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ttl_app_runtime',v_signature);
 END LOOP;
END;
$permissions$;

COMMENT ON TABLE public.ttl_windows_agent_device_authorizations_v2 IS
'Stage 3 device-initiated enrollment. Stores code hashes, token hash and public key only; never raw user/device codes, raw bearer token or private key.';
COMMENT ON TABLE public.ttl_windows_agent_inventory_v2 IS
'Latest privacy-minimized desktop discovery snapshot. No local paths, PIDs, account identifiers, or credentials.';
COMMIT;
