BEGIN;

DO $wlc01_preflight$
DECLARE
    v_runtime_oid oid;
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_runtime_login boolean;
    v_memberships integer;
    v_workspace_id_type text;
    v_users_id_type text;
    v_workspace_owner text;
    v_workspace_count bigint;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'WLC01 requires database neondb; found %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'WLC01 must be applied by neondb_owner; found %', current_user;
    END IF;
    SELECT data_type INTO v_workspace_id_type FROM information_schema.columns
      WHERE table_schema='public' AND table_name='workspaces' AND column_name='id';
    SELECT data_type INTO v_users_id_type FROM information_schema.columns
      WHERE table_schema='public' AND table_name='users' AND column_name='id';
    IF v_workspace_id_type <> 'integer' OR v_users_id_type <> 'integer' THEN
        RAISE EXCEPTION 'WLC01 expects integer workspaces.id and users.id; found %, %', v_workspace_id_type, v_users_id_type;
    END IF;
    SELECT pg_get_userbyid(c.relowner) INTO v_workspace_owner
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relname='workspaces' AND c.relkind='r';
    IF v_workspace_owner IS DISTINCT FROM current_user THEN
        RAISE EXCEPTION 'WLC01 requires workspaces table ownership by neondb_owner; owner is %', v_workspace_owner;
    END IF;
    SELECT count(*) INTO v_workspace_count FROM public.workspaces;
    IF v_workspace_count < 1 THEN
        RAISE EXCEPTION 'WLC01 baseline stopped: no workspaces exist';
    END IF;
    SELECT oid, rolsuper, rolbypassrls, rolcanlogin INTO v_runtime_oid, v_runtime_super, v_runtime_bypass, v_runtime_login
      FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF v_runtime_oid IS NULL THEN RAISE EXCEPTION 'ttl_app_runtime role does not exist'; END IF;
    IF v_runtime_super OR v_runtime_bypass OR NOT v_runtime_login THEN
        RAISE EXCEPTION 'ttl_app_runtime role attributes are not acceptable';
    END IF;
    SELECT count(*) INTO v_memberships FROM pg_auth_members WHERE member=v_runtime_oid;
    IF v_memberships <> 0 THEN RAISE EXCEPTION 'ttl_app_runtime has unexpected role memberships'; END IF;
    IF NOT has_schema_privilege('ttl_app_runtime','public','USAGE')
       OR has_schema_privilege('ttl_app_runtime','public','CREATE') THEN
        RAISE EXCEPTION 'ttl_app_runtime public schema privileges are not acceptable';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.workspaces','DELETE') THEN
        RAISE EXCEPTION 'ttl_app_runtime must not have workspace DELETE privilege';
    END IF;
    IF to_regprocedure('gen_random_uuid()') IS NULL AND to_regprocedure('public.gen_random_uuid()') IS NULL THEN
        RAISE EXCEPTION 'gen_random_uuid() is unavailable';
    END IF;
    IF to_regclass('public.ttl_workspace_lifecycle_states_v2') IS NOT NULL
       OR to_regclass('public.ttl_workspace_lifecycle_events_v2') IS NOT NULL
       OR to_regprocedure('public.ttl_workspace_lifecycle_initialize_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_workspace_lifecycle_event_immutable_v2()') IS NOT NULL
       OR EXISTS (
          SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
          JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname='public' AND c.relname='workspaces'
            AND t.tgname='trg_ttl_workspace_lifecycle_initialize_v2' AND NOT t.tgisinternal
       ) THEN
        RAISE EXCEPTION 'WLC01 target objects already exist; stop for explicit reconciliation';
    END IF;
END;
$wlc01_preflight$;

