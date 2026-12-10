-- TTL PTL Recipient Registry Foundation V1.1
-- Additive schema installation only. No existing PTL grant, event, snapshot,
-- hash, publication, evidence, or recipient history is rewritten or deleted.
-- Execute only on the approved notifications_acceptance branch as neondb_owner.
-- Canonical entity reads are limited to the origin workspace or a workspace
-- with its own registration; no blanket cross-workspace directory read.

BEGIN;

DO $guard$
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_APPLY_DATABASE_MISMATCH';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_APPLY_REQUIRES_SCHEMA_OWNER';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_APPLY_BRANCH_MISMATCH';
    END IF;
    IF current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_APPLY_PROJECT_MISMATCH';
    END IF;
END;
$guard$;

CREATE TABLE IF NOT EXISTS public.ttl_ptl_recipient_entities_v2 (
    recipient_entity_id uuid NOT NULL DEFAULT gen_random_uuid(),
    recipient_reference varchar(29) NOT NULL DEFAULT
        ('PTLR-' || upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 24))),
    legal_name varchar(512) NOT NULL,
    institution_type varchar(128) NOT NULL,
    jurisdiction varchar(128),
    registry_authority varchar(256),
    external_registry_reference varchar(256),
    created_in_workspace_id integer NOT NULL,
    created_by_user_id integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ttl_ptl_recipient_entities_v2_pkey PRIMARY KEY (recipient_entity_id),
    CONSTRAINT uq_ttl_ptl_recipient_entity_reference_v2 UNIQUE (recipient_reference),
    CONSTRAINT fk_ttl_ptl_recipient_entity_workspace_v2
        FOREIGN KEY (created_in_workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_recipient_entity_creator_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_recipient_entity_legal_name_v2 CHECK (length(btrim(legal_name)) > 0),
    CONSTRAINT ck_ttl_ptl_recipient_entity_type_v2 CHECK (length(btrim(institution_type)) > 0),
    CONSTRAINT ck_ttl_ptl_recipient_entity_reference_v2 CHECK (recipient_reference ~ '^PTLR-[A-F0-9]{24}$')
);

