-- NOTIFICATIONS-01C delivery foundation. Run only after 005 passes.
-- Creates inbox + email outbox + delivery-attempt ledger, dedicated worker roles,
-- and three narrowly scoped SECURITY DEFINER functions.
-- Provider acceptance is NOT mailbox delivery. No provider webhook is added here.
BEGIN;

DO $ttl_notifications_01c_preconditions$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01C must be applied by neondb_owner';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)) THEN
        RAISE EXCEPTION 'neondb_owner must have BYPASSRLS or superuser privilege for the fixed-search-path SECURITY DEFINER functions';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND (rolsuper OR rolcreaterole)) THEN
        RAISE EXCEPTION 'neondb_owner must be able to create the dedicated dispatcher roles';
    END IF;
    IF NOT has_schema_privilege(current_user,'public','CREATE') THEN
        RAISE EXCEPTION 'neondb_owner lacks CREATE privilege on public schema';
    END IF;
    IF current_setting('server_version_num')::integer < 160000 THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01C requires PostgreSQL 16 or newer';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='users' AND column_name='email_verified' AND data_type='boolean') THEN
        RAISE EXCEPTION 'users.email_verified boolean column is missing';
    END IF;
    IF to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
       OR to_regclass('public.ttl_workspace_notification_policies_v2') IS NULL
       OR to_regclass('public.ttl_user_notification_preferences_v2') IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B persistence tables are missing';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid=to_regclass('public.ttl_notification_event_receipts_v2') AND c.relrowsecurity AND c.relforcerowsecurity)
       OR NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid=to_regclass('public.ttl_workspace_notification_policies_v2') AND c.relrowsecurity AND c.relforcerowsecurity)
       OR NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid=to_regclass('public.ttl_user_notification_preferences_v2') AND c.relrowsecurity AND c.relforcerowsecurity) THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B tables must all have enabled and forced RLS';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='users' AND column_name='email')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='workspace_memberships' AND column_name='membership_status')
       OR (SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_workspace_notification_policies_v2' AND column_name IN ('notifications_enabled','in_app_enabled','email_enabled')) <> 3
       OR (SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_user_notification_preferences_v2' AND column_name IN ('in_app_enabled','email_enabled')) <> 2 THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B required policy, preference, membership or user columns are missing';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conrelid=to_regclass('public.workspace_memberships') AND c.contype='u' AND c.conname='uq_workspace_membership_workspace_user' AND pg_get_constraintdef(c.oid) ILIKE '%UNIQUE (workspace_id, user_id)%') THEN
        RAISE EXCEPTION 'workspace_memberships composite workspace/user unique key is missing';
    END IF;
    IF NOT has_schema_privilege('neondb_owner','public','USAGE')
       OR NOT has_table_privilege('neondb_owner','public.workspace_memberships','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.users','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_event_receipts_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_workspace_notification_policies_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_user_notification_preferences_v2','SELECT') THEN
        RAISE EXCEPTION 'neondb_owner lacks required schema/table privileges for fixed-path SECURITY DEFINER functions';
    END IF;
    -- The dispatcher roles must not exist before this migration (checked below).
    -- Resolve memberships through catalog OIDs so an absent role name cannot raise
    -- SQLSTATE 42704 before the migration gets to its explicit absence guard.
    IF EXISTS (
        SELECT 1
        FROM pg_roles runtime_role
        CROSS JOIN pg_roles dispatcher_role
        WHERE runtime_role.rolname = 'ttl_app_runtime'
          AND dispatcher_role.rolname IN (
              'ttl_notifications_dispatcher',
              'ttl_notifications_dispatcher_worker'
          )
          AND pg_has_role(runtime_role.oid, dispatcher_role.oid, 'MEMBER')
    ) THEN
        RAISE EXCEPTION 'ttl_app_runtime must not be a member of Notifications dispatcher roles';
    END IF;
    IF to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL
       OR to_regclass('public.ttl_notification_delivery_outbox_v2') IS NOT NULL
       OR to_regclass('public.ttl_notification_delivery_attempts_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01C target tables already exist; inspect before applying';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('ttl_notifications_dispatcher','ttl_notifications_dispatcher_worker')) THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01C dispatcher role already exists; inspect before applying';
    END IF;
    IF to_regprocedure('public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)') IS NOT NULL
       OR to_regprocedure('public.ttl_notifications_claim_next_email_delivery_v2(text,integer)') IS NOT NULL
       OR to_regprocedure('public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)') IS NOT NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01C delivery function already exists; inspect before applying';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
        RAISE EXCEPTION 'ttl_app_runtime missing or has unsafe elevated attributes';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_roles e
        WHERE (e.rolsuper OR e.rolbypassrls)
          AND pg_has_role('ttl_app_runtime', e.oid, 'MEMBER')
    ) THEN
        RAISE EXCEPTION 'ttl_app_runtime must not be a member of any superuser or BYPASSRLS role';
    END IF;
