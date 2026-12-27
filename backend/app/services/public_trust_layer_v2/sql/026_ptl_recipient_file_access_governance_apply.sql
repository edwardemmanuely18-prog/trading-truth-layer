-- Recipient-specific PTL private artifact file access governance.
-- Additive only. This migration never changes artifact publication/access flags,
-- existing report publication rows, disclosure grants, or AIV2 registrations.
BEGIN;

DO $guard$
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
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_PARENT_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_APPLY_RUNTIME_ROLE_MISSING';
    END IF;
END;
$guard$;

CREATE TABLE public.ttl_ptl_artifact_access_requests_v2 (
    request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    artifact_id uuid NOT NULL,
    artifact_version integer NOT NULL CHECK (artifact_version >= 1),
    artifact_type varchar(48) NOT NULL CHECK (artifact_type IN ('ALLOCATOR_DUE_DILIGENCE_REPORT','EVIDENCE_BUNDLE')),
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
    CONSTRAINT ck_ptl_file_request_independent_approver_v2 CHECK (approver_user_id IS NULL OR approver_user_id <> requester_user_id),
    CONSTRAINT fk_ptl_file_request_artifact_version_v2
        FOREIGN KEY (workspace_id, artifact_id, artifact_version)
        REFERENCES public.ttl_ptl_artifacts_v2(workspace_id, artifact_id, artifact_version) ON DELETE RESTRICT,
    CONSTRAINT fk_ptl_file_request_recipient_registration_v2
        FOREIGN KEY (workspace_id, recipient_registration_id)
        REFERENCES public.ttl_ptl_workspace_recipient_registrations_v2(workspace_id, registration_id) ON DELETE RESTRICT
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
    CONSTRAINT fk_ptl_file_grant_request_v2
        FOREIGN KEY (workspace_id, request_id)
        REFERENCES public.ttl_ptl_artifact_access_requests_v2(workspace_id, request_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ptl_file_grant_expiry_v2 CHECK (expires_at > created_at),
    CONSTRAINT ck_ptl_file_grant_consumption_time_v2 CHECK (consumed_at IS NULL OR consumed_at <= expires_at)
);
CREATE INDEX ix_ptl_file_grant_request_v2
    ON public.ttl_ptl_artifact_access_grants_v2(workspace_id, request_id);

CREATE TABLE public.ttl_ptl_artifact_access_events_v2 (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    request_id uuid NOT NULL,
    grant_id uuid,
    event_sequence integer NOT NULL CHECK (event_sequence >= 1),
    event_type varchar(32) NOT NULL CHECK (event_type IN ('REQUESTED','APPROVED','REJECTED','CANCELLED','GRANT_ISSUED','GRANT_REVOKED','DOWNLOAD_CONSUMED')),
    actor_user_id integer REFERENCES public.users(id) ON DELETE RESTRICT,
    event_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    previous_event_sha256 varchar(64),
    event_sha256 varchar(64) NOT NULL CHECK (event_sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_ptl_file_event_sequence_v2 UNIQUE (workspace_id, request_id, event_sequence),
    CONSTRAINT fk_ptl_file_event_request_v2
        FOREIGN KEY (workspace_id, request_id)
        REFERENCES public.ttl_ptl_artifact_access_requests_v2(workspace_id, request_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ptl_file_event_grant_v2
        FOREIGN KEY (workspace_id, grant_id)
        REFERENCES public.ttl_ptl_artifact_access_grants_v2(workspace_id, grant_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ptl_file_event_previous_hash_v2 CHECK (previous_event_sha256 IS NULL OR previous_event_sha256 ~ '^[0-9a-f]{64}$')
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

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_guard_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_DELETE_FORBIDDEN'; END IF;
    IF ROW(NEW.request_id,NEW.workspace_id,NEW.artifact_id,NEW.artifact_version,NEW.artifact_type,
           NEW.recipient_registration_id,NEW.requester_user_id,NEW.purpose,NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.request_id,OLD.workspace_id,OLD.artifact_id,OLD.artifact_version,OLD.artifact_type,
           OLD.recipient_registration_id,OLD.requester_user_id,OLD.purpose,OLD.created_at) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_BINDING_IMMUTABLE';
    END IF;
    IF OLD.request_status <> 'PENDING_APPROVAL' OR NEW.request_status NOT IN ('APPROVED','REJECTED','CANCELLED') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_INVALID_TRANSITION';
    END IF;
    IF NEW.request_status IN ('APPROVED','REJECTED') AND
       (NEW.approver_user_id IS NULL OR NEW.approver_user_id=OLD.requester_user_id OR NEW.decided_at IS NULL) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_INDEPENDENT_APPROVAL_REQUIRED';
    END IF;
    RETURN NEW;
END;
$fn$;
CREATE TRIGGER trg_ptl_file_access_request_guard_v2
BEFORE UPDATE OR DELETE ON public.ttl_ptl_artifact_access_requests_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_file_access_request_guard_v2();

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_guard_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_DELETE_FORBIDDEN'; END IF;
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

-- Permit the narrowly scoped SECURITY DEFINER token resolver to validate
-- recipient lifecycle state without granting cross-workspace registry reads
-- to ordinary application queries.
CREATE POLICY ttl_ptl_file_consumer_recipient_scope_v2
ON public.ttl_ptl_workspace_recipient_registrations_v2 FOR SELECT TO ttl_app_runtime
USING (
    current_setting('ttl.ptl_file_access_definer',true)='true'
    OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer
);

CREATE POLICY ttl_ptl_file_requests_workspace_scope_v2
ON public.ttl_ptl_artifact_access_requests_v2 FOR ALL TO ttl_app_runtime
USING (current_setting('ttl.ptl_file_access_definer',true)='true' OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
WITH CHECK (current_setting('ttl.ptl_file_access_definer',true)='true' OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_ptl_file_grants_workspace_scope_v2
ON public.ttl_ptl_artifact_access_grants_v2 FOR ALL TO ttl_app_runtime
USING (current_setting('ttl.ptl_file_access_definer',true)='true' OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
WITH CHECK (current_setting('ttl.ptl_file_access_definer',true)='true' OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);
CREATE POLICY ttl_ptl_file_events_workspace_scope_v2
ON public.ttl_ptl_artifact_access_events_v2 FOR ALL TO ttl_app_runtime
USING (current_setting('ttl.ptl_file_access_definer',true)='true' OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
WITH CHECK (current_setting('ttl.ptl_file_access_definer',true)='true' OR workspace_id=NULLIF(current_setting('ttl.workspace_id',true),'')::integer);

REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_requests_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_grants_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_artifact_access_events_v2 FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON public.ttl_ptl_artifact_access_requests_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON public.ttl_ptl_artifact_access_grants_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON public.ttl_ptl_artifact_access_events_v2 TO ttl_app_runtime;


-- Public recipient bearer resolution is intentionally a narrow SECURITY DEFINER
-- function: callers cannot enumerate workspaces or grants; only an exact,
-- unexpired, unrevoked, unused token hash can atomically consume one grant.
CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(p_token_sha256 text)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_row record;
    v_event_id uuid;
    v_created_at timestamptz;
    v_event_hash text;
    v_doc jsonb;
    v_canonical text;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> (SELECT pg_get_userbyid(proowner) FROM pg_proc WHERE oid='public.ttl_ptl_consume_recipient_file_grant_v2(text)'::regprocedure) THEN
        RETURN NULL;
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}
       SET consumed_at=statement_timestamp()
      FROM public.ttl_ptl_artifact_access_requests_v2 r,
           public.ttl_ptl_workspace_recipient_registrations_v2 rr
     WHERE g.request_id=r.request_id AND g.workspace_id=r.workspace_id
       AND rr.registration_id=r.recipient_registration_id AND rr.workspace_id=r.workspace_id
       AND g.token_sha256=p_token_sha256
       AND g.consumed_at IS NULL AND g.revoked_at IS NULL
       AND g.expires_at>statement_timestamp()
       AND r.request_status='APPROVED'
       AND rr.lifecycle_state='VERIFIED' AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
       AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
     RETURNING g.workspace_id,g.request_id,g.grant_id,r.artifact_id,
               r.artifact_version,r.artifact_type,r.recipient_registration_id
          INTO v_row;
    IF NOT FOUND THEN PERFORM set_config('ttl.ptl_file_access_definer','',true); RETURN NULL; END IF;

    v_event_id:=gen_random_uuid();
    v_created_at:=statement_timestamp();
    PERFORM 1 FROM public.ttl_ptl_artifact_access_requests_v2
     WHERE workspace_id=v_row.workspace_id AND request_id=v_row.request_id
     FOR UPDATE;
    SELECT coalesce(max(event_sequence),0)+1 INTO v_row.event_sequence
      FROM public.ttl_ptl_artifact_access_events_v2
     WHERE workspace_id=v_row.workspace_id AND request_id=v_row.request_id;
    SELECT event_sha256 INTO v_row.previous_event_sha256
      FROM public.ttl_ptl_artifact_access_events_v2
     WHERE workspace_id=v_row.workspace_id AND request_id=v_row.request_id
     ORDER BY event_sequence DESC LIMIT 1;
    v_doc:=jsonb_build_object(
        'event_id',v_event_id,'workspace_id',v_row.workspace_id,
        'request_id',v_row.request_id,'grant_id',v_row.grant_id,
        'event_sequence',v_row.event_sequence,'event_type','DOWNLOAD_CONSUMED',
        'actor_user_id',NULL,'event_payload','{}'::jsonb,
        'previous_event_sha256',v_row.previous_event_sha256,
        'created_at',v_created_at
    );
    v_canonical:=replace(replace(v_doc::text, ', ', ', '), ': ', ': ');
    v_event_hash:=encode(sha256(convert_to(v_canonical,'UTF8')),'hex');
    INSERT INTO public.ttl_ptl_artifact_access_events_v2(
        event_id,workspace_id,request_id,grant_id,event_sequence,event_type,
        actor_user_id,event_payload,previous_event_sha256,event_sha256,created_at
    ) VALUES (
        v_event_id,v_row.workspace_id,v_row.request_id,v_row.grant_id,
        v_row.event_sequence,'DOWNLOAD_CONSUMED',NULL,'{}'::jsonb,
        v_row.previous_event_sha256,v_event_hash,v_created_at
    );
    PERFORM set_config('ttl.ptl_file_access_definer','',true);
    RETURN jsonb_build_object(
        'workspace_id',v_row.workspace_id,'request_id',v_row.request_id,
        'grant_id',v_row.grant_id,'artifact_id',v_row.artifact_id,
        'artifact_version',v_row.artifact_version,'artifact_type',v_row.artifact_type,
        'recipient_registration_id',v_row.recipient_registration_id
    );
END;
$function$;
REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text) TO ttl_app_runtime;

COMMIT;
 THEN
        RETURN NULL;
    END IF;
    -- The definer may inspect only this narrowly scoped access ledger.
    PERFORM set_config('ttl.ptl_file_access_definer','true',true);

    UPDATE public.ttl_ptl_artifact_access_grants_v2 g
       SET consumed_at=statement_timestamp()
      FROM public.ttl_ptl_artifact_access_requests_v2 r,
           public.ttl_ptl_workspace_recipient_registrations_v2 rr
     WHERE g.request_id=r.request_id AND g.workspace_id=r.workspace_id
       AND rr.registration_id=r.recipient_registration_id AND rr.workspace_id=r.workspace_id
       AND g.token_sha256=p_token_sha256
       AND g.consumed_at IS NULL AND g.revoked_at IS NULL
       AND g.expires_at>statement_timestamp()
       AND r.request_status='APPROVED'
       AND rr.lifecycle_state='VERIFIED' AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
       AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
     RETURNING g.workspace_id,g.request_id,g.grant_id,r.artifact_id,
               r.artifact_version,r.artifact_type,r.recipient_registration_id
          INTO v_row;
    IF NOT FOUND THEN RETURN NULL; END IF;

    v_event_id:=gen_random_uuid();
    v_created_at:=statement_timestamp();
    PERFORM 1 FROM public.ttl_ptl_artifact_access_requests_v2
     WHERE workspace_id=v_row.workspace_id AND request_id=v_row.request_id
     FOR UPDATE;
    SELECT coalesce(max(event_sequence),0)+1 INTO v_row.event_sequence
      FROM public.ttl_ptl_artifact_access_events_v2
     WHERE workspace_id=v_row.workspace_id AND request_id=v_row.request_id;
    SELECT event_sha256 INTO v_row.previous_event_sha256
      FROM public.ttl_ptl_artifact_access_events_v2
     WHERE workspace_id=v_row.workspace_id AND request_id=v_row.request_id
     ORDER BY event_sequence DESC LIMIT 1;
    v_doc:=jsonb_build_object(
        'event_id',v_event_id,'workspace_id',v_row.workspace_id,
        'request_id',v_row.request_id,'grant_id',v_row.grant_id,
        'event_sequence',v_row.event_sequence,'event_type','DOWNLOAD_CONSUMED',
        'actor_user_id',NULL,'event_payload','{}'::jsonb,
        'previous_event_sha256',v_row.previous_event_sha256,
        'created_at',v_created_at
    );
    v_event_hash:=encode(sha256(convert_to(v_doc::text,'UTF8')),'hex');
    INSERT INTO public.ttl_ptl_artifact_access_events_v2(
        event_id,workspace_id,request_id,grant_id,event_sequence,event_type,
        actor_user_id,event_payload,previous_event_sha256,event_sha256,created_at
    ) VALUES (
        v_event_id,v_row.workspace_id,v_row.request_id,v_row.grant_id,
        v_row.event_sequence,'DOWNLOAD_CONSUMED',NULL,'{}'::jsonb,
        v_row.previous_event_sha256,v_event_hash,v_created_at
    );
    RETURN jsonb_build_object(
        'workspace_id',v_row.workspace_id,'request_id',v_row.request_id,
        'grant_id',v_row.grant_id,'artifact_id',v_row.artifact_id,
        'artifact_version',v_row.artifact_version,'artifact_type',v_row.artifact_type,
        'recipient_registration_id',v_row.recipient_registration_id
    );
END;
$function$;
REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text) TO ttl_app_runtime;

COMMIT;