CREATE TABLE IF NOT EXISTS public.ttl_ptl_workspace_recipient_registrations_v2 (
    registration_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    recipient_entity_id uuid NOT NULL,
    audience_class varchar(32) NOT NULL,
    lifecycle_state varchar(24) NOT NULL DEFAULT 'PENDING_VERIFICATION',
    identity_assurance_level varchar(24) NOT NULL DEFAULT 'DECLARED',
    evidence_source_type varchar(48),
    evidence_reference varchar(256),
    evidence_sha256 varchar(64),
    created_by_user_id integer NOT NULL,
    verified_by_user_id integer,
    verified_at timestamptz,
    suspended_at timestamptz,
    revoked_at timestamptz,
    version_number integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ttl_ptl_workspace_recipient_registrations_v2_pkey PRIMARY KEY (registration_id),
    CONSTRAINT uq_ttl_ptl_recipient_registration_workspace_id_v2 UNIQUE (workspace_id, registration_id),
    CONSTRAINT uq_ttl_ptl_recipient_registration_audience_v2
        UNIQUE (workspace_id, recipient_entity_id, audience_class),
    CONSTRAINT fk_ttl_ptl_recipient_registration_workspace_v2
        FOREIGN KEY (workspace_id) REFERENCES public.workspaces(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_recipient_registration_entity_v2
        FOREIGN KEY (recipient_entity_id) REFERENCES public.ttl_ptl_recipient_entities_v2(recipient_entity_id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_recipient_registration_creator_v2
        FOREIGN KEY (created_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_recipient_registration_verifier_v2
        FOREIGN KEY (verified_by_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_recipient_registration_audience_v2 CHECK (
        audience_class IN ('ALLOCATOR','REGULATOR','INDEPENDENT_AUDITOR','MANAGEMENT_REPRESENTATIVE','INTERNAL_USER')
    ),
    CONSTRAINT ck_ttl_ptl_recipient_registration_state_v2 CHECK (
        lifecycle_state IN ('PENDING_VERIFICATION','VERIFIED','SUSPENDED','REVOKED')
    ),
    CONSTRAINT ck_ttl_ptl_recipient_registration_assurance_v2 CHECK (
        identity_assurance_level IN ('DECLARED','DOCUMENTED','REGISTRY_CONFIRMED')
    ),
    CONSTRAINT ck_ttl_ptl_recipient_registration_independent_verifier_v2 CHECK (
        verified_by_user_id IS NULL OR verified_by_user_id <> created_by_user_id
    ),
    CONSTRAINT ck_ttl_ptl_recipient_registration_verified_evidence_v2 CHECK (
        lifecycle_state <> 'VERIFIED' OR (
            verified_by_user_id IS NOT NULL AND verified_at IS NOT NULL
            AND identity_assurance_level <> 'DECLARED'
            AND evidence_source_type IS NOT NULL
            AND evidence_reference IS NOT NULL
            AND evidence_sha256 IS NOT NULL
            AND length(evidence_sha256) = 64
        )
    ),
    CONSTRAINT ck_ttl_ptl_recipient_registration_evidence_hash_v2 CHECK (
        evidence_sha256 IS NULL OR length(evidence_sha256) = 64
    ),
    CONSTRAINT ck_ttl_ptl_recipient_registration_version_v2 CHECK (version_number >= 1)
);

CREATE TABLE IF NOT EXISTS public.ttl_ptl_workspace_recipient_events_v2 (
    event_id uuid NOT NULL DEFAULT gen_random_uuid(),
    workspace_id integer NOT NULL,
    registration_id uuid NOT NULL,
    event_sequence integer NOT NULL,
    event_type varchar(32) NOT NULL,
    previous_state varchar(24),
    new_state varchar(24),
    actor_user_id integer NOT NULL,
    reason text NOT NULL,
    evidence_source_type varchar(48),
    evidence_reference varchar(256),
    evidence_sha256 varchar(64),
    previous_event_sha256 varchar(64),
    event_sha256 varchar(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ttl_ptl_workspace_recipient_events_v2_pkey PRIMARY KEY (event_id),
    CONSTRAINT uq_ttl_ptl_recipient_event_sequence_v2 UNIQUE (workspace_id, registration_id, event_sequence),
    CONSTRAINT fk_ttl_ptl_recipient_event_registration_v2
        FOREIGN KEY (workspace_id, registration_id)
        REFERENCES public.ttl_ptl_workspace_recipient_registrations_v2(workspace_id, registration_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ttl_ptl_recipient_event_actor_v2
        FOREIGN KEY (actor_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_ttl_ptl_recipient_event_sequence_v2 CHECK (event_sequence >= 1),
    CONSTRAINT ck_ttl_ptl_recipient_event_type_v2 CHECK (
        event_type IN ('REGISTERED','VERIFICATION_SUBMITTED','VERIFIED','SUSPENDED','REACTIVATED','REVOKED')
    ),
    CONSTRAINT ck_ttl_ptl_recipient_event_hash_v2 CHECK (length(event_sha256) = 64),
    CONSTRAINT ck_ttl_ptl_recipient_event_previous_hash_v2 CHECK (
        previous_event_sha256 IS NULL OR length(previous_event_sha256) = 64
    ),
    CONSTRAINT ck_ttl_ptl_recipient_event_evidence_hash_v2 CHECK (
        evidence_sha256 IS NULL OR length(evidence_sha256) = 64
    ),
    CONSTRAINT ck_ttl_ptl_recipient_event_reason_v2 CHECK (length(btrim(reason)) > 0)
);

CREATE INDEX IF NOT EXISTS ix_ttl_ptl_recipient_entity_legal_name_v2
    ON public.ttl_ptl_recipient_entities_v2 (lower(legal_name));
CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_ptl_recipient_entity_external_registry_v2
    ON public.ttl_ptl_recipient_entities_v2 (
        lower(registry_authority), upper(jurisdiction), external_registry_reference
    )
    WHERE registry_authority IS NOT NULL
      AND jurisdiction IS NOT NULL
      AND external_registry_reference IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_ttl_ptl_recipient_registration_workspace_state_v2
    ON public.ttl_ptl_workspace_recipient_registrations_v2 (workspace_id, lifecycle_state, audience_class);
CREATE INDEX IF NOT EXISTS ix_ttl_ptl_recipient_registration_entity_v2
    ON public.ttl_ptl_workspace_recipient_registrations_v2 (recipient_entity_id, workspace_id);
CREATE INDEX IF NOT EXISTS ix_ttl_ptl_recipient_event_registration_v2
    ON public.ttl_ptl_workspace_recipient_events_v2 (workspace_id, registration_id, event_sequence);

CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_registry_reject_mutation_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRY_APPEND_ONLY_RECORD';
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_registration_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF NEW.registration_id IS DISTINCT FROM OLD.registration_id
       OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
       OR NEW.recipient_entity_id IS DISTINCT FROM OLD.recipient_entity_id
       OR NEW.audience_class IS DISTINCT FROM OLD.audience_class
       OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_IDENTITY_FIELDS_IMMUTABLE';
    END IF;
    IF NEW.version_number <> OLD.version_number + 1 THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_VERSION_MUST_INCREMENT_BY_ONE';
    END IF;
    IF OLD.lifecycle_state = 'REVOKED' AND NEW.lifecycle_state <> 'REVOKED' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_REVOKED_IS_TERMINAL';
    END IF;
    IF OLD.lifecycle_state = 'PENDING_VERIFICATION'
       AND NEW.lifecycle_state NOT IN ('PENDING_VERIFICATION','VERIFIED','SUSPENDED','REVOKED') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_INVALID_TRANSITION';
    END IF;
    IF OLD.lifecycle_state = 'VERIFIED'
       AND NEW.lifecycle_state NOT IN ('VERIFIED','SUSPENDED','REVOKED') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_INVALID_TRANSITION';
    END IF;
    IF OLD.lifecycle_state = 'SUSPENDED'
       AND NEW.lifecycle_state NOT IN ('SUSPENDED','VERIFIED','REVOKED') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_INVALID_TRANSITION';
    END IF;
    IF NEW.lifecycle_state = 'VERIFIED' AND (
        NEW.verified_by_user_id IS NULL
        OR NEW.verified_by_user_id = NEW.created_by_user_id
        OR NEW.verified_at IS NULL
        OR NEW.identity_assurance_level = 'DECLARED'
        OR NEW.evidence_source_type IS NULL
        OR NEW.evidence_reference IS NULL
        OR NEW.evidence_sha256 IS NULL
        OR length(NEW.evidence_sha256) <> 64
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_VERIFICATION_REQUIREMENTS_NOT_MET';
    END IF;
    IF OLD.lifecycle_state <> 'SUSPENDED' AND NEW.lifecycle_state = 'SUSPENDED'
       AND NEW.suspended_at IS NULL THEN
        NEW.suspended_at := clock_timestamp();
    END IF;
    IF OLD.lifecycle_state <> 'REVOKED' AND NEW.lifecycle_state = 'REVOKED'
       AND NEW.revoked_at IS NULL THEN
        NEW.revoked_at := clock_timestamp();
    END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$function$;

DO $triggers$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_ttl_ptl_recipient_entity_no_mutation_v2' AND NOT tgisinternal) THEN
        CREATE TRIGGER trg_ttl_ptl_recipient_entity_no_mutation_v2
        BEFORE UPDATE OR DELETE ON public.ttl_ptl_recipient_entities_v2
        FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_recipient_registry_reject_mutation_v2();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_ttl_ptl_recipient_registration_no_delete_v2' AND NOT tgisinternal) THEN
        CREATE TRIGGER trg_ttl_ptl_recipient_registration_no_delete_v2
        BEFORE DELETE ON public.ttl_ptl_workspace_recipient_registrations_v2
        FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_recipient_registry_reject_mutation_v2();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_ttl_ptl_recipient_registration_guard_v2' AND NOT tgisinternal) THEN
        CREATE TRIGGER trg_ttl_ptl_recipient_registration_guard_v2
        BEFORE UPDATE ON public.ttl_ptl_workspace_recipient_registrations_v2
        FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_recipient_registration_guard_v2();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_ttl_ptl_recipient_event_no_mutation_v2' AND NOT tgisinternal) THEN
        CREATE TRIGGER trg_ttl_ptl_recipient_event_no_mutation_v2
        BEFORE UPDATE OR DELETE ON public.ttl_ptl_workspace_recipient_events_v2
        FOR EACH ROW EXECUTE FUNCTION public.ttl_ptl_recipient_registry_reject_mutation_v2();
    END IF;
END;
$triggers$;

ALTER TABLE public.ttl_ptl_recipient_entities_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_recipient_entities_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2 FORCE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2 FORCE ROW LEVEL SECURITY;

DO $policies$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_recipient_entities_v2'
          AND policyname='ttl_ptl_recipient_entities_workspace_context_v2'
    ) THEN
        CREATE POLICY ttl_ptl_recipient_entities_workspace_context_v2
        ON public.ttl_ptl_recipient_entities_v2
        FOR SELECT TO ttl_app_runtime
        USING (
            created_in_workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            OR EXISTS (
                SELECT 1
                FROM public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
                WHERE registration.recipient_entity_id = ttl_ptl_recipient_entities_v2.recipient_entity_id
                  AND registration.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            )
        );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_recipient_entities_v2'
          AND policyname='ttl_ptl_recipient_entities_origin_workspace_insert_v2'
    ) THEN
        CREATE POLICY ttl_ptl_recipient_entities_origin_workspace_insert_v2
        ON public.ttl_ptl_recipient_entities_v2
        FOR INSERT TO ttl_app_runtime
        WITH CHECK (
            created_in_workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        );
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_workspace_recipient_registrations_v2'
          AND policyname='ttl_ptl_workspace_recipient_registrations_scope_v2'
    ) THEN
        CREATE POLICY ttl_ptl_workspace_recipient_registrations_scope_v2
        ON public.ttl_ptl_workspace_recipient_registrations_v2
        FOR ALL TO ttl_app_runtime
        USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
        WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public' AND tablename='ttl_ptl_workspace_recipient_events_v2'
          AND policyname='ttl_ptl_workspace_recipient_events_scope_v2'
    ) THEN
        CREATE POLICY ttl_ptl_workspace_recipient_events_scope_v2
        ON public.ttl_ptl_workspace_recipient_events_v2
        FOR ALL TO ttl_app_runtime
        USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
        WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);
    END IF;
END;
$policies$;

REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_recipient_entities_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_workspace_recipient_registrations_v2 FROM PUBLIC;
REVOKE ALL PRIVILEGES ON TABLE public.ttl_ptl_workspace_recipient_events_v2 FROM PUBLIC;
GRANT SELECT, INSERT ON TABLE public.ttl_ptl_recipient_entities_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT, UPDATE ON TABLE public.ttl_ptl_workspace_recipient_registrations_v2 TO ttl_app_runtime;
GRANT SELECT, INSERT ON TABLE public.ttl_ptl_workspace_recipient_events_v2 TO ttl_app_runtime;

COMMIT;
