-- Notifications V2 Batch 3: Resend delivery-event audit and durable suppression.
-- Apply as neondb_owner only after 033_notifications_v2_resend_webhook_preflight_read_only.sql passes.
-- No existing email preference or workspace policy is changed.
BEGIN;

DO $notifications_033_preconditions$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'NOTIFICATIONS-033 must be applied by neondb_owner';
    END IF;
    IF to_regclass('public.ttl_notification_delivery_outbox_v2') IS NULL
       OR to_regclass('public.ttl_notification_delivery_attempts_v2') IS NULL
       OR to_regclass('public.ttl_notifications_inbox_v2') IS NULL
       OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-033 requires the existing 01C delivery schema';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls) THEN
        RAISE EXCEPTION 'NOTIFICATIONS-033 requires a non-elevated ttl_app_runtime role';
    END IF;
    IF to_regclass('public.ttl_notification_resend_events_v2') IS NOT NULL
       OR to_regclass('public.ttl_notification_email_suppressions_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-033 objects already exist; inspect current schema before retrying';
    END IF;
END;
$notifications_033_preconditions$;

ALTER TABLE public.ttl_notification_delivery_outbox_v2
    ADD COLUMN provider_delivery_status varchar(24) NULL,
    ADD COLUMN provider_delivery_event_at timestamptz NULL;

ALTER TABLE public.ttl_notification_delivery_outbox_v2
    DROP CONSTRAINT ck_ttl_notification_delivery_suppression_v2;

ALTER TABLE public.ttl_notification_delivery_outbox_v2
    ADD CONSTRAINT ck_ttl_notification_delivery_suppression_v2
    CHECK (suppression_reason IS NULL OR suppression_reason IN (
        'WORKSPACE_NOTIFICATIONS_DISABLED',
        'WORKSPACE_EMAIL_DISABLED',
        'RECIPIENT_EMAIL_DISABLED',
        'RECIPIENT_EMAIL_UNVERIFIED',
        'RECIPIENT_MEMBERSHIP_INACTIVE',
        'RECIPIENT_EMAIL_SUPPRESSED'
    ));

ALTER TABLE public.ttl_notification_delivery_outbox_v2
    ADD CONSTRAINT ck_ttl_notification_provider_delivery_status_v2
    CHECK (provider_delivery_status IS NULL OR provider_delivery_status IN (
        'DELIVERED','DELIVERY_DELAYED','BOUNCED','COMPLAINED','SUPPRESSED'
    ));

CREATE TABLE public.ttl_notification_resend_events_v2 (
    provider_event_id varchar(128) PRIMARY KEY,
    workspace_id integer NOT NULL,
    delivery_id uuid NOT NULL,
    provider_message_id varchar(128) NOT NULL,
    event_type varchar(32) NOT NULL,
    recipient_sha256 char(64) NOT NULL,
    payload_sha256 char(64) NOT NULL,
    provider_occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_ttl_notification_resend_event_delivery_v2
        FOREIGN KEY (workspace_id, delivery_id)
        REFERENCES public.ttl_notification_delivery_outbox_v2(workspace_id, delivery_id)
        ON DELETE CASCADE,
    CONSTRAINT ck_ttl_notification_resend_event_id_v2
        CHECK (provider_event_id ~ '^[A-Za-z0-9._:-]{1,128}),
    CONSTRAINT ck_ttl_notification_resend_message_id_v2
        CHECK (provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    CONSTRAINT ck_ttl_notification_resend_event_type_v2
        CHECK (event_type IN ('email.delivered','email.delivery_delayed','email.bounced','email.complained','email.suppressed')),
    CONSTRAINT ck_ttl_notification_resend_recipient_hash_v2
        CHECK (recipient_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_notification_resend_payload_hash_v2
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_ttl_notification_resend_events_delivery_v2
    ON public.ttl_notification_resend_events_v2(workspace_id, delivery_id, provider_occurred_at DESC);

CREATE TABLE public.ttl_notification_email_suppressions_v2 (
    recipient_sha256 char(64) PRIMARY KEY,
    suppression_reason varchar(24) NOT NULL,
    provider_event_id varchar(128) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ttl_notification_email_suppression_hash_v2
        CHECK (recipient_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_notification_email_suppression_reason_v2
        CHECK (suppression_reason IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
);

ALTER TABLE public.ttl_notification_resend_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_resend_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_email_suppressions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_email_suppressions_v2 FORCE ROW LEVEL SECURITY;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_notifications_dispatcher;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_notifications_dispatcher;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_notifications_dispatcher_worker;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_notifications_dispatcher_worker;

CREATE OR REPLACE FUNCTION public.ttl_notifications_apply_resend_event_v2(
    p_provider_event_id text,
    p_delivery_id uuid,
    p_provider_message_id text,
    p_event_type text,
    p_recipient_sha256 text,
    p_payload_sha256 text,
    p_provider_occurred_at timestamptz,
    p_suppression_reason text DEFAULT NULL
)
RETURNS TABLE(result_code text, workspace_id integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_resend_event$
DECLARE
    v_workspace_id integer;
    v_inserted_event_id text;
    v_existing_event record;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_CALLER_NOT_ALLOWED';
    END IF;
    IF p_provider_event_id IS NULL OR p_provider_event_id !~ '^[A-Za-z0-9._:-]{1,128}
       OR p_delivery_id IS NULL
       OR p_provider_message_id IS NULL OR p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$'
       OR p_event_type IS NULL OR p_event_type NOT IN (
            'email.delivered','email.delivery_delayed','email.bounced','email.complained','email.suppressed'
       )
       OR p_recipient_sha256 IS NULL OR p_recipient_sha256 !~ '^[0-9a-f]{64}$'
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR p_provider_occurred_at IS NULL
       OR (p_suppression_reason IS NOT NULL AND p_suppression_reason NOT IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
       OR (p_event_type='email.complained' AND p_suppression_reason IS DISTINCT FROM 'COMPLAINT')
       OR (p_event_type='email.suppressed' AND p_suppression_reason IS DISTINCT FROM 'PROVIDER_SUPPRESSED')
       OR (p_event_type='email.bounced' AND p_suppression_reason NOT IN ('HARD_BOUNCE') AND p_suppression_reason IS NOT NULL)
       OR (p_event_type NOT IN ('email.bounced','email.complained','email.suppressed') AND p_suppression_reason IS NOT NULL) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_ARGUMENT_INVALID';
    END IF;

    -- Correlate the provider tag to both the exact delivery and the exact
    -- normalized recipient captured by Resend. A valid signature alone must
    -- never let a malformed/mismatched event suppress an unrelated address.
    SELECT o.workspace_id INTO v_workspace_id
    FROM public.ttl_notification_delivery_outbox_v2 o
    JOIN public.ttl_notifications_inbox_v2 n
      ON n.workspace_id=o.workspace_id AND n.notification_id=o.notification_id
    JOIN public.users u ON u.id=n.recipient_user_id
    WHERE o.delivery_id=p_delivery_id
      AND o.channel='EMAIL'
      AND o.provider='RESEND'
      AND (o.provider_message_id IS NULL OR o.provider_message_id=p_provider_message_id)
      AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256
    FOR UPDATE OF o;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'DELIVERY_NOT_FOUND'::text, NULL::integer;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notification_resend_events_v2 (
        provider_event_id, workspace_id, delivery_id, provider_message_id,
        event_type, recipient_sha256, payload_sha256, provider_occurred_at
    ) VALUES (
        p_provider_event_id, v_workspace_id, p_delivery_id, p_provider_message_id,
        p_event_type, p_recipient_sha256, p_payload_sha256, p_provider_occurred_at
    )
    ON CONFLICT (provider_event_id) DO NOTHING
    RETURNING provider_event_id INTO v_inserted_event_id;

    IF v_inserted_event_id IS NULL THEN
        SELECT e.workspace_id, e.delivery_id, e.provider_message_id, e.event_type,
               e.recipient_sha256, e.payload_sha256
          INTO v_existing_event
          FROM public.ttl_notification_resend_events_v2 e
         WHERE e.provider_event_id=p_provider_event_id;
        IF NOT FOUND
           OR v_existing_event.workspace_id IS DISTINCT FROM v_workspace_id
           OR v_existing_event.delivery_id IS DISTINCT FROM p_delivery_id
           OR v_existing_event.provider_message_id IS DISTINCT FROM p_provider_message_id
           OR v_existing_event.event_type IS DISTINCT FROM p_event_type
           OR v_existing_event.recipient_sha256 IS DISTINCT FROM p_recipient_sha256
           OR v_existing_event.payload_sha256 IS DISTINCT FROM p_payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_RESEND_EVENT_ID_COLLISION';
        END IF;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_workspace_id;
        RETURN;
    END IF;

    UPDATE public.ttl_notification_delivery_outbox_v2 o
       SET provider_message_id=COALESCE(o.provider_message_id,p_provider_message_id),
           provider_delivery_status=CASE
               WHEN o.provider_delivery_event_at IS NULL OR p_provider_occurred_at >= o.provider_delivery_event_at
               THEN CASE p_event_type
                    WHEN 'email.delivered' THEN 'DELIVERED'
                    WHEN 'email.delivery_delayed' THEN 'DELIVERY_DELAYED'
                    WHEN 'email.bounced' THEN 'BOUNCED'
                    WHEN 'email.complained' THEN 'COMPLAINED'
                    WHEN 'email.suppressed' THEN 'SUPPRESSED'
               END
               ELSE o.provider_delivery_status
           END,
           provider_delivery_event_at=GREATEST(
               COALESCE(o.provider_delivery_event_at,p_provider_occurred_at),
               p_provider_occurred_at
           ),
           updated_at=now()
     WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;

    IF p_suppression_reason IS NOT NULL THEN
        INSERT INTO public.ttl_notification_email_suppressions_v2 (
            recipient_sha256, suppression_reason, provider_event_id
        ) VALUES (
            p_recipient_sha256, p_suppression_reason, p_provider_event_id
        )
        ON CONFLICT (recipient_sha256) DO UPDATE
            SET suppression_reason=CASE
                    WHEN public.ttl_notification_email_suppressions_v2.suppression_reason='COMPLAINT'
                    THEN 'COMPLAINT'
                    ELSE EXCLUDED.suppression_reason
                END,
                provider_event_id=EXCLUDED.provider_event_id,
                updated_at=now();

        -- Suppress queued copies for this exact normalized address. Never modify
        -- user preferences, workspace policy, in-flight leases or accepted sends.
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='SUPPRESSED',
               suppression_reason='RECIPIENT_EMAIL_SUPPRESSED',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=now()
          FROM public.ttl_notifications_inbox_v2 n
          JOIN public.users u ON u.id=n.recipient_user_id
         WHERE o.workspace_id=n.workspace_id
           AND o.notification_id=n.notification_id
           AND o.channel='EMAIL'
           AND o.delivery_status IN ('PENDING','RETRY_SCHEDULED')
           AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256;
    END IF;

    RETURN QUERY SELECT 'APPLIED'::text, v_workspace_id;
END;
$ttl_notifications_resend_event$;

REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_suppress_new_email_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_suppress_new_email$
DECLARE
    v_recipient_email text;
    v_recipient_hash text;
BEGIN
    IF NEW.channel <> 'EMAIL' OR NEW.delivery_status NOT IN ('PENDING','RETRY_SCHEDULED') THEN
        RETURN NEW;
    END IF;

    SELECT u.email INTO v_recipient_email
      FROM public.ttl_notifications_inbox_v2 n
      JOIN public.users u ON u.id=n.recipient_user_id
     WHERE n.workspace_id=NEW.workspace_id AND n.notification_id=NEW.notification_id;

    IF v_recipient_email IS NOT NULL THEN
        v_recipient_hash := encode(pg_catalog.sha256(convert_to(lower(btrim(v_recipient_email)),'UTF8')),'hex');
        IF EXISTS (
            SELECT 1 FROM public.ttl_notification_email_suppressions_v2 s
            WHERE s.recipient_sha256=v_recipient_hash
        ) THEN
            NEW.delivery_status := 'SUPPRESSED';
            NEW.suppression_reason := 'RECIPIENT_EMAIL_SUPPRESSED';
            NEW.lease_owner := NULL;
            NEW.lease_token := NULL;
            NEW.lease_expires_at := NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$ttl_notifications_suppress_new_email$;

REVOKE ALL ON FUNCTION public.ttl_notifications_suppress_new_email_v2() FROM PUBLIC;
CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2
BEFORE INSERT OR UPDATE OF delivery_status ON public.ttl_notification_delivery_outbox_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_notifications_suppress_new_email_v2();

DO $notifications_033_final_guard$
BEGIN
    IF NOT has_function_privilege('ttl_app_runtime',
        'public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamp with time zone,text)','EXECUTE') THEN
        RAISE EXCEPTION 'Notifications webhook function grant missing';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','INSERT') THEN
        RAISE EXCEPTION 'API runtime must use the narrow webhook SECURITY DEFINER function only';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid='public.ttl_notification_delivery_outbox_v2'::regclass
          AND tgname='trg_ttl_notifications_suppress_new_email_v2'
          AND NOT tgisinternal
          AND (tgtype & 2) = 2
          AND (tgtype & 16) = 16
          AND (tgtype & 4) = 4
    ) THEN
        RAISE EXCEPTION 'Suppression-on-enqueue trigger missing';
    END IF;
END;
$notifications_033_final_guard$;

COMMIT;
),
    CONSTRAINT ck_ttl_notification_resend_message_id_v2
        CHECK (provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    CONSTRAINT ck_ttl_notification_resend_event_type_v2
        CHECK (event_type IN ('email.delivered','email.delivery_delayed','email.bounced','email.complained','email.suppressed')),
    CONSTRAINT ck_ttl_notification_resend_recipient_hash_v2
        CHECK (recipient_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_notification_resend_payload_hash_v2
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_ttl_notification_resend_events_delivery_v2
    ON public.ttl_notification_resend_events_v2(workspace_id, delivery_id, provider_occurred_at DESC);

CREATE TABLE public.ttl_notification_email_suppressions_v2 (
    recipient_sha256 char(64) PRIMARY KEY,
    suppression_reason varchar(24) NOT NULL,
    provider_event_id varchar(128) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ttl_notification_email_suppression_hash_v2
        CHECK (recipient_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_notification_email_suppression_reason_v2
        CHECK (suppression_reason IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
);

ALTER TABLE public.ttl_notification_resend_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_resend_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_email_suppressions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_email_suppressions_v2 FORCE ROW LEVEL SECURITY;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_notifications_dispatcher;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_notifications_dispatcher;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_notifications_dispatcher_worker;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_notifications_dispatcher_worker;

CREATE OR REPLACE FUNCTION public.ttl_notifications_apply_resend_event_v2(
    p_provider_event_id text,
    p_delivery_id uuid,
    p_provider_message_id text,
    p_event_type text,
    p_recipient_sha256 text,
    p_payload_sha256 text,
    p_provider_occurred_at timestamptz,
    p_suppression_reason text DEFAULT NULL
)
RETURNS TABLE(result_code text, workspace_id integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_resend_event$
DECLARE
    v_workspace_id integer;
    v_inserted_event_id text;
    v_existing_event record;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_CALLER_NOT_ALLOWED';
    END IF;
    IF p_provider_event_id IS NULL OR p_provider_event_id !~ '^[A-Za-z0-9._:-]{1,128}$'
       OR p_delivery_id IS NULL
       OR p_provider_message_id IS NULL OR p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$'
       OR p_event_type IS NULL OR p_event_type NOT IN (
            'email.delivered','email.delivery_delayed','email.bounced','email.complained'
       )
       OR p_recipient_sha256 IS NULL OR p_recipient_sha256 !~ '^[0-9a-f]{64}$'
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR p_provider_occurred_at IS NULL
       OR (p_suppression_reason IS NOT NULL AND p_suppression_reason NOT IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
       OR (p_event_type='email.complained' AND p_suppression_reason IS DISTINCT FROM 'COMPLAINT')
       OR (p_event_type='email.suppressed' AND p_suppression_reason IS DISTINCT FROM 'PROVIDER_SUPPRESSED')
       OR (p_event_type='email.bounced' AND p_suppression_reason NOT IN ('HARD_BOUNCE') AND p_suppression_reason IS NOT NULL)
       OR (p_event_type NOT IN ('email.bounced','email.complained','email.suppressed') AND p_suppression_reason IS NOT NULL) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_ARGUMENT_INVALID';
    END IF;

    -- Correlate the provider tag to both the exact delivery and the exact
    -- normalized recipient captured by Resend. A valid signature alone must
    -- never let a malformed/mismatched event suppress an unrelated address.
    SELECT o.workspace_id INTO v_workspace_id
    FROM public.ttl_notification_delivery_outbox_v2 o
    JOIN public.ttl_notifications_inbox_v2 n
      ON n.workspace_id=o.workspace_id AND n.notification_id=o.notification_id
    JOIN public.users u ON u.id=n.recipient_user_id
    WHERE o.delivery_id=p_delivery_id
      AND o.channel='EMAIL'
      AND o.provider='RESEND'
      AND (o.provider_message_id IS NULL OR o.provider_message_id=p_provider_message_id)
      AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256
    FOR UPDATE OF o;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'DELIVERY_NOT_FOUND'::text, NULL::integer;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notification_resend_events_v2 (
        provider_event_id, workspace_id, delivery_id, provider_message_id,
        event_type, recipient_sha256, payload_sha256, provider_occurred_at
    ) VALUES (
        p_provider_event_id, v_workspace_id, p_delivery_id, p_provider_message_id,
        p_event_type, p_recipient_sha256, p_payload_sha256, p_provider_occurred_at
    )
    ON CONFLICT (provider_event_id) DO NOTHING
    RETURNING provider_event_id INTO v_inserted_event_id;

    IF v_inserted_event_id IS NULL THEN
        SELECT e.workspace_id, e.delivery_id, e.provider_message_id, e.event_type,
               e.recipient_sha256, e.payload_sha256
          INTO v_existing_event
          FROM public.ttl_notification_resend_events_v2 e
         WHERE e.provider_event_id=p_provider_event_id;
        IF NOT FOUND
           OR v_existing_event.workspace_id IS DISTINCT FROM v_workspace_id
           OR v_existing_event.delivery_id IS DISTINCT FROM p_delivery_id
           OR v_existing_event.provider_message_id IS DISTINCT FROM p_provider_message_id
           OR v_existing_event.event_type IS DISTINCT FROM p_event_type
           OR v_existing_event.recipient_sha256 IS DISTINCT FROM p_recipient_sha256
           OR v_existing_event.payload_sha256 IS DISTINCT FROM p_payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_RESEND_EVENT_ID_COLLISION';
        END IF;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_workspace_id;
        RETURN;
    END IF;

    UPDATE public.ttl_notification_delivery_outbox_v2 o
       SET provider_message_id=COALESCE(o.provider_message_id,p_provider_message_id),
           provider_delivery_status=CASE
               WHEN o.provider_delivery_event_at IS NULL OR p_provider_occurred_at >= o.provider_delivery_event_at
               THEN CASE p_event_type
                    WHEN 'email.delivered' THEN 'DELIVERED'
                    WHEN 'email.delivery_delayed' THEN 'DELIVERY_DELAYED'
                    WHEN 'email.bounced' THEN 'BOUNCED'
                    WHEN 'email.complained' THEN 'COMPLAINED'
                    WHEN 'email.suppressed' THEN 'SUPPRESSED'
               END
               ELSE o.provider_delivery_status
           END,
           provider_delivery_event_at=GREATEST(
               COALESCE(o.provider_delivery_event_at,p_provider_occurred_at),
               p_provider_occurred_at
           ),
           updated_at=now()
     WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;

    IF p_suppression_reason IS NOT NULL THEN
        INSERT INTO public.ttl_notification_email_suppressions_v2 (
            recipient_sha256, suppression_reason, provider_event_id
        ) VALUES (
            p_recipient_sha256, p_suppression_reason, p_provider_event_id
        )
        ON CONFLICT (recipient_sha256) DO UPDATE
            SET suppression_reason=CASE
                    WHEN public.ttl_notification_email_suppressions_v2.suppression_reason='COMPLAINT'
                    THEN 'COMPLAINT'
                    ELSE EXCLUDED.suppression_reason
                END,
                provider_event_id=EXCLUDED.provider_event_id,
                updated_at=now();

        -- Suppress queued copies for this exact normalized address. Never modify
        -- user preferences, workspace policy, in-flight leases or accepted sends.
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='SUPPRESSED',
               suppression_reason='RECIPIENT_EMAIL_SUPPRESSED',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=now()
          FROM public.ttl_notifications_inbox_v2 n
          JOIN public.users u ON u.id=n.recipient_user_id
         WHERE o.workspace_id=n.workspace_id
           AND o.notification_id=n.notification_id
           AND o.channel='EMAIL'
           AND o.delivery_status IN ('PENDING','RETRY_SCHEDULED')
           AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256;
    END IF;

    RETURN QUERY SELECT 'APPLIED'::text, v_workspace_id;
END;
$ttl_notifications_resend_event$;

REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_suppress_new_email_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_suppress_new_email$
DECLARE
    v_recipient_email text;
    v_recipient_hash text;
BEGIN
    IF NEW.channel <> 'EMAIL' OR NEW.delivery_status='SUPPRESSED' THEN
        RETURN NEW;
    END IF;

    SELECT u.email INTO v_recipient_email
      FROM public.ttl_notifications_inbox_v2 n
      JOIN public.users u ON u.id=n.recipient_user_id
     WHERE n.workspace_id=NEW.workspace_id AND n.notification_id=NEW.notification_id;

    IF v_recipient_email IS NOT NULL THEN
        v_recipient_hash := encode(pg_catalog.sha256(convert_to(lower(btrim(v_recipient_email)),'UTF8')),'hex');
        IF EXISTS (
            SELECT 1 FROM public.ttl_notification_email_suppressions_v2 s
            WHERE s.recipient_sha256=v_recipient_hash
        ) THEN
            NEW.delivery_status := 'SUPPRESSED';
            NEW.suppression_reason := 'RECIPIENT_EMAIL_SUPPRESSED';
            NEW.lease_owner := NULL;
            NEW.lease_token := NULL;
            NEW.lease_expires_at := NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$ttl_notifications_suppress_new_email$;

REVOKE ALL ON FUNCTION public.ttl_notifications_suppress_new_email_v2() FROM PUBLIC;
CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2
BEFORE INSERT ON public.ttl_notification_delivery_outbox_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_notifications_suppress_new_email_v2();

DO $notifications_033_final_guard$
BEGIN
    IF NOT has_function_privilege('ttl_app_runtime',
        'public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamp with time zone,text)','EXECUTE') THEN
        RAISE EXCEPTION 'Notifications webhook function grant missing';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','INSERT') THEN
        RAISE EXCEPTION 'API runtime must use the narrow webhook SECURITY DEFINER function only';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid='public.ttl_notification_delivery_outbox_v2'::regclass
          AND tgname='trg_ttl_notifications_suppress_new_email_v2'
          AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION 'Suppression-on-enqueue trigger missing';
    END IF;
END;
$notifications_033_final_guard$;

COMMIT;

       OR p_delivery_id IS NULL
       OR p_provider_message_id IS NULL OR p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$'
       OR p_event_type IS NULL OR p_event_type NOT IN (
            'email.delivered','email.delivery_delayed','email.bounced','email.complained'
       )
       OR p_recipient_sha256 IS NULL OR p_recipient_sha256 !~ '^[0-9a-f]{64}$'
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR p_provider_occurred_at IS NULL
       OR (p_suppression_reason IS NOT NULL AND p_suppression_reason NOT IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
       OR (p_event_type='email.complained' AND p_suppression_reason IS DISTINCT FROM 'COMPLAINT')
       OR (p_event_type='email.suppressed' AND p_suppression_reason IS DISTINCT FROM 'PROVIDER_SUPPRESSED')
       OR (p_event_type='email.bounced' AND p_suppression_reason NOT IN ('HARD_BOUNCE') AND p_suppression_reason IS NOT NULL)
       OR (p_event_type NOT IN ('email.bounced','email.complained','email.suppressed') AND p_suppression_reason IS NOT NULL) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_ARGUMENT_INVALID';
    END IF;

    -- Correlate the provider tag to both the exact delivery and the exact
    -- normalized recipient captured by Resend. A valid signature alone must
    -- never let a malformed/mismatched event suppress an unrelated address.
    SELECT o.workspace_id INTO v_workspace_id
    FROM public.ttl_notification_delivery_outbox_v2 o
    JOIN public.ttl_notifications_inbox_v2 n
      ON n.workspace_id=o.workspace_id AND n.notification_id=o.notification_id
    JOIN public.users u ON u.id=n.recipient_user_id
    WHERE o.delivery_id=p_delivery_id
      AND o.channel='EMAIL'
      AND o.provider='RESEND'
      AND (o.provider_message_id IS NULL OR o.provider_message_id=p_provider_message_id)
      AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256
    FOR UPDATE OF o;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'DELIVERY_NOT_FOUND'::text, NULL::integer;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notification_resend_events_v2 (
        provider_event_id, workspace_id, delivery_id, provider_message_id,
        event_type, recipient_sha256, payload_sha256, provider_occurred_at
    ) VALUES (
        p_provider_event_id, v_workspace_id, p_delivery_id, p_provider_message_id,
        p_event_type, p_recipient_sha256, p_payload_sha256, p_provider_occurred_at
    )
    ON CONFLICT (provider_event_id) DO NOTHING
    RETURNING provider_event_id INTO v_inserted_event_id;

    IF v_inserted_event_id IS NULL THEN
        SELECT e.workspace_id, e.delivery_id, e.provider_message_id, e.event_type,
               e.recipient_sha256, e.payload_sha256
          INTO v_existing_event
          FROM public.ttl_notification_resend_events_v2 e
         WHERE e.provider_event_id=p_provider_event_id;
        IF NOT FOUND
           OR v_existing_event.workspace_id IS DISTINCT FROM v_workspace_id
           OR v_existing_event.delivery_id IS DISTINCT FROM p_delivery_id
           OR v_existing_event.provider_message_id IS DISTINCT FROM p_provider_message_id
           OR v_existing_event.event_type IS DISTINCT FROM p_event_type
           OR v_existing_event.recipient_sha256 IS DISTINCT FROM p_recipient_sha256
           OR v_existing_event.payload_sha256 IS DISTINCT FROM p_payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_RESEND_EVENT_ID_COLLISION';
        END IF;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_workspace_id;
        RETURN;
    END IF;

    UPDATE public.ttl_notification_delivery_outbox_v2 o
       SET provider_message_id=COALESCE(o.provider_message_id,p_provider_message_id),
           provider_delivery_status=CASE
               WHEN o.provider_delivery_event_at IS NULL OR p_provider_occurred_at >= o.provider_delivery_event_at
               THEN CASE p_event_type
                    WHEN 'email.delivered' THEN 'DELIVERED'
                    WHEN 'email.delivery_delayed' THEN 'DELIVERY_DELAYED'
                    WHEN 'email.bounced' THEN 'BOUNCED'
                    WHEN 'email.complained' THEN 'COMPLAINED'
                    WHEN 'email.suppressed' THEN 'SUPPRESSED'
               END
               ELSE o.provider_delivery_status
           END,
           provider_delivery_event_at=GREATEST(
               COALESCE(o.provider_delivery_event_at,p_provider_occurred_at),
               p_provider_occurred_at
           ),
           updated_at=now()
     WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;

    IF p_suppression_reason IS NOT NULL THEN
        INSERT INTO public.ttl_notification_email_suppressions_v2 (
            recipient_sha256, suppression_reason, provider_event_id
        ) VALUES (
            p_recipient_sha256, p_suppression_reason, p_provider_event_id
        )
        ON CONFLICT (recipient_sha256) DO UPDATE
            SET suppression_reason=CASE
                    WHEN public.ttl_notification_email_suppressions_v2.suppression_reason='COMPLAINT'
                    THEN 'COMPLAINT'
                    ELSE EXCLUDED.suppression_reason
                END,
                provider_event_id=EXCLUDED.provider_event_id,
                updated_at=now();

        -- Suppress queued copies for this exact normalized address. Never modify
        -- user preferences, workspace policy, in-flight leases or accepted sends.
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='SUPPRESSED',
               suppression_reason='RECIPIENT_EMAIL_SUPPRESSED',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=now()
          FROM public.ttl_notifications_inbox_v2 n
          JOIN public.users u ON u.id=n.recipient_user_id
         WHERE o.workspace_id=n.workspace_id
           AND o.notification_id=n.notification_id
           AND o.channel='EMAIL'
           AND o.delivery_status IN ('PENDING','RETRY_SCHEDULED')
           AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256;
    END IF;

    RETURN QUERY SELECT 'APPLIED'::text, v_workspace_id;
END;
$ttl_notifications_resend_event$;

REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_suppress_new_email_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_suppress_new_email$
DECLARE
    v_recipient_email text;
    v_recipient_hash text;
BEGIN
    IF NEW.channel <> 'EMAIL' OR NEW.delivery_status='SUPPRESSED' THEN
        RETURN NEW;
    END IF;

    SELECT u.email INTO v_recipient_email
      FROM public.ttl_notifications_inbox_v2 n
      JOIN public.users u ON u.id=n.recipient_user_id
     WHERE n.workspace_id=NEW.workspace_id AND n.notification_id=NEW.notification_id;

    IF v_recipient_email IS NOT NULL THEN
        v_recipient_hash := encode(pg_catalog.sha256(convert_to(lower(btrim(v_recipient_email)),'UTF8')),'hex');
        IF EXISTS (
            SELECT 1 FROM public.ttl_notification_email_suppressions_v2 s
            WHERE s.recipient_sha256=v_recipient_hash
        ) THEN
            NEW.delivery_status := 'SUPPRESSED';
            NEW.suppression_reason := 'RECIPIENT_EMAIL_SUPPRESSED';
            NEW.lease_owner := NULL;
            NEW.lease_token := NULL;
            NEW.lease_expires_at := NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$ttl_notifications_suppress_new_email$;

REVOKE ALL ON FUNCTION public.ttl_notifications_suppress_new_email_v2() FROM PUBLIC;
CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2
BEFORE INSERT ON public.ttl_notification_delivery_outbox_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_notifications_suppress_new_email_v2();

DO $notifications_033_final_guard$
BEGIN
    IF NOT has_function_privilege('ttl_app_runtime',
        'public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamp with time zone,text)','EXECUTE') THEN
        RAISE EXCEPTION 'Notifications webhook function grant missing';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','INSERT') THEN
        RAISE EXCEPTION 'API runtime must use the narrow webhook SECURITY DEFINER function only';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid='public.ttl_notification_delivery_outbox_v2'::regclass
          AND tgname='trg_ttl_notifications_suppress_new_email_v2'
          AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION 'Suppression-on-enqueue trigger missing';
    END IF;
END;
$notifications_033_final_guard$;

COMMIT;
),
    CONSTRAINT ck_ttl_notification_resend_message_id_v2
        CHECK (provider_message_id ~ '^[A-Za-z0-9._:-]{1,128}$'),
    CONSTRAINT ck_ttl_notification_resend_event_type_v2
        CHECK (event_type IN ('email.delivered','email.delivery_delayed','email.bounced','email.complained','email.suppressed')),
    CONSTRAINT ck_ttl_notification_resend_recipient_hash_v2
        CHECK (recipient_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_notification_resend_payload_hash_v2
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_ttl_notification_resend_events_delivery_v2
    ON public.ttl_notification_resend_events_v2(workspace_id, delivery_id, provider_occurred_at DESC);

CREATE TABLE public.ttl_notification_email_suppressions_v2 (
    recipient_sha256 char(64) PRIMARY KEY,
    suppression_reason varchar(24) NOT NULL,
    provider_event_id varchar(128) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_ttl_notification_email_suppression_hash_v2
        CHECK (recipient_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_ttl_notification_email_suppression_reason_v2
        CHECK (suppression_reason IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
);

ALTER TABLE public.ttl_notification_resend_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_resend_events_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_email_suppressions_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_email_suppressions_v2 FORCE ROW LEVEL SECURITY;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_notifications_dispatcher;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_notifications_dispatcher;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_resend_events_v2 FROM ttl_notifications_dispatcher_worker;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_email_suppressions_v2 FROM ttl_notifications_dispatcher_worker;

CREATE OR REPLACE FUNCTION public.ttl_notifications_apply_resend_event_v2(
    p_provider_event_id text,
    p_delivery_id uuid,
    p_provider_message_id text,
    p_event_type text,
    p_recipient_sha256 text,
    p_payload_sha256 text,
    p_provider_occurred_at timestamptz,
    p_suppression_reason text DEFAULT NULL
)
RETURNS TABLE(result_code text, workspace_id integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_resend_event$
DECLARE
    v_workspace_id integer;
    v_inserted_event_id text;
    v_existing_event record;
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_CALLER_NOT_ALLOWED';
    END IF;
    IF p_provider_event_id IS NULL OR p_provider_event_id !~ '^[A-Za-z0-9._:-]{1,128}
       OR p_delivery_id IS NULL
       OR p_provider_message_id IS NULL OR p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$'
       OR p_event_type IS NULL OR p_event_type NOT IN (
            'email.delivered','email.delivery_delayed','email.bounced','email.complained'
       )
       OR p_recipient_sha256 IS NULL OR p_recipient_sha256 !~ '^[0-9a-f]{64}$'
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR p_provider_occurred_at IS NULL
       OR (p_suppression_reason IS NOT NULL AND p_suppression_reason NOT IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
       OR (p_event_type='email.complained' AND p_suppression_reason IS DISTINCT FROM 'COMPLAINT')
       OR (p_event_type='email.suppressed' AND p_suppression_reason IS DISTINCT FROM 'PROVIDER_SUPPRESSED')
       OR (p_event_type='email.bounced' AND p_suppression_reason NOT IN ('HARD_BOUNCE') AND p_suppression_reason IS NOT NULL)
       OR (p_event_type NOT IN ('email.bounced','email.complained','email.suppressed') AND p_suppression_reason IS NOT NULL) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_ARGUMENT_INVALID';
    END IF;

    -- Correlate the provider tag to both the exact delivery and the exact
    -- normalized recipient captured by Resend. A valid signature alone must
    -- never let a malformed/mismatched event suppress an unrelated address.
    SELECT o.workspace_id INTO v_workspace_id
    FROM public.ttl_notification_delivery_outbox_v2 o
    JOIN public.ttl_notifications_inbox_v2 n
      ON n.workspace_id=o.workspace_id AND n.notification_id=o.notification_id
    JOIN public.users u ON u.id=n.recipient_user_id
    WHERE o.delivery_id=p_delivery_id
      AND o.channel='EMAIL'
      AND o.provider='RESEND'
      AND (o.provider_message_id IS NULL OR o.provider_message_id=p_provider_message_id)
      AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256
    FOR UPDATE OF o;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'DELIVERY_NOT_FOUND'::text, NULL::integer;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notification_resend_events_v2 (
        provider_event_id, workspace_id, delivery_id, provider_message_id,
        event_type, recipient_sha256, payload_sha256, provider_occurred_at
    ) VALUES (
        p_provider_event_id, v_workspace_id, p_delivery_id, p_provider_message_id,
        p_event_type, p_recipient_sha256, p_payload_sha256, p_provider_occurred_at
    )
    ON CONFLICT (provider_event_id) DO NOTHING
    RETURNING provider_event_id INTO v_inserted_event_id;

    IF v_inserted_event_id IS NULL THEN
        SELECT e.workspace_id, e.delivery_id, e.provider_message_id, e.event_type,
               e.recipient_sha256, e.payload_sha256
          INTO v_existing_event
          FROM public.ttl_notification_resend_events_v2 e
         WHERE e.provider_event_id=p_provider_event_id;
        IF NOT FOUND
           OR v_existing_event.workspace_id IS DISTINCT FROM v_workspace_id
           OR v_existing_event.delivery_id IS DISTINCT FROM p_delivery_id
           OR v_existing_event.provider_message_id IS DISTINCT FROM p_provider_message_id
           OR v_existing_event.event_type IS DISTINCT FROM p_event_type
           OR v_existing_event.recipient_sha256 IS DISTINCT FROM p_recipient_sha256
           OR v_existing_event.payload_sha256 IS DISTINCT FROM p_payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_RESEND_EVENT_ID_COLLISION';
        END IF;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_workspace_id;
        RETURN;
    END IF;

    UPDATE public.ttl_notification_delivery_outbox_v2 o
       SET provider_message_id=COALESCE(o.provider_message_id,p_provider_message_id),
           provider_delivery_status=CASE
               WHEN o.provider_delivery_event_at IS NULL OR p_provider_occurred_at >= o.provider_delivery_event_at
               THEN CASE p_event_type
                    WHEN 'email.delivered' THEN 'DELIVERED'
                    WHEN 'email.delivery_delayed' THEN 'DELIVERY_DELAYED'
                    WHEN 'email.bounced' THEN 'BOUNCED'
                    WHEN 'email.complained' THEN 'COMPLAINED'
                    WHEN 'email.suppressed' THEN 'SUPPRESSED'
               END
               ELSE o.provider_delivery_status
           END,
           provider_delivery_event_at=GREATEST(
               COALESCE(o.provider_delivery_event_at,p_provider_occurred_at),
               p_provider_occurred_at
           ),
           updated_at=now()
     WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;

    IF p_suppression_reason IS NOT NULL THEN
        INSERT INTO public.ttl_notification_email_suppressions_v2 (
            recipient_sha256, suppression_reason, provider_event_id
        ) VALUES (
            p_recipient_sha256, p_suppression_reason, p_provider_event_id
        )
        ON CONFLICT (recipient_sha256) DO UPDATE
            SET suppression_reason=CASE
                    WHEN public.ttl_notification_email_suppressions_v2.suppression_reason='COMPLAINT'
                    THEN 'COMPLAINT'
                    ELSE EXCLUDED.suppression_reason
                END,
                provider_event_id=EXCLUDED.provider_event_id,
                updated_at=now();

        -- Suppress queued copies for this exact normalized address. Never modify
        -- user preferences, workspace policy, in-flight leases or accepted sends.
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='SUPPRESSED',
               suppression_reason='RECIPIENT_EMAIL_SUPPRESSED',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=now()
          FROM public.ttl_notifications_inbox_v2 n
          JOIN public.users u ON u.id=n.recipient_user_id
         WHERE o.workspace_id=n.workspace_id
           AND o.notification_id=n.notification_id
           AND o.channel='EMAIL'
           AND o.delivery_status IN ('PENDING','RETRY_SCHEDULED')
           AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256;
    END IF;

    RETURN QUERY SELECT 'APPLIED'::text, v_workspace_id;
END;
$ttl_notifications_resend_event$;

REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_suppress_new_email_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_suppress_new_email$
DECLARE
    v_recipient_email text;
    v_recipient_hash text;
BEGIN
    IF NEW.channel <> 'EMAIL' OR NEW.delivery_status='SUPPRESSED' THEN
        RETURN NEW;
    END IF;

    SELECT u.email INTO v_recipient_email
      FROM public.ttl_notifications_inbox_v2 n
      JOIN public.users u ON u.id=n.recipient_user_id
     WHERE n.workspace_id=NEW.workspace_id AND n.notification_id=NEW.notification_id;

    IF v_recipient_email IS NOT NULL THEN
        v_recipient_hash := encode(pg_catalog.sha256(convert_to(lower(btrim(v_recipient_email)),'UTF8')),'hex');
        IF EXISTS (
            SELECT 1 FROM public.ttl_notification_email_suppressions_v2 s
            WHERE s.recipient_sha256=v_recipient_hash
        ) THEN
            NEW.delivery_status := 'SUPPRESSED';
            NEW.suppression_reason := 'RECIPIENT_EMAIL_SUPPRESSED';
            NEW.lease_owner := NULL;
            NEW.lease_token := NULL;
            NEW.lease_expires_at := NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$ttl_notifications_suppress_new_email$;

REVOKE ALL ON FUNCTION public.ttl_notifications_suppress_new_email_v2() FROM PUBLIC;
CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2
BEFORE INSERT ON public.ttl_notification_delivery_outbox_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_notifications_suppress_new_email_v2();

DO $notifications_033_final_guard$
BEGIN
    IF NOT has_function_privilege('ttl_app_runtime',
        'public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamp with time zone,text)','EXECUTE') THEN
        RAISE EXCEPTION 'Notifications webhook function grant missing';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','INSERT') THEN
        RAISE EXCEPTION 'API runtime must use the narrow webhook SECURITY DEFINER function only';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid='public.ttl_notification_delivery_outbox_v2'::regclass
          AND tgname='trg_ttl_notifications_suppress_new_email_v2'
          AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION 'Suppression-on-enqueue trigger missing';
    END IF;
END;
$notifications_033_final_guard$;

COMMIT;

       OR p_delivery_id IS NULL
       OR p_provider_message_id IS NULL OR p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$'
       OR p_event_type IS NULL OR p_event_type NOT IN (
            'email.delivered','email.delivery_delayed','email.bounced','email.complained'
       )
       OR p_recipient_sha256 IS NULL OR p_recipient_sha256 !~ '^[0-9a-f]{64}$'
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR p_provider_occurred_at IS NULL
       OR (p_suppression_reason IS NOT NULL AND p_suppression_reason NOT IN ('HARD_BOUNCE','COMPLAINT','PROVIDER_SUPPRESSED'))
       OR (p_event_type='email.complained' AND p_suppression_reason IS DISTINCT FROM 'COMPLAINT')
       OR (p_event_type='email.suppressed' AND p_suppression_reason IS DISTINCT FROM 'PROVIDER_SUPPRESSED')
       OR (p_event_type='email.bounced' AND p_suppression_reason NOT IN ('HARD_BOUNCE') AND p_suppression_reason IS NOT NULL)
       OR (p_event_type NOT IN ('email.bounced','email.complained','email.suppressed') AND p_suppression_reason IS NOT NULL) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_RESEND_WEBHOOK_ARGUMENT_INVALID';
    END IF;

    -- Correlate the provider tag to both the exact delivery and the exact
    -- normalized recipient captured by Resend. A valid signature alone must
    -- never let a malformed/mismatched event suppress an unrelated address.
    SELECT o.workspace_id INTO v_workspace_id
    FROM public.ttl_notification_delivery_outbox_v2 o
    JOIN public.ttl_notifications_inbox_v2 n
      ON n.workspace_id=o.workspace_id AND n.notification_id=o.notification_id
    JOIN public.users u ON u.id=n.recipient_user_id
    WHERE o.delivery_id=p_delivery_id
      AND o.channel='EMAIL'
      AND o.provider='RESEND'
      AND (o.provider_message_id IS NULL OR o.provider_message_id=p_provider_message_id)
      AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256
    FOR UPDATE OF o;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'DELIVERY_NOT_FOUND'::text, NULL::integer;
        RETURN;
    END IF;

    INSERT INTO public.ttl_notification_resend_events_v2 (
        provider_event_id, workspace_id, delivery_id, provider_message_id,
        event_type, recipient_sha256, payload_sha256, provider_occurred_at
    ) VALUES (
        p_provider_event_id, v_workspace_id, p_delivery_id, p_provider_message_id,
        p_event_type, p_recipient_sha256, p_payload_sha256, p_provider_occurred_at
    )
    ON CONFLICT (provider_event_id) DO NOTHING
    RETURNING provider_event_id INTO v_inserted_event_id;

    IF v_inserted_event_id IS NULL THEN
        SELECT e.workspace_id, e.delivery_id, e.provider_message_id, e.event_type,
               e.recipient_sha256, e.payload_sha256
          INTO v_existing_event
          FROM public.ttl_notification_resend_events_v2 e
         WHERE e.provider_event_id=p_provider_event_id;
        IF NOT FOUND
           OR v_existing_event.workspace_id IS DISTINCT FROM v_workspace_id
           OR v_existing_event.delivery_id IS DISTINCT FROM p_delivery_id
           OR v_existing_event.provider_message_id IS DISTINCT FROM p_provider_message_id
           OR v_existing_event.event_type IS DISTINCT FROM p_event_type
           OR v_existing_event.recipient_sha256 IS DISTINCT FROM p_recipient_sha256
           OR v_existing_event.payload_sha256 IS DISTINCT FROM p_payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_RESEND_EVENT_ID_COLLISION';
        END IF;
        RETURN QUERY SELECT 'DUPLICATE'::text, v_workspace_id;
        RETURN;
    END IF;

    UPDATE public.ttl_notification_delivery_outbox_v2 o
       SET provider_message_id=COALESCE(o.provider_message_id,p_provider_message_id),
           provider_delivery_status=CASE
               WHEN o.provider_delivery_event_at IS NULL OR p_provider_occurred_at >= o.provider_delivery_event_at
               THEN CASE p_event_type
                    WHEN 'email.delivered' THEN 'DELIVERED'
                    WHEN 'email.delivery_delayed' THEN 'DELIVERY_DELAYED'
                    WHEN 'email.bounced' THEN 'BOUNCED'
                    WHEN 'email.complained' THEN 'COMPLAINED'
                    WHEN 'email.suppressed' THEN 'SUPPRESSED'
               END
               ELSE o.provider_delivery_status
           END,
           provider_delivery_event_at=GREATEST(
               COALESCE(o.provider_delivery_event_at,p_provider_occurred_at),
               p_provider_occurred_at
           ),
           updated_at=now()
     WHERE o.workspace_id=v_workspace_id AND o.delivery_id=p_delivery_id;

    IF p_suppression_reason IS NOT NULL THEN
        INSERT INTO public.ttl_notification_email_suppressions_v2 (
            recipient_sha256, suppression_reason, provider_event_id
        ) VALUES (
            p_recipient_sha256, p_suppression_reason, p_provider_event_id
        )
        ON CONFLICT (recipient_sha256) DO UPDATE
            SET suppression_reason=CASE
                    WHEN public.ttl_notification_email_suppressions_v2.suppression_reason='COMPLAINT'
                    THEN 'COMPLAINT'
                    ELSE EXCLUDED.suppression_reason
                END,
                provider_event_id=EXCLUDED.provider_event_id,
                updated_at=now();

        -- Suppress queued copies for this exact normalized address. Never modify
        -- user preferences, workspace policy, in-flight leases or accepted sends.
        UPDATE public.ttl_notification_delivery_outbox_v2 o
           SET delivery_status='SUPPRESSED',
               suppression_reason='RECIPIENT_EMAIL_SUPPRESSED',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=now()
          FROM public.ttl_notifications_inbox_v2 n
          JOIN public.users u ON u.id=n.recipient_user_id
         WHERE o.workspace_id=n.workspace_id
           AND o.notification_id=n.notification_id
           AND o.channel='EMAIL'
           AND o.delivery_status IN ('PENDING','RETRY_SCHEDULED')
           AND encode(pg_catalog.sha256(convert_to(lower(btrim(u.email)),'UTF8')),'hex')=p_recipient_sha256;
    END IF;

    RETURN QUERY SELECT 'APPLIED'::text, v_workspace_id;
END;
$ttl_notifications_resend_event$;

REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_notifications_suppress_new_email_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $ttl_notifications_suppress_new_email$
DECLARE
    v_recipient_email text;
    v_recipient_hash text;
BEGIN
    IF NEW.channel <> 'EMAIL' OR NEW.delivery_status='SUPPRESSED' THEN
        RETURN NEW;
    END IF;

    SELECT u.email INTO v_recipient_email
      FROM public.ttl_notifications_inbox_v2 n
      JOIN public.users u ON u.id=n.recipient_user_id
     WHERE n.workspace_id=NEW.workspace_id AND n.notification_id=NEW.notification_id;

    IF v_recipient_email IS NOT NULL THEN
        v_recipient_hash := encode(pg_catalog.sha256(convert_to(lower(btrim(v_recipient_email)),'UTF8')),'hex');
        IF EXISTS (
            SELECT 1 FROM public.ttl_notification_email_suppressions_v2 s
            WHERE s.recipient_sha256=v_recipient_hash
        ) THEN
            NEW.delivery_status := 'SUPPRESSED';
            NEW.suppression_reason := 'RECIPIENT_EMAIL_SUPPRESSED';
            NEW.lease_owner := NULL;
            NEW.lease_token := NULL;
            NEW.lease_expires_at := NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$ttl_notifications_suppress_new_email$;

REVOKE ALL ON FUNCTION public.ttl_notifications_suppress_new_email_v2() FROM PUBLIC;
CREATE TRIGGER trg_ttl_notifications_suppress_new_email_v2
BEFORE INSERT ON public.ttl_notification_delivery_outbox_v2
FOR EACH ROW EXECUTE FUNCTION public.ttl_notifications_suppress_new_email_v2();

DO $notifications_033_final_guard$
BEGIN
    IF NOT has_function_privilege('ttl_app_runtime',
        'public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamp with time zone,text)','EXECUTE') THEN
        RAISE EXCEPTION 'Notifications webhook function grant missing';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','INSERT') THEN
        RAISE EXCEPTION 'API runtime must use the narrow webhook SECURITY DEFINER function only';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid='public.ttl_notification_delivery_outbox_v2'::regclass
          AND tgname='trg_ttl_notifications_suppress_new_email_v2'
          AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION 'Suppression-on-enqueue trigger missing';
    END IF;
END;
$notifications_033_final_guard$;

COMMIT;