CREATE TABLE public.ttl_workspace_lifecycle_states_v2 (
    workspace_id integer PRIMARY KEY
        REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    operational_state varchar(24) NOT NULL DEFAULT 'ACTIVE',
    state_version integer NOT NULL DEFAULT 1,
    last_reason_code varchar(64) NOT NULL,
    last_reason_text text NOT NULL,
    last_actor_user_id integer NULL
        REFERENCES public.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ttl_workspace_lifecycle_state_v2
        CHECK (operational_state IN ('ACTIVE','SUSPENDED','QUARANTINED','DECOMMISSIONED')),
    CONSTRAINT ck_ttl_workspace_lifecycle_state_version_v2 CHECK (state_version >= 1),
    CONSTRAINT ck_ttl_workspace_lifecycle_reason_code_v2 CHECK (length(btrim(last_reason_code)) > 0),
    CONSTRAINT ck_ttl_workspace_lifecycle_reason_text_v2 CHECK (length(btrim(last_reason_text)) > 0)
);

CREATE TABLE public.ttl_workspace_lifecycle_events_v2 (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL
        REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    state_version integer NOT NULL,
    event_type varchar(64) NOT NULL,
    from_state varchar(24) NULL,
    to_state varchar(24) NOT NULL,
    actor_kind varchar(24) NOT NULL,
    actor_user_id integer NULL
        REFERENCES public.users(id) ON DELETE RESTRICT,
    reason_code varchar(64) NOT NULL,
    reason_text text NOT NULL,
    metadata_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_ttl_workspace_lifecycle_event_state_version_v2 UNIQUE(workspace_id,state_version),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_version_v2 CHECK (state_version >= 1),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_type_v2 CHECK (event_type IN ('WORKSPACE_BASELINED','WORKSPACE_CREATED','STATE_TRANSITIONED')),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_from_state_v2 CHECK (from_state IS NULL OR from_state IN ('ACTIVE','SUSPENDED','QUARANTINED','DECOMMISSIONED')),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_to_state_v2 CHECK (to_state IN ('ACTIVE','SUSPENDED','QUARANTINED','DECOMMISSIONED')),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_actor_kind_v2 CHECK (actor_kind IN ('USER','SYSTEM','SECURITY_SERVICE','PLATFORM_OPERATOR')),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_reason_code_v2 CHECK (length(btrim(reason_code)) > 0),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_reason_text_v2 CHECK (length(btrim(reason_text)) > 0),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_metadata_object_v2 CHECK (jsonb_typeof(metadata_json) = 'object'),
    CONSTRAINT ck_ttl_workspace_lifecycle_event_actor_v2 CHECK (
        (actor_kind = 'SYSTEM' AND actor_user_id IS NULL)
        OR (actor_kind IN ('USER','SECURITY_SERVICE','PLATFORM_OPERATOR') AND actor_user_id IS NOT NULL)
    )
);

CREATE INDEX ix_ttl_workspace_lifecycle_events_workspace_created_v2
    ON public.ttl_workspace_lifecycle_events_v2 (workspace_id, created_at DESC, state_version DESC);

COMMENT ON TABLE public.ttl_workspace_lifecycle_states_v2 IS
    'Canonical workspace operational lifecycle state. Batch 1 is read-only for ttl_app_runtime; transitions are introduced in WLC Batch 2.';
COMMENT ON TABLE public.ttl_workspace_lifecycle_events_v2 IS
    'Append-only workspace lifecycle event ledger. Records initial baseline/provisioning and future authorized transitions.';

CREATE OR REPLACE FUNCTION public.ttl_workspace_lifecycle_event_immutable_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    RAISE EXCEPTION 'workspace lifecycle event ledger is append-only'
        USING ERRCODE = '55000';
END;
$function$;

CREATE TRIGGER trg_ttl_workspace_lifecycle_events_no_update_delete_v2
    BEFORE UPDATE OR DELETE ON public.ttl_workspace_lifecycle_events_v2
    FOR EACH ROW EXECUTE FUNCTION public.ttl_workspace_lifecycle_event_immutable_v2();

CREATE TRIGGER trg_ttl_workspace_lifecycle_events_no_truncate_v2
    BEFORE TRUNCATE ON public.ttl_workspace_lifecycle_events_v2
    FOR EACH STATEMENT EXECUTE FUNCTION public.ttl_workspace_lifecycle_event_immutable_v2();