END;
$ttl_notifications_01c_preconditions$;

CREATE TABLE public.ttl_notifications_inbox_v2 (
    notification_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    receipt_id uuid NOT NULL,
    recipient_user_id integer NOT NULL,
    template_key varchar(64) NOT NULL DEFAULT 'workspace_notice_v1',
    title_text varchar(160) NOT NULL,
    summary_text text NOT NULL,
    in_app_visible boolean NOT NULL DEFAULT true,
    recipient_state varchar(16) NOT NULL DEFAULT 'UNREAD',
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz NULL,
    archived_at timestamptz NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_notifications_inbox_v2 PRIMARY KEY (notification_id),
    CONSTRAINT uq_ttl_notifications_inbox_workspace_id_v2 UNIQUE (workspace_id, notification_id),
    CONSTRAINT uq_ttl_notifications_inbox_recipient_event_v2 UNIQUE (workspace_id, receipt_id, recipient_user_id),
    CONSTRAINT fk_ttl_notifications_inbox_receipt_v2
        FOREIGN KEY (workspace_id, receipt_id)
        REFERENCES public.ttl_notification_event_receipts_v2(workspace_id, receipt_id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_notifications_inbox_membership_v2
        FOREIGN KEY (workspace_id, recipient_user_id)
        REFERENCES public.workspace_memberships(workspace_id, user_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_notifications_inbox_template_v2 CHECK (template_key = 'workspace_notice_v1'),
    CONSTRAINT ck_ttl_notifications_inbox_title_v2 CHECK (length(btrim(title_text)) BETWEEN 1 AND 160 AND title_text !~ '[[:cntrl:]]'),
    CONSTRAINT ck_ttl_notifications_inbox_summary_v2 CHECK (length(btrim(summary_text)) BETWEEN 1 AND 1000),
    CONSTRAINT ck_ttl_notifications_inbox_state_v2 CHECK (recipient_state IN ('UNREAD','READ','ARCHIVED')),
    CONSTRAINT ck_ttl_notifications_inbox_state_timestamps_v2 CHECK (
        (recipient_state='UNREAD' AND read_at IS NULL AND archived_at IS NULL) OR
        (recipient_state='READ' AND read_at IS NOT NULL AND archived_at IS NULL) OR
        (recipient_state='ARCHIVED' AND archived_at IS NOT NULL)
    )
);
CREATE INDEX ix_ttl_notifications_inbox_recipient_created_v2
    ON public.ttl_notifications_inbox_v2 (workspace_id, recipient_user_id, created_at DESC);
CREATE INDEX ix_ttl_notifications_inbox_workspace_receipt_v2
    ON public.ttl_notifications_inbox_v2 (workspace_id, receipt_id);

CREATE TABLE public.ttl_notification_delivery_outbox_v2 (
    delivery_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    notification_id uuid NOT NULL,
    channel varchar(16) NOT NULL DEFAULT 'EMAIL',
    provider varchar(24) NOT NULL DEFAULT 'RESEND',
    delivery_status varchar(32) NOT NULL DEFAULT 'PENDING',
    attempt_count smallint NOT NULL DEFAULT 0,
    max_attempts smallint NOT NULL DEFAULT 8,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    lease_owner varchar(120) NULL,
    lease_token uuid NULL,
    lease_expires_at timestamptz NULL,
    provider_message_id varchar(128) NULL,
    provider_status_code integer NULL,
    accepted_at timestamptz NULL,
    last_error_type varchar(80) NULL,
    suppression_reason varchar(48) NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_notification_delivery_outbox_v2 PRIMARY KEY (delivery_id),
    CONSTRAINT uq_ttl_notification_delivery_outbox_workspace_id_v2 UNIQUE (workspace_id, delivery_id),
    CONSTRAINT uq_ttl_notification_delivery_outbox_channel_v2 UNIQUE (workspace_id, notification_id, channel),
    CONSTRAINT fk_ttl_notification_delivery_outbox_inbox_v2
        FOREIGN KEY (workspace_id, notification_id)
        REFERENCES public.ttl_notifications_inbox_v2(workspace_id, notification_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_notification_delivery_channel_v2 CHECK (channel = 'EMAIL'),
    CONSTRAINT ck_ttl_notification_delivery_provider_v2 CHECK (provider = 'RESEND'),
    CONSTRAINT ck_ttl_notification_delivery_status_v2
        CHECK (delivery_status IN ('PENDING','PROCESSING','RETRY_SCHEDULED','ACCEPTED_BY_PROVIDER','FAILED_FINAL','SUPPRESSED')),
    CONSTRAINT ck_ttl_notification_delivery_attempt_count_v2 CHECK (attempt_count >= 0 AND attempt_count <= 12),
    CONSTRAINT ck_ttl_notification_delivery_max_attempts_v2 CHECK (max_attempts BETWEEN 1 AND 12),
    CONSTRAINT ck_ttl_notification_delivery_attempt_count_max_v2 CHECK (attempt_count <= max_attempts),
    CONSTRAINT ck_ttl_notification_delivery_suppression_v2
        CHECK (suppression_reason IS NULL OR suppression_reason IN ('WORKSPACE_NOTIFICATIONS_DISABLED','WORKSPACE_EMAIL_DISABLED','RECIPIENT_EMAIL_DISABLED','RECIPIENT_EMAIL_UNVERIFIED','RECIPIENT_MEMBERSHIP_INACTIVE')),
    CONSTRAINT ck_ttl_notification_delivery_provider_message_v2
        CHECK (provider_message_id IS NULL OR provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    CONSTRAINT ck_ttl_notification_delivery_error_type_v2
        CHECK (last_error_type IS NULL OR last_error_type ~ '^[a-z0-9_]{1,80}$'),
    CONSTRAINT ck_ttl_notification_delivery_status_code_v2
        CHECK (provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599),
    CONSTRAINT ck_ttl_notification_delivery_lease_state_v2 CHECK (
        (delivery_status='PROCESSING' AND lease_owner IS NOT NULL AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL) OR
        (delivery_status<>'PROCESSING' AND lease_owner IS NULL AND lease_token IS NULL AND lease_expires_at IS NULL)
    ),
    CONSTRAINT ck_ttl_notification_delivery_accepted_state_v2 CHECK (
        (delivery_status='ACCEPTED_BY_PROVIDER' AND accepted_at IS NOT NULL) OR
        (delivery_status<>'ACCEPTED_BY_PROVIDER' AND accepted_at IS NULL)
    ),
    CONSTRAINT ck_ttl_notification_delivery_suppression_state_v2 CHECK (
        (delivery_status='SUPPRESSED' AND suppression_reason IS NOT NULL) OR
        (delivery_status<>'SUPPRESSED' AND suppression_reason IS NULL)
    )
);
CREATE INDEX ix_ttl_notification_delivery_queue_v2
    ON public.ttl_notification_delivery_outbox_v2 (delivery_status, next_attempt_at, created_at)
    WHERE delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING');
CREATE INDEX ix_ttl_notification_delivery_lease_v2
    ON public.ttl_notification_delivery_outbox_v2 (lease_expires_at)
    WHERE delivery_status='PROCESSING';

CREATE TABLE public.ttl_notification_delivery_attempts_v2 (
    attempt_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    delivery_id uuid NOT NULL,
    attempt_number smallint NOT NULL,
    lease_token uuid NOT NULL,
    worker_id varchar(120) NOT NULL,
    provider varchar(24) NOT NULL DEFAULT 'RESEND',
    attempt_status varchar(32) NOT NULL DEFAULT 'STARTED',
    provider_message_id varchar(128) NULL,
    provider_status_code integer NULL,
    error_type varchar(80) NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz NULL,
    CONSTRAINT pk_ttl_notification_delivery_attempts_v2 PRIMARY KEY (attempt_id),
    CONSTRAINT uq_ttl_notification_delivery_attempt_workspace_id_v2 UNIQUE (workspace_id, attempt_id),
    CONSTRAINT uq_ttl_notification_delivery_attempt_number_v2 UNIQUE (workspace_id, delivery_id, attempt_number),
    CONSTRAINT fk_ttl_notification_delivery_attempt_outbox_v2
        FOREIGN KEY (workspace_id, delivery_id)
        REFERENCES public.ttl_notification_delivery_outbox_v2(workspace_id, delivery_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_notification_delivery_attempt_number_v2 CHECK (attempt_number BETWEEN 1 AND 12),
    CONSTRAINT ck_ttl_notification_delivery_attempt_provider_v2 CHECK (provider='RESEND'),
    CONSTRAINT ck_ttl_notification_delivery_attempt_status_v2
        CHECK (attempt_status IN ('STARTED','ACCEPTED_BY_PROVIDER','RETRYABLE_FAILURE','PERMANENT_FAILURE','ABANDONED')),
    CONSTRAINT ck_ttl_notification_delivery_attempt_worker_v2 CHECK (worker_id ~ '^[A-Za-z0-9._:-]{1,120}$'),
    CONSTRAINT ck_ttl_notification_delivery_attempt_provider_message_v2
        CHECK (provider_message_id IS NULL OR provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    CONSTRAINT ck_ttl_notification_delivery_attempt_error_type_v2
        CHECK (error_type IS NULL OR error_type ~ '^[a-z0-9_]{1,80}$'),
    CONSTRAINT ck_ttl_notification_delivery_attempt_status_code_v2
        CHECK (provider_status_code IS NULL OR provider_status_code BETWEEN 100 AND 599),
    CONSTRAINT ck_ttl_notification_delivery_attempt_completion_v2 CHECK (
        (attempt_status='STARTED' AND completed_at IS NULL) OR
        (attempt_status<>'STARTED' AND completed_at IS NOT NULL)
    )
);
CREATE INDEX ix_ttl_notification_delivery_attempts_delivery_v2
    ON public.ttl_notification_delivery_attempts_v2 (workspace_id, delivery_id, attempt_number);

-- Tenant-owned records are enabled AND forced under RLS.
ALTER TABLE public.ttl_notifications_inbox_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notifications_inbox_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_delivery_outbox_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_delivery_outbox_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_delivery_attempts_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_delivery_attempts_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_notifications_inbox_recipient_select_v2
ON public.ttl_notifications_inbox_v2 FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND recipient_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND in_app_visible = true
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=ttl_notifications_inbox_v2.workspace_id
          AND m.user_id=ttl_notifications_inbox_v2.recipient_user_id
          AND m.membership_status='active'
    )
);
CREATE POLICY ttl_notifications_inbox_recipient_update_v2
ON public.ttl_notifications_inbox_v2 FOR UPDATE TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND recipient_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND in_app_visible = true
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=ttl_notifications_inbox_v2.workspace_id
          AND m.user_id=ttl_notifications_inbox_v2.recipient_user_id
          AND m.membership_status='active'
    )
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND recipient_user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
    AND in_app_visible = true
    AND EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=ttl_notifications_inbox_v2.workspace_id
          AND m.user_id=ttl_notifications_inbox_v2.recipient_user_id
          AND m.membership_status='active'
    )
);
-- No direct policies or table grants for the API/worker on outbox or attempts.

-- Functional capability role has EXECUTE privileges only; login worker has no table grants.
CREATE ROLE ttl_notifications_dispatcher NOLOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE ttl_notifications_dispatcher_worker LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 2;
GRANT ttl_notifications_dispatcher TO ttl_notifications_dispatcher_worker WITH INHERIT TRUE, SET FALSE;
GRANT USAGE ON SCHEMA public TO ttl_notifications_dispatcher;
ALTER ROLE ttl_notifications_dispatcher_worker SET search_path = pg_catalog, public;
ALTER ROLE ttl_notifications_dispatcher_worker SET statement_timeout = '30s';

REVOKE ALL PRIVILEGES ON TABLE public.ttl_notifications_inbox_v2 FROM PUBLIC, ttl_app_runtime, ttl_notifications_dispatcher, ttl_notifications_dispatcher_worker;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_delivery_outbox_v2 FROM PUBLIC, ttl_app_runtime, ttl_notifications_dispatcher, ttl_notifications_dispatcher_worker;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_delivery_attempts_v2 FROM PUBLIC, ttl_app_runtime, ttl_notifications_dispatcher, ttl_notifications_dispatcher_worker;
GRANT SELECT ON TABLE public.ttl_notifications_inbox_v2 TO ttl_app_runtime;
GRANT UPDATE (recipient_state, read_at, archived_at, updated_at) ON TABLE public.ttl_notifications_inbox_v2 TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_enqueue_recipient_v2(
    p_workspace_id integer,
    p_receipt_id uuid,
    p_recipient_user_id integer,
    p_template_key text,
    p_title_text text,
    p_summary_text text
)
RETURNS TABLE(result_code text, notification_id uuid, email_delivery_id uuid)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_enqueue$
DECLARE
    v_actor_user_id integer;
    v_actor_active boolean;
    v_recipient_active boolean;
    v_workspace_notifications_enabled boolean;
    v_workspace_in_app_enabled boolean;
    v_workspace_email_enabled boolean;
    v_user_in_app_enabled boolean;
    v_user_email_enabled boolean;
    v_email_verified boolean;
    v_notification_id uuid;
    v_email_delivery_id uuid;
    v_in_app_visible boolean;
    v_email_eligible boolean;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_CALLER_NOT_ALLOWED';
    END IF;
    IF p_workspace_id IS NULL OR p_recipient_user_id IS NULL OR p_receipt_id IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_REQUIRED_ID_MISSING';
    END IF;
    IF COALESCE(NULLIF(current_setting('ttl.workspace_id', true), '')::integer, -1) <> p_workspace_id THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_WORKSPACE_CONTEXT_MISMATCH';
    END IF;
    v_actor_user_id := COALESCE(NULLIF(current_setting('ttl.user_id', true), '')::integer, -1);
    IF v_actor_user_id <= 0 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_VERIFIED_ACTOR_REQUIRED';
    END IF;
    IF p_template_key IS DISTINCT FROM 'workspace_notice_v1'
       OR length(btrim(COALESCE(p_title_text,''))) NOT BETWEEN 1 AND 160
       OR length(btrim(COALESCE(p_summary_text,''))) NOT BETWEEN 1 AND 1000
       OR COALESCE(p_title_text,'') ~ '[[:cntrl:]]' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_RENDER_FIELDS_INVALID';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=p_workspace_id AND m.user_id=v_actor_user_id AND m.membership_status='active'
    ) INTO v_actor_active;
    IF NOT v_actor_active THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_ACTOR_NOT_ACTIVE_MEMBER';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
        WHERE m.workspace_id=p_workspace_id AND m.user_id=p_recipient_user_id AND m.membership_status='active'
    ) INTO v_recipient_active;
    IF NOT v_recipient_active THEN
        RETURN QUERY SELECT 'SUPPRESSED_RECIPIENT_MEMBERSHIP'::text, NULL::uuid, NULL::uuid;
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.ttl_notification_event_receipts_v2 r
        WHERE r.workspace_id=p_workspace_id AND r.receipt_id=p_receipt_id
    ) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_ENQUEUE_EVENT_RECEIPT_NOT_FOUND';
    END IF;
    SELECT COALESCE(p.notifications_enabled,true), COALESCE(p.in_app_enabled,true), COALESCE(p.email_enabled,false)
      INTO v_workspace_notifications_enabled, v_workspace_in_app_enabled, v_workspace_email_enabled
      FROM (SELECT 1) seed LEFT JOIN public.ttl_workspace_notification_policies_v2 p ON p.workspace_id=p_workspace_id;
    SELECT COALESCE(p.in_app_enabled,true), COALESCE(p.email_enabled,false)
      INTO v_user_in_app_enabled, v_user_email_enabled
      FROM (SELECT 1) seed LEFT JOIN public.ttl_user_notification_preferences_v2 p
        ON p.workspace_id=p_workspace_id AND p.user_id=p_recipient_user_id;
    IF NOT v_workspace_notifications_enabled THEN
        RETURN QUERY SELECT 'SUPPRESSED_WORKSPACE_POLICY'::text, NULL::uuid, NULL::uuid;
        RETURN;
    END IF;
    v_in_app_visible := v_workspace_in_app_enabled AND v_user_in_app_enabled;
    v_email_eligible := v_workspace_email_enabled AND v_user_email_enabled;
    IF NOT v_in_app_visible AND NOT v_email_eligible THEN
        RETURN QUERY SELECT 'SUPPRESSED_RECIPIENT_PREFERENCES'::text, NULL::uuid, NULL::uuid;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notifications_inbox_v2 (
        workspace_id, receipt_id, recipient_user_id, template_key,
        title_text, summary_text, in_app_visible, recipient_state
    ) VALUES (
        p_workspace_id, p_receipt_id, p_recipient_user_id, p_template_key,
        btrim(p_title_text), btrim(p_summary_text), v_in_app_visible, 'UNREAD'
    )
    ON CONFLICT (workspace_id, receipt_id, recipient_user_id) DO NOTHING
    RETURNING ttl_notifications_inbox_v2.notification_id INTO v_notification_id;

    IF v_notification_id IS NULL THEN
        SELECT n.notification_id INTO v_notification_id
        FROM public.ttl_notifications_inbox_v2 n
        WHERE n.workspace_id=p_workspace_id AND n.receipt_id=p_receipt_id AND n.recipient_user_id=p_recipient_user_id;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_notification_id, NULL::uuid;
        RETURN;
    END IF;

    IF v_email_eligible THEN
        SELECT u.email_verified INTO v_email_verified
        FROM public.users u WHERE u.id=p_recipient_user_id;
        INSERT INTO public.ttl_notification_delivery_outbox_v2 (
            workspace_id, notification_id, channel, provider, delivery_status, suppression_reason
        ) VALUES (
            p_workspace_id, v_notification_id, 'EMAIL', 'RESEND',
            CASE WHEN COALESCE(v_email_verified,false) THEN 'PENDING' ELSE 'SUPPRESSED' END,
            CASE WHEN COALESCE(v_email_verified,false) THEN NULL ELSE 'RECIPIENT_EMAIL_UNVERIFIED' END
        )
        ON CONFLICT (workspace_id, notification_id, channel) DO NOTHING
        RETURNING ttl_notification_delivery_outbox_v2.delivery_id INTO v_email_delivery_id;
    END IF;
    RETURN QUERY SELECT 'CREATED'::text, v_notification_id, v_email_delivery_id;
