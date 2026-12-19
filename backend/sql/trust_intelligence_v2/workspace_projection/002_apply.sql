-- TTL Trust Intelligence Workspace Projection v1
-- ADDITIVE APPLY ONLY. Run only after 001_preflight_read_only.sql is reviewed.
-- Run on the intended non-production acceptance branch first.
-- Do not run from an application session. No existing canonical records are updated.

BEGIN;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, public;

DO $preflight$
DECLARE
    v_name text;
    v_oid oid;
    v_bad integer;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_DATABASE_CONTEXT_INVALID';
    END IF;

    IF to_regclass('public.workspaces') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_WORKSPACE_FK_PARENT_MISSING';
    END IF;

    FOREACH v_name IN ARRAY ARRAY[
      'ucs_claims',
      'ucs_claim_snapshot_revisions',
      'ucs_claim_snapshots',
      'ucs_ti_history_projections',
      'market_environment_claim_context_snapshots'
    ] LOOP
      SELECT c.oid INTO v_oid
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
       WHERE n.nspname='public' AND c.relname=v_name
         AND c.relkind IN ('r','p');
      IF v_oid IS NULL THEN
        RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_SOURCE_TABLE_MISSING:%', v_name;
      END IF;
      IF NOT (SELECT relrowsecurity FROM pg_catalog.pg_class WHERE oid=v_oid) THEN
        RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_SOURCE_RLS_NOT_ENABLED:%', v_name;
      END IF;
    END LOOP;

    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_API_ROLE_INVALID';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_market_environment_worker' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_MARKET_WORKER_ROLE_INVALID';
    END IF;

    FOREACH v_name IN ARRAY ARRAY[
      'ucs_ti_workspace_intelligence_projections',
      'ucs_ti_workspace_projection_heads',
      'ucs_ti_workspace_projection_refresh_queue'
    ] LOOP
      SELECT c.oid INTO v_oid
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
       WHERE n.nspname='public' AND c.relname=v_name;
      IF v_oid IS NOT NULL THEN
        RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_OBJECT_ALREADY_EXISTS:%', v_name;
      END IF;
    END LOOP;

    -- This batch owns fresh role provisioning. Never adopt an existing role
    -- implicitly, even if its current attributes appear compatible.
    IF EXISTS (
      SELECT 1 FROM pg_catalog.pg_roles
       WHERE rolname IN (
         'ttl_ti_workspace_projection',
         'ttl_ti_workspace_projection_worker_login'
       )
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_ROLE_ALREADY_EXISTS_REQUIRES_REVIEW';
    END IF;
END;
$preflight$;

-- Login is deliberately created without an embedded password. Provision its
-- secret through the deployment secret manager/Neon role management workflow.
CREATE ROLE ttl_ti_workspace_projection NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE ttl_ti_workspace_projection_worker_login LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 2;
GRANT ttl_ti_workspace_projection TO ttl_ti_workspace_projection_worker_login;

CREATE TABLE public.ucs_ti_workspace_intelligence_projections (
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    generation bigint NOT NULL CHECK (generation > 0),
    projection_schema_version smallint NOT NULL CHECK (projection_schema_version > 0),
    payload_zlib bytea NOT NULL,
    payload_sha256 varchar(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}    payload_compressed_bytes integer NOT NULL CHECK (payload_compressed_bytes > 0),
    source_claim_inventory_count integer NOT NULL DEFAULT 0 CHECK (source_claim_inventory_count >= 0),
    source_projection_count integer NOT NULL DEFAULT 0 CHECK (source_projection_count >= 0),
    built_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, generation)
);

CREATE INDEX ix_ucs_ti_workspace_projection_built_at
    ON public.ucs_ti_workspace_intelligence_projections(workspace_id, built_at DESC);

