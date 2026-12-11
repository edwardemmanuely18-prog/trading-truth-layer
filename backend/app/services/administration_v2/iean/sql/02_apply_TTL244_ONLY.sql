-- TTL Batch 2.4.4-D4A — IEAN invitation issuance + encrypted delivery outbox.
-- ADDITIVE ONLY. Execute only in the isolated ttl244_acceptance database as
-- neondb_owner after 01 preflight confirms every required source object/role.
-- No production catalogue, subscription, grant, feature-flag or V1 changes.

BEGIN;

DO $preflight$
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'D4A_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'D4A_OWNER_ROLE_REQUIRED';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls AND NOT rolsuper) THEN
        RAISE EXCEPTION 'D4A_OWNER_MUST_HAVE_BYPASSRLS_WITHOUT_SUPERUSER';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls AND NOT rolinherit)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_dispatcher_worker' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls AND rolinherit)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_dispatcher' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls) THEN
        RAISE EXCEPTION 'D4A_EXPECTED_RUNTIME_ROLES_MISSING_OR_UNSAFE';
    END IF;
    IF NOT pg_has_role('ttl_notifications_dispatcher_worker','ttl_notifications_dispatcher','MEMBER') THEN
        RAISE EXCEPTION 'D4A_DISPATCHER_WORKER_GROUP_MEMBERSHIP_REQUIRED';
    END IF;
    IF to_regclass('public.iean_evidence_requests') IS NULL
       OR to_regclass('public.external_participants') IS NULL
       OR to_regclass('public.iean_invitations') IS NULL
       OR to_regclass('public.iean_submission_sessions') IS NULL
       OR to_regclass('public.authorization_v2_grants') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL
       OR to_regclass('public.workspaces') IS NULL THEN
        RAISE EXCEPTION 'D4A_REQUIRED_IEAN_SOURCE_TABLE_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_iean_invitation_issue_context_v2(integer,character varying,integer)') IS NOT NULL
       OR to_regprocedure('public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text)') IS NOT NULL
       OR to_regprocedure('public.ttl_iean_claim_next_invitation_delivery_v2(text,integer)') IS NOT NULL
       OR to_regprocedure('public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text)') IS NOT NULL
       OR to_regprocedure('public.ttl_iean_cancel_pending_invitation_delivery_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_iean_cancel_request_invitation_delivery_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_iean_cancel_participant_invitation_delivery_v2()') IS NOT NULL
       OR to_regclass('public.ttl_iean_invitation_delivery_outbox_v2') IS NOT NULL
       OR to_regclass('public.ttl_iean_invitation_delivery_attempts_v2') IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_trigger WHERE NOT tgisinternal AND tgname IN (
           'trg_ttl_iean_cancel_pending_invitation_delivery_v2',
           'trg_ttl_iean_cancel_request_invitation_delivery_v2',
           'trg_ttl_iean_cancel_participant_invitation_delivery_v2'
       )) THEN
        RAISE EXCEPTION 'D4A_OBJECT_ALREADY_EXISTS: reconcile before applying; never rerun blindly';
    END IF;
    -- The existing ORM models use generated BIGINT primary keys for these
    -- two source tables. D4A inserts by business key and deliberately omits id;
    -- refuse the batch unless the live database has a real identity/sequence.
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('iean_evidence_requests','id'),
            ('iean_evidence_requests','request_id'),
            ('iean_evidence_requests','workspace_id'),
            ('iean_evidence_requests','participant_id'),
            ('iean_evidence_requests','status'),
            ('iean_evidence_requests','expires_at'),
            ('iean_evidence_requests','claim_id'),
            ('iean_evidence_requests','claim_version'),
            ('iean_evidence_requests','evidence_class'),
            ('iean_evidence_requests','issued_at'),
            ('iean_evidence_requests','updated_at'),
            ('iean_evidence_requests','revision'),
            ('external_participants','workspace_id'),
            ('external_participants','participant_id'),
            ('external_participants','status'),
            ('external_participants','email'),
            ('iean_invitations','id'),
            ('iean_invitations','invitation_id'),
            ('iean_invitations','request_id'),
            ('iean_invitations','participant_id'),
            ('iean_invitations','issued_by_user_id'),
            ('iean_invitations','token_hash'),
            ('iean_invitations','status'),
            ('iean_invitations','issued_at'),
            ('iean_invitations','expires_at'),
            ('iean_invitations','revoked_at'),
            ('iean_submission_sessions','invitation_id'),
            ('iean_submission_sessions','status'),
            ('iean_submission_sessions','revoked_at'),
            ('authorization_v2_grants','id'),
            ('authorization_v2_grants','grant_id'),
            ('authorization_v2_grants','workspace_id'),
            ('authorization_v2_grants','principal_kind'),
            ('authorization_v2_grants','principal_id'),
            ('authorization_v2_grants','capability'),
            ('authorization_v2_grants','resource_kind'),
            ('authorization_v2_grants','resource_id'),
            ('authorization_v2_grants','scope_kind'),
            ('authorization_v2_grants','claim_id'),
            ('authorization_v2_grants','claim_version'),
            ('authorization_v2_grants','evidence_class'),
            ('authorization_v2_grants','request_id'),
            ('authorization_v2_grants','submission_id'),
            ('authorization_v2_grants','scope_resource_kind'),
            ('authorization_v2_grants','scope_resource_id'),
            ('authorization_v2_grants','issued_at'),
            ('authorization_v2_grants','effective_at'),
            ('authorization_v2_grants','expires_at'),
            ('authorization_v2_grants','status'),
            ('authorization_v2_grants','issued_by_kind'),
            ('authorization_v2_grants','issued_by_id'),
            ('authorization_v2_grants','reason'),
            ('authorization_v2_grants','metadata_json'),
            ('authorization_v2_grants','created_at'),
            ('authorization_v2_grants','updated_at'),
            ('authorization_v2_grants','revoked_at'),
            ('authorization_v2_grants','revoked_by_kind'),
            ('authorization_v2_grants','revoked_by_id'),
            ('authorization_v2_grants','revocation_reason'),
            ('workspace_memberships','workspace_id'),
            ('workspace_memberships','user_id'),
            ('workspace_memberships','membership_status'),
            ('workspaces','id')
        ) AS required(table_name,column_name)
        WHERE NOT EXISTS (
            SELECT 1 FROM information_schema.columns c
             WHERE c.table_schema='public'
               AND c.table_name=required.table_name
               AND c.column_name=required.column_name
        )
    ) THEN
        RAISE EXCEPTION 'D4A_REQUIRED_SOURCE_COLUMN_MISSING';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='public' AND table_name='iean_invitations'
           AND column_name='id' AND is_nullable='NO'
           AND (column_default LIKE 'nextval(%' OR is_identity='YES')
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='public' AND table_name='authorization_v2_grants'
           AND column_name='id' AND is_nullable='NO'
           AND (column_default LIKE 'nextval(%' OR is_identity='YES')
    ) THEN
        RAISE EXCEPTION 'D4A_SOURCE_PRIMARY_KEY_GENERATOR_MISSING';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.iean_evidence_requests'::regclass
           AND contype IN ('p','u')
           AND pg_get_constraintdef(oid) IN ('UNIQUE (request_id)','PRIMARY KEY (request_id)')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.iean_invitations'::regclass
           AND contype IN ('p','u')
           AND pg_get_constraintdef(oid) IN ('UNIQUE (invitation_id)','PRIMARY KEY (invitation_id)')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.external_participants'::regclass
           AND contype IN ('p','u')
           AND pg_get_constraintdef(oid) IN ('UNIQUE (participant_id)','PRIMARY KEY (participant_id)')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.authorization_v2_grants'::regclass
           AND contype IN ('p','u')
           AND pg_get_constraintdef(oid) IN ('UNIQUE (grant_id)','PRIMARY KEY (grant_id)')
    ) THEN
        RAISE EXCEPTION 'D4A_SOURCE_UNIQUE_IDENTITY_CONSTRAINT_MISSING';
    END IF;
    IF NOT has_table_privilege('neondb_owner','public.workspace_memberships','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_evidence_requests','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_evidence_requests','UPDATE')
       OR NOT has_table_privilege('neondb_owner','public.external_participants','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_invitations','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_invitations','INSERT')
       OR NOT has_table_privilege('neondb_owner','public.iean_invitations','UPDATE')
       OR NOT has_table_privilege('neondb_owner','public.iean_submission_sessions','UPDATE')
       OR NOT has_table_privilege('neondb_owner','public.authorization_v2_grants','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.authorization_v2_grants','INSERT')
       OR NOT has_table_privilege('neondb_owner','public.authorization_v2_grants','UPDATE') THEN
        RAISE EXCEPTION 'D4A_DEFINER_SOURCE_PRIVILEGES_INSUFFICIENT';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.authorization_v2_grants'::regclass
           AND conname='ck_authorization_v2_scope_kind'
           AND pg_get_constraintdef(oid) ILIKE '%request%'
    ) THEN
        RAISE EXCEPTION 'D4A_AUTHORIZATION_V2_REQUEST_SCOPE_NOT_SUPPORTED';
    END IF;
    -- If this deployment constrains resource_kind/principal_kind, verify the
    -- exact canonical IEAN values used by the existing Authorization V2 enums.
    IF EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.authorization_v2_grants'::regclass AND contype='c'
           AND pg_get_constraintdef(oid) ILIKE '%resource_kind%'
           AND pg_get_constraintdef(oid) NOT ILIKE '%scope_resource_kind%'
           AND pg_get_constraintdef(oid) NOT ILIKE '%iean_request%'
    ) OR EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.authorization_v2_grants'::regclass AND contype='c'
           AND pg_get_constraintdef(oid) ILIKE '%principal_kind%'
           AND pg_get_constraintdef(oid) NOT ILIKE '%external_participant%'
    ) THEN
        RAISE EXCEPTION 'D4A_AUTHORIZATION_V2_IEAN_PRINCIPAL_OR_RESOURCE_NOT_SUPPORTED';
    END IF;
    IF NOT has_schema_privilege('neondb_owner','public','USAGE')
       OR NOT has_schema_privilege('neondb_owner','public','CREATE')
       OR to_regprocedure('pg_catalog.gen_random_uuid()') IS NULL
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL THEN
        RAISE EXCEPTION 'D4A_OWNER_SCHEMA_OR_CRYPTO_FUNCTION_CONTRACT_MISMATCH';
    END IF;
