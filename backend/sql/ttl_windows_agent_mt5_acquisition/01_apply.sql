-- TTL Windows Agent MT5 Native Acquisition — additive command/result contract.
-- Apply only after 00_preflight_read_only.sql passes, using neondb_owner.
-- Agent commands contain opaque installation/account references only.
BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '45s';

DO $guard$
BEGIN
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'MT5 acquisition apply requires neondb_owner';
  END IF;
  IF to_regclass('public.ttl_windows_agents_v2') IS NULL
     OR to_regclass('public.ttl_windows_agent_inventory_v2') IS NULL THEN
    RAISE EXCEPTION 'Windows Agent Stage 3/inventory tables are missing';
  END IF;
  IF to_regclass('public.ttl_windows_agent_commands_v2') IS NOT NULL THEN
    RAISE EXCEPTION 'MT5 Agent command table already exists; refusing overwrite';
  END IF;
END;
$guard$;

CREATE TABLE public.ttl_windows_agent_commands_v2 (
  command_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id integer NOT NULL,
  agent_id uuid NOT NULL,
  provider_connection_id text,
  command_type text NOT NULL,
  command_payload jsonb NOT NULL,
  command_status text NOT NULL DEFAULT 'pending',
  created_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL,
  claimed_at timestamptz,
  completed_at timestamptz,
  attempt_count smallint NOT NULL DEFAULT 0,
  result_payload jsonb,
  result_sha256 char(64),
  error_code text,
  CONSTRAINT fk_ttl_windows_agent_commands_agent
    FOREIGN KEY (workspace_id, agent_id)
    REFERENCES public.ttl_windows_agents_v2(workspace_id, agent_id) ON DELETE CASCADE,
  CONSTRAINT ck_ttl_windows_agent_commands_type
    CHECK (command_type IN ('mt5.verify','mt5.acquire')),
  CONSTRAINT ck_ttl_windows_agent_commands_status
    CHECK (command_status IN ('pending','claimed','completed','failed','expired')),
  CONSTRAINT ck_ttl_windows_agent_commands_expiry
    CHECK (expires_at > created_at AND expires_at <= created_at + interval '10 minutes'),
  CONSTRAINT ck_ttl_windows_agent_commands_attempts
    CHECK (attempt_count BETWEEN 0 AND 3),
  CONSTRAINT ck_ttl_windows_agent_commands_payload
    CHECK (COALESCE(
      jsonb_typeof(command_payload)='object'
      AND command_payload ?& ARRAY['provider_key','installation_id','account_ref','inventory_sha256','environment','evidence_categories','history_days']
      AND command_payload->>'provider_key'='mt5'
      AND command_payload->>'installation_id' ~ '^[0-9a-f]{64}$'
      AND command_payload->>'account_ref' ~ '^[0-9a-f]{64}$'
      AND command_payload->>'inventory_sha256' ~ '^[0-9a-f]{64}$'
      AND command_payload->>'environment' IN ('demo','live')
      AND CASE
        WHEN jsonb_typeof(command_payload->'evidence_categories')='array'
        THEN jsonb_array_length(command_payload->'evidence_categories') BETWEEN 1 AND 15
             AND command_payload->'evidence_categories' <@ '["trades","orders","deals","positions","account","balance","equity","margin","buying_power","broker","server","terminal","symbols","prices","history"]'::jsonb
        ELSE false
      END
      AND CASE
        WHEN jsonb_typeof(command_payload->'history_days')='number'
        THEN (command_payload->>'history_days') ~ '^[0-9]{1,2}$'
             AND (command_payload->>'history_days')::integer BETWEEN 1 AND 90
        ELSE false
      END
      AND pg_column_size(command_payload) <= 16384
      AND NOT (command_payload ?| ARRAY['credentials','password','passwd','token','secret','login','account_id','account_number','terminal_path','executable_path','process_id'])
    ,false)),
  CONSTRAINT ck_ttl_windows_agent_commands_result
    CHECK (result_payload IS NULL OR (jsonb_typeof(result_payload)='object' AND pg_column_size(result_payload) <= 3670016)),
  CONSTRAINT ck_ttl_windows_agent_commands_result_hash
    CHECK (result_sha256 IS NULL OR result_sha256 ~ '^[0-9a-f]{64}$'),
  CONSTRAINT ck_ttl_windows_agent_commands_completion
    CHECK (
      (command_status IN ('pending','claimed','expired') AND completed_at IS NULL)
      OR (command_status IN ('completed','failed') AND completed_at IS NOT NULL AND result_payload IS NOT NULL AND result_sha256 IS NOT NULL)
    )
);