CREATE TABLE public.ucs_ti_workspace_projection_heads (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    generation bigint NOT NULL,
    projection_schema_version smallint NOT NULL CHECK (projection_schema_version > 0),
    payload_sha256 varchar(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    source_claim_inventory_count integer NOT NULL DEFAULT 0 CHECK (source_claim_inventory_count >= 0),
    source_projection_count integer NOT NULL DEFAULT 0 CHECK (source_projection_count >= 0),
    built_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ucs_ti_workspace_projection_head_generation
      FOREIGN KEY (workspace_id, generation)
      REFERENCES public.ucs_ti_workspace_intelligence_projections(workspace_id, generation)
      ON DELETE RESTRICT
);

CREATE TABLE public.ucs_ti_workspace_projection_refresh_queue (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    requested_generation bigint NOT NULL DEFAULT 1 CHECK (requested_generation > 0),
    completed_generation bigint NOT NULL DEFAULT 0 CHECK (completed_generation >= 0 AND completed_generation <= requested_generation),
    status varchar(16) NOT NULL DEFAULT 'PENDING'
      CHECK (status IN ('PENDING','RUNNING','READY','FAILED')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 12),
    lease_token uuid NULL,
    lease_owner varchar(128) NULL,
    lease_expires_at timestamptz NULL,
    last_error_code varchar(96) NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz NULL,
    completed_at timestamptz NULL,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ucs_ti_workspace_projection_queue_lease_state CHECK (
      (status='RUNNING' AND lease_token IS NOT NULL AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
      OR
      (status<>'RUNNING' AND lease_token IS NULL AND lease_owner IS NULL AND lease_expires_at IS NULL)
    )
);

CREATE INDEX ix_ucs_ti_workspace_projection_queue_next
    ON public.ucs_ti_workspace_projection_refresh_queue(status, next_attempt_at, lease_expires_at);

ALTER TABLE public.ucs_ti_workspace_intelligence_projections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_workspace_projection_heads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_workspace_projection_refresh_queue ENABLE ROW LEVEL SECURITY;

-- API reads are restricted to the currently authorized workspace context.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

CREATE POLICY ttl_ti_workspace_projection_api_read_v1
ON public.ucs_ti_workspace_intelligence_projections
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ti_workspace_projection_head_api_read_v1
ON public.ucs_ti_workspace_projection_heads
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ti_workspace_projection_queue_api_read_v1
ON public.ucs_ti_workspace_projection_refresh_queue
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

-- Worker source reads are allowed only under an unexpired, exact queue lease.
GRANT SELECT ON public.ucs_claims,
                public.ucs_claim_snapshot_revisions,
                public.ucs_claim_snapshots,
                public.ucs_ti_history_projections,
                public.market_environment_claim_context_snapshots
TO ttl_ti_workspace_projection;

GRANT USAGE ON SCHEMA public TO ttl_ti_workspace_projection,
                                ttl_ti_workspace_projection_worker_login;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(p_workspace_id integer)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
    SELECT EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_projection_refresh_queue q
       WHERE q.workspace_id = p_workspace_id
         AND q.status = 'RUNNING'
         AND q.lease_expires_at > now()
         AND q.lease_owner = NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
         AND q.lease_token = NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')::uuid
         AND p_workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    )
$function$;

REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer)
TO ttl_ti_workspace_projection;

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claims
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claim_snapshot_revisions
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claim_snapshots
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_ti_history_projections
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.market_environment_claim_context_snapshots
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

-- The refresh queue itself is never writable directly by runtime roles.
REVOKE ALL ON public.ucs_ti_workspace_intelligence_projections,
              public.ucs_ti_workspace_projection_heads,
              public.ucs_ti_workspace_projection_refresh_queue