CREATE OR REPLACE FUNCTION public.ttl_workspace_lifecycle_initialize_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_actor_user_id integer;
    v_actor_kind varchar(24);
BEGIN
    v_actor_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    v_actor_kind := CASE WHEN v_actor_user_id IS NULL THEN 'SYSTEM' ELSE 'USER' END;

    INSERT INTO public.ttl_workspace_lifecycle_states_v2 (
        workspace_id, operational_state, state_version,
        last_reason_code, last_reason_text, last_actor_user_id,
        created_at, updated_at
    ) VALUES (
        NEW.id, 'ACTIVE', 1,
        'WORKSPACE_PROVISIONED',
        'Workspace lifecycle state initialized to ACTIVE during controlled workspace provisioning.',
        v_actor_user_id, now(), now()
    );

    INSERT INTO public.ttl_workspace_lifecycle_events_v2 (
        workspace_id, state_version, event_type, from_state, to_state,
        actor_kind, actor_user_id, reason_code, reason_text, metadata_json
    ) VALUES (
        NEW.id, 1, 'WORKSPACE_CREATED', NULL, 'ACTIVE',
        v_actor_kind, v_actor_user_id,
        'WORKSPACE_PROVISIONED',
        'Workspace lifecycle state initialized to ACTIVE during controlled workspace provisioning.',
        jsonb_build_object('initialization_source','workspaces_after_insert_trigger')
    );
    RETURN NEW;
END;
$function$;

ALTER FUNCTION public.ttl_workspace_lifecycle_initialize_v2() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_workspace_lifecycle_initialize_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_workspace_lifecycle_event_immutable_v2() FROM PUBLIC;

CREATE TRIGGER trg_ttl_workspace_lifecycle_initialize_v2
    AFTER INSERT ON public.workspaces
    FOR EACH ROW EXECUTE FUNCTION public.ttl_workspace_lifecycle_initialize_v2();

-- Existing workspaces receive a non-disruptive ACTIVE baseline. These are
-- system baseline events, not claims that a human performed a state transition.
INSERT INTO public.ttl_workspace_lifecycle_states_v2 (
    workspace_id, operational_state, state_version,
    last_reason_code, last_reason_text, last_actor_user_id,
    created_at, updated_at
)
SELECT w.id, 'ACTIVE', 1,
       'BASELINE_INITIALIZATION',
       'Initial lifecycle baseline established for an existing workspace; no operational status or membership was changed.',
       NULL, now(), now()
FROM public.workspaces w;

INSERT INTO public.ttl_workspace_lifecycle_events_v2 (
    workspace_id, state_version, event_type, from_state, to_state,
    actor_kind, actor_user_id, reason_code, reason_text, metadata_json
)
SELECT s.workspace_id, s.state_version, 'WORKSPACE_BASELINED', NULL, 'ACTIVE',
       'SYSTEM', NULL,
       'BASELINE_INITIALIZATION',
       'Initial lifecycle baseline established for an existing workspace; no operational status or membership was changed.',
       jsonb_build_object('initialization_source','wlc01_batch1_database_baseline')
FROM public.ttl_workspace_lifecycle_states_v2 s;

ALTER TABLE public.ttl_workspace_lifecycle_states_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_workspace_lifecycle_events_v2 ENABLE ROW LEVEL SECURITY;

CREATE POLICY ttl_workspace_lifecycle_state_workspace_select_v2
    ON public.ttl_workspace_lifecycle_states_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY ttl_workspace_lifecycle_events_workspace_select_v2
    ON public.ttl_workspace_lifecycle_events_v2
    FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

REVOKE ALL ON TABLE public.ttl_workspace_lifecycle_states_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON TABLE public.ttl_workspace_lifecycle_events_v2 FROM PUBLIC, ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_states_v2 TO ttl_app_runtime;
GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_events_v2 TO ttl_app_runtime;

COMMIT;
