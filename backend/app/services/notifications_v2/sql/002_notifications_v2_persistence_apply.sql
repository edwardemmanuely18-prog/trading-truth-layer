-- NOTIFICATIONS-01B persistence foundation.
-- Execute only after 001_notifications_v2_persistence_preflight_read_only.sql passes.
-- This script creates exactly three tables. It does not create routes, workers,
-- inbox items, delivery tables, new roles, entitlements, or billing objects.

BEGIN;

DO $ttl_notifications_01b_preconditions$
BEGIN
    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.users') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B parent tables are missing';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B expected runtime role ttl_app_runtime is missing';
    END IF;
    IF NOT has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B operator lacks CREATE privilege on schema public';
    END IF;
    IF to_regclass('public.ttl_notification_event_receipts_v2') IS NOT NULL
       OR to_regclass('public.ttl_workspace_notification_policies_v2') IS NOT NULL
       OR to_regclass('public.ttl_user_notification_preferences_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B target table already exists; inspect schema before applying';
    END IF;
    IF to_regprocedure('gen_random_uuid()') IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B gen_random_uuid() is unavailable';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = 'public.workspace_memberships'::regclass
          AND c.contype = 'u'
          AND c.conname = 'uq_workspace_membership_workspace_user'
          AND pg_get_constraintdef(c.oid) ILIKE '%UNIQUE (workspace_id, user_id)%'
    ) THEN
        RAISE EXCEPTION 'NOTIFICATIONS-01B required workspace membership composite unique key is missing';
    END IF;
END;
$ttl_notifications_01b_preconditions$;

CREATE TABLE public.ttl_workspace_notification_policies_v2 (
    workspace_id integer NOT NULL,
    notifications_enabled boolean NOT NULL DEFAULT true,
    in_app_enabled boolean NOT NULL DEFAULT true,
    email_enabled boolean NOT NULL DEFAULT false,
    policy_version integer NOT NULL DEFAULT 1,
    created_by_user_id integer NULL,
    updated_by_user_id integer NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_workspace_notification_policies_v2 PRIMARY KEY (workspace_id),
    CONSTRAINT fk_ttl_workspace_notification_policy_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT fk_ttl_workspace_notification_policy_created_by_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL,
    CONSTRAINT fk_ttl_workspace_notification_policy_updated_by_v2
        FOREIGN KEY (updated_by_user_id) REFERENCES public.users(id) ON DELETE SET NULL,
    CONSTRAINT ck_ttl_workspace_notification_policy_version_v2 CHECK (policy_version >= 1)
);

