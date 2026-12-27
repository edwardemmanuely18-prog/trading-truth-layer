-- PTL recipient-specific private artifact file access governance.
-- Additive tables/functions only. Existing PTL publications, disclosure grants,
-- artifact flags, private files and AIV2 registrations are not changed.
-- Execute only after the read-only 025 preflight, on the approved acceptance DB.
BEGIN;

DO $guard$
DECLARE
    v_definer_role text := current_user;
BEGIN
    IF current_setting('transaction_read_only') = 'on' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_READ_ONLY_SESSION';
    END IF;
    IF to_regclass('public.ttl_ptl_artifact_access_requests_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_artifact_access_grants_v2') IS NOT NULL
       OR to_regclass('public.ttl_ptl_artifact_access_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_TARGET_EXISTS_INSPECT_FIRST';
    END IF;
    IF to_regclass('public.ttl_ptl_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_entities_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_PARENT_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_RUNTIME_ROLE_MISSING';
    END IF;
    IF v_definer_role = 'ttl_app_runtime'
       OR pg_has_role('ttl_app_runtime', v_definer_role, 'MEMBER') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_DEFINER_ROLE_NOT_ISOLATED';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname=v_definer_role AND (rolsuper OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_DEFINER_ROLE_MUST_NOT_BYPASS_RLS';
    END IF;
END;
$guard$;

CREATE TABLE public.ttl_ptl_artifact_access_requests_v2 (
    request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    artifact_id uuid NOT NULL,
    artifact_version integer NOT NULL CHECK (artifact_version >= 1),
    artifact_type varchar(48) NOT NULL
        CHECK (artifact_type IN ('ALLOCATOR_DUE_DILIGENCE_REPORT','EVIDENCE_BUNDLE')),
    recipient_registration_id uuid NOT NULL,
    requester_user_id integer NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    request_status varchar(24) NOT NULL DEFAULT 'PENDING_APPROVAL'
        CHECK (request_status IN ('PENDING_APPROVAL','APPROVED','REJECTED','CANCELLED')),
    purpose varchar(1000) NOT NULL CHECK (length(btrim(purpose)) BETWEEN 1 AND 1000),
    approver_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
    decision_reason varchar(2000),
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_ptl_file_request_workspace_id_v2 UNIQUE (workspace_id, request_id),
    CONSTRAINT ck_ptl_file_request_independent_approver_v2
        CHECK (approver_user_id IS NULL OR approver_user_id <> requester_user_id),
    CONSTRAINT fk_ptl_file_request_artifact_version_v2
        FOREIGN KEY (workspace_id, artifact_id, artifact_version)
        REFERENCES public.ttl_ptl_artifacts_v2(workspace_id, artifact_id, artifact_version)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ptl_file_request_recipient_registration_v2
        FOREIGN KEY (workspace_id, recipient_registration_id)
        REFERENCES public.ttl_ptl_workspace_recipient_registrations_v2(workspace_id, registration_id)
        ON DELETE RESTRICT
);
CREATE INDEX ix_ptl_file_request_workspace_status_v2
    ON public.ttl_ptl_artifact_access_requests_v2(workspace_id, request_status, created_at);

CREATE TABLE public.ttl_ptl_artifact_access_grants_v2 (
    grant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    request_id uuid NOT NULL,
    token_sha256 varchar(64) NOT NULL UNIQUE CHECK (token_sha256 ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_ptl_file_grant_workspace_id_v2 UNIQUE (workspace_id, grant_id),
    CONSTRAINT uq_ptl_file_grant_request_v2 UNIQUE (workspace_id, request_id),
    CONSTRAINT fk_ptl_file_grant_request_v2
        FOREIGN KEY (workspace_id, request_id)
        REFERENCES public.ttl_ptl_artifact_access_requests_v2(workspace_id, request_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ptl_file_grant_expiry_v2 CHECK (expires_at > created_at AND expires_at <= created_at + interval '15 minutes'),
    CONSTRAINT ck_ptl_file_grant_consumption_time_v2
        CHECK (consumed_at IS NULL OR consumed_at <= expires_at)
);
CREATE INDEX ix_ptl_file_grant_request_v2
    ON public.ttl_ptl_artifact_access_grants_v2(workspace_id, request_id);

CREATE TABLE public.ttl_ptl_artifact_access_events_v2 (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    request_id uuid NOT NULL,
    grant_id uuid,
    event_sequence integer NOT NULL CHECK (event_sequence >= 1),
    event_type varchar(32) NOT NULL
        CHECK (event_type IN ('REQUESTED','APPROVED','REJECTED','CANCELLED','GRANT_ISSUED','GRANT_REVOKED','DOWNLOAD_CONSUMED')),
    actor_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
    event_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    previous_event_sha256 varchar(64),
    event_sha256 varchar(64) NOT NULL CHECK (event_sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_ptl_file_event_sequence_v2
        UNIQUE (workspace_id, request_id, event_sequence),
    CONSTRAINT fk_ptl_file_event_request_v2
        FOREIGN KEY (workspace_id, request_id)
        REFERENCES public.ttl_ptl_artifact_access_requests_v2(workspace_id, request_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ptl_file_event_grant_v2
        FOREIGN KEY (workspace_id, grant_id)
        REFERENCES public.ttl_ptl_artifact_access_grants_v2(workspace_id, grant_id)
        ON DELETE RESTRICT,
    CONSTRAINT ck_ptl_file_event_previous_hash_v2
        CHECK (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE INDEX ix_ptl_file_event_request_v2
    ON public.ttl_ptl_artifact_access_events_v2(workspace_id, request_id, event_sequence);

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_reject_mutation_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    RAISE EXCEPTION 'PTL_FILE_ACCESS_APPEND_ONLY_EVENT';
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_event_immutable_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_artifact_access_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_reject_mutation_v2();

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_event_prepare_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path='pg_catalog','public'
AS $fn$
DECLARE
    v_previous_sequence integer;
    v_previous_hash varchar(64);
    v_document jsonb;
BEGIN
    -- Lock the parent request so every lifecycle append has one ordered writer.
    PERFORM 1 FROM public.ttl_ptl_artifact_access_requests_v2
     WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_EVENT_REQUEST_NOT_FOUND';
    END IF;

    SELECT event_sequence,event_sha256
      INTO v_previous_sequence,v_previous_hash
      FROM public.ttl_ptl_artifact_access_events_v2
     WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
     ORDER BY event_sequence DESC
     LIMIT 1;

    NEW.event_sequence := coalesce(v_previous_sequence,0)+1;
    NEW.previous_event_sha256 := v_previous_hash;
    NEW.created_at := coalesce(NEW.created_at,clock_timestamp());
    v_document := jsonb_build_object(
        'event_id',NEW.event_id,
        'workspace_id',NEW.workspace_id,
        'request_id',NEW.request_id,
        'grant_id',NEW.grant_id,
        'event_sequence',NEW.event_sequence,
        'event_type',NEW.event_type,
        'actor_user_id',NEW.actor_user_id,
        'event_payload',NEW.event_payload,
        'previous_event_sha256',NEW.previous_event_sha256,
        'created_at',NEW.created_at
    );
    NEW.event_sha256 := encode(sha256(convert_to(v_document::text,'UTF8')),'hex');
    RETURN NEW;
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_event_prepare_v2
BEFORE INSERT ON public.ttl_ptl_artifact_access_events_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_event_prepare_v2();

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_guard_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_DELETE_FORBIDDEN';
    END IF;
    IF ROW(NEW.request_id,NEW.workspace_id,NEW.artifact_id,NEW.artifact_version,NEW.artifact_type,
           NEW.recipient_registration_id,NEW.requester_user_id,NEW.purpose,NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.request_id,OLD.workspace_id,OLD.artifact_id,OLD.artifact_version,OLD.artifact_type,
           OLD.recipient_registration_id,OLD.requester_user_id,OLD.purpose,OLD.created_at) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_BINDING_IMMUTABLE';
    END IF;
    IF OLD.request_status <> 'PENDING_APPROVAL'
       OR NEW.request_status NOT IN ('APPROVED','REJECTED','CANCELLED') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_INVALID_TRANSITION';
    END IF;
    IF NEW.request_status IN ('APPROVED','REJECTED') AND
       (NEW.approver_user_id IS NULL OR NEW.approver_user_id=OLD.requester_user_id
        OR NEW.decided_at IS NULL OR length(btrim(coalesce(NEW.decision_reason,'')))=0) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_INDEPENDENT_APPROVAL_REQUIRED';
    END IF;
    RETURN NEW;
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_request_guard_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_artifact_access_requests_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_request_guard_v2();

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF NEW.expires_at <= clock_timestamp()
       OR NEW.expires_at > NEW.created_at + interval '15 minutes' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_EXPIRY_OUT_OF_POLICY';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.ttl_ptl_artifact_access_requests_v2 r
          JOIN public.ttl_ptl_workspace_recipient_registrations_v2 rr
            ON rr.workspace_id=r.workspace_id
           AND rr.registration_id=r.recipient_registration_id
         WHERE r.workspace_id=NEW.workspace_id
           AND r.request_id=NEW.request_id
           AND r.request_status='APPROVED'
           AND r.approver_user_id IS NOT NULL
           AND r.approver_user_id<>r.requester_user_id
           AND rr.lifecycle_state='VERIFIED'
           AND rr.suspended_at IS NULL
           AND rr.revoked_at IS NULL
           AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
           AND rr.verified_by_user_id IS NOT NULL
           AND rr.verified_by_user_id<>rr.created_by_user_id
           AND rr.verified_at IS NOT NULL
           AND rr.evidence_source_type IS NOT NULL
           AND rr.evidence_reference IS NOT NULL
           AND rr.evidence_sha256 ~ '^[0-9a-f]{64}
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_DELETE_FORBIDDEN';
    END IF;
    IF ROW(NEW.grant_id,NEW.workspace_id,NEW.request_id,NEW.token_sha256,NEW.expires_at,NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.grant_id,OLD.workspace_id,OLD.request_id,OLD.token_sha256,OLD.expires_at,OLD.created_at) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_BINDING_IMMUTABLE';
    END IF;
    IF OLD.consumed_at IS NOT NULL OR OLD.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_ALREADY_TERMINAL';
    END IF;
    IF (NEW.consumed_at IS NOT NULL AND OLD.consumed_at IS NULL AND NEW.revoked_at IS NULL)
       OR (NEW.revoked_at IS NOT NULL AND OLD.revoked_at IS NULL AND NEW.consumed_at IS NULL) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_INVALID_TRANSITION';
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_grant_guard_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_artifact_access_grants_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_grant_guard_v2();

ALTER TABLE public.ttl_ptl_artifact_access_requests_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_requests_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_grants_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_grants_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_events_v2 FORCE ROW LEVEL SECURITY;

-- Function-owner RLS grants are evaluated using current_user inside the
-- SECURITY DEFINER routines. A caller-controlled custom GUC is never a bypass.
DO $policies$
DECLARE
    v_definer_role text := current_user;
BEGIN
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_requests_workspace_scope_v2 ON public.ttl_ptl_artifact_access_requests_v2 FOR ALL TO PUBLIC USING (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer) WITH CHECK (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)',
        v_definer_role,v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_grants_workspace_scope_v2 ON public.ttl_ptl_artifact_access_grants_v2 FOR ALL TO PUBLIC USING (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer) WITH CHECK (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)',
        v_definer_role,v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_events_workspace_scope_v2 ON public.ttl_ptl_artifact_access_events_v2 FOR ALL TO PUBLIC USING (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer) WITH CHECK (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)',
        v_definer_role,v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_consumer_registration_read_v2 ON public.ttl_ptl_workspace_recipient_registrations_v2 FOR SELECT TO PUBLIC USING (current_user = %L)',
        v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_consumer_entity_read_v2 ON public.ttl_ptl_recipient_entities_v2 FOR SELECT TO PUBLIC USING (current_user = %L)',
        v_definer_role
    );
END;
$policies$;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_requests_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_grants_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_events_v2 FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON public.ttl_ptl_artifact_access_requests_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON public.ttl_ptl_artifact_access_grants_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_ptl_artifact_access_events_v2 TO ttl_app_runtime;

-- Exact token hash + exact canonical recipient reference hash. This function
-- atomically consumes one grant, validates the live verified registration,
-- and inserts the DOWNLOAD_CONSUMED event through the event hash trigger.
CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(
    p_token_sha256 text,
    p_recipient_reference_sha256 text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_row record;
    v_event_id uuid;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user = 'ttl_app_runtime' THEN
        RETURN NULL;
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_recipient_reference_sha256 IS NULL
       OR p_recipient_reference_sha256 !~ '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;

    -- Establish a single lock order: request, recipient registration, grant.
    -- This coordinates download with independent approval and registry suspension.
    SELECT g.workspace_id,g.request_id,g.grant_id
      INTO v_row
      FROM public.ttl_ptl_artifact_access_grants_v2 g
     WHERE g.token_sha256=p_token_sha256
       AND g.consumed_at IS NULL AND g.revoked_at IS NULL
       AND g.expires_at>statement_timestamp();
    IF NOT FOUND THEN RETURN NULL; END IF;

    PERFORM 1
      FROM public.ttl_ptl_artifact_access_requests_v2 r
     WHERE r.workspace_id=v_row.workspace_id AND r.request_id=v_row.request_id
     FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;

    PERFORM 1
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 rr
      JOIN public.ttl_ptl_recipient_entities_v2 e
        ON e.recipient_entity_id=rr.recipient_entity_id
     WHERE rr.workspace_id=v_row.workspace_id
       AND rr.registration_id=(
           SELECT r.recipient_registration_id
             FROM public.ttl_ptl_artifact_access_requests_v2 r
            WHERE r.workspace_id=v_row.workspace_id AND r.request_id=v_row.request_id
       )
       AND encode(sha256(convert_to(e.recipient_reference,'UTF8')),'hex')=p_recipient_reference_sha256
       AND rr.lifecycle_state='VERIFIED'
       AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
       AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
       AND rr.verified_by_user_id IS NOT NULL
       AND rr.verified_by_user_id<>rr.created_by_user_id
       AND rr.verified_at IS NOT NULL
       AND rr.evidence_source_type IS NOT NULL
       AND rr.evidence_reference IS NOT NULL
       AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
     FOR UPDATE OF rr;
    IF NOT FOUND THEN RETURN NULL; END IF;

    UPDATE public.ttl_ptl_artifact_access_grants_v2 g
       SET consumed_at=statement_timestamp()
     WHERE g.workspace_id=v_row.workspace_id
       AND g.request_id=v_row.request_id
       AND g.grant_id=v_row.grant_id
       AND g.token_sha256=p_token_sha256
       AND g.consumed_at IS NULL AND g.revoked_at IS NULL
       AND g.expires_at>statement_timestamp()
     RETURNING g.workspace_id,g.request_id,g.grant_id
          INTO v_row;
    IF NOT FOUND THEN RETURN NULL; END IF;

    SELECT r.artifact_id,r.artifact_version,r.artifact_type,
           r.recipient_registration_id,r.approver_user_id
      INTO v_row.artifact_id,v_row.artifact_version,v_row.artifact_type,
           v_row.recipient_registration_id,v_row.approver_user_id
      FROM public.ttl_ptl_artifact_access_requests_v2 r
     WHERE r.workspace_id=v_row.workspace_id AND r.request_id=v_row.request_id
       AND r.request_status='APPROVED'
       AND r.approver_user_id IS NOT NULL
       AND r.approver_user_id<>r.requester_user_id;
    IF NOT FOUND THEN RETURN NULL; END IF;

    v_event_id := gen_random_uuid();
    INSERT INTO public.ttl_ptl_artifact_access_events_v2 (
        event_id,workspace_id,request_id,grant_id,event_sequence,event_type,
        actor_user_id,event_payload,previous_event_sha256,event_sha256
    ) VALUES (
        v_event_id,v_row.workspace_id,v_row.request_id,v_row.grant_id,1,
        'DOWNLOAD_CONSUMED',NULL,'{}'::jsonb,NULL,repeat('0',64)
    );

    RETURN jsonb_build_object(
        'workspace_id',v_row.workspace_id,
        'request_id',v_row.request_id,
        'grant_id',v_row.grant_id,
        'artifact_id',v_row.artifact_id,
        'artifact_version',v_row.artifact_version,
        'artifact_type',v_row.artifact_type,
        'recipient_registration_id',v_row.recipient_registration_id,
        'approver_user_id',v_row.approver_user_id
    );
END;
$function$;
REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) TO ttl_app_runtime;

REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_file_access_event_prepare_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_file_access_event_prepare_v2() TO ttl_app_runtime;

COMMIT;

    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_REQUIRES_APPROVED_REQUEST_AND_VERIFIED_RECIPIENT';
    END IF;
    RETURN NEW;
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_grant_insert_guard_v2
BEFORE INSERT ON public.ttl_ptl_artifact_access_grants_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2();

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_guard_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_DELETE_FORBIDDEN';
    END IF;
    IF ROW(NEW.grant_id,NEW.workspace_id,NEW.request_id,NEW.token_sha256,NEW.expires_at,NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.grant_id,OLD.workspace_id,OLD.request_id,OLD.token_sha256,OLD.expires_at,OLD.created_at) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_BINDING_IMMUTABLE';
    END IF;
    IF OLD.consumed_at IS NOT NULL OR OLD.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_ALREADY_TERMINAL';
    END IF;
    IF (NEW.consumed_at IS NOT NULL AND OLD.consumed_at IS NULL AND NEW.revoked_at IS NULL)
       OR (NEW.revoked_at IS NOT NULL AND OLD.revoked_at IS NULL AND NEW.consumed_at IS NULL) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_INVALID_TRANSITION';
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_grant_guard_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_artifact_access_grants_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_grant_guard_v2();

ALTER TABLE public.ttl_ptl_artifact_access_requests_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_requests_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_grants_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_grants_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_artifact_access_events_v2 FORCE ROW LEVEL SECURITY;

-- Function-owner RLS grants are evaluated using current_user inside the
-- SECURITY DEFINER routines. A caller-controlled custom GUC is never a bypass.
DO $policies$
DECLARE
    v_definer_role text := current_user;
BEGIN
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_requests_workspace_scope_v2 ON public.ttl_ptl_artifact_access_requests_v2 FOR ALL TO PUBLIC USING (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer) WITH CHECK (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)',
        v_definer_role,v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_grants_workspace_scope_v2 ON public.ttl_ptl_artifact_access_grants_v2 FOR ALL TO PUBLIC USING (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer) WITH CHECK (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)',
        v_definer_role,v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_events_workspace_scope_v2 ON public.ttl_ptl_artifact_access_events_v2 FOR ALL TO PUBLIC USING (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer) WITH CHECK (current_user = %L OR workspace_id = NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)',
        v_definer_role,v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_consumer_registration_read_v2 ON public.ttl_ptl_workspace_recipient_registrations_v2 FOR SELECT TO PUBLIC USING (current_user = %L)',
        v_definer_role
    );
    EXECUTE format(
        'CREATE POLICY ttl_ptl_file_consumer_entity_read_v2 ON public.ttl_ptl_recipient_entities_v2 FOR SELECT TO PUBLIC USING (current_user = %L)',
        v_definer_role
    );
END;
$policies$;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_requests_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_grants_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_events_v2 FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON public.ttl_ptl_artifact_access_requests_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON public.ttl_ptl_artifact_access_grants_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_ptl_artifact_access_events_v2 TO ttl_app_runtime;

-- Exact token hash + exact canonical recipient reference hash. This function
-- atomically consumes one grant, validates the live verified registration,
-- and inserts the DOWNLOAD_CONSUMED event through the event hash trigger.
CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(
    p_token_sha256 text,
    p_recipient_reference_sha256 text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_row record;
    v_event_id uuid;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user = 'ttl_app_runtime' THEN
        RETURN NULL;
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_recipient_reference_sha256 IS NULL
       OR p_recipient_reference_sha256 !~ '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;

    UPDATE public.ttl_ptl_artifact_access_grants_v2 g
       SET consumed_at=statement_timestamp()
      FROM public.ttl_ptl_artifact_access_requests_v2 r,
           public.ttl_ptl_workspace_recipient_registrations_v2 rr,
           public.ttl_ptl_recipient_entities_v2 e
     WHERE g.request_id=r.request_id AND g.workspace_id=r.workspace_id
       AND rr.registration_id=r.recipient_registration_id AND rr.workspace_id=r.workspace_id
       AND e.recipient_entity_id=rr.recipient_entity_id
       AND encode(sha256(convert_to(e.recipient_reference,'UTF8')),'hex')=p_recipient_reference_sha256
       AND g.token_sha256=p_token_sha256
       AND g.consumed_at IS NULL AND g.revoked_at IS NULL
       AND g.expires_at>statement_timestamp()
       AND r.request_status='APPROVED'
       AND r.approver_user_id IS NOT NULL AND r.approver_user_id<>r.requester_user_id
       AND rr.lifecycle_state='VERIFIED' AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
       AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
       AND rr.verified_by_user_id IS NOT NULL
       AND rr.verified_by_user_id<>rr.created_by_user_id
       AND rr.verified_at IS NOT NULL
       AND rr.evidence_source_type IS NOT NULL
       AND rr.evidence_reference IS NOT NULL
       AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
     RETURNING g.workspace_id,g.request_id,g.grant_id,
               r.artifact_id,r.artifact_version,r.artifact_type,
               r.recipient_registration_id,r.approver_user_id
          INTO v_row;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    v_event_id := gen_random_uuid();
    INSERT INTO public.ttl_ptl_artifact_access_events_v2 (
        event_id,workspace_id,request_id,grant_id,event_sequence,event_type,
        actor_user_id,event_payload,previous_event_sha256,event_sha256
    ) VALUES (
        v_event_id,v_row.workspace_id,v_row.request_id,v_row.grant_id,1,
        'DOWNLOAD_CONSUMED',NULL,'{}'::jsonb,NULL,repeat('0',64)
    );

    RETURN jsonb_build_object(
        'workspace_id',v_row.workspace_id,
        'request_id',v_row.request_id,
        'grant_id',v_row.grant_id,
        'artifact_id',v_row.artifact_id,
        'artifact_version',v_row.artifact_version,
        'artifact_type',v_row.artifact_type,
        'recipient_registration_id',v_row.recipient_registration_id,
        'approver_user_id',v_row.approver_user_id
    );
END;
$function$;
REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) TO ttl_app_runtime;

REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_file_access_event_prepare_v2() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_file_access_event_prepare_v2() TO ttl_app_runtime;

COMMIT;