END;
$preflight$;

CREATE TABLE public.ttl_iean_invitation_delivery_outbox_v2 (
    dispatch_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    request_id varchar(64) NOT NULL REFERENCES public.iean_evidence_requests(request_id) ON DELETE RESTRICT,
    invitation_id varchar(64) NOT NULL REFERENCES public.iean_invitations(invitation_id) ON DELETE RESTRICT,
    participant_id varchar(64) NOT NULL REFERENCES public.external_participants(participant_id) ON DELETE RESTRICT,
    recipient_email_sha256 varchar(64),
    recipient_email_ciphertext text,
    invitation_token_ciphertext text,
    delivery_status varchar(32) NOT NULL DEFAULT 'PENDING',
    attempts smallint NOT NULL DEFAULT 0,
    max_attempts smallint NOT NULL DEFAULT 8,
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    lease_owner varchar(120),
    lease_token uuid,
    lease_expires_at timestamptz,
    provider_message_id varchar(128),
    provider_status_code integer,
    accepted_at timestamptz,
    last_error_type varchar(80),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_ttl_iean_invitation_dispatch_workspace_id UNIQUE (workspace_id, dispatch_id),
    CONSTRAINT uq_ttl_iean_invitation_dispatch_invitation UNIQUE (workspace_id, invitation_id),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_status CHECK (
        delivery_status IN ('PENDING','PROCESSING','RETRY_SCHEDULED','ACCEPTED_BY_PROVIDER','FAILED_FINAL')
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempts CHECK (
        attempts >= 0 AND max_attempts BETWEEN 1 AND 12 AND attempts <= max_attempts
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_lease CHECK (
        (delivery_status='PROCESSING' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL)
        OR (delivery_status<>'PROCESSING' AND lease_owner IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL)
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_accepted CHECK (
        (delivery_status='ACCEPTED_BY_PROVIDER' AND accepted_at IS NOT NULL)
        OR (delivery_status<>'ACCEPTED_BY_PROVIDER' AND accepted_at IS NULL)
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_envelope CHECK (
        (
            delivery_status IN ('PENDING','PROCESSING','RETRY_SCHEDULED')
            AND recipient_email_sha256 IS NOT NULL
            AND (recipient_email_sha256 ~ '^[0-9a-f]{64}$') IS TRUE
            AND recipient_email_ciphertext IS NOT NULL
            AND invitation_token_ciphertext IS NOT NULL
        )
        OR
        (
            delivery_status IN ('ACCEPTED_BY_PROVIDER','FAILED_FINAL')
            AND recipient_email_sha256 IS NULL
            AND recipient_email_ciphertext IS NULL
            AND invitation_token_ciphertext IS NULL
        )
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_provider_message CHECK (
        provider_message_id IS NULL OR provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_status_code CHECK (
        provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_error CHECK (
        last_error_type IS NULL OR last_error_type ~ '^[a-z0-9_]{1,80}$'
    )
);

CREATE INDEX ix_ttl_iean_invitation_dispatch_queue_v2
    ON public.ttl_iean_invitation_delivery_outbox_v2(delivery_status, next_attempt_at, created_at)
    WHERE delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING');
CREATE INDEX ix_ttl_iean_invitation_dispatch_workspace_request_v2
    ON public.ttl_iean_invitation_delivery_outbox_v2(workspace_id, request_id, created_at);

CREATE TABLE public.ttl_iean_invitation_delivery_attempts_v2 (
    attempt_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    dispatch_id uuid NOT NULL,
    attempt_number smallint NOT NULL,
    lease_token uuid NOT NULL,
    worker_id varchar(120) NOT NULL,
    provider varchar(24) NOT NULL DEFAULT 'RESEND',
    attempt_status varchar(32) NOT NULL DEFAULT 'STARTED',
    provider_message_id varchar(128),
    provider_status_code integer,
    error_type varchar(80),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CONSTRAINT uq_ttl_iean_invitation_dispatch_attempt_number_v2 UNIQUE (workspace_id, dispatch_id, attempt_number),
    CONSTRAINT fk_ttl_iean_invitation_dispatch_attempt_outbox_v2
        FOREIGN KEY (workspace_id, dispatch_id)
        REFERENCES public.ttl_iean_invitation_delivery_outbox_v2(workspace_id, dispatch_id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_number CHECK (attempt_number BETWEEN 1 AND 12),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_provider CHECK (provider='RESEND'),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_status CHECK (
        attempt_status IN ('STARTED','ACCEPTED_BY_PROVIDER','RETRYABLE_FAILURE','PERMANENT_FAILURE','ABANDONED')
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_worker CHECK (worker_id ~ '^[A-Za-z0-9._:-]{1,120}$'),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_message CHECK (
        provider_message_id IS NULL OR provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_code CHECK (
        provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_error CHECK (
        error_type IS NULL OR error_type ~ '^[a-z0-9_]{1,80}$'
    ),
    CONSTRAINT ck_ttl_iean_invitation_dispatch_attempt_completion CHECK (
        (attempt_status='STARTED' AND completed_at IS NULL)
        OR (attempt_status<>'STARTED' AND completed_at IS NOT NULL)
    )
);

CREATE INDEX ix_ttl_iean_invitation_dispatch_attempts_v2
    ON public.ttl_iean_invitation_delivery_attempts_v2(workspace_id, dispatch_id, attempt_number);

ALTER TABLE public.ttl_iean_invitation_delivery_outbox_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_iean_invitation_delivery_outbox_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_iean_invitation_delivery_attempts_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_iean_invitation_delivery_attempts_v2 FORCE ROW LEVEL SECURITY;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_iean_invitation_delivery_outbox_v2
    FROM PUBLIC, ttl_app_runtime, ttl_notifications_dispatcher, ttl_notifications_dispatcher_worker;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_iean_invitation_delivery_attempts_v2
    FROM PUBLIC, ttl_app_runtime, ttl_notifications_dispatcher, ttl_notifications_dispatcher_worker;

CREATE FUNCTION public.ttl_iean_cancel_pending_invitation_delivery_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_now timestamptz := clock_timestamp();
    v_error text;
BEGIN
    IF NEW.status IN ('ACCEPTED','REVOKED','EXPIRED','DECLINED')
       AND NEW.status IS DISTINCT FROM OLD.status THEN
        v_error := CASE NEW.status
            WHEN 'ACCEPTED' THEN 'invitation_already_accepted'
            WHEN 'REVOKED' THEN 'invitation_revoked'
            WHEN 'EXPIRED' THEN 'invitation_expired'
            ELSE 'invitation_declined'
        END;
        WITH cancelled AS (
            UPDATE public.ttl_iean_invitation_delivery_outbox_v2
               SET delivery_status='FAILED_FINAL',
                   recipient_email_sha256=NULL,
                   recipient_email_ciphertext=NULL,
                   invitation_token_ciphertext=NULL,
                   last_error_type=v_error,
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
                   updated_at=v_now
             WHERE invitation_id=NEW.invitation_id
               AND delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')
             RETURNING workspace_id, dispatch_id, attempts
        )
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
           SET attempt_status='ABANDONED', completed_at=v_now,
               error_type='invitation_terminal_state'
          FROM cancelled c
         WHERE c.dispatch_id=a.dispatch_id AND c.workspace_id=a.workspace_id
           AND a.attempt_number=c.attempts AND a.attempt_status='STARTED';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_iean_cancel_pending_invitation_delivery_v2
AFTER UPDATE OF status ON public.iean_invitations
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION public.ttl_iean_cancel_pending_invitation_delivery_v2();

CREATE FUNCTION public.ttl_iean_cancel_request_invitation_delivery_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_now timestamptz := clock_timestamp();
BEGIN
    -- Every outbox row is created only while the request is ISSUED. Any
    -- transition away from ISSUED invalidates dispatch, including accepted,
    -- submitted, preserved, assured and canonicalization states.
    IF OLD.status='ISSUED' AND NEW.status IS DISTINCT FROM 'ISSUED' THEN
        WITH cancelled AS (
            UPDATE public.ttl_iean_invitation_delivery_outbox_v2
               SET delivery_status='FAILED_FINAL',
                   recipient_email_sha256=NULL,
                   recipient_email_ciphertext=NULL,
                   invitation_token_ciphertext=NULL,
                   last_error_type='request_terminal_state',
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
                   updated_at=v_now
             WHERE request_id=NEW.request_id
               AND delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')
             RETURNING workspace_id, dispatch_id, attempts
        )
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
           SET attempt_status='ABANDONED', completed_at=v_now,
               error_type='request_terminal_state'
          FROM cancelled c
         WHERE c.dispatch_id=a.dispatch_id AND c.workspace_id=a.workspace_id
           AND a.attempt_number=c.attempts AND a.attempt_status='STARTED';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_iean_cancel_request_invitation_delivery_v2
AFTER UPDATE OF status ON public.iean_evidence_requests
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION public.ttl_iean_cancel_request_invitation_delivery_v2();

CREATE FUNCTION public.ttl_iean_cancel_participant_invitation_delivery_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_now timestamptz := clock_timestamp();
BEGIN
    IF upper(coalesce(NEW.status,'')) <> 'ACTIVE'
       AND upper(coalesce(OLD.status,'')) = 'ACTIVE'
       AND NEW.status IS DISTINCT FROM OLD.status THEN
        WITH cancelled AS (
            UPDATE public.ttl_iean_invitation_delivery_outbox_v2
               SET delivery_status='FAILED_FINAL',
                   recipient_email_sha256=NULL,
                   recipient_email_ciphertext=NULL,
                   invitation_token_ciphertext=NULL,
                   last_error_type='participant_inactive',
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
                   updated_at=v_now
             WHERE participant_id=NEW.participant_id AND workspace_id=NEW.workspace_id
               AND delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')
             RETURNING workspace_id, dispatch_id, attempts
        )
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
           SET attempt_status='ABANDONED', completed_at=v_now,
               error_type='participant_inactive'
          FROM cancelled c
         WHERE c.dispatch_id=a.dispatch_id AND c.workspace_id=a.workspace_id
           AND a.attempt_number=c.attempts AND a.attempt_status='STARTED';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE TRIGGER trg_ttl_iean_cancel_participant_invitation_delivery_v2
AFTER UPDATE OF status ON public.external_participants
FOR EACH ROW
WHEN (OLD.status IS DISTINCT FROM NEW.status)
EXECUTE FUNCTION public.ttl_iean_cancel_participant_invitation_delivery_v2();

CREATE FUNCTION public.ttl_iean_invitation_issue_context_v2(
    p_workspace_id integer,
    p_request_id character varying,
    p_issued_by_user_id integer
) RETURNS TABLE (
    request_id character varying,
    participant_id character varying,
    request_status character varying,
    participant_status character varying,
    request_expires_at timestamp with time zone,
    participant_email character varying
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_user_id integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'D4A_API_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_workspace_id IS NULL OR p_workspace_id<=0 OR p_issued_by_user_id IS NULL OR p_issued_by_user_id<=0
       OR p_request_id IS NULL OR length(btrim(p_request_id)) NOT BETWEEN 1 AND 64 THEN
        RAISE EXCEPTION 'D4A_INVITATION_CONTEXT_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;
    v_workspace_id := NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
    v_user_id := NULLIF(current_setting('ttl.user_id',true),'')::integer;
    IF v_workspace_id IS DISTINCT FROM p_workspace_id OR v_user_id IS DISTINCT FROM p_issued_by_user_id THEN
        RAISE EXCEPTION 'D4A_VERIFIED_WORKSPACE_ACTOR_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
         WHERE m.workspace_id=p_workspace_id AND m.user_id=p_issued_by_user_id
           AND lower(m.membership_status)='active'
    ) THEN
        RAISE EXCEPTION 'D4A_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;
    RETURN QUERY
    SELECT r.request_id, r.participant_id, r.status, p.status, r.expires_at, p.email
      FROM public.iean_evidence_requests r
      JOIN public.external_participants p
        ON p.workspace_id=r.workspace_id AND p.participant_id=r.participant_id
     WHERE r.workspace_id=p_workspace_id AND r.request_id=p_request_id;
END;
$function$;

CREATE FUNCTION public.ttl_iean_issue_invitation_v2(
    p_workspace_id integer,
    p_request_id character varying,
    p_issued_by_user_id integer,
    p_invitation_id character varying,
    p_token_hash character varying,
    p_expires_at timestamp with time zone,
    p_recipient_email_sha256 character varying,
    p_recipient_email_ciphertext text,
    p_invitation_token_ciphertext text
) RETURNS TABLE (
    result_code text,
    expires_at timestamp with time zone,
    delivery_state text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_user_id integer;
    v_participant_id varchar(64);
    v_participant public.external_participants%ROWTYPE;
    v_request public.iean_evidence_requests%ROWTYPE;
    v_prior public.iean_invitations%ROWTYPE;
    v_grant record;
    v_metadata jsonb;
    v_now timestamptz := clock_timestamp();
    v_expires_at timestamptz;
    v_delivery_state text := 'MANUAL_DELIVERY_REQUIRED';
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'D4A_API_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_workspace_id IS NULL OR p_workspace_id<=0 OR p_issued_by_user_id IS NULL OR p_issued_by_user_id<=0
       OR p_request_id IS NULL OR length(btrim(p_request_id)) NOT BETWEEN 1 AND 64
       OR p_invitation_id IS NULL OR p_invitation_id !~ '^INV-[A-F0-9]{32}$'
       OR p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL THEN
        RAISE EXCEPTION 'D4A_INVITATION_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;
    v_workspace_id := NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
    v_user_id := NULLIF(current_setting('ttl.user_id',true),'')::integer;
    IF v_workspace_id IS DISTINCT FROM p_workspace_id OR v_user_id IS DISTINCT FROM p_issued_by_user_id THEN
        RAISE EXCEPTION 'D4A_VERIFIED_WORKSPACE_ACTOR_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
         WHERE m.workspace_id=p_workspace_id AND m.user_id=p_issued_by_user_id
           AND lower(m.membership_status)='active'
    ) THEN
        RAISE EXCEPTION 'D4A_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;

    -- Preserve the existing lock order: participant -> request -> invitation -> session.
    SELECT r.participant_id INTO v_participant_id
      FROM public.iean_evidence_requests r
     WHERE r.workspace_id=p_workspace_id AND r.request_id=p_request_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'D4A_IEAN_REQUEST_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    SELECT p.* INTO v_participant
      FROM public.external_participants p
     WHERE p.workspace_id=p_workspace_id AND p.participant_id=v_participant_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'D4A_IEAN_PARTICIPANT_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    SELECT r.* INTO v_request
      FROM public.iean_evidence_requests r
     WHERE r.workspace_id=p_workspace_id AND r.request_id=p_request_id
     FOR UPDATE;
    IF NOT FOUND OR v_request.participant_id IS DISTINCT FROM v_participant.participant_id THEN
        RAISE EXCEPTION 'D4A_IEAN_REQUEST_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_participant.status <> 'ACTIVE' THEN
        RAISE EXCEPTION 'D4A_EXTERNAL_PARTICIPANT_NOT_ACTIVE' USING ERRCODE='42501';
    END IF;
    IF v_request.expires_at <= v_now THEN
        IF v_request.status NOT IN ('CANCELLED','REVOKED','EXPIRED','REGISTERED','DECLINED','FAILED') THEN
            v_request.status := 'EXPIRED';
            v_request.updated_at := v_now;
            v_request.revision := v_request.revision + 1;
            UPDATE public.iean_evidence_requests
               SET status='EXPIRED', updated_at=v_now, revision=revision+1
             WHERE id=v_request.id;
        END IF;
        RETURN QUERY SELECT 'REQUEST_EXPIRED'::text, v_request.expires_at, 'NOT_DISPATCHED'::text;
        RETURN;
    END IF;
    IF v_request.status NOT IN ('AUTHORIZED','ISSUED') THEN
        RAISE EXCEPTION 'D4A_REQUEST_STATE_NOT_ISSUABLE: %', v_request.status USING ERRCODE='55000';
    END IF;
    IF p_expires_at <= v_now OR p_expires_at > v_request.expires_at THEN
        RAISE EXCEPTION 'D4A_INVITATION_EXPIRY_INVALID' USING ERRCODE='22023';
    END IF;

    IF coalesce(nullif(btrim(v_participant.email),''),'') = '' THEN
        IF p_recipient_email_sha256 IS NOT NULL OR p_recipient_email_ciphertext IS NOT NULL OR p_invitation_token_ciphertext IS NOT NULL THEN
            RAISE EXCEPTION 'D4A_MANUAL_DELIVERY_ENVELOPE_MUST_BE_EMPTY' USING ERRCODE='22023';
        END IF;
        v_delivery_state := 'MANUAL_DELIVERY_REQUIRED';
    ELSE
        IF p_recipient_email_sha256 IS NULL OR p_recipient_email_sha256 !~ '^[0-9a-f]{64}$'
           OR p_recipient_email_ciphertext IS NULL OR length(p_recipient_email_ciphertext) NOT BETWEEN 64 AND 4096
           OR p_invitation_token_ciphertext IS NULL OR length(p_invitation_token_ciphertext) NOT BETWEEN 64 AND 4096
           OR encode(pg_catalog.sha256(convert_to(lower(btrim(v_participant.email)),'UTF8')),'hex') <> p_recipient_email_sha256 THEN
            RAISE EXCEPTION 'D4A_RECIPIENT_ENVELOPE_MISMATCH' USING ERRCODE='22023';
        END IF;
        v_delivery_state := 'QUEUED';
    END IF;

    FOR v_prior IN
        SELECT i.* FROM public.iean_invitations i
         WHERE i.request_id=p_request_id
           AND i.status IN ('ISSUED','ACCEPTED')
         ORDER BY i.invitation_id ASC
         FOR UPDATE
    LOOP
        UPDATE public.iean_invitations
           SET status='REVOKED', revoked_at=v_now
         WHERE id=v_prior.id AND status IN ('ISSUED','ACCEPTED');
        UPDATE public.iean_submission_sessions
           SET status='REVOKED', revoked_at=v_now
         WHERE invitation_id=v_prior.invitation_id AND status='ACTIVE';

        FOR v_grant IN
            SELECT g.grant_id, g.metadata_json
              FROM public.authorization_v2_grants g
             WHERE g.workspace_id=p_workspace_id AND g.status='active'
        LOOP
            v_metadata := '{}'::jsonb;
            IF v_grant.metadata_json IS NOT NULL THEN
                BEGIN
                    v_metadata := v_grant.metadata_json::jsonb;
                EXCEPTION WHEN others THEN
                    v_metadata := '{}'::jsonb;
                END;
            END IF;
            IF v_metadata->>'invitation_id' = v_prior.invitation_id THEN
                UPDATE public.authorization_v2_grants
                   SET status='revoked', revoked_at=v_now,
                       revoked_by_kind='internal_user', revoked_by_id=p_issued_by_user_id::text,
                       revocation_reason='Invitation superseded', updated_at=v_now
                 WHERE grant_id=v_grant.grant_id AND workspace_id=p_workspace_id AND status='active';
            END IF;
        END LOOP;
    END LOOP;

    INSERT INTO public.iean_invitations (
        invitation_id, request_id, participant_id, issued_by_user_id,
        token_hash, status, issued_at, expires_at
    ) VALUES (
        p_invitation_id, v_request.request_id, v_participant.participant_id,
        p_issued_by_user_id, p_token_hash, 'ISSUED', v_now, p_expires_at
    );

    UPDATE public.iean_evidence_requests
       SET status='ISSUED', issued_at=coalesce(issued_at,v_now),
           updated_at=v_now, revision=revision+1
     WHERE id=v_request.id;

    INSERT INTO public.authorization_v2_grants (
        grant_id, workspace_id, principal_kind, principal_id, capability,
        resource_kind, resource_id, scope_kind, claim_id, claim_version,
        evidence_class, request_id, submission_id, scope_resource_kind,
        scope_resource_id, issued_at, effective_at, expires_at, status,
        issued_by_kind, issued_by_id, reason, metadata_json, created_at, updated_at
    )
    SELECT
        'IEAN-GRANT-' || upper(replace(gen_random_uuid()::text,'-','')),
        p_workspace_id, 'external_participant', v_participant.participant_id,
        capability_name, 'iean_request', v_request.request_id, 'request',
        v_request.claim_id, v_request.claim_version, v_request.evidence_class,
        v_request.request_id, NULL, NULL, NULL, v_now, v_now, p_expires_at,
        'active', 'internal_user', p_issued_by_user_id::text,
        'Scoped IEAN invitation authorization',
        jsonb_build_object(
            'authorization_surface','IEAN',
            'invitation_id',p_invitation_id,
            'request_id',v_request.request_id,
            'participant_id',v_participant.participant_id
        )::text,
        v_now, v_now
      FROM (VALUES ('iean.submission.create'),('iean.submission.read')) AS caps(capability_name);

    IF v_delivery_state='QUEUED' THEN
        INSERT INTO public.ttl_iean_invitation_delivery_outbox_v2 (
            workspace_id, request_id, invitation_id, participant_id,
            recipient_email_sha256, recipient_email_ciphertext,
            invitation_token_ciphertext, delivery_status, next_attempt_at,
            created_at, updated_at
        ) VALUES (
            p_workspace_id, v_request.request_id, p_invitation_id, v_participant.participant_id,
            p_recipient_email_sha256, p_recipient_email_ciphertext,
            p_invitation_token_ciphertext, 'PENDING', v_now, v_now, v_now
        );
    END IF;

    RETURN QUERY SELECT 'ISSUED'::text, p_expires_at, v_delivery_state;
END;
$function$;

CREATE FUNCTION public.ttl_iean_claim_next_invitation_delivery_v2(
    p_worker_id text,
    p_lease_seconds integer
) RETURNS TABLE (
    dispatch_id uuid,
    workspace_id integer,
    request_id varchar,
    invitation_id varchar,
    attempt_id uuid,
    lease_token uuid,
    recipient_email_sha256 varchar,
    recipient_email_ciphertext text,
    invitation_token_ciphertext text,
    expires_at timestamp with time zone
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_row public.ttl_iean_invitation_delivery_outbox_v2%ROWTYPE;
    v_attempt_id uuid;
    v_lease_token uuid;
    v_attempt_number smallint;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker' THEN
        RAISE EXCEPTION 'D4A_DISPATCHER_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_worker_id IS NULL OR p_worker_id !~ '^[A-Za-z0-9._:-]{1,120}$'
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 600 THEN
        RAISE EXCEPTION 'D4A_DISPATCH_CLAIM_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    -- Fail closed on any request/participant/invitation that is no longer
    -- eligible. Update/lock the outbox first, then its attempt rows; the same
    -- lock order is used by completion and lifecycle triggers.
    WITH cancelled AS (
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2 d
           SET delivery_status='FAILED_FINAL',
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               last_error_type='invitation_source_not_eligible',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=v_now
          FROM public.iean_invitations i
          JOIN public.iean_evidence_requests r
            ON r.request_id=i.request_id
          JOIN public.external_participants p
            ON p.workspace_id=r.workspace_id AND p.participant_id=i.participant_id
         WHERE i.invitation_id=d.invitation_id AND i.request_id=d.request_id
           AND i.participant_id=d.participant_id
           AND r.request_id=d.request_id AND r.workspace_id=d.workspace_id
           AND p.workspace_id=d.workspace_id AND p.participant_id=d.participant_id
           AND (i.status<>'ISSUED' OR r.status<>'ISSUED' OR upper(p.status)<>'ACTIVE'
                OR i.expires_at<=v_now OR r.expires_at<=v_now)
           AND d.delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')
         RETURNING d.workspace_id, d.dispatch_id, d.attempts
    )
    UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
       SET attempt_status='ABANDONED', completed_at=v_now,
           error_type='invitation_source_not_eligible'
      FROM cancelled c
     WHERE a.workspace_id=c.workspace_id AND a.dispatch_id=c.dispatch_id
       AND a.attempt_number=c.attempts AND a.attempt_status='STARTED';

    -- The same audit handling applies if the last permitted lease expires.
    WITH exhausted AS (
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2 d
           SET delivery_status='FAILED_FINAL',
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               last_error_type='max_attempts_exhausted', updated_at=v_now
         WHERE d.attempts>=d.max_attempts
           AND (
                d.delivery_status IN ('PENDING','RETRY_SCHEDULED')
                OR (d.delivery_status='PROCESSING' AND d.lease_expires_at<=v_now)
           )
         RETURNING d.workspace_id, d.dispatch_id, d.attempts
    )
    UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
       SET attempt_status='ABANDONED', completed_at=v_now,
           error_type='max_attempts_exhausted'
      FROM exhausted e
     WHERE a.workspace_id=e.workspace_id AND a.dispatch_id=e.dispatch_id
       AND a.attempt_number=e.attempts AND a.attempt_status='STARTED';

    SELECT d.* INTO v_row
      FROM public.ttl_iean_invitation_delivery_outbox_v2 d
      JOIN public.iean_invitations i ON i.invitation_id=d.invitation_id
     JOIN public.iean_evidence_requests r
       ON r.request_id=d.request_id AND r.workspace_id=d.workspace_id
     JOIN public.external_participants p
       ON p.workspace_id=d.workspace_id AND p.participant_id=d.participant_id
     WHERE d.attempts<d.max_attempts
       AND i.status='ISSUED' AND r.status='ISSUED' AND upper(p.status)='ACTIVE'
       AND i.expires_at>v_now AND r.expires_at>v_now
       AND d.next_attempt_at<=v_now
       AND (
            d.delivery_status IN ('PENDING','RETRY_SCHEDULED')
            OR (d.delivery_status='PROCESSING' AND d.lease_expires_at<=v_now)
       )
     ORDER BY d.next_attempt_at, d.created_at, d.dispatch_id
     LIMIT 1
     FOR UPDATE OF d SKIP LOCKED;
    IF NOT FOUND THEN
        RETURN;
    END IF;

    IF v_row.delivery_status='PROCESSING' THEN
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='ABANDONED', completed_at=v_now,
               error_type='worker_lease_expired'
         WHERE workspace_id=v_row.workspace_id AND dispatch_id=v_row.dispatch_id
           AND attempt_number=v_row.attempts AND attempt_status='STARTED';
    END IF;

    v_attempt_number := v_row.attempts + 1;
    v_attempt_id := gen_random_uuid();
    v_lease_token := gen_random_uuid();

    UPDATE public.ttl_iean_invitation_delivery_outbox_v2
       SET delivery_status='PROCESSING', attempts=v_attempt_number,
           lease_owner=p_worker_id, lease_token=v_lease_token,
           lease_expires_at=v_now + make_interval(secs=>p_lease_seconds),
           updated_at=v_now
     WHERE dispatch_id=v_row.dispatch_id;

    INSERT INTO public.ttl_iean_invitation_delivery_attempts_v2 (
        attempt_id, workspace_id, dispatch_id, attempt_number,
        lease_token, worker_id, provider, attempt_status, started_at
    ) VALUES (
        v_attempt_id, v_row.workspace_id, v_row.dispatch_id, v_attempt_number,
        v_lease_token, p_worker_id, 'RESEND', 'STARTED', v_now
    );

    RETURN QUERY SELECT v_row.dispatch_id, v_row.workspace_id, v_row.request_id,
        v_row.invitation_id, v_attempt_id, v_lease_token,
        v_row.recipient_email_sha256, v_row.recipient_email_ciphertext,
        v_row.invitation_token_ciphertext,
        (SELECT i.expires_at FROM public.iean_invitations i WHERE i.invitation_id=v_row.invitation_id);
END;
$function$;

CREATE FUNCTION public.ttl_iean_complete_invitation_delivery_v2(
    p_dispatch_id uuid,
    p_attempt_id uuid,
    p_lease_token uuid,
    p_result_code text,
    p_provider_message_id text,
    p_provider_status_code integer,
    p_error_type text
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_row public.ttl_iean_invitation_delivery_outbox_v2%ROWTYPE;
    v_attempt public.ttl_iean_invitation_delivery_attempts_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
    v_next_status text;
    v_delay_seconds integer;
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker' THEN
        RAISE EXCEPTION 'D4A_DISPATCHER_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_dispatch_id IS NULL OR p_attempt_id IS NULL OR p_lease_token IS NULL
       OR p_result_code NOT IN ('ACCEPTED_BY_PROVIDER','RETRYABLE_FAILURE','PERMANENT_FAILURE')
       OR (p_provider_message_id IS NOT NULL AND p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$')
       OR (p_provider_status_code IS NOT NULL AND p_provider_status_code NOT BETWEEN 100 AND 599)
       OR (p_error_type IS NOT NULL AND p_error_type !~ '^[a-z0-9_]{1,80}$') THEN
        RAISE EXCEPTION 'D4A_DISPATCH_COMPLETION_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT d.* INTO v_row
      FROM public.ttl_iean_invitation_delivery_outbox_v2 d
     WHERE d.dispatch_id=p_dispatch_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF v_row.delivery_status='ACCEPTED_BY_PROVIDER' THEN
        RETURN true;
    END IF;
    IF v_row.delivery_status<>'PROCESSING' OR v_row.lease_token IS DISTINCT FROM p_lease_token THEN
        RETURN false;
    END IF;

    SELECT a.* INTO v_attempt
      FROM public.ttl_iean_invitation_delivery_attempts_v2 a
     WHERE a.attempt_id=p_attempt_id AND a.workspace_id=v_row.workspace_id
       AND a.dispatch_id=v_row.dispatch_id AND a.lease_token=p_lease_token
       AND a.attempt_status='STARTED'
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;

    IF p_result_code='ACCEPTED_BY_PROVIDER' THEN
        v_next_status := 'ACCEPTED_BY_PROVIDER';
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2
           SET delivery_status=v_next_status, accepted_at=coalesce(accepted_at,v_now),
               provider_message_id=p_provider_message_id,
               provider_status_code=p_provider_status_code, last_error_type=NULL,
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=v_now
         WHERE dispatch_id=v_row.dispatch_id;
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='ACCEPTED_BY_PROVIDER', provider_message_id=p_provider_message_id,
               provider_status_code=p_provider_status_code, error_type=NULL, completed_at=v_now
         WHERE attempt_id=p_attempt_id;
    ELSIF p_result_code='PERMANENT_FAILURE' OR v_row.attempts>=v_row.max_attempts THEN
        v_next_status := 'FAILED_FINAL';
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2
           SET delivery_status=v_next_status, provider_status_code=p_provider_status_code,
               last_error_type=coalesce(p_error_type,'provider_permanent_failure'),
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=v_now
         WHERE dispatch_id=v_row.dispatch_id;
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='PERMANENT_FAILURE', provider_status_code=p_provider_status_code,
               error_type=coalesce(p_error_type,'provider_permanent_failure'), completed_at=v_now
         WHERE attempt_id=p_attempt_id;
    ELSE
        v_next_status := 'RETRY_SCHEDULED';
        v_delay_seconds := least(3600, (15 * power(2, greatest(0,v_row.attempts-1)))::integer);
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2
           SET delivery_status=v_next_status, next_attempt_at=v_now + make_interval(secs=>v_delay_seconds),
               provider_status_code=p_provider_status_code,
               last_error_type=coalesce(p_error_type,'provider_transient_failure'),
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=v_now
         WHERE dispatch_id=v_row.dispatch_id;
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='RETRYABLE_FAILURE', provider_status_code=p_provider_status_code,
               error_type=coalesce(p_error_type,'provider_transient_failure'), completed_at=v_now
         WHERE attempt_id=p_attempt_id;
    END IF;
    RETURN true;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_iean_cancel_pending_invitation_delivery_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_iean_cancel_request_invitation_delivery_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_iean_cancel_participant_invitation_delivery_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_iean_invitation_issue_context_v2(integer,character varying,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_iean_claim_next_invitation_delivery_v2(text,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_iean_invitation_issue_context_v2(integer,character varying,integer) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_iean_claim_next_invitation_delivery_v2(text,integer) TO ttl_notifications_dispatcher;
GRANT EXECUTE ON FUNCTION public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text) TO ttl_notifications_dispatcher;

COMMIT;