END;
$ttl_notifications_enqueue$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_claim_next_email_delivery_v2(
    p_worker_id text,
    p_lease_seconds integer DEFAULT 180
)
RETURNS TABLE(
    out_delivery_id uuid,
    out_notification_id uuid,
    out_workspace_id integer,
    out_recipient_user_id integer,
    out_attempt_id uuid,
    out_attempt_number smallint,
    out_lease_token uuid,
    out_recipient_email text,
    out_template_key text,
    out_title_text text,
    out_summary_text text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_claim$
DECLARE
    v_delivery_id uuid;
    v_workspace_id integer;
    v_notification_id uuid;
    v_current_status text;
    v_attempt_count smallint;
    v_max_attempts smallint;
    v_old_lease_token uuid;
    v_member_status text;
    v_email text;
    v_email_verified boolean;
    v_workspace_notifications_enabled boolean;
    v_workspace_email_enabled boolean;
    v_user_email_enabled boolean;
    v_template_key text;
    v_title_text text;
    v_summary_text text;
    v_suppression_reason text;
    v_new_lease_token uuid;
    v_attempt_id uuid;
    v_attempt_number smallint;
    v_scanned integer := 0;
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker'
       OR NOT pg_has_role(session_user, 'ttl_notifications_dispatcher', 'MEMBER') THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_CALLER_NOT_ALLOWED';
    END IF;
    IF p_worker_id IS NULL OR p_worker_id !~ '^[A-Za-z0-9._:-]{1,120}$'
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 600 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_CLAIM_ARGUMENT_INVALID';
    END IF;

    WHILE v_scanned < 50 LOOP
        v_scanned := v_scanned + 1;
        SELECT o.delivery_id, o.workspace_id, o.notification_id, o.delivery_status,
               o.attempt_count, o.max_attempts, o.lease_token
          INTO v_delivery_id, v_workspace_id, v_notification_id, v_current_status,
               v_attempt_count, v_max_attempts, v_old_lease_token
        FROM public.ttl_notification_delivery_outbox_v2 o
        WHERE (
            (o.delivery_status IN ('PENDING','RETRY_SCHEDULED') AND o.next_attempt_at <= now())
            OR (o.delivery_status='PROCESSING' AND o.lease_expires_at < now())
        )
        ORDER BY o.next_attempt_at, o.created_at, o.delivery_id
        LIMIT 1
        FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN
            RETURN;
        END IF;

        IF v_current_status='PROCESSING' AND v_old_lease_token IS NOT NULL THEN
            UPDATE public.ttl_notification_delivery_attempts_v2 a
               SET attempt_status='ABANDONED', error_type='lease_expired', completed_at=now()
             WHERE a.workspace_id=v_workspace_id AND a.delivery_id=v_delivery_id
               AND a.lease_token=v_old_lease_token AND a.attempt_status='STARTED';
        END IF;

        IF v_attempt_count >= v_max_attempts THEN
            UPDATE public.ttl_notification_delivery_outbox_v2 o
               SET delivery_status='FAILED_FINAL', last_error_type='attempt_limit_exceeded',
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=now()
             WHERE o.workspace_id=v_workspace_id AND o.delivery_id=v_delivery_id;
            CONTINUE;
        END IF;

        SELECT m.membership_status, u.email, u.email_verified,
               COALESCE(wp.notifications_enabled,true), COALESCE(wp.email_enabled,false),
               COALESCE(up.email_enabled,false), n.template_key, n.title_text, n.summary_text
          INTO v_member_status, v_email, v_email_verified,
               v_workspace_notifications_enabled, v_workspace_email_enabled,
               v_user_email_enabled, v_template_key, v_title_text, v_summary_text
        FROM public.ttl_notifications_inbox_v2 n
        LEFT JOIN public.workspace_memberships m
          ON m.workspace_id=n.workspace_id AND m.user_id=n.recipient_user_id
        LEFT JOIN public.users u ON u.id=n.recipient_user_id
        LEFT JOIN public.ttl_workspace_notification_policies_v2 wp ON wp.workspace_id=n.workspace_id
        LEFT JOIN public.ttl_user_notification_preferences_v2 up
          ON up.workspace_id=n.workspace_id AND up.user_id=n.recipient_user_id
        WHERE n.workspace_id=v_workspace_id AND n.notification_id=v_notification_id;

        v_suppression_reason := CASE
            WHEN v_member_status IS DISTINCT FROM 'active' THEN 'RECIPIENT_MEMBERSHIP_INACTIVE'
            WHEN COALESCE(v_workspace_notifications_enabled,false)=false THEN 'WORKSPACE_NOTIFICATIONS_DISABLED'
            WHEN COALESCE(v_workspace_email_enabled,false)=false THEN 'WORKSPACE_EMAIL_DISABLED'
            WHEN COALESCE(v_user_email_enabled,false)=false THEN 'RECIPIENT_EMAIL_DISABLED'
            WHEN COALESCE(v_email_verified,false)=false OR v_email IS NULL THEN 'RECIPIENT_EMAIL_UNVERIFIED'
            ELSE NULL
        END;
        IF v_suppression_reason IS NOT NULL THEN
            UPDATE public.ttl_notification_delivery_outbox_v2 o
               SET delivery_status='SUPPRESSED', suppression_reason=v_suppression_reason,
                   lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=now()
             WHERE o.workspace_id=v_workspace_id AND o.delivery_id=v_delivery_id;
            CONTINUE;
        END IF;

        v_attempt_number := v_attempt_count + 1;
        v_new_lease_token := gen_random_uuid();
        v_attempt_id := gen_random_uuid();
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='PROCESSING', attempt_count=v_attempt_number,
               lease_owner=p_worker_id, lease_token=v_new_lease_token,
               lease_expires_at=now() + make_interval(secs => p_lease_seconds),
               next_attempt_at=now(), updated_at=now(), suppression_reason=NULL
         WHERE o.workspace_id=v_workspace_id AND o.delivery_id=v_delivery_id;
        INSERT INTO public.ttl_notification_delivery_attempts_v2 (
            attempt_id, workspace_id, delivery_id, attempt_number, lease_token,
            worker_id, provider, attempt_status
        ) VALUES (
            v_attempt_id, v_workspace_id, v_delivery_id, v_attempt_number,
            v_new_lease_token, p_worker_id, 'RESEND', 'STARTED'
        );

        RETURN QUERY SELECT v_delivery_id, v_notification_id, v_workspace_id,
                            (SELECT n.recipient_user_id FROM public.ttl_notifications_inbox_v2 n
                             WHERE n.workspace_id=v_workspace_id AND n.notification_id=v_notification_id),
                            v_attempt_id, v_attempt_number, v_new_lease_token,
                            v_email, v_template_key, v_title_text, v_summary_text;
        RETURN;
    END LOOP;
    RETURN;
END;
$ttl_notifications_claim$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_complete_email_delivery_v2(
    p_delivery_id uuid,
    p_attempt_id uuid,
    p_lease_token uuid,
    p_result_code text,
    p_provider_message_id text DEFAULT NULL,
    p_provider_status_code integer DEFAULT NULL,
    p_error_type text DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_complete$
DECLARE
    v_workspace_id integer;
    v_attempt_number smallint;
    v_max_attempts smallint;
    v_status text;
    v_delay integer;
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker'
       OR NOT pg_has_role(session_user, 'ttl_notifications_dispatcher', 'MEMBER') THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_CALLER_NOT_ALLOWED';
    END IF;
    IF p_delivery_id IS NULL OR p_attempt_id IS NULL OR p_lease_token IS NULL
       OR p_result_code IS NULL OR p_result_code NOT IN ('ACCEPTED_BY_PROVIDER','RETRYABLE_FAILURE','PERMANENT_FAILURE')
       OR (p_provider_message_id IS NOT NULL AND p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$')
       OR (p_provider_status_code IS NOT NULL AND p_provider_status_code NOT BETWEEN 100 AND 599)
       OR (p_error_type IS NOT NULL AND p_error_type !~ '^[a-z0-9_]{1,80}$') THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_RESULT_ARGUMENT_INVALID';
    END IF;

    SELECT o.workspace_id, o.attempt_count, o.max_attempts
      INTO v_workspace_id, v_attempt_number, v_max_attempts
    FROM public.ttl_notification_delivery_outbox_v2 o
    WHERE o.delivery_id=p_delivery_id AND o.delivery_status='PROCESSING' AND o.lease_token=p_lease_token
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_LEASE_STALE';
    END IF;

    UPDATE public.ttl_notification_delivery_attempts_v2 a
       SET attempt_status=CASE p_result_code
             WHEN 'ACCEPTED_BY_PROVIDER' THEN 'ACCEPTED_BY_PROVIDER'
             WHEN 'RETRYABLE_FAILURE' THEN 'RETRYABLE_FAILURE'
             ELSE 'PERMANENT_FAILURE' END,
           provider_message_id=p_provider_message_id,
           provider_status_code=p_provider_status_code,
           error_type=p_error_type,
           completed_at=now()
     WHERE a.workspace_id=v_workspace_id AND a.delivery_id=p_delivery_id
       AND a.attempt_id=p_attempt_id AND a.lease_token=p_lease_token
       AND a.attempt_status='STARTED';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_DISPATCHER_ATTEMPT_NOT_ACTIVE';
    END IF;

    IF p_result_code='ACCEPTED_BY_PROVIDER' THEN
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='ACCEPTED_BY_PROVIDER', provider_message_id=p_provider_message_id,
               provider_status_code=p_provider_status_code, accepted_at=now(),
               last_error_type=NULL, lease_owner=NULL, lease_token=NULL,
               lease_expires_at=NULL, updated_at=now()
         WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;
    ELSIF p_result_code='RETRYABLE_FAILURE' AND v_attempt_number < v_max_attempts THEN
        v_delay := LEAST(3600, (30 * power(2, LEAST(v_attempt_number - 1, 7)) + floor(random() * 15))::integer);
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='RETRY_SCHEDULED', next_attempt_at=now() + make_interval(secs => v_delay),
               last_error_type=p_error_type, provider_status_code=p_provider_status_code,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=now()
         WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;
    ELSE
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='FAILED_FINAL', last_error_type=COALESCE(p_error_type,'provider_permanent_failure'),
               provider_status_code=p_provider_status_code,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=now()
         WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;
    END IF;
END;
$ttl_notifications_complete$;

REVOKE ALL ON FUNCTION public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_claim_next_email_delivery_v2(text,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_claim_next_email_delivery_v2(text,integer) TO ttl_notifications_dispatcher;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text) TO ttl_notifications_dispatcher;

DO $ttl_notifications_01c_final_guard$
BEGIN
    IF pg_has_role('ttl_app_runtime','ttl_notifications_dispatcher','MEMBER')
       OR pg_has_role('ttl_app_runtime','ttl_notifications_dispatcher_worker','MEMBER') THEN
        RAISE EXCEPTION 'API runtime must not inherit Notifications dispatcher roles';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM (VALUES
            ('ttl_app_runtime','public.ttl_notification_delivery_outbox_v2'),
            ('ttl_app_runtime','public.ttl_notification_delivery_attempts_v2'),
            ('ttl_notifications_dispatcher_worker','public.ttl_notifications_inbox_v2'),
            ('ttl_notifications_dispatcher_worker','public.ttl_notification_delivery_outbox_v2'),
            ('ttl_notifications_dispatcher_worker','public.ttl_notification_delivery_attempts_v2'),
            ('ttl_notifications_dispatcher','public.ttl_notifications_inbox_v2'),
            ('ttl_notifications_dispatcher','public.ttl_notification_delivery_outbox_v2'),
            ('ttl_notifications_dispatcher','public.ttl_notification_delivery_attempts_v2')
        ) AS scoped(role_name, table_name)
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) AS privilege(privilege_name)
        WHERE has_table_privilege(scoped.role_name, scoped.table_name, privilege.privilege_name)
    ) THEN
        RAISE EXCEPTION 'API or dispatcher has unexpected direct table privileges';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime','public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)','EXECUTE')
       OR NOT has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_claim_next_email_delivery_v2(text,integer)','EXECUTE')
       OR NOT has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)','EXECUTE') THEN
        RAISE EXCEPTION 'Required Notifications function grants are missing';
    END IF;
END;
$ttl_notifications_01c_final_guard$;

COMMIT;