CREATE TABLE public.ttl_user_notification_preferences_v2 (
    workspace_id integer NOT NULL,
    user_id integer NOT NULL,
    in_app_enabled boolean NOT NULL DEFAULT true,
    email_enabled boolean NOT NULL DEFAULT false,
    preference_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_user_notification_preferences_v2 PRIMARY KEY (workspace_id, user_id),
    CONSTRAINT fk_ttl_user_notification_preference_membership_v2
        FOREIGN KEY (workspace_id, user_id)
        REFERENCES public.workspace_memberships(workspace_id, user_id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_user_notification_preference_version_v2 CHECK (preference_version >= 1)
);

CREATE INDEX ix_ttl_user_notification_preferences_user_workspace_v2
    ON public.ttl_user_notification_preferences_v2 (user_id, workspace_id);

CREATE TABLE public.ttl_notification_event_receipts_v2 (
    receipt_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    source_domain varchar(64) NOT NULL,
    source_event_id varchar(128) NOT NULL,
    schema_version integer NOT NULL,
    source_event_type varchar(120) NOT NULL,
    source_entity_type varchar(96) NOT NULL,
    source_entity_id varchar(128) NOT NULL,
    occurred_at timestamptz NOT NULL,
    actor_kind varchar(24) NULL,
    actor_id varchar(128) NULL,
    severity varchar(16) NULL,
    visibility_class varchar(32) NOT NULL DEFAULT 'WORKSPACE_INTERNAL',
    correlation_id varchar(128) NULL,
    causation_id varchar(128) NULL,
    safe_context_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    payload_sha256 varchar(64) NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_ttl_notification_event_receipts_v2 PRIMARY KEY (receipt_id),
    CONSTRAINT uq_ttl_notification_event_receipt_idempotency_v2
        UNIQUE (workspace_id, source_domain, source_event_id),
    CONSTRAINT uq_ttl_notification_event_receipt_workspace_id_v2
        UNIQUE (workspace_id, receipt_id),
    CONSTRAINT fk_ttl_notification_event_receipt_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE CASCADE,
    CONSTRAINT ck_ttl_notification_event_schema_version_v2 CHECK (schema_version >= 1),
    CONSTRAINT ck_ttl_notification_event_source_domain_v2
        CHECK (source_domain ~ '^[a-z][a-z0-9_]{0,63}$'),
    CONSTRAINT ck_ttl_notification_event_type_v2
        CHECK (source_event_type ~ '^[A-Z][A-Z0-9_.-]{0,119}$'),
    CONSTRAINT ck_ttl_notification_event_entity_type_v2
        CHECK (source_entity_type ~ '^[a-z][a-z0-9_.-]{0,95}$'),
    CONSTRAINT ck_ttl_notification_event_source_event_id_v2
        CHECK (length(btrim(source_event_id)) BETWEEN 1 AND 128),
    CONSTRAINT ck_ttl_notification_event_source_entity_id_v2
        CHECK (length(btrim(source_entity_id)) BETWEEN 1 AND 128),
    CONSTRAINT ck_ttl_notification_event_visibility_v2
        CHECK (visibility_class = 'WORKSPACE_INTERNAL'),
    CONSTRAINT ck_ttl_notification_event_severity_v2
        CHECK (severity IS NULL OR severity IN ('INFO','LOW','MEDIUM','HIGH','CRITICAL')),
    CONSTRAINT ck_ttl_notification_event_actor_pair_v2
        CHECK (
            (actor_kind IS NULL AND actor_id IS NULL)
            OR (
                actor_kind IN ('INTERNAL_USER','SYSTEM','SERVICE')
                AND actor_id IS NOT NULL
                AND length(btrim(actor_id)) BETWEEN 1 AND 128
            )
        ),
    CONSTRAINT ck_ttl_notification_event_safe_context_v2
        CHECK (
            jsonb_typeof(safe_context_json) = 'object'
            AND octet_length(safe_context_json::text) <= 16384
        ),
    CONSTRAINT ck_ttl_notification_event_payload_sha256_v2
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX ix_ttl_notification_event_receipts_workspace_received_v2
    ON public.ttl_notification_event_receipts_v2 (workspace_id, received_at);
CREATE INDEX ix_ttl_notification_event_receipts_workspace_source_type_v2
    ON public.ttl_notification_event_receipts_v2 (workspace_id, source_domain, source_event_type, occurred_at);

-- All tenant-owned tables are both enabled and forced under RLS.
ALTER TABLE public.ttl_workspace_notification_policies_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_workspace_notification_policies_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_user_notification_preferences_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_user_notification_preferences_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_event_receipts_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_notification_event_receipts_v2 FORCE ROW LEVEL SECURITY;

CREATE POLICY ttl_workspace_notification_policy_workspace_scope_v2
ON public.ttl_workspace_notification_policies_v2
FOR ALL TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_user_notification_preferences_self_scope_v2
ON public.ttl_user_notification_preferences_v2
FOR ALL TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
)
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND user_id = NULLIF(current_setting('ttl.user_id', true), '')::integer
);

CREATE POLICY ttl_notification_event_receipts_workspace_select_v2
ON public.ttl_notification_event_receipts_v2
FOR SELECT TO ttl_app_runtime
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notification_event_receipts_workspace_insert_v2
ON public.ttl_notification_event_receipts_v2
FOR INSERT TO ttl_app_runtime
WITH CHECK (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

-- Runtime privileges are least-privilege. There are no DELETE, TRUNCATE or
-- sequence grants. Event receipts are immutable to the API runtime role.
REVOKE ALL PRIVILEGES ON TABLE public.ttl_workspace_notification_policies_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_user_notification_preferences_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_notification_event_receipts_v2 FROM PUBLIC, ttl_app_runtime;

GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_workspace_notification_policies_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_user_notification_preferences_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE public.ttl_notification_event_receipts_v2 TO ttl_app_runtime;

COMMIT;