FROM PUBLIC, ttl_app_runtime, ttl_ti_workspace_projection, ttl_ti_workspace_projection_worker_login;
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(p_workspace_id integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_generation bigint;
BEGIN
    IF p_workspace_id IS NULL OR p_workspace_id <= 0 THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_WORKSPACE_ID_INVALID';
    END IF;
    INSERT INTO public.ucs_ti_workspace_projection_refresh_queue (
      workspace_id, requested_generation, completed_generation, status,
      attempt_count, requested_at, updated_at, next_attempt_at
    )
    VALUES (p_workspace_id, 1, 0, 'PENDING', 0, now(), now(), now())
    ON CONFLICT (workspace_id) DO UPDATE
      SET requested_generation = public.ucs_ti_workspace_projection_refresh_queue.requested_generation + 1,
          status = CASE
            WHEN public.ucs_ti_workspace_projection_refresh_queue.status='RUNNING' THEN 'RUNNING'
            ELSE 'PENDING'
          END,
          attempt_count = 0,
          last_error_code = NULL,
          requested_at = now(),
          next_attempt_at = now(),
          updated_at = now()
    RETURNING requested_generation INTO v_generation;
    RETURN v_generation;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(p_workspace_id integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','ttl_market_environment_worker','neondb_owner') THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_ENQUEUE_NOT_AUTHORIZED';
    END IF;
    RETURN public.ttl_ti_workspace_projection_enqueue_internal_v1(p_workspace_id);
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_workspace_id integer;
BEGIN
    IF TG_OP='DELETE' THEN
      v_workspace_id := OLD.workspace_id;
    ELSE
      v_workspace_id := NEW.workspace_id;
    END IF;
    PERFORM public.ttl_ti_workspace_projection_enqueue_internal_v1(v_workspace_id);
    IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_claim_v1(
    p_worker_id varchar,
    p_lease_seconds integer
)
RETURNS TABLE(workspace_id integer, requested_generation bigint, lease_token uuid, lease_owner varchar, lease_expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_workspace_id integer; v_token uuid;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_worker_id IS NULL OR length(p_worker_id) < 1 OR length(p_worker_id) > 120
       OR p_lease_seconds < 60 OR p_lease_seconds > 1800 THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_CLAIM_NOT_AUTHORIZED';
    END IF;

    SELECT q.workspace_id INTO v_workspace_id
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.attempt_count < 12
       AND (
         (q.status='PENDING' AND q.next_attempt_at <= now())
         OR (q.status='RUNNING' AND q.lease_expires_at <= now())
       )
     ORDER BY q.requested_at, q.workspace_id
     FOR UPDATE SKIP LOCKED
     LIMIT 1;

    IF v_workspace_id IS NULL THEN RETURN; END IF;
    v_token := gen_random_uuid();

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET status='RUNNING',
           attempt_count=q.attempt_count + 1,
           lease_token=v_token,
           lease_owner=p_worker_id,
           lease_expires_at=now() + make_interval(secs => p_lease_seconds),
           started_at=now(),
           updated_at=now()
     WHERE q.workspace_id=v_workspace_id;

    RETURN QUERY
      SELECT q.workspace_id, q.requested_generation, q.lease_token,
             q.lease_owner, q.lease_expires_at
        FROM public.ucs_ti_workspace_projection_refresh_queue q
       WHERE q.workspace_id=v_workspace_id;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_fail_v1(
    p_workspace_id integer,
    p_lease_token uuid,
    p_worker_id varchar,
    p_error_code varchar,
    p_retry_delay_seconds integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_updated integer;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_workspace_id IS NULL OR p_workspace_id <= 0
       OR p_error_code IS NULL OR length(p_error_code) > 96
       OR p_worker_id IS NULL
       OR p_retry_delay_seconds < 15 OR p_retry_delay_seconds > 3600
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR p_worker_id IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '') THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_FAILURE_NOT_AUTHORIZED';
    END IF;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET status = CASE WHEN q.attempt_count >= 12 THEN 'FAILED' ELSE 'PENDING' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           last_error_code=p_error_code,
           next_attempt_at=now() + make_interval(secs => p_retry_delay_seconds),
           updated_at=now()
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=p_worker_id
       AND q.lease_expires_at > now();
    GET DIAGNOSTICS v_updated = ROW_COUNT;
    RETURN v_updated = 1;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_publish_v1(
    p_workspace_id integer,
    p_generation bigint,
    p_lease_token uuid,
    p_payload_zlib bytea,
    p_payload_sha256 varchar,
    p_uncompressed_bytes integer,
    p_market_context_json jsonb,
    p_market_context_sha256 varchar,
    p_compressed_bytes integer,
    p_inventory_count integer,
    p_projection_count integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_queue public.ucs_ti_workspace_projection_refresh_queue%ROWTYPE;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_workspace_id IS NULL OR p_workspace_id <= 0
       OR p_generation IS NULL OR p_generation <= 0
       OR p_payload_zlib IS NULL
       OR p_compressed_bytes IS NULL OR p_compressed_bytes <> octet_length(p_payload_zlib)
       OR p_uncompressed_bytes IS NULL
       OR p_compressed_bytes <= 0 OR p_uncompressed_bytes <= 0
       OR p_compressed_bytes > 16777216 OR p_uncompressed_bytes > 67108864
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, market_context_json, market_context_sha256,
      payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_market_context_json, p_market_context_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=0,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,jsonb,varchar,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,jsonb,varchar,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_inventory_count IS NULL OR p_projection_count IS NULL
       OR p_inventory_count < 0 OR p_projection_count < 0
       OR p_lease_token::text <> NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text <> NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=CASE WHEN q.requested_generation>p_generation THEN q.attempt_count ELSE 0 END,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_lease_token IS NULL
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=0,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_inventory_count IS NULL OR p_projection_count IS NULL
       OR p_inventory_count < 0 OR p_projection_count < 0
       OR p_lease_token::text <> NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text <> NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=CASE WHEN q.requested_generation>p_generation THEN q.attempt_count ELSE 0 END,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;
),
    market_context_json jsonb NOT NULL DEFAULT '{}'::jsonb
      CHECK (jsonb_typeof(market_context_json) = 'object'),
    market_context_sha256 varchar(64) NOT NULL
      CHECK (market_context_sha256 ~ '^[0-9a-f]{64}    payload_compressed_bytes integer NOT NULL CHECK (payload_compressed_bytes > 0),
    source_claim_inventory_count integer NOT NULL DEFAULT 0 CHECK (source_claim_inventory_count >= 0),
    source_projection_count integer NOT NULL DEFAULT 0 CHECK (source_projection_count >= 0),
    built_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, generation)
);

CREATE INDEX ix_ucs_ti_workspace_projection_built_at
    ON public.ucs_ti_workspace_intelligence_projections(workspace_id, built_at DESC);

CREATE TABLE public.ucs_ti_workspace_projection_heads (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    generation bigint NOT NULL,
    projection_schema_version smallint NOT NULL CHECK (projection_schema_version > 0),
    payload_sha256 varchar(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    source_claim_inventory_count integer NOT NULL DEFAULT 0 CHECK (source_claim_inventory_count >= 0),
    source_projection_count integer NOT NULL DEFAULT 0 CHECK (source_projection_count >= 0),
    built_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ucs_ti_workspace_projection_head_generation
      FOREIGN KEY (workspace_id, generation)
      REFERENCES public.ucs_ti_workspace_intelligence_projections(workspace_id, generation)
      ON DELETE RESTRICT
);

CREATE TABLE public.ucs_ti_workspace_projection_refresh_queue (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    requested_generation bigint NOT NULL DEFAULT 1 CHECK (requested_generation > 0),
    completed_generation bigint NOT NULL DEFAULT 0 CHECK (completed_generation >= 0 AND completed_generation <= requested_generation),
    status varchar(16) NOT NULL DEFAULT 'PENDING'
      CHECK (status IN ('PENDING','RUNNING','READY','FAILED')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 12),
    lease_token uuid NULL,
    lease_owner varchar(128) NULL,
    lease_expires_at timestamptz NULL,
    last_error_code varchar(96) NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz NULL,
    completed_at timestamptz NULL,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ucs_ti_workspace_projection_queue_lease_state CHECK (
      (status='RUNNING' AND lease_token IS NOT NULL AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
      OR
      (status<>'RUNNING' AND lease_token IS NULL AND lease_owner IS NULL AND lease_expires_at IS NULL)
    )
);

CREATE INDEX ix_ucs_ti_workspace_projection_queue_next
    ON public.ucs_ti_workspace_projection_refresh_queue(status, next_attempt_at, lease_expires_at);

ALTER TABLE public.ucs_ti_workspace_intelligence_projections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_workspace_projection_heads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_workspace_projection_refresh_queue ENABLE ROW LEVEL SECURITY;

-- API reads are restricted to the currently authorized workspace context.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

CREATE POLICY ttl_ti_workspace_projection_api_read_v1
ON public.ucs_ti_workspace_intelligence_projections
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ti_workspace_projection_head_api_read_v1
ON public.ucs_ti_workspace_projection_heads
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ti_workspace_projection_queue_api_read_v1
ON public.ucs_ti_workspace_projection_refresh_queue
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

-- Worker source reads are allowed only under an unexpired, exact queue lease.
GRANT SELECT ON public.ucs_claims,
                public.ucs_claim_snapshot_revisions,
                public.ucs_claim_snapshots,
                public.ucs_ti_history_projections,
                public.market_environment_claim_context_snapshots
TO ttl_ti_workspace_projection;

GRANT USAGE ON SCHEMA public TO ttl_ti_workspace_projection,
                                ttl_ti_workspace_projection_worker_login;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(p_workspace_id integer)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
    SELECT EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_projection_refresh_queue q
       WHERE q.workspace_id = p_workspace_id
         AND q.status = 'RUNNING'
         AND q.lease_expires_at > now()
         AND q.lease_owner = NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
         AND q.lease_token = NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')::uuid
         AND p_workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    )
$function$;

REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer)
TO ttl_ti_workspace_projection;

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claims
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claim_snapshot_revisions
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claim_snapshots
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_ti_history_projections
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.market_environment_claim_context_snapshots
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

-- The refresh queue itself is never writable directly by runtime roles.
REVOKE ALL ON public.ucs_ti_workspace_intelligence_projections,
              public.ucs_ti_workspace_projection_heads,
              public.ucs_ti_workspace_projection_refresh_queue
FROM PUBLIC, ttl_app_runtime, ttl_ti_workspace_projection, ttl_ti_workspace_projection_worker_login;
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(p_workspace_id integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_generation bigint;
BEGIN
    IF p_workspace_id IS NULL OR p_workspace_id <= 0 THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_WORKSPACE_ID_INVALID';
    END IF;
    INSERT INTO public.ucs_ti_workspace_projection_refresh_queue (
      workspace_id, requested_generation, completed_generation, status,
      attempt_count, requested_at, updated_at, next_attempt_at
    )
    VALUES (p_workspace_id, 1, 0, 'PENDING', 0, now(), now(), now())
    ON CONFLICT (workspace_id) DO UPDATE
      SET requested_generation = public.ucs_ti_workspace_projection_refresh_queue.requested_generation + 1,
          status = CASE
            WHEN public.ucs_ti_workspace_projection_refresh_queue.status='RUNNING' THEN 'RUNNING'
            ELSE 'PENDING'
          END,
          attempt_count = 0,
          last_error_code = NULL,
          requested_at = now(),
          next_attempt_at = now(),
          updated_at = now()
    RETURNING requested_generation INTO v_generation;
    RETURN v_generation;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(p_workspace_id integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','ttl_market_environment_worker','neondb_owner') THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_ENQUEUE_NOT_AUTHORIZED';
    END IF;
    RETURN public.ttl_ti_workspace_projection_enqueue_internal_v1(p_workspace_id);
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_workspace_id integer;
BEGIN
    IF TG_OP='DELETE' THEN
      v_workspace_id := OLD.workspace_id;
    ELSE
      v_workspace_id := NEW.workspace_id;
    END IF;
    PERFORM public.ttl_ti_workspace_projection_enqueue_internal_v1(v_workspace_id);
    IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_claim_v1(
    p_worker_id varchar,
    p_lease_seconds integer
)
RETURNS TABLE(workspace_id integer, requested_generation bigint, lease_token uuid, lease_owner varchar, lease_expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_workspace_id integer; v_token uuid;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_worker_id IS NULL OR length(p_worker_id) < 1 OR length(p_worker_id) > 120
       OR p_lease_seconds < 60 OR p_lease_seconds > 1800 THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_CLAIM_NOT_AUTHORIZED';
    END IF;

    SELECT q.workspace_id INTO v_workspace_id
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.attempt_count < 12
       AND (
         (q.status='PENDING' AND q.next_attempt_at <= now())
         OR (q.status='RUNNING' AND q.lease_expires_at <= now())
       )
     ORDER BY q.requested_at, q.workspace_id
     FOR UPDATE SKIP LOCKED
     LIMIT 1;

    IF v_workspace_id IS NULL THEN RETURN; END IF;
    v_token := gen_random_uuid();

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET status='RUNNING',
           attempt_count=q.attempt_count + 1,
           lease_token=v_token,
           lease_owner=p_worker_id,
           lease_expires_at=now() + make_interval(secs => p_lease_seconds),
           started_at=now(),
           updated_at=now()
     WHERE q.workspace_id=v_workspace_id;

    RETURN QUERY
      SELECT q.workspace_id, q.requested_generation, q.lease_token,
             q.lease_owner, q.lease_expires_at
        FROM public.ucs_ti_workspace_projection_refresh_queue q
       WHERE q.workspace_id=v_workspace_id;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_fail_v1(
    p_workspace_id integer,
    p_lease_token uuid,
    p_worker_id varchar,
    p_error_code varchar,
    p_retry_delay_seconds integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_updated integer;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_workspace_id IS NULL OR p_workspace_id <= 0
       OR p_error_code IS NULL OR length(p_error_code) > 96
       OR p_worker_id IS NULL
       OR p_retry_delay_seconds < 15 OR p_retry_delay_seconds > 3600
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR p_worker_id IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '') THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_FAILURE_NOT_AUTHORIZED';
    END IF;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET status = CASE WHEN q.attempt_count >= 12 THEN 'FAILED' ELSE 'PENDING' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           last_error_code=p_error_code,
           next_attempt_at=now() + make_interval(secs => p_retry_delay_seconds),
           updated_at=now()
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=p_worker_id
       AND q.lease_expires_at > now();
    GET DIAGNOSTICS v_updated = ROW_COUNT;
    RETURN v_updated = 1;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_publish_v1(
    p_workspace_id integer,
    p_generation bigint,
    p_lease_token uuid,
    p_payload_zlib bytea,
    p_payload_sha256 varchar,
    p_uncompressed_bytes integer,
    p_compressed_bytes integer,
    p_inventory_count integer,
    p_projection_count integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_queue public.ucs_ti_workspace_projection_refresh_queue%ROWTYPE;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_workspace_id IS NULL OR p_workspace_id <= 0
       OR p_generation IS NULL OR p_generation <= 0
       OR p_payload_zlib IS NULL
       OR p_compressed_bytes IS NULL OR p_compressed_bytes <> octet_length(p_payload_zlib)
       OR p_uncompressed_bytes IS NULL
       OR p_compressed_bytes <= 0 OR p_uncompressed_bytes <= 0
       OR p_compressed_bytes > 16777216 OR p_uncompressed_bytes > 67108864
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=0,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_inventory_count IS NULL OR p_projection_count IS NULL
       OR p_inventory_count < 0 OR p_projection_count < 0
       OR p_lease_token::text <> NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text <> NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=CASE WHEN q.requested_generation>p_generation THEN q.attempt_count ELSE 0 END,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_lease_token IS NULL
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=0,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_inventory_count IS NULL OR p_projection_count IS NULL
       OR p_inventory_count < 0 OR p_projection_count < 0
       OR p_lease_token::text <> NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text <> NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=CASE WHEN q.requested_generation>p_generation THEN q.attempt_count ELSE 0 END,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;
),
    payload_uncompressed_bytes integer NOT NULL CHECK (payload_uncompressed_bytes > 0),
    payload_compressed_bytes integer NOT NULL CHECK (payload_compressed_bytes > 0),
    source_claim_inventory_count integer NOT NULL DEFAULT 0 CHECK (source_claim_inventory_count >= 0),
    source_projection_count integer NOT NULL DEFAULT 0 CHECK (source_projection_count >= 0),
    built_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, generation)
);

CREATE INDEX ix_ucs_ti_workspace_projection_built_at
    ON public.ucs_ti_workspace_intelligence_projections(workspace_id, built_at DESC);

CREATE TABLE public.ucs_ti_workspace_projection_heads (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    generation bigint NOT NULL,
    projection_schema_version smallint NOT NULL CHECK (projection_schema_version > 0),
    payload_sha256 varchar(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    source_claim_inventory_count integer NOT NULL DEFAULT 0 CHECK (source_claim_inventory_count >= 0),
    source_projection_count integer NOT NULL DEFAULT 0 CHECK (source_projection_count >= 0),
    built_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ucs_ti_workspace_projection_head_generation
      FOREIGN KEY (workspace_id, generation)
      REFERENCES public.ucs_ti_workspace_intelligence_projections(workspace_id, generation)
      ON DELETE RESTRICT
);

CREATE TABLE public.ucs_ti_workspace_projection_refresh_queue (
    workspace_id integer PRIMARY KEY REFERENCES public.workspaces(id) ON DELETE CASCADE,
    requested_generation bigint NOT NULL DEFAULT 1 CHECK (requested_generation > 0),
    completed_generation bigint NOT NULL DEFAULT 0 CHECK (completed_generation >= 0 AND completed_generation <= requested_generation),
    status varchar(16) NOT NULL DEFAULT 'PENDING'
      CHECK (status IN ('PENDING','RUNNING','READY','FAILED')),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 12),
    lease_token uuid NULL,
    lease_owner varchar(128) NULL,
    lease_expires_at timestamptz NULL,
    last_error_code varchar(96) NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz NULL,
    completed_at timestamptz NULL,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ucs_ti_workspace_projection_queue_lease_state CHECK (
      (status='RUNNING' AND lease_token IS NOT NULL AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
      OR
      (status<>'RUNNING' AND lease_token IS NULL AND lease_owner IS NULL AND lease_expires_at IS NULL)
    )
);

CREATE INDEX ix_ucs_ti_workspace_projection_queue_next
    ON public.ucs_ti_workspace_projection_refresh_queue(status, next_attempt_at, lease_expires_at);

ALTER TABLE public.ucs_ti_workspace_intelligence_projections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_workspace_projection_heads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ucs_ti_workspace_projection_refresh_queue ENABLE ROW LEVEL SECURITY;

-- API reads are restricted to the currently authorized workspace context.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

CREATE POLICY ttl_ti_workspace_projection_api_read_v1
ON public.ucs_ti_workspace_intelligence_projections
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ti_workspace_projection_head_api_read_v1
ON public.ucs_ti_workspace_projection_heads
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_ti_workspace_projection_queue_api_read_v1
ON public.ucs_ti_workspace_projection_refresh_queue
FOR SELECT TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

-- Worker source reads are allowed only under an unexpired, exact queue lease.
GRANT SELECT ON public.ucs_claims,
                public.ucs_claim_snapshot_revisions,
                public.ucs_claim_snapshots,
                public.ucs_ti_history_projections,
                public.market_environment_claim_context_snapshots
TO ttl_ti_workspace_projection;

GRANT USAGE ON SCHEMA public TO ttl_ti_workspace_projection,
                                ttl_ti_workspace_projection_worker_login;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(p_workspace_id integer)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
    SELECT EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_projection_refresh_queue q
       WHERE q.workspace_id = p_workspace_id
         AND q.status = 'RUNNING'
         AND q.lease_expires_at > now()
         AND q.lease_owner = NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
         AND q.lease_token = NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')::uuid
         AND p_workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    )
$function$;

REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer)
TO ttl_ti_workspace_projection;

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claims
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claim_snapshot_revisions
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_claim_snapshots
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.ucs_ti_history_projections
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

CREATE POLICY ttl_ti_workspace_projection_worker_source_read_v1
ON public.market_environment_claim_context_snapshots
FOR SELECT TO ttl_ti_workspace_projection
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
       AND public.ttl_ti_workspace_projection_is_active_lease_v1(workspace_id));

-- The refresh queue itself is never writable directly by runtime roles.
REVOKE ALL ON public.ucs_ti_workspace_intelligence_projections,
              public.ucs_ti_workspace_projection_heads,
              public.ucs_ti_workspace_projection_refresh_queue
FROM PUBLIC, ttl_app_runtime, ttl_ti_workspace_projection, ttl_ti_workspace_projection_worker_login;
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(p_workspace_id integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_generation bigint;
BEGIN
    IF p_workspace_id IS NULL OR p_workspace_id <= 0 THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_WORKSPACE_ID_INVALID';
    END IF;
    INSERT INTO public.ucs_ti_workspace_projection_refresh_queue (
      workspace_id, requested_generation, completed_generation, status,
      attempt_count, requested_at, updated_at, next_attempt_at
    )
    VALUES (p_workspace_id, 1, 0, 'PENDING', 0, now(), now(), now())
    ON CONFLICT (workspace_id) DO UPDATE
      SET requested_generation = public.ucs_ti_workspace_projection_refresh_queue.requested_generation + 1,
          status = CASE
            WHEN public.ucs_ti_workspace_projection_refresh_queue.status='RUNNING' THEN 'RUNNING'
            ELSE 'PENDING'
          END,
          attempt_count = 0,
          last_error_code = NULL,
          requested_at = now(),
          next_attempt_at = now(),
          updated_at = now()
    RETURNING requested_generation INTO v_generation;
    RETURN v_generation;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(p_workspace_id integer)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','ttl_market_environment_worker','neondb_owner') THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_ENQUEUE_NOT_AUTHORIZED';
    END IF;
    RETURN public.ttl_ti_workspace_projection_enqueue_internal_v1(p_workspace_id);
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_workspace_id integer;
BEGIN
    IF TG_OP='DELETE' THEN
      v_workspace_id := OLD.workspace_id;
    ELSE
      v_workspace_id := NEW.workspace_id;
    END IF;
    PERFORM public.ttl_ti_workspace_projection_enqueue_internal_v1(v_workspace_id);
    IF TG_OP='DELETE' THEN RETURN OLD; ELSE RETURN NEW; END IF;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_claim_v1(
    p_worker_id varchar,
    p_lease_seconds integer
)
RETURNS TABLE(workspace_id integer, requested_generation bigint, lease_token uuid, lease_owner varchar, lease_expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_workspace_id integer; v_token uuid;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_worker_id IS NULL OR length(p_worker_id) < 1 OR length(p_worker_id) > 120
       OR p_lease_seconds < 60 OR p_lease_seconds > 1800 THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_CLAIM_NOT_AUTHORIZED';
    END IF;

    SELECT q.workspace_id INTO v_workspace_id
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.attempt_count < 12
       AND (
         (q.status='PENDING' AND q.next_attempt_at <= now())
         OR (q.status='RUNNING' AND q.lease_expires_at <= now())
       )
     ORDER BY q.requested_at, q.workspace_id
     FOR UPDATE SKIP LOCKED
     LIMIT 1;

    IF v_workspace_id IS NULL THEN RETURN; END IF;
    v_token := gen_random_uuid();

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET status='RUNNING',
           attempt_count=q.attempt_count + 1,
           lease_token=v_token,
           lease_owner=p_worker_id,
           lease_expires_at=now() + make_interval(secs => p_lease_seconds),
           started_at=now(),
           updated_at=now()
     WHERE q.workspace_id=v_workspace_id;

    RETURN QUERY
      SELECT q.workspace_id, q.requested_generation, q.lease_token,
             q.lease_owner, q.lease_expires_at
        FROM public.ucs_ti_workspace_projection_refresh_queue q
       WHERE q.workspace_id=v_workspace_id;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_fail_v1(
    p_workspace_id integer,
    p_lease_token uuid,
    p_worker_id varchar,
    p_error_code varchar,
    p_retry_delay_seconds integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_updated integer;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_workspace_id IS NULL OR p_workspace_id <= 0
       OR p_error_code IS NULL OR length(p_error_code) > 96
       OR p_worker_id IS NULL
       OR p_retry_delay_seconds < 15 OR p_retry_delay_seconds > 3600
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR p_worker_id IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '') THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_FAILURE_NOT_AUTHORIZED';
    END IF;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET status = CASE WHEN q.attempt_count >= 12 THEN 'FAILED' ELSE 'PENDING' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           last_error_code=p_error_code,
           next_attempt_at=now() + make_interval(secs => p_retry_delay_seconds),
           updated_at=now()
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=p_worker_id
       AND q.lease_expires_at > now();
    GET DIAGNOSTICS v_updated = ROW_COUNT;
    RETURN v_updated = 1;
END
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ti_workspace_projection_publish_v1(
    p_workspace_id integer,
    p_generation bigint,
    p_lease_token uuid,
    p_payload_zlib bytea,
    p_payload_sha256 varchar,
    p_uncompressed_bytes integer,
    p_compressed_bytes integer,
    p_inventory_count integer,
    p_projection_count integer
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $function$
DECLARE v_queue public.ucs_ti_workspace_projection_refresh_queue%ROWTYPE;
BEGIN
    IF session_user <> 'ttl_ti_workspace_projection_worker_login'
       OR p_workspace_id IS NULL OR p_workspace_id <= 0
       OR p_generation IS NULL OR p_generation <= 0
       OR p_payload_zlib IS NULL
       OR p_compressed_bytes IS NULL OR p_compressed_bytes <> octet_length(p_payload_zlib)
       OR p_uncompressed_bytes IS NULL
       OR p_compressed_bytes <= 0 OR p_uncompressed_bytes <= 0
       OR p_compressed_bytes > 16777216 OR p_uncompressed_bytes > 67108864
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=0,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_inventory_count IS NULL OR p_projection_count IS NULL
       OR p_inventory_count < 0 OR p_projection_count < 0
       OR p_lease_token::text <> NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text <> NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=CASE WHEN q.requested_generation>p_generation THEN q.attempt_count ELSE 0 END,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_lease_token IS NULL
       OR p_lease_token::text IS DISTINCT FROM NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=0,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;

       OR p_inventory_count IS NULL OR p_projection_count IS NULL
       OR p_inventory_count < 0 OR p_projection_count < 0
       OR p_lease_token::text <> NULLIF(current_setting('ttl.ti_workspace_projection_lease_token', true), '')
       OR p_workspace_id::text <> NULLIF(current_setting('ttl.workspace_id', true), '')
       OR NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_PUBLISH_NOT_AUTHORIZED';
    END IF;

    SELECT q.* INTO v_queue
      FROM public.ucs_ti_workspace_projection_refresh_queue q
     WHERE q.workspace_id=p_workspace_id
       AND q.status='RUNNING'
       AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '')
       AND q.lease_expires_at > now()
     FOR UPDATE;

    IF NOT FOUND OR v_queue.requested_generation < p_generation THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_LEASE_OR_GENERATION_STALE';
    END IF;

    INSERT INTO public.ucs_ti_workspace_intelligence_projections (
      workspace_id, generation, projection_schema_version, payload_zlib,
      payload_sha256, payload_uncompressed_bytes, payload_compressed_bytes,
      source_claim_inventory_count, source_projection_count, built_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_zlib, p_payload_sha256,
      p_uncompressed_bytes, p_compressed_bytes, p_inventory_count,
      p_projection_count, now()
    )
    ON CONFLICT (workspace_id, generation) DO NOTHING;

    IF EXISTS (
      SELECT 1
        FROM public.ucs_ti_workspace_intelligence_projections p
       WHERE p.workspace_id=p_workspace_id AND p.generation=p_generation
         AND p.payload_sha256 <> p_payload_sha256
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_GENERATION_HASH_CONFLICT';
    END IF;

    INSERT INTO public.ucs_ti_workspace_projection_heads (
      workspace_id, generation, projection_schema_version, payload_sha256,
      source_claim_inventory_count, source_projection_count, built_at, updated_at
    )
    VALUES (
      p_workspace_id, p_generation, 1, p_payload_sha256,
      p_inventory_count, p_projection_count, now(), now()
    )
    ON CONFLICT (workspace_id) DO UPDATE
      SET generation=EXCLUDED.generation,
          projection_schema_version=EXCLUDED.projection_schema_version,
          payload_sha256=EXCLUDED.payload_sha256,
          source_claim_inventory_count=EXCLUDED.source_claim_inventory_count,
          source_projection_count=EXCLUDED.source_projection_count,
          built_at=EXCLUDED.built_at,
          updated_at=now()
      WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation;

    UPDATE public.ucs_ti_workspace_projection_refresh_queue q
       SET completed_generation=GREATEST(q.completed_generation,p_generation),
           status=CASE WHEN q.requested_generation>p_generation THEN 'PENDING' ELSE 'READY' END,
           lease_token=NULL, lease_owner=NULL, lease_expires_at=NULL,
           attempt_count=CASE WHEN q.requested_generation>p_generation THEN q.attempt_count ELSE 0 END,
           last_error_code=NULL, completed_at=now(), next_attempt_at=now(), updated_at=now()
     WHERE q.workspace_id=p_workspace_id AND q.lease_token=p_lease_token
       AND q.lease_owner=NULLIF(current_setting('ttl.ti_workspace_projection_worker_id', true), '');
    RETURN true;
END
$function$;

-- Trigger changes refresh requests inside the same source transaction.
CREATE TRIGGER trg_ttl_ti_workspace_projection_claims
AFTER INSERT OR UPDATE OR DELETE ON public.ucs_claims
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_snapshot_revisions
AFTER INSERT ON public.ucs_claim_snapshot_revisions
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_legacy_snapshots
AFTER INSERT OR UPDATE ON public.ucs_claim_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_history_sidecars
AFTER INSERT ON public.ucs_ti_history_projections
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

CREATE TRIGGER trg_ttl_ti_workspace_projection_market_context
AFTER INSERT ON public.market_environment_claim_context_snapshots
FOR EACH ROW EXECUTE FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1();

-- Runtime roles cannot mutate queue, payload, or head tables directly.
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_internal_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_trigger_enqueue_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
TO ttl_app_runtime, ttl_market_environment_worker;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,integer,integer,integer)
TO ttl_ti_workspace_projection_worker_login;

-- API reads only the published projection contract; it cannot touch the queue
-- except via the RLS-limited freshness metadata read.
GRANT SELECT ON public.ucs_ti_workspace_intelligence_projections,
                public.ucs_ti_workspace_projection_heads,
                public.ucs_ti_workspace_projection_refresh_queue
TO ttl_app_runtime;

COMMIT;