CREATE INDEX ix_ttl_windows_agent_commands_pending
  ON public.ttl_windows_agent_commands_v2(agent_id, created_at)
  WHERE command_status IN ('pending','claimed');
CREATE INDEX ix_ttl_windows_agent_commands_workspace
  ON public.ttl_windows_agent_commands_v2(workspace_id, created_at DESC);
CREATE INDEX ix_ttl_windows_agent_commands_connection
  ON public.ttl_windows_agent_commands_v2(workspace_id, provider_connection_id, created_at DESC)
  WHERE provider_connection_id IS NOT NULL;

ALTER TABLE public.ttl_windows_agent_commands_v2 ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.ttl_windows_agent_commands_v2 FROM PUBLIC, ttl_app_runtime;

CREATE FUNCTION public.ttl_windows_agent_enqueue_command_v1(
  p_workspace_id integer,
  p_agent_id uuid,
  p_provider_connection_id text,
  p_command_type text,
  p_command_payload jsonb,
  p_expires_at timestamptz
) RETURNS TABLE(command_id uuid, command_status text, expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_id uuid; v_now timestamptz := clock_timestamp();
BEGIN
  IF session_user <> 'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime'; END IF;
  IF NULLIF(current_setting('ttl.workspace_id',true),'')::integer IS DISTINCT FROM p_workspace_id
     OR NULLIF(current_setting('ttl.user_id',true),'')::integer IS NULL
     OR NOT EXISTS(SELECT 1 FROM public.workspace_memberships wm WHERE wm.workspace_id=p_workspace_id AND wm.user_id=NULLIF(current_setting('ttl.user_id',true),'')::integer AND wm.membership_status='active') THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent command workspace context mismatch';
  END IF;
  IF p_command_type IS NULL OR p_command_type NOT IN ('mt5.verify','mt5.acquire')
     OR p_expires_at IS NULL OR p_expires_at <= v_now OR p_expires_at > v_now + interval '10 minutes'
     OR (p_provider_connection_id IS NOT NULL AND length(btrim(p_provider_connection_id)) NOT BETWEEN 1 AND 200)
     OR NOT COALESCE(
       jsonb_typeof(p_command_payload) = 'object'
       AND p_command_payload ?& ARRAY['provider_key','installation_id','account_ref','inventory_sha256','environment','evidence_categories','history_days']
       AND p_command_payload->>'provider_key' = 'mt5'
       AND p_command_payload->>'installation_id' ~ '^[0-9a-f]{64}$'
       AND p_command_payload->>'account_ref' ~ '^[0-9a-f]{64}$'
       AND p_command_payload->>'inventory_sha256' ~ '^[0-9a-f]{64}$'
       AND p_command_payload->>'environment' IN ('demo','live')
       AND CASE
         WHEN jsonb_typeof(p_command_payload->'evidence_categories') = 'array'
         THEN jsonb_array_length(p_command_payload->'evidence_categories') BETWEEN 1 AND 15
               AND p_command_payload->'evidence_categories' <@ '["trades","orders","deals","positions","account","balance","equity","margin","buying_power","broker","server","terminal","symbols","prices","history"]'::jsonb
         ELSE false
       END
       AND CASE
         WHEN jsonb_typeof(p_command_payload->'history_days') = 'number'
         THEN (p_command_payload->>'history_days') ~ '^[0-9]{1,2}$'
              AND (p_command_payload->>'history_days')::integer BETWEEN 1 AND 90
         ELSE false
       END
       AND pg_column_size(p_command_payload) <= 16384
       AND NOT (p_command_payload ?| ARRAY['credentials','password','passwd','token','secret','login','account_id','account_number','terminal_path','executable_path','process_id'])
     ,false) THEN
    RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent MT5 command parameters invalid';
  END IF;
  IF p_command_type='mt5.verify' AND p_provider_connection_id IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='MT5 verification command cannot reference a persisted connection';
  END IF;
  IF p_command_type='mt5.acquire' AND p_provider_connection_id IS NULL THEN
    RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='MT5 acquisition command requires a Provider Connection';
  END IF;
  IF NOT EXISTS(SELECT 1 FROM public.ttl_windows_agents_v2 a WHERE a.workspace_id=p_workspace_id AND a.agent_id=p_agent_id AND a.agent_status='active') THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='Approved TTL Windows Agent is unavailable';
  END IF;
  INSERT INTO public.ttl_windows_agent_commands_v2(
    workspace_id,agent_id,provider_connection_id,command_type,command_payload,created_by_user_id,expires_at
  ) VALUES (
    p_workspace_id,p_agent_id,p_provider_connection_id,p_command_type,p_command_payload,
    NULLIF(current_setting('ttl.user_id',true),'')::integer,p_expires_at
  ) RETURNING ttl_windows_agent_commands_v2.command_id INTO v_id;
  command_id:=v_id; command_status:='pending'; expires_at:=p_expires_at; RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_claim_command_v1(
  p_token_hash char(64), p_agent_id uuid
) RETURNS TABLE(command_id uuid,workspace_id integer,provider_connection_id text,command_type text,command_payload jsonb,expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_agent public.ttl_windows_agents_v2%ROWTYPE; v_command public.ttl_windows_agent_commands_v2%ROWTYPE; v_now timestamptz:=clock_timestamp();
BEGIN
  IF session_user <> 'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime'; END IF;
  SELECT * INTO v_agent FROM public.ttl_windows_agents_v2 a WHERE a.agent_id=p_agent_id AND a.token_hash=p_token_hash AND a.agent_status='active' FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent authorization required'; END IF;
  UPDATE public.ttl_windows_agent_commands_v2 c SET command_status='expired'
    WHERE c.agent_id=p_agent_id AND c.command_status IN ('pending','claimed') AND c.expires_at<=v_now;
  SELECT * INTO v_command FROM public.ttl_windows_agent_commands_v2 c
    WHERE c.agent_id=p_agent_id AND c.workspace_id=v_agent.workspace_id AND c.expires_at>v_now
      AND c.attempt_count<3 AND (c.command_status='pending' OR (c.command_status='claimed' AND c.claimed_at<v_now-interval '2 minutes'))
    ORDER BY c.created_at ASC FOR UPDATE SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN; END IF;
  UPDATE public.ttl_windows_agent_commands_v2 c SET command_status='claimed',claimed_at=v_now,attempt_count=c.attempt_count+1
    WHERE c.command_id=v_command.command_id;
  command_id:=v_command.command_id; workspace_id:=v_command.workspace_id; provider_connection_id:=v_command.provider_connection_id;
  command_type:=v_command.command_type; command_payload:=v_command.command_payload; expires_at:=v_command.expires_at; RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_get_claimed_command_v1(
  p_token_hash char(64),p_agent_id uuid,p_command_id uuid
) RETURNS TABLE(command_status text,command_type text,workspace_id integer,provider_connection_id text,command_payload jsonb,expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_agent public.ttl_windows_agents_v2%ROWTYPE;
BEGIN
  IF session_user <> 'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime'; END IF;
  SELECT * INTO v_agent FROM public.ttl_windows_agents_v2 a WHERE a.agent_id=p_agent_id AND a.token_hash=p_token_hash AND a.agent_status='active' FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent authorization required'; END IF;
  RETURN QUERY SELECT c.command_status,c.command_type,c.workspace_id,c.provider_connection_id,c.command_payload,c.expires_at
    FROM public.ttl_windows_agent_commands_v2 c
    WHERE c.command_id=p_command_id AND c.agent_id=p_agent_id AND c.workspace_id=v_agent.workspace_id
      AND c.command_status IN ('claimed','completed','failed');
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_complete_command_v1(
  p_token_hash char(64),p_agent_id uuid,p_command_id uuid,p_success boolean,p_result_payload jsonb,p_result_sha256 char(64),p_error_code text
) RETURNS TABLE(accepted boolean,already_completed boolean,command_type text,workspace_id integer,provider_connection_id text,command_payload jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
DECLARE v_agent public.ttl_windows_agents_v2%ROWTYPE; v_command public.ttl_windows_agent_commands_v2%ROWTYPE; v_now timestamptz:=clock_timestamp();
BEGIN
  IF session_user <> 'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime'; END IF;
  SELECT * INTO v_agent FROM public.ttl_windows_agents_v2 a WHERE a.agent_id=p_agent_id AND a.token_hash=p_token_hash AND a.agent_status='active' FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent authorization required'; END IF;
  SELECT * INTO v_command FROM public.ttl_windows_agent_commands_v2 c WHERE c.command_id=p_command_id AND c.agent_id=p_agent_id AND c.workspace_id=v_agent.workspace_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent command not found'; END IF;
  IF v_command.command_status IN ('completed','failed') THEN
    accepted:=true; already_completed:=true; command_type:=v_command.command_type; workspace_id:=v_command.workspace_id;
    provider_connection_id:=v_command.provider_connection_id; command_payload:=v_command.command_payload; RETURN NEXT; RETURN;
  END IF;
  IF p_success IS NULL OR v_command.command_status<>'claimed' OR v_command.expires_at<=v_now OR p_result_sha256 IS NULL OR p_result_sha256 !~ '^[0-9a-f]{64}$'
     OR jsonb_typeof(p_result_payload)<>'object' OR pg_column_size(p_result_payload)>3670016
     OR p_result_payload->>'success' IS DISTINCT FROM (CASE WHEN p_success THEN 'true' ELSE 'false' END)
     OR p_result_payload->>'account_ref' IS DISTINCT FROM v_command.command_payload->>'account_ref'
     OR p_result_payload->>'operation' IS DISTINCT FROM (CASE WHEN v_command.command_type='mt5.verify' THEN 'verify' ELSE 'acquire' END) THEN
    RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='TTL Windows Agent command result invalid or expired';
  END IF;
  UPDATE public.ttl_windows_agent_commands_v2 c SET
    command_status=CASE WHEN p_success THEN 'completed' ELSE 'failed' END,
    completed_at=v_now,result_payload=p_result_payload,result_sha256=p_result_sha256,
    error_code=CASE WHEN p_success THEN NULL ELSE left(coalesce(p_error_code,'mt5_agent_operation_failed'),96) END
  WHERE c.command_id=p_command_id;
  accepted:=true; already_completed:=false; command_type:=v_command.command_type; workspace_id:=v_command.workspace_id;
  provider_connection_id:=v_command.provider_connection_id; command_payload:=v_command.command_payload; RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_get_command_status_v1(
  p_workspace_id integer,p_user_id integer,p_agent_id uuid,p_command_id uuid
) RETURNS TABLE(command_status text,command_type text,created_at timestamptz,completed_at timestamptz,result_payload jsonb,error_code text,provider_connection_id text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path TO pg_catalog,public
AS $function$
BEGIN
  IF session_user <> 'ttl_app_runtime' THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent function requires ttl_app_runtime'; END IF;
  IF NULLIF(current_setting('ttl.workspace_id',true),'')::integer IS DISTINCT FROM p_workspace_id
     OR NULLIF(current_setting('ttl.user_id',true),'')::integer IS DISTINCT FROM p_user_id
     OR NOT EXISTS(SELECT 1 FROM public.workspace_memberships wm WHERE wm.workspace_id=p_workspace_id AND wm.user_id=p_user_id AND wm.membership_status='active') THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='TTL Windows Agent command workspace context mismatch';
  END IF;
  RETURN QUERY SELECT c.command_status,c.command_type,c.created_at,c.completed_at,c.result_payload,c.error_code,c.provider_connection_id
    FROM public.ttl_windows_agent_commands_v2 c
    WHERE c.workspace_id=p_workspace_id AND c.agent_id=p_agent_id AND c.command_id=p_command_id;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_windows_agent_enqueue_command_v1(integer,uuid,text,text,jsonb,timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_windows_agent_claim_command_v1(char(64),uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_windows_agent_get_claimed_command_v1(char(64),uuid,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_windows_agent_complete_command_v1(char(64),uuid,uuid,boolean,jsonb,char(64),text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_windows_agent_get_command_status_v1(integer,integer,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_windows_agent_enqueue_command_v1(integer,uuid,text,text,jsonb,timestamptz) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_windows_agent_claim_command_v1(char(64),uuid) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_windows_agent_get_claimed_command_v1(char(64),uuid,uuid) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_windows_agent_complete_command_v1(char(64),uuid,uuid,boolean,jsonb,char(64),text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_windows_agent_get_command_status_v1(integer,integer,uuid,uuid) TO ttl_app_runtime;

COMMIT;
