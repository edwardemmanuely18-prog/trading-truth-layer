-- TTL Windows Agent Stage 3 | additive pairing and outbound stream foundation
-- Apply only after preflight succeeds, using the approved Neon DDL role.
BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_WRONG_DDL_ROLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_RUNTIME_ROLE_MISSING';
    END IF;
    IF to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_WORKSPACE_MEMBERSHIPS_MISSING';
    END IF;
    IF to_regclass('public.ttl_windows_agents_v2') IS NOT NULL
       OR to_regclass('public.ttl_windows_agent_pairing_codes_v2') IS NOT NULL
       OR to_regclass('public.ttl_windows_agent_challenges_v2') IS NOT NULL
       OR to_regclass('public.ttl_windows_agent_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_OBJECT_EXISTS_REVIEW_BEFORE_APPLY';
    END IF;
END;
$guard$;

CREATE TABLE public.ttl_windows_agents_v2 (
    agent_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    agent_label text NOT NULL,
    platform text NOT NULL,
    agent_version text NOT NULL,
    public_key_hex char(64) NOT NULL,
    token_prefix text NOT NULL,
    token_hash char(64) NOT NULL,
    agent_status text NOT NULL DEFAULT 'active',
    created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    paired_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_seen_at timestamptz,
    last_sequence bigint NOT NULL DEFAULT 0,
    last_message_id uuid,
    last_message_at timestamptz,
    last_runtime_state text,
    last_provider_count smallint,
    last_installed_provider_count smallint,
    last_running_provider_count smallint,
    last_scan_at timestamptz,
    revoked_at timestamptz,
    revoked_by_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
    revocation_reason text,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_ttl_windows_agents_workspace_agent UNIQUE (workspace_id, agent_id),
    CONSTRAINT uq_ttl_windows_agents_token_hash UNIQUE (token_hash),
    CONSTRAINT ck_ttl_windows_agents_label CHECK (length(btrim(agent_label)) BETWEEN 1 AND 80),
    CONSTRAINT ck_ttl_windows_agents_platform CHECK (platform = 'windows'),
    CONSTRAINT ck_ttl_windows_agents_version CHECK (length(btrim(agent_version)) BETWEEN 1 AND 32),
    CONSTRAINT ck_ttl_windows_agents_public_key CHECK (public_key_hex ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_windows_agents_token_prefix CHECK (length(btrim(token_prefix)) BETWEEN 8 AND 32),
    CONSTRAINT ck_ttl_windows_agents_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_windows_agents_status CHECK (agent_status IN ('active','revoked')),
    CONSTRAINT ck_ttl_windows_agents_sequence CHECK (last_sequence >= 0),
    CONSTRAINT ck_ttl_windows_agents_runtime_state CHECK (last_runtime_state IS NULL OR last_runtime_state IN ('running','degraded')),
    CONSTRAINT ck_ttl_windows_agents_provider_counts CHECK (
        (last_provider_count IS NULL OR last_provider_count BETWEEN 0 AND 10)
        AND (last_installed_provider_count IS NULL OR last_installed_provider_count BETWEEN 0 AND 10)
        AND (last_running_provider_count IS NULL OR last_running_provider_count BETWEEN 0 AND 10)
    ),
    CONSTRAINT ck_ttl_windows_agents_revoked CHECK (
        (agent_status = 'active' AND revoked_at IS NULL AND revoked_by_user_id IS NULL AND revocation_reason IS NULL)
        OR
        (agent_status = 'revoked' AND revoked_at IS NOT NULL AND revoked_by_user_id IS NOT NULL AND revocation_reason IS NOT NULL)
    )
);

CREATE INDEX ix_ttl_windows_agents_workspace_paired
ON public.ttl_windows_agents_v2 (workspace_id, paired_at DESC);

CREATE INDEX ix_ttl_windows_agents_workspace_seen
ON public.ttl_windows_agents_v2 (workspace_id, last_seen_at DESC);

CREATE TABLE public.ttl_windows_agent_pairing_codes_v2 (
    pairing_code_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    code_prefix text NOT NULL,
    code_hash char(64) NOT NULL,
    display_label text NOT NULL,
    created_by_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    redeemed_at timestamptz,
    redeemed_agent_id uuid,
    revoked_at timestamptz,
    CONSTRAINT uq_ttl_windows_agent_pairing_hash UNIQUE (code_hash),
    CONSTRAINT ck_ttl_windows_agent_pairing_hash CHECK (code_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_windows_agent_pairing_prefix CHECK (length(btrim(code_prefix)) BETWEEN 8 AND 16),
    CONSTRAINT ck_ttl_windows_agent_pairing_label CHECK (length(btrim(display_label)) BETWEEN 1 AND 80),
    CONSTRAINT ck_ttl_windows_agent_pairing_expiry CHECK (expires_at > created_at AND expires_at <= created_at + interval '15 minutes'),
    CONSTRAINT ck_ttl_windows_agent_pairing_consumed CHECK (
        (redeemed_at IS NULL AND redeemed_agent_id IS NULL)
        OR
        (redeemed_at IS NOT NULL AND redeemed_agent_id IS NOT NULL)
    ),
    CONSTRAINT fk_ttl_windows_agent_pairing_redeemed_agent
        FOREIGN KEY (workspace_id, redeemed_agent_id)
        REFERENCES public.ttl_windows_agents_v2(workspace_id, agent_id)
        ON DELETE RESTRICT
);

CREATE INDEX ix_ttl_windows_agent_pairing_workspace_created
ON public.ttl_windows_agent_pairing_codes_v2 (workspace_id, created_at DESC);

CREATE TABLE public.ttl_windows_agent_challenges_v2 (
    challenge_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    agent_id uuid NOT NULL,
    nonce_hash char(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CONSTRAINT fk_ttl_windows_agent_challenge_agent
        FOREIGN KEY (workspace_id, agent_id)
        REFERENCES public.ttl_windows_agents_v2(workspace_id, agent_id)
        ON DELETE CASCADE,
    CONSTRAINT ck_ttl_windows_agent_challenge_hash CHECK (nonce_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_windows_agent_challenge_expiry CHECK (expires_at > created_at AND expires_at <= created_at + interval '2 minutes')
);

CREATE INDEX ix_ttl_windows_agent_challenges_agent_expiry
ON public.ttl_windows_agent_challenges_v2 (agent_id, expires_at DESC);

CREATE TABLE public.ttl_windows_agent_events_v2 (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    agent_id uuid,
    pairing_code_id uuid,
    event_type text NOT NULL,
    message_id uuid,
    event_identity text NOT NULL,
    actor_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
    event_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT fk_ttl_windows_agent_event_agent
        FOREIGN KEY (workspace_id, agent_id)
        REFERENCES public.ttl_windows_agents_v2(workspace_id, agent_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_windows_agent_event_pairing
        FOREIGN KEY (pairing_code_id)
        REFERENCES public.ttl_windows_agent_pairing_codes_v2(pairing_code_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_windows_agent_event_type CHECK (
        event_type IN ('pairing_code_created','agent_paired','challenge_issued','stream_authenticated','heartbeat','agent_revoked')
    ),
    CONSTRAINT ck_ttl_windows_agent_event_identity CHECK (length(btrim(event_identity)) BETWEEN 1 AND 200),
    CONSTRAINT ck_ttl_windows_agent_event_metadata CHECK (jsonb_typeof(event_metadata) = 'object')
);

CREATE INDEX ix_ttl_windows_agent_events_workspace_agent_time
ON public.ttl_windows_agent_events_v2 (workspace_id, agent_id, occurred_at DESC);


ALTER TABLE public.ttl_windows_agents_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_windows_agent_pairing_codes_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_windows_agent_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_windows_agent_challenges_v2 ENABLE ROW LEVEL SECURITY;

CREATE POLICY ttl_windows_agents_workspace_read_v2
ON public.ttl_windows_agents_v2
FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_windows_agents_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);

CREATE POLICY ttl_windows_agent_pairing_workspace_read_v2
ON public.ttl_windows_agent_pairing_codes_v2
FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_windows_agent_pairing_codes_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);

CREATE POLICY ttl_windows_agent_events_workspace_read_v2
ON public.ttl_windows_agent_events_v2
FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = ttl_windows_agent_events_v2.workspace_id
          AND wm.user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
          AND wm.membership_status = 'active'
    )
);

REVOKE ALL ON public.ttl_windows_agents_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_windows_agent_pairing_codes_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_windows_agent_challenges_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON public.ttl_windows_agent_events_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT ON public.ttl_windows_agents_v2 TO ttl_app_runtime;
GRANT SELECT ON public.ttl_windows_agent_pairing_codes_v2 TO ttl_app_runtime;
GRANT SELECT ON public.ttl_windows_agent_events_v2 TO ttl_app_runtime;

CREATE FUNCTION public.ttl_windows_agent_create_pairing_code_v1(
    p_workspace_id integer,
    p_code_hash char(64),
    p_code_prefix text,
    p_label text,
    p_expires_at timestamptz
)
RETURNS TABLE(pairing_code_id uuid, expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_user_id integer;
    v_workspace_id integer;
    v_pairing_id uuid;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    v_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    IF v_user_id IS NULL OR v_workspace_id IS DISTINCT FROM p_workspace_id THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent pairing workspace context mismatch';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships wm
        WHERE wm.workspace_id = p_workspace_id
          AND wm.user_id = v_user_id
          AND wm.membership_status = 'active'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent pairing requires active membership';
    END IF;
    IF p_code_hash !~ '^[0-9a-f]{64}$'
       OR length(btrim(p_code_prefix)) NOT BETWEEN 8 AND 16
       OR length(btrim(p_label)) NOT BETWEEN 1 AND 80
       OR p_expires_at <= clock_timestamp()
       OR p_expires_at > clock_timestamp() + interval '15 minutes' THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent pairing code parameters invalid';
    END IF;

    INSERT INTO public.ttl_windows_agent_pairing_codes_v2(
        workspace_id, code_prefix, code_hash, display_label, created_by_user_id, expires_at
    ) VALUES (
        p_workspace_id, p_code_prefix, p_code_hash, p_label, v_user_id, p_expires_at
    )
    RETURNING ttl_windows_agent_pairing_codes_v2.pairing_code_id,
              ttl_windows_agent_pairing_codes_v2.expires_at
    INTO v_pairing_id, expires_at;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, pairing_code_id, event_type, event_identity, actor_user_id, event_metadata
    ) VALUES (
        p_workspace_id, v_pairing_id, 'pairing_code_created',
        'pairing-created:' || v_pairing_id::text, v_user_id,
        jsonb_build_object('code_prefix', p_code_prefix, 'expires_at', p_expires_at)
    );

    pairing_code_id := v_pairing_id;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_redeem_pairing_code_v1(
    p_code_hash char(64),
    p_device_public_key_hex text,
    p_agent_label text,
    p_agent_version text,
    p_platform text,
    p_token_prefix text,
    p_token_hash char(64)
)
RETURNS TABLE(agent_id uuid, workspace_id integer, agent_label text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_pairing public.ttl_windows_agent_pairing_codes_v2%ROWTYPE;
    v_agent_id uuid;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    IF p_code_hash !~ '^[0-9a-f]{64}$'
       OR p_device_public_key_hex !~ '^[0-9a-f]{64}$'
       OR p_token_hash !~ '^[0-9a-f]{64}$'
       OR p_platform <> 'windows'
       OR length(btrim(p_agent_label)) NOT BETWEEN 1 AND 80
       OR length(btrim(p_agent_version)) NOT BETWEEN 1 AND 32
       OR length(btrim(p_token_prefix)) NOT BETWEEN 8 AND 32 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent redeem parameters invalid';
    END IF;

    SELECT c.* INTO v_pairing
    FROM public.ttl_windows_agent_pairing_codes_v2 c
    WHERE c.code_hash = p_code_hash
      AND c.redeemed_at IS NULL
      AND c.revoked_at IS NULL
      AND c.expires_at > clock_timestamp()
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;

    INSERT INTO public.ttl_windows_agents_v2(
        workspace_id, agent_label, platform, agent_version,
        public_key_hex, token_prefix, token_hash, created_by_user_id
    ) VALUES (
        v_pairing.workspace_id, p_agent_label, p_platform, p_agent_version,
        p_device_public_key_hex, p_token_prefix, p_token_hash, v_pairing.created_by_user_id
    )
    RETURNING ttl_windows_agents_v2.agent_id INTO v_agent_id;

    UPDATE public.ttl_windows_agent_pairing_codes_v2
    SET redeemed_at = clock_timestamp(), redeemed_agent_id = v_agent_id
    WHERE pairing_code_id = v_pairing.pairing_code_id;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, pairing_code_id, event_type, event_identity,
        actor_user_id, event_metadata
    ) VALUES (
        v_pairing.workspace_id, v_agent_id, v_pairing.pairing_code_id, 'agent_paired',
        'agent-paired:' || v_agent_id::text, v_pairing.created_by_user_id,
        jsonb_build_object('platform', p_platform, 'agent_version', p_agent_version)
    );

    agent_id := v_agent_id;
    workspace_id := v_pairing.workspace_id;
    agent_label := p_agent_label;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_issue_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(challenge_id uuid, expires_at timestamptz, last_sequence bigint, agent_status text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_workspace_id integer;
    v_challenge_id uuid;
    v_status text;
    v_last_sequence bigint;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    SELECT a.workspace_id, a.agent_status, a.last_sequence
      INTO v_workspace_id, v_status, v_last_sequence
    FROM public.ttl_windows_agents_v2 a
    WHERE a.agent_id = p_agent_id
      AND a.token_hash = p_token_hash;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    agent_status := v_status;
    last_sequence := v_last_sequence;
    IF v_status = 'revoked' THEN
        challenge_id := NULL;
        expires_at := NULL;
        RETURN NEXT;
        RETURN;
    END IF;
    IF p_nonce_hash IS NULL OR p_nonce_hash !~ '^[0-9a-f]{64}        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent nonce hash invalid';
    END IF;

    INSERT INTO public.ttl_windows_agent_challenges_v2(
        workspace_id, agent_id, nonce_hash, expires_at
    ) VALUES (
        v_workspace_id, p_agent_id, p_nonce_hash, clock_timestamp() + interval '60 seconds'
    ) RETURNING ttl_windows_agent_challenges_v2.challenge_id,
                ttl_windows_agent_challenges_v2.expires_at
      INTO v_challenge_id, expires_at;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, event_metadata
    ) VALUES (
        v_workspace_id, p_agent_id, 'challenge_issued',
        'challenge-issued:' || v_challenge_id::text, '{}'::jsonb
    );

    challenge_id := v_challenge_id;
    last_sequence := v_last_sequence;
    agent_status := 'active';
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_get_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(public_key_hex text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    RETURN QUERY
    SELECT a.public_key_hex::text
    FROM public.ttl_windows_agents_v2 a
    JOIN public.ttl_windows_agent_challenges_v2 c
      ON c.workspace_id = a.workspace_id AND c.agent_id = a.agent_id
    WHERE a.agent_id = p_agent_id
      AND a.token_hash = p_token_hash
      AND a.agent_status = 'active'
      AND c.challenge_id = p_challenge_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp();
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_consume_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(consumed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_rows integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    UPDATE public.ttl_windows_agent_challenges_v2 c
    SET consumed_at = clock_timestamp()
    WHERE c.challenge_id = p_challenge_id
      AND c.agent_id = p_agent_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND EXISTS (
          SELECT 1 FROM public.ttl_windows_agents_v2 a
          WHERE a.agent_id = p_agent_id
            AND a.workspace_id = c.workspace_id
            AND a.token_hash = p_token_hash
            AND a.agent_status = 'active'
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    consumed := v_rows = 1;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_record_heartbeat_v1(
    p_token_hash char(64),
    p_message_id uuid,
    p_sequence bigint,
    p_sent_at timestamptz,
    p_runtime_state text,
    p_agent_version text,
    p_provider_count smallint,
    p_installed_provider_count smallint,
    p_running_provider_count smallint,
    p_last_scan_at timestamptz
)
RETURNS TABLE(accepted boolean, agent_revoked boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    IF p_message_id IS NULL
       OR p_sequence < 1
       OR p_sent_at < v_now - interval '5 minutes'
       OR p_sent_at > v_now + interval '2 minutes'
       OR p_runtime_state NOT IN ('running','degraded')
       OR length(btrim(p_agent_version)) NOT BETWEEN 1 AND 32
       OR p_provider_count NOT BETWEEN 0 AND 10
       OR p_installed_provider_count NOT BETWEEN 0 AND 10
       OR p_running_provider_count NOT BETWEEN 0 AND 10 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent heartbeat parameters invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.token_hash = p_token_hash
    FOR UPDATE;
    IF NOT FOUND THEN
        accepted := false;
        agent_revoked := false;
        RETURN NEXT;
        RETURN;
    END IF;
    IF v_agent.agent_status = 'revoked' THEN
        accepted := false;
        agent_revoked := true;
        RETURN NEXT;
        RETURN;
    END IF;
    IF p_message_id IS NULL
       OR p_sequence <= v_agent.last_sequence
       OR p_message_id IS NOT DISTINCT FROM v_agent.last_message_id THEN
        accepted := false;
        agent_revoked := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET last_seen_at = v_now,
        last_sequence = p_sequence,
        last_message_id = p_message_id,
        last_message_at = p_sent_at,
        last_runtime_state = p_runtime_state,
        last_provider_count = p_provider_count,
        last_installed_provider_count = p_installed_provider_count,
        last_running_provider_count = p_running_provider_count,
        last_scan_at = p_last_scan_at,
        agent_version = p_agent_version,
        updated_at = v_now
    WHERE agent_id = v_agent.agent_id
      AND workspace_id = v_agent.workspace_id
      AND agent_status = 'active';

    -- Keep one latest heartbeat on the Agent row. Append an audit snapshot only
    -- when runtime state changes or at most once per 15-minute interval.
    IF v_agent.last_runtime_state IS DISTINCT FROM p_runtime_state
       OR NOT EXISTS (
           SELECT 1
           FROM public.ttl_windows_agent_events_v2 e
           WHERE e.agent_id = v_agent.agent_id
             AND e.event_type = 'heartbeat'
             AND e.occurred_at > v_now - interval '15 minutes'
       ) THEN
        INSERT INTO public.ttl_windows_agent_events_v2(
            workspace_id, agent_id, event_type, message_id, event_identity, event_metadata, occurred_at
        ) VALUES (
            v_agent.workspace_id, v_agent.agent_id, 'heartbeat', p_message_id,
            'heartbeat-snapshot:' || p_sequence::text,
            jsonb_build_object(
                'sequence', p_sequence,
                'runtime_state', p_runtime_state,
                'provider_count', p_provider_count,
                'installed_provider_count', p_installed_provider_count,
                'running_provider_count', p_running_provider_count
            ),
            v_now
        );
    END IF;

    accepted := true;
    agent_revoked := false;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_revoke_v1(
    p_workspace_id integer,
    p_agent_id uuid,
    p_actor_user_id integer,
    p_reason text
)
RETURNS TABLE(changed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_workspace_context integer;
    v_user_context integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    v_workspace_context := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_user_context := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF v_workspace_context IS DISTINCT FROM p_workspace_id
       OR v_user_context IS DISTINCT FROM p_actor_user_id
       OR NOT EXISTS (
          SELECT 1 FROM public.workspace_memberships wm
          WHERE wm.workspace_id = p_workspace_id
            AND wm.user_id = p_actor_user_id
            AND wm.membership_status = 'active'
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent revoke context mismatch';
    END IF;
    IF length(btrim(p_reason)) NOT BETWEEN 10 AND 500 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='Revocation reason invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.workspace_id = p_workspace_id AND a.agent_id = p_agent_id
    FOR UPDATE;
    IF NOT FOUND THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;
    IF v_agent.agent_status = 'revoked' THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET agent_status = 'revoked',
        revoked_at = clock_timestamp(),
        revoked_by_user_id = p_actor_user_id,
        revocation_reason = btrim(p_reason),
        updated_at = clock_timestamp()
    WHERE workspace_id = p_workspace_id AND agent_id = p_agent_id;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, actor_user_id, event_metadata
    ) VALUES (
        p_workspace_id, p_agent_id, 'agent_revoked',
        'agent-revoked:' || p_agent_id::text, p_actor_user_id,
        jsonb_build_object('reason', btrim(p_reason))
    );

    -- Pairing codes that have not yet been redeemed cannot create more devices
    -- after the workspace administrator revokes an agent? Pair codes are scoped
    -- separately and must be explicitly revoked through their own lifecycle.
    changed := true;
    RETURN NEXT;
END;
$function$;

DO $permissions$
DECLARE
    v_signature regprocedure;
BEGIN
    FOREACH v_signature IN ARRAY ARRAY[
        to_regprocedure('public.ttl_windows_agent_create_pairing_code_v1(integer,character,text,text,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_redeem_pairing_code_v1(character,text,text,text,text,text,character)'),
        to_regprocedure('public.ttl_windows_agent_issue_challenge_v1(character,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_get_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_consume_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_record_heartbeat_v1(character,uuid,bigint,timestamp with time zone,text,text,smallint,smallint,smallint,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_revoke_v1(integer,uuid,integer,text)')
    ] LOOP
        IF v_signature IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_FUNCTION_SIGNATURE_MISMATCH';
        END IF;
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC, ttl_app_runtime', v_signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ttl_app_runtime', v_signature);
    END LOOP;
END;
$permissions$;

COMMENT ON TABLE public.ttl_windows_agents_v2 IS
'Stage 3 Windows Agent device identity and latest aggregate heartbeat. Stores only token hash and public signing key, never device private key or raw bearer token.';
COMMENT ON TABLE public.ttl_windows_agent_pairing_codes_v2 IS
'Stage 3 one-time, hashed, short-lived workspace pairing codes. Raw codes are shown once and never persisted.';
COMMENT ON TABLE public.ttl_windows_agent_challenges_v2 IS
'Stage 3 one-use, 60-second nonce challenges used to bind the device bearer token to the registered Ed25519 private key.';
COMMENT ON TABLE public.ttl_windows_agent_events_v2 IS
'Stage 3 append-only lifecycle and aggregate heartbeat audit records. No raw credentials, private keys, nonce values, or trading account data are stored.';

COMMIT;
 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent nonce hash invalid';
    END IF;

    INSERT INTO public.ttl_windows_agent_challenges_v2(
        workspace_id, agent_id, nonce_hash, expires_at
    ) VALUES (
        v_workspace_id, p_agent_id, p_nonce_hash, clock_timestamp() + interval '60 seconds'
    ) RETURNING ttl_windows_agent_challenges_v2.challenge_id,
                ttl_windows_agent_challenges_v2.expires_at
      INTO v_challenge_id, expires_at;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, event_metadata
    ) VALUES (
        v_workspace_id, p_agent_id, 'challenge_issued',
        'challenge-issued:' || v_challenge_id::text, '{}'::jsonb
    );

    challenge_id := v_challenge_id;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_get_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(public_key_hex text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    RETURN QUERY
    SELECT a.public_key_hex::text
    FROM public.ttl_windows_agents_v2 a
    JOIN public.ttl_windows_agent_challenges_v2 c
      ON c.workspace_id = a.workspace_id AND c.agent_id = a.agent_id
    WHERE a.agent_id = p_agent_id
      AND a.token_hash = p_token_hash
      AND a.agent_status = 'active'
      AND c.challenge_id = p_challenge_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp();
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_consume_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(consumed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_rows integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    UPDATE public.ttl_windows_agent_challenges_v2 c
    SET consumed_at = clock_timestamp()
    WHERE c.challenge_id = p_challenge_id
      AND c.agent_id = p_agent_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND EXISTS (
          SELECT 1 FROM public.ttl_windows_agents_v2 a
          WHERE a.agent_id = p_agent_id
            AND a.workspace_id = c.workspace_id
            AND a.token_hash = p_token_hash
            AND a.agent_status = 'active'
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    consumed := v_rows = 1;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_record_heartbeat_v1(
    p_token_hash char(64),
    p_message_id uuid,
    p_sequence bigint,
    p_sent_at timestamptz,
    p_runtime_state text,
    p_agent_version text,
    p_provider_count smallint,
    p_installed_provider_count smallint,
    p_running_provider_count smallint,
    p_last_scan_at timestamptz
)
RETURNS TABLE(accepted boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    IF p_message_id IS NULL
       OR p_sequence < 1
       OR p_sent_at < v_now - interval '5 minutes'
       OR p_sent_at > v_now + interval '2 minutes'
       OR p_runtime_state NOT IN ('running','degraded')
       OR length(btrim(p_agent_version)) NOT BETWEEN 1 AND 32
       OR p_provider_count NOT BETWEEN 0 AND 10
       OR p_installed_provider_count NOT BETWEEN 0 AND 10
       OR p_running_provider_count NOT BETWEEN 0 AND 10 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent heartbeat parameters invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.token_hash = p_token_hash
      AND a.agent_status = 'active'
    FOR UPDATE;
    IF NOT FOUND
       OR p_message_id IS NULL
       OR p_sequence <= v_agent.last_sequence
       OR p_message_id IS NOT DISTINCT FROM v_agent.last_message_id THEN
        accepted := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET last_seen_at = v_now,
        last_sequence = p_sequence,
        last_message_id = p_message_id,
        last_message_at = p_sent_at,
        last_runtime_state = p_runtime_state,
        last_provider_count = p_provider_count,
        last_installed_provider_count = p_installed_provider_count,
        last_running_provider_count = p_running_provider_count,
        last_scan_at = p_last_scan_at,
        agent_version = p_agent_version,
        updated_at = v_now
    WHERE agent_id = v_agent.agent_id
      AND workspace_id = v_agent.workspace_id
      AND agent_status = 'active';

    -- Keep one latest heartbeat on the Agent row. Append an audit snapshot only
    -- when runtime state changes or at most once per 15-minute interval.
    IF v_agent.last_runtime_state IS DISTINCT FROM p_runtime_state
       OR NOT EXISTS (
           SELECT 1
           FROM public.ttl_windows_agent_events_v2 e
           WHERE e.agent_id = v_agent.agent_id
             AND e.event_type = 'heartbeat'
             AND e.occurred_at > v_now - interval '15 minutes'
       ) THEN
        INSERT INTO public.ttl_windows_agent_events_v2(
            workspace_id, agent_id, event_type, message_id, event_identity, event_metadata, occurred_at
        ) VALUES (
            v_agent.workspace_id, v_agent.agent_id, 'heartbeat', p_message_id,
            'heartbeat-snapshot:' || p_sequence::text,
            jsonb_build_object(
                'sequence', p_sequence,
                'runtime_state', p_runtime_state,
                'provider_count', p_provider_count,
                'installed_provider_count', p_installed_provider_count,
                'running_provider_count', p_running_provider_count
            ),
            v_now
        );
    END IF;

    accepted := true;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_revoke_v1(
    p_workspace_id integer,
    p_agent_id uuid,
    p_actor_user_id integer,
    p_reason text
)
RETURNS TABLE(changed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_workspace_context integer;
    v_user_context integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    v_workspace_context := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_user_context := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF v_workspace_context IS DISTINCT FROM p_workspace_id
       OR v_user_context IS DISTINCT FROM p_actor_user_id
       OR NOT EXISTS (
          SELECT 1 FROM public.workspace_memberships wm
          WHERE wm.workspace_id = p_workspace_id
            AND wm.user_id = p_actor_user_id
            AND wm.membership_status = 'active'
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent revoke context mismatch';
    END IF;
    IF length(btrim(p_reason)) NOT BETWEEN 10 AND 500 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='Revocation reason invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.workspace_id = p_workspace_id AND a.agent_id = p_agent_id
    FOR UPDATE;
    IF NOT FOUND THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;
    IF v_agent.agent_status = 'revoked' THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET agent_status = 'revoked',
        revoked_at = clock_timestamp(),
        revoked_by_user_id = p_actor_user_id,
        revocation_reason = btrim(p_reason),
        updated_at = clock_timestamp()
    WHERE workspace_id = p_workspace_id AND agent_id = p_agent_id;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, actor_user_id, event_metadata
    ) VALUES (
        p_workspace_id, p_agent_id, 'agent_revoked',
        'agent-revoked:' || p_agent_id::text, p_actor_user_id,
        jsonb_build_object('reason', btrim(p_reason))
    );

    -- Pairing codes that have not yet been redeemed cannot create more devices
    -- after the workspace administrator revokes an agent? Pair codes are scoped
    -- separately and must be explicitly revoked through their own lifecycle.
    changed := true;
    RETURN NEXT;
END;
$function$;

DO $permissions$
DECLARE
    v_signature regprocedure;
BEGIN
    FOREACH v_signature IN ARRAY ARRAY[
        to_regprocedure('public.ttl_windows_agent_create_pairing_code_v1(integer,character,text,text,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_redeem_pairing_code_v1(character,text,text,text,text,text,character)'),
        to_regprocedure('public.ttl_windows_agent_issue_challenge_v1(character,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_get_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_consume_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_record_heartbeat_v1(character,uuid,bigint,timestamp with time zone,text,text,smallint,smallint,smallint,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_revoke_v1(integer,uuid,integer,text)')
    ] LOOP
        IF v_signature IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_FUNCTION_SIGNATURE_MISMATCH';
        END IF;
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC, ttl_app_runtime', v_signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ttl_app_runtime', v_signature);
    END LOOP;
END;
$permissions$;

COMMENT ON TABLE public.ttl_windows_agents_v2 IS
'Stage 3 Windows Agent device identity and latest aggregate heartbeat. Stores only token hash and public signing key, never device private key or raw bearer token.';
COMMENT ON TABLE public.ttl_windows_agent_pairing_codes_v2 IS
'Stage 3 one-time, hashed, short-lived workspace pairing codes. Raw codes are shown once and never persisted.';
COMMENT ON TABLE public.ttl_windows_agent_challenges_v2 IS
'Stage 3 one-use, 60-second nonce challenges used to bind the device bearer token to the registered Ed25519 private key.';
COMMENT ON TABLE public.ttl_windows_agent_events_v2 IS
'Stage 3 append-only lifecycle and aggregate heartbeat audit records. No raw credentials, private keys, nonce values, or trading account data are stored.';

COMMIT;
 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent nonce hash invalid';
    END IF;

    INSERT INTO public.ttl_windows_agent_challenges_v2(
        workspace_id, agent_id, nonce_hash, expires_at
    ) VALUES (
        v_workspace_id, p_agent_id, p_nonce_hash, clock_timestamp() + interval '60 seconds'
    ) RETURNING ttl_windows_agent_challenges_v2.challenge_id,
                ttl_windows_agent_challenges_v2.expires_at
      INTO v_challenge_id, expires_at;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, event_metadata
    ) VALUES (
        v_workspace_id, p_agent_id, 'challenge_issued',
        'challenge-issued:' || v_challenge_id::text, '{}'::jsonb
    );

    challenge_id := v_challenge_id;
    last_sequence := v_last_sequence;
    agent_status := 'active';
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_get_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(public_key_hex text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    RETURN QUERY
    SELECT a.public_key_hex::text
    FROM public.ttl_windows_agents_v2 a
    JOIN public.ttl_windows_agent_challenges_v2 c
      ON c.workspace_id = a.workspace_id AND c.agent_id = a.agent_id
    WHERE a.agent_id = p_agent_id
      AND a.token_hash = p_token_hash
      AND a.agent_status = 'active'
      AND c.challenge_id = p_challenge_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp();
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_consume_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(consumed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_rows integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    UPDATE public.ttl_windows_agent_challenges_v2 c
    SET consumed_at = clock_timestamp()
    WHERE c.challenge_id = p_challenge_id
      AND c.agent_id = p_agent_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND EXISTS (
          SELECT 1 FROM public.ttl_windows_agents_v2 a
          WHERE a.agent_id = p_agent_id
            AND a.workspace_id = c.workspace_id
            AND a.token_hash = p_token_hash
            AND a.agent_status = 'active'
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    consumed := v_rows = 1;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_record_heartbeat_v1(
    p_token_hash char(64),
    p_message_id uuid,
    p_sequence bigint,
    p_sent_at timestamptz,
    p_runtime_state text,
    p_agent_version text,
    p_provider_count smallint,
    p_installed_provider_count smallint,
    p_running_provider_count smallint,
    p_last_scan_at timestamptz
)
RETURNS TABLE(accepted boolean, agent_revoked boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    IF p_message_id IS NULL
       OR p_sequence < 1
       OR p_sent_at < v_now - interval '5 minutes'
       OR p_sent_at > v_now + interval '2 minutes'
       OR p_runtime_state NOT IN ('running','degraded')
       OR length(btrim(p_agent_version)) NOT BETWEEN 1 AND 32
       OR p_provider_count NOT BETWEEN 0 AND 10
       OR p_installed_provider_count NOT BETWEEN 0 AND 10
       OR p_running_provider_count NOT BETWEEN 0 AND 10 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent heartbeat parameters invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.token_hash = p_token_hash
    FOR UPDATE;
    IF NOT FOUND THEN
        accepted := false;
        agent_revoked := false;
        RETURN NEXT;
        RETURN;
    END IF;
    IF v_agent.agent_status = 'revoked' THEN
        accepted := false;
        agent_revoked := true;
        RETURN NEXT;
        RETURN;
    END IF;
    IF p_message_id IS NULL
       OR p_sequence <= v_agent.last_sequence
       OR p_message_id IS NOT DISTINCT FROM v_agent.last_message_id THEN
        accepted := false;
        agent_revoked := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET last_seen_at = v_now,
        last_sequence = p_sequence,
        last_message_id = p_message_id,
        last_message_at = p_sent_at,
        last_runtime_state = p_runtime_state,
        last_provider_count = p_provider_count,
        last_installed_provider_count = p_installed_provider_count,
        last_running_provider_count = p_running_provider_count,
        last_scan_at = p_last_scan_at,
        agent_version = p_agent_version,
        updated_at = v_now
    WHERE agent_id = v_agent.agent_id
      AND workspace_id = v_agent.workspace_id
      AND agent_status = 'active';

    -- Keep one latest heartbeat on the Agent row. Append an audit snapshot only
    -- when runtime state changes or at most once per 15-minute interval.
    IF v_agent.last_runtime_state IS DISTINCT FROM p_runtime_state
       OR NOT EXISTS (
           SELECT 1
           FROM public.ttl_windows_agent_events_v2 e
           WHERE e.agent_id = v_agent.agent_id
             AND e.event_type = 'heartbeat'
             AND e.occurred_at > v_now - interval '15 minutes'
       ) THEN
        INSERT INTO public.ttl_windows_agent_events_v2(
            workspace_id, agent_id, event_type, message_id, event_identity, event_metadata, occurred_at
        ) VALUES (
            v_agent.workspace_id, v_agent.agent_id, 'heartbeat', p_message_id,
            'heartbeat-snapshot:' || p_sequence::text,
            jsonb_build_object(
                'sequence', p_sequence,
                'runtime_state', p_runtime_state,
                'provider_count', p_provider_count,
                'installed_provider_count', p_installed_provider_count,
                'running_provider_count', p_running_provider_count
            ),
            v_now
        );
    END IF;

    accepted := true;
    agent_revoked := false;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_revoke_v1(
    p_workspace_id integer,
    p_agent_id uuid,
    p_actor_user_id integer,
    p_reason text
)
RETURNS TABLE(changed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_workspace_context integer;
    v_user_context integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    v_workspace_context := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_user_context := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF v_workspace_context IS DISTINCT FROM p_workspace_id
       OR v_user_context IS DISTINCT FROM p_actor_user_id
       OR NOT EXISTS (
          SELECT 1 FROM public.workspace_memberships wm
          WHERE wm.workspace_id = p_workspace_id
            AND wm.user_id = p_actor_user_id
            AND wm.membership_status = 'active'
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent revoke context mismatch';
    END IF;
    IF length(btrim(p_reason)) NOT BETWEEN 10 AND 500 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='Revocation reason invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.workspace_id = p_workspace_id AND a.agent_id = p_agent_id
    FOR UPDATE;
    IF NOT FOUND THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;
    IF v_agent.agent_status = 'revoked' THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET agent_status = 'revoked',
        revoked_at = clock_timestamp(),
        revoked_by_user_id = p_actor_user_id,
        revocation_reason = btrim(p_reason),
        updated_at = clock_timestamp()
    WHERE workspace_id = p_workspace_id AND agent_id = p_agent_id;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, actor_user_id, event_metadata
    ) VALUES (
        p_workspace_id, p_agent_id, 'agent_revoked',
        'agent-revoked:' || p_agent_id::text, p_actor_user_id,
        jsonb_build_object('reason', btrim(p_reason))
    );

    -- Pairing codes that have not yet been redeemed cannot create more devices
    -- after the workspace administrator revokes an agent? Pair codes are scoped
    -- separately and must be explicitly revoked through their own lifecycle.
    changed := true;
    RETURN NEXT;
END;
$function$;

DO $permissions$
DECLARE
    v_signature regprocedure;
BEGIN
    FOREACH v_signature IN ARRAY ARRAY[
        to_regprocedure('public.ttl_windows_agent_create_pairing_code_v1(integer,character,text,text,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_redeem_pairing_code_v1(character,text,text,text,text,text,character)'),
        to_regprocedure('public.ttl_windows_agent_issue_challenge_v1(character,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_get_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_consume_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_record_heartbeat_v1(character,uuid,bigint,timestamp with time zone,text,text,smallint,smallint,smallint,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_revoke_v1(integer,uuid,integer,text)')
    ] LOOP
        IF v_signature IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_FUNCTION_SIGNATURE_MISMATCH';
        END IF;
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC, ttl_app_runtime', v_signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ttl_app_runtime', v_signature);
    END LOOP;
END;
$permissions$;

COMMENT ON TABLE public.ttl_windows_agents_v2 IS
'Stage 3 Windows Agent device identity and latest aggregate heartbeat. Stores only token hash and public signing key, never device private key or raw bearer token.';
COMMENT ON TABLE public.ttl_windows_agent_pairing_codes_v2 IS
'Stage 3 one-time, hashed, short-lived workspace pairing codes. Raw codes are shown once and never persisted.';
COMMENT ON TABLE public.ttl_windows_agent_challenges_v2 IS
'Stage 3 one-use, 60-second nonce challenges used to bind the device bearer token to the registered Ed25519 private key.';
COMMENT ON TABLE public.ttl_windows_agent_events_v2 IS
'Stage 3 append-only lifecycle and aggregate heartbeat audit records. No raw credentials, private keys, nonce values, or trading account data are stored.';

COMMIT;
 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent nonce hash invalid';
    END IF;

    INSERT INTO public.ttl_windows_agent_challenges_v2(
        workspace_id, agent_id, nonce_hash, expires_at
    ) VALUES (
        v_workspace_id, p_agent_id, p_nonce_hash, clock_timestamp() + interval '60 seconds'
    ) RETURNING ttl_windows_agent_challenges_v2.challenge_id,
                ttl_windows_agent_challenges_v2.expires_at
      INTO v_challenge_id, expires_at;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, event_metadata
    ) VALUES (
        v_workspace_id, p_agent_id, 'challenge_issued',
        'challenge-issued:' || v_challenge_id::text, '{}'::jsonb
    );

    challenge_id := v_challenge_id;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_get_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(public_key_hex text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    RETURN QUERY
    SELECT a.public_key_hex::text
    FROM public.ttl_windows_agents_v2 a
    JOIN public.ttl_windows_agent_challenges_v2 c
      ON c.workspace_id = a.workspace_id AND c.agent_id = a.agent_id
    WHERE a.agent_id = p_agent_id
      AND a.token_hash = p_token_hash
      AND a.agent_status = 'active'
      AND c.challenge_id = p_challenge_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp();
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_consume_challenge_v1(
    p_token_hash char(64),
    p_agent_id uuid,
    p_challenge_id uuid,
    p_nonce_hash char(64)
)
RETURNS TABLE(consumed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_rows integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    UPDATE public.ttl_windows_agent_challenges_v2 c
    SET consumed_at = clock_timestamp()
    WHERE c.challenge_id = p_challenge_id
      AND c.agent_id = p_agent_id
      AND c.nonce_hash = p_nonce_hash
      AND c.consumed_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND EXISTS (
          SELECT 1 FROM public.ttl_windows_agents_v2 a
          WHERE a.agent_id = p_agent_id
            AND a.workspace_id = c.workspace_id
            AND a.token_hash = p_token_hash
            AND a.agent_status = 'active'
      );
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    consumed := v_rows = 1;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_record_heartbeat_v1(
    p_token_hash char(64),
    p_message_id uuid,
    p_sequence bigint,
    p_sent_at timestamptz,
    p_runtime_state text,
    p_agent_version text,
    p_provider_count smallint,
    p_installed_provider_count smallint,
    p_running_provider_count smallint,
    p_last_scan_at timestamptz
)
RETURNS TABLE(accepted boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    IF p_message_id IS NULL
       OR p_sequence < 1
       OR p_sent_at < v_now - interval '5 minutes'
       OR p_sent_at > v_now + interval '2 minutes'
       OR p_runtime_state NOT IN ('running','degraded')
       OR length(btrim(p_agent_version)) NOT BETWEEN 1 AND 32
       OR p_provider_count NOT BETWEEN 0 AND 10
       OR p_installed_provider_count NOT BETWEEN 0 AND 10
       OR p_running_provider_count NOT BETWEEN 0 AND 10 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='TTL Windows Agent heartbeat parameters invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.token_hash = p_token_hash
      AND a.agent_status = 'active'
    FOR UPDATE;
    IF NOT FOUND
       OR p_message_id IS NULL
       OR p_sequence <= v_agent.last_sequence
       OR p_message_id IS NOT DISTINCT FROM v_agent.last_message_id THEN
        accepted := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET last_seen_at = v_now,
        last_sequence = p_sequence,
        last_message_id = p_message_id,
        last_message_at = p_sent_at,
        last_runtime_state = p_runtime_state,
        last_provider_count = p_provider_count,
        last_installed_provider_count = p_installed_provider_count,
        last_running_provider_count = p_running_provider_count,
        last_scan_at = p_last_scan_at,
        agent_version = p_agent_version,
        updated_at = v_now
    WHERE agent_id = v_agent.agent_id
      AND workspace_id = v_agent.workspace_id
      AND agent_status = 'active';

    -- Keep one latest heartbeat on the Agent row. Append an audit snapshot only
    -- when runtime state changes or at most once per 15-minute interval.
    IF v_agent.last_runtime_state IS DISTINCT FROM p_runtime_state
       OR NOT EXISTS (
           SELECT 1
           FROM public.ttl_windows_agent_events_v2 e
           WHERE e.agent_id = v_agent.agent_id
             AND e.event_type = 'heartbeat'
             AND e.occurred_at > v_now - interval '15 minutes'
       ) THEN
        INSERT INTO public.ttl_windows_agent_events_v2(
            workspace_id, agent_id, event_type, message_id, event_identity, event_metadata, occurred_at
        ) VALUES (
            v_agent.workspace_id, v_agent.agent_id, 'heartbeat', p_message_id,
            'heartbeat-snapshot:' || p_sequence::text,
            jsonb_build_object(
                'sequence', p_sequence,
                'runtime_state', p_runtime_state,
                'provider_count', p_provider_count,
                'installed_provider_count', p_installed_provider_count,
                'running_provider_count', p_running_provider_count
            ),
            v_now
        );
    END IF;

    accepted := true;
    RETURN NEXT;
END;
$function$;

CREATE FUNCTION public.ttl_windows_agent_revoke_v1(
    p_workspace_id integer,
    p_agent_id uuid,
    p_actor_user_id integer,
    p_reason text
)
RETURNS TABLE(changed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_agent public.ttl_windows_agents_v2%ROWTYPE;
    v_workspace_context integer;
    v_user_context integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent function requires ttl_app_runtime';
    END IF;
    v_workspace_context := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_user_context := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF v_workspace_context IS DISTINCT FROM p_workspace_id
       OR v_user_context IS DISTINCT FROM p_actor_user_id
       OR NOT EXISTS (
          SELECT 1 FROM public.workspace_memberships wm
          WHERE wm.workspace_id = p_workspace_id
            AND wm.user_id = p_actor_user_id
            AND wm.membership_status = 'active'
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='TTL Windows Agent revoke context mismatch';
    END IF;
    IF length(btrim(p_reason)) NOT BETWEEN 10 AND 500 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='Revocation reason invalid';
    END IF;

    SELECT a.* INTO v_agent
    FROM public.ttl_windows_agents_v2 a
    WHERE a.workspace_id = p_workspace_id AND a.agent_id = p_agent_id
    FOR UPDATE;
    IF NOT FOUND THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;
    IF v_agent.agent_status = 'revoked' THEN
        changed := false;
        RETURN NEXT;
        RETURN;
    END IF;

    UPDATE public.ttl_windows_agents_v2
    SET agent_status = 'revoked',
        revoked_at = clock_timestamp(),
        revoked_by_user_id = p_actor_user_id,
        revocation_reason = btrim(p_reason),
        updated_at = clock_timestamp()
    WHERE workspace_id = p_workspace_id AND agent_id = p_agent_id;

    INSERT INTO public.ttl_windows_agent_events_v2(
        workspace_id, agent_id, event_type, event_identity, actor_user_id, event_metadata
    ) VALUES (
        p_workspace_id, p_agent_id, 'agent_revoked',
        'agent-revoked:' || p_agent_id::text, p_actor_user_id,
        jsonb_build_object('reason', btrim(p_reason))
    );

    -- Pairing codes that have not yet been redeemed cannot create more devices
    -- after the workspace administrator revokes an agent? Pair codes are scoped
    -- separately and must be explicitly revoked through their own lifecycle.
    changed := true;
    RETURN NEXT;
END;
$function$;

DO $permissions$
DECLARE
    v_signature regprocedure;
BEGIN
    FOREACH v_signature IN ARRAY ARRAY[
        to_regprocedure('public.ttl_windows_agent_create_pairing_code_v1(integer,character,text,text,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_redeem_pairing_code_v1(character,text,text,text,text,text,character)'),
        to_regprocedure('public.ttl_windows_agent_issue_challenge_v1(character,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_get_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_consume_challenge_v1(character,uuid,uuid,character)'),
        to_regprocedure('public.ttl_windows_agent_record_heartbeat_v1(character,uuid,bigint,timestamp with time zone,text,text,smallint,smallint,smallint,timestamp with time zone)'),
        to_regprocedure('public.ttl_windows_agent_revoke_v1(integer,uuid,integer,text)')
    ] LOOP
        IF v_signature IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_FUNCTION_SIGNATURE_MISMATCH';
        END IF;
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC, ttl_app_runtime', v_signature);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO ttl_app_runtime', v_signature);
    END LOOP;
END;
$permissions$;

COMMENT ON TABLE public.ttl_windows_agents_v2 IS
'Stage 3 Windows Agent device identity and latest aggregate heartbeat. Stores only token hash and public signing key, never device private key or raw bearer token.';
COMMENT ON TABLE public.ttl_windows_agent_pairing_codes_v2 IS
'Stage 3 one-time, hashed, short-lived workspace pairing codes. Raw codes are shown once and never persisted.';
COMMENT ON TABLE public.ttl_windows_agent_challenges_v2 IS
'Stage 3 one-use, 60-second nonce challenges used to bind the device bearer token to the registered Ed25519 private key.';
COMMENT ON TABLE public.ttl_windows_agent_events_v2 IS
'Stage 3 append-only lifecycle and aggregate heartbeat audit records. No raw credentials, private keys, nonce values, or trading account data are stored.';

COMMIT;
