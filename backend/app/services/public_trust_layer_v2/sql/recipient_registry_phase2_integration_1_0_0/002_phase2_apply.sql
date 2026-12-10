-- TTL PTL Recipient Registry Phase 2 — additive integration apply.
-- Idempotent and non-destructive. Existing rows remain NULL/unbound.
-- This package mirrors the guarded changes already applied to the pinned
-- notifications_acceptance branch; do not execute it against another target.
BEGIN;

DO $preflight$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_WRONG_DATABASE_BRANCH_OR_OPERATOR';
    END IF;
    IF to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grant_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_entities_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_FOUNDATION_MISSING';
    END IF;
END;
$preflight$;

-- Additive nullable bindings preserve every pre-existing grant/access row.
ALTER TABLE public.ttl_ptl_recipient_grants_v2
    ADD COLUMN IF NOT EXISTS recipient_registration_id uuid;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2
    ADD COLUMN IF NOT EXISTS recipient_registration_id uuid;

-- Exact Evidence Registry version is recorded with a verification decision and its event.
ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
    ADD COLUMN IF NOT EXISTS evidence_version integer;
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    ADD COLUMN IF NOT EXISTS evidence_version integer;

DO $constraints$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_ttl_ptl_grant_registration_workspace_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_recipient_grants_v2
            ADD CONSTRAINT fk_ttl_ptl_grant_registration_workspace_v2
            FOREIGN KEY (workspace_id, recipient_registration_id)
            REFERENCES public.ttl_ptl_workspace_recipient_registrations_v2 (workspace_id, registration_id)
            ON DELETE RESTRICT NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_ttl_ptl_access_registration_workspace_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_recipient_access_events_v2
            ADD CONSTRAINT fk_ttl_ptl_access_registration_workspace_v2
            FOREIGN KEY (workspace_id, recipient_registration_id)
            REFERENCES public.ttl_ptl_workspace_recipient_registrations_v2 (workspace_id, registration_id)
            ON DELETE RESTRICT NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_ttl_ptl_recipient_registration_evidence_version_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
            ADD CONSTRAINT ck_ttl_ptl_recipient_registration_evidence_version_v2
            CHECK (evidence_version IS NULL OR evidence_version >= 1) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_ttl_ptl_recipient_registration_verified_evidence_version_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
            ADD CONSTRAINT ck_ttl_ptl_recipient_registration_verified_evidence_version_v2
            CHECK (lifecycle_state <> 'VERIFIED' OR (evidence_version IS NOT NULL AND evidence_version >= 1)) NOT VALID;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_ttl_ptl_recipient_event_evidence_version_v2'
    ) THEN
        ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
            ADD CONSTRAINT ck_ttl_ptl_recipient_event_evidence_version_v2
            CHECK (evidence_version IS NULL OR evidence_version >= 1) NOT VALID;
    END IF;
END;
$constraints$;

ALTER TABLE public.ttl_ptl_recipient_grants_v2
    VALIDATE CONSTRAINT fk_ttl_ptl_grant_registration_workspace_v2;
ALTER TABLE public.ttl_ptl_recipient_access_events_v2
    VALIDATE CONSTRAINT fk_ttl_ptl_access_registration_workspace_v2;
ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
    VALIDATE CONSTRAINT ck_ttl_ptl_recipient_registration_evidence_version_v2;
ALTER TABLE public.ttl_ptl_workspace_recipient_registrations_v2
    VALIDATE CONSTRAINT ck_ttl_ptl_recipient_registration_verified_evidence_version_v2;
ALTER TABLE public.ttl_ptl_workspace_recipient_events_v2
    VALIDATE CONSTRAINT ck_ttl_ptl_recipient_event_evidence_version_v2;

CREATE INDEX IF NOT EXISTS ix_ttl_ptl08_grant_registration_workspace_v2
    ON public.ttl_ptl_recipient_grants_v2 (workspace_id, recipient_registration_id)
    WHERE recipient_registration_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_ttl_ptl09_access_registration_workspace_v2
    ON public.ttl_ptl_recipient_access_events_v2 (workspace_id, recipient_registration_id, accessed_at DESC)
    WHERE recipient_registration_id IS NOT NULL;

-- New external grants must point to a verified registration in the same workspace.
-- INTERNAL_USER remains bound to active workspace membership, not the external institution registry.
CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_lifecycle_state text;
    v_audience_class text;
    v_recipient_reference text;
BEGIN
    IF NEW.audience_class = 'INTERNAL_USER' THEN
        IF NEW.recipient_registration_id IS NOT NULL
           OR NEW.purpose_code <> 'INTERNAL_OVERSIGHT' THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_MUST_USE_WORKSPACE_MEMBERSHIP_BINDING';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM public.workspace_memberships AS membership
            WHERE membership.workspace_id = NEW.workspace_id
              AND membership.membership_status = 'active'
              AND encode(sha256(convert_to(
                'TTL-INTERNAL-USER:' || membership.workspace_id::text || ':' || membership.user_id::text,
                'UTF8'
              )), 'hex') = NEW.recipient_reference_sha256
        ) THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.recipient_registration_id IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_REQUIRED_FOR_NEW_GRANT';
    END IF;

    SELECT registration.lifecycle_state, registration.audience_class, entity.recipient_reference
      INTO v_lifecycle_state, v_audience_class, v_recipient_reference
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
      JOIN public.ttl_ptl_recipient_entities_v2 AS entity
        ON entity.recipient_entity_id = registration.recipient_entity_id
     WHERE registration.workspace_id = NEW.workspace_id
       AND registration.registration_id = NEW.recipient_registration_id
     FOR SHARE OF registration;

    IF NOT FOUND OR v_lifecycle_state <> 'VERIFIED' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_NOT_VERIFIED';
    END IF;
    IF v_audience_class IS DISTINCT FROM NEW.audience_class THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_AUDIENCE_MISMATCH';
    END IF;
    IF NEW.recipient_reference_sha256 IS DISTINCT FROM encode(
        sha256(convert_to(v_recipient_reference, 'UTF8')), 'hex'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_CANONICAL_REFERENCE_HASH_MISMATCH';
    END IF;
    IF NOT (
        (NEW.audience_class = 'ALLOCATOR' AND NEW.purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'REGULATOR' AND NEW.purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'INDEPENDENT_AUDITOR' AND NEW.purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'MANAGEMENT_REPRESENTATIVE' AND NEW.purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS'))
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_AUDIENCE_PURPOSE_MISMATCH';
    END IF;
    RETURN NEW;
END;
$function$;

DO $grant_trigger$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid = 'public.ttl_ptl_recipient_grants_v2'::regclass
          AND tgname = 'trg_ttl_ptl_require_verified_registration_v2'
          AND NOT tgisinternal
    ) THEN
        CREATE TRIGGER trg_ttl_ptl_require_verified_registration_v2
        BEFORE INSERT ON public.ttl_ptl_recipient_grants_v2
        FOR EACH ROW
        EXECUTE FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2();
    END IF;
END;
$grant_trigger$;

-- Successful-access events must bind to the exact grant and its currently verified registration.
CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_grant_registration_id uuid;
    v_grant_reference_hash text;
    v_grant_audience_class text;
    v_purpose_code text;
    v_lifecycle_state text;
    v_registration_audience text;
    v_recipient_reference text;
BEGIN
    SELECT grant_row.recipient_registration_id,
           grant_row.recipient_reference_sha256,
           grant_row.audience_class,
           grant_row.purpose_code
      INTO v_grant_registration_id, v_grant_reference_hash, v_grant_audience_class, v_purpose_code
      FROM public.ttl_ptl_recipient_grants_v2 AS grant_row
     WHERE grant_row.workspace_id = NEW.workspace_id
       AND grant_row.grant_id = NEW.grant_id
     FOR SHARE OF grant_row;

    IF NOT FOUND
       OR NEW.recipient_reference_sha256 IS DISTINCT FROM v_grant_reference_hash
       OR NEW.audience_class IS DISTINCT FROM v_grant_audience_class
       OR NEW.purpose_code IS DISTINCT FROM v_purpose_code THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_ACCESS_EVENT_GRANT_BINDING_INVALID';
    END IF;

    IF NEW.audience_class = 'INTERNAL_USER' THEN
        IF NEW.recipient_registration_id IS NOT NULL
           OR v_grant_registration_id IS NOT NULL
           OR NEW.purpose_code <> 'INTERNAL_OVERSIGHT'
           OR NOT EXISTS (
                SELECT 1 FROM public.workspace_memberships AS membership
                WHERE membership.workspace_id = NEW.workspace_id
                  AND membership.membership_status = 'active'
                  AND encode(sha256(convert_to(
                    'TTL-INTERNAL-USER:' || membership.workspace_id::text || ':' || membership.user_id::text,
                    'UTF8'
                  )), 'hex') = NEW.recipient_reference_sha256
           ) THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACCESS_EVENT_MEMBERSHIP_BINDING_INVALID';
        END IF;
        RETURN NEW;
    END IF;

    SELECT registration.lifecycle_state, registration.audience_class, entity.recipient_reference
      INTO v_lifecycle_state, v_registration_audience, v_recipient_reference
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
      JOIN public.ttl_ptl_recipient_entities_v2 AS entity
        ON entity.recipient_entity_id = registration.recipient_entity_id
     WHERE registration.workspace_id = NEW.workspace_id
       AND registration.registration_id = v_grant_registration_id
     FOR SHARE OF registration;

    IF NOT FOUND
       OR NEW.recipient_registration_id IS DISTINCT FROM v_grant_registration_id
       OR v_grant_registration_id IS NULL
       OR v_lifecycle_state <> 'VERIFIED'
       OR v_registration_audience IS DISTINCT FROM v_grant_audience_class
       OR v_recipient_reference IS NULL
       OR NOT EXISTS (
            SELECT 1
            FROM public.ttl_ptl_publication_governance_events_v2 AS issued
            WHERE issued.workspace_id = NEW.workspace_id
              AND issued.publication_id = (SELECT g.publication_id FROM public.ttl_ptl_recipient_grants_v2 AS g
                                            WHERE g.workspace_id = NEW.workspace_id AND g.grant_id = NEW.grant_id)
              AND issued.recipient_grant_id = NEW.grant_id
              AND issued.event_type = 'RECIPIENT_GRANT_ISSUED'
              AND issued.event_payload->>'recipient_registration_id' = v_grant_registration_id::text
              AND issued.event_payload->>'registration_version' = v_registration_version::text
       )
       OR NEW.recipient_reference_sha256 IS DISTINCT FROM encode(
            sha256(convert_to(v_recipient_reference, 'UTF8')), 'hex'
       ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_ACCESS_EVENT_REGISTRATION_BINDING_INVALID';
    END IF;
    RETURN NEW;
END;
$function$;

DO $access_trigger$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgrelid = 'public.ttl_ptl_recipient_access_events_v2'::regclass
          AND tgname = 'trg_ttl_ptl_access_event_registration_guard_v2'
          AND NOT tgisinternal
    ) THEN
        CREATE TRIGGER trg_ttl_ptl_access_event_registration_guard_v2
        BEFORE INSERT ON public.ttl_ptl_recipient_access_events_v2
        FOR EACH ROW
        EXECUTE FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2();
    END IF;
END;
$access_trigger$;

-- Resolver denies unbound historical external grants. Internal users are still resolved
-- through an active workspace_memberships row. Access-event insertion is atomic with resolution.
CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2(
    p_token_sha256 text,
    p_recipient_reference_sha256 text DEFAULT NULL::text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_payload jsonb;
    v_workspace_id integer;
    v_publication_id uuid;
    v_grant_id uuid;
    v_registration_id uuid;
    v_snapshot_id uuid;
    v_publication_version integer;
    v_audience_class varchar(32);
    v_purpose_code varchar(64);
    v_recipient_reference_sha256 varchar(64);
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN RETURN NULL; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN RETURN NULL; END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_recipient_reference_sha256 IS NULL
       OR p_recipient_reference_sha256 !~ '^[0-9a-f]{64}$' THEN RETURN NULL; END IF;

    PERFORM set_config('ttl.ptl08_definer_access', 'true', true);

    SELECT disclosure.disclosure_payload, grant_row.workspace_id, grant_row.publication_id,
           grant_row.grant_id, grant_row.recipient_registration_id, grant_row.disclosure_snapshot_id,
           grant_row.publication_version, grant_row.audience_class, grant_row.purpose_code,
           grant_row.recipient_reference_sha256
      INTO v_payload, v_workspace_id, v_publication_id, v_grant_id, v_registration_id,
           v_snapshot_id, v_publication_version, v_audience_class, v_purpose_code,
           v_recipient_reference_sha256
      FROM public.ttl_ptl_recipient_grants_v2 AS grant_row
      LEFT JOIN public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
        ON registration.workspace_id = grant_row.workspace_id
       AND registration.registration_id = grant_row.recipient_registration_id
      LEFT JOIN public.ttl_ptl_recipient_entities_v2 AS recipient_entity
        ON recipient_entity.recipient_entity_id = registration.recipient_entity_id
      JOIN public.ttl_ptl_publications_v2 AS publication
        ON publication.workspace_id = grant_row.workspace_id
       AND publication.publication_id = grant_row.publication_id
      JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 AS disclosure
        ON disclosure.workspace_id = grant_row.workspace_id
       AND disclosure.snapshot_id = grant_row.disclosure_snapshot_id
       AND disclosure.disclosure_sha256 = grant_row.disclosure_sha256
      JOIN public.ttl_ptl_subjects_v2 AS subject
        ON subject.workspace_id = publication.workspace_id
       AND subject.subject_id = publication.subject_id
     WHERE grant_row.token_sha256 = p_token_sha256
       AND grant_row.expires_at > statement_timestamp()
       AND publication.lifecycle_state = 'PUBLISHED'
       AND (publication.valid_from IS NULL OR publication.valid_from <= statement_timestamp())
       AND (publication.valid_to IS NULL OR publication.valid_to > statement_timestamp())
       AND publication.publication_version = grant_row.publication_version
       AND publication.audience_class = grant_row.audience_class
       AND publication.purpose_code = grant_row.purpose_code
       AND disclosure.publication_version = grant_row.publication_version
       AND disclosure.audience_class = grant_row.audience_class
       AND disclosure.purpose_code = grant_row.purpose_code
       AND publication.source_profile_version = subject.version
       AND subject.profile_status = 'ACTIVE'
       AND grant_row.recipient_reference_sha256 = p_recipient_reference_sha256
       AND NOT EXISTS (
           SELECT 1 FROM public.ttl_ptl_recipient_grant_events_v2 AS revoke_event
           WHERE revoke_event.workspace_id = grant_row.workspace_id
             AND revoke_event.grant_id = grant_row.grant_id
             AND revoke_event.event_type = 'REVOKED'
       )
       AND (
          (
            grant_row.audience_class = 'INTERNAL_USER'
            AND grant_row.recipient_registration_id IS NULL
            AND grant_row.purpose_code = 'INTERNAL_OVERSIGHT'
            AND EXISTS (
                SELECT 1 FROM public.workspace_memberships AS membership
                WHERE membership.workspace_id = grant_row.workspace_id
                  AND membership.membership_status = 'active'
                  AND encode(sha256(convert_to(
                    'TTL-INTERNAL-USER:' || membership.workspace_id::text || ':' || membership.user_id::text,
                    'UTF8'
                  )), 'hex') = grant_row.recipient_reference_sha256
            )
          )
          OR
          (
            grant_row.audience_class <> 'INTERNAL_USER'
            AND registration.lifecycle_state = 'VERIFIED'
            AND registration.suspended_at IS NULL
            AND registration.revoked_at IS NULL
            AND registration.audience_class = grant_row.audience_class
            AND recipient_entity.recipient_reference IS NOT NULL
            AND grant_row.recipient_registration_id IS NOT NULL
            -- The immutable issuance event binds this grant to one exact
            -- registration version. Suspend/re-verify increments the version,
            -- so an old grant cannot become valid again.
            AND EXISTS (
                SELECT 1
                FROM public.ttl_ptl_publication_governance_events_v2 AS issued
                WHERE issued.workspace_id = grant_row.workspace_id
                  AND issued.publication_id = grant_row.publication_id
                  AND issued.recipient_grant_id = grant_row.grant_id
                  AND issued.event_type = 'RECIPIENT_GRANT_ISSUED'
                  AND issued.event_payload->>'recipient_registration_id' = registration.registration_id::text
                  AND issued.event_payload->>'registration_version' = registration.version_number::text
            )
            AND grant_row.recipient_reference_sha256 = encode(
                sha256(convert_to(recipient_entity.recipient_reference, 'UTF8')), 'hex'
            )
            AND (
                (grant_row.audience_class = 'ALLOCATOR' AND grant_row.purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS'))
                OR (grant_row.audience_class = 'REGULATOR' AND grant_row.purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS'))
                OR (grant_row.audience_class = 'INDEPENDENT_AUDITOR' AND grant_row.purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS'))
                OR (grant_row.audience_class = 'MANAGEMENT_REPRESENTATIVE' AND grant_row.purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS'))
            )
          )
       )
     LIMIT 1
     FOR SHARE OF grant_row;

    IF v_payload IS NOT NULL THEN
        INSERT INTO public.ttl_ptl_recipient_access_events_v2 (
            workspace_id, publication_id, grant_id, disclosure_snapshot_id, publication_version,
            audience_class, purpose_code, recipient_reference_sha256, recipient_registration_id
        ) VALUES (
            v_workspace_id, v_publication_id, v_grant_id, v_snapshot_id, v_publication_version,
            v_audience_class, v_purpose_code, v_recipient_reference_sha256, v_registration_id
        );
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access', '', true);
    RETURN v_payload;
END;
$function$;

-- Exact, opaque-reference lookup is not a searchable directory. It requires the
-- active authenticated workspace/user context and returns only the exact match.
CREATE OR REPLACE FUNCTION public.ttl_ptl_lookup_recipient_entity_by_reference_v2(
    p_workspace_id integer,
    p_recipient_reference text
)
RETURNS TABLE (
    recipient_entity_id uuid,
    recipient_reference varchar,
    legal_name varchar,
    institution_type varchar,
    jurisdiction varchar,
    registry_authority varchar,
    external_registry_reference varchar
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '3s'
AS $function$
DECLARE
    v_user_id integer;
    v_workspace_id integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN RETURN; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN RETURN; END IF;
    v_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR v_workspace_id IS NULL
       OR p_workspace_id IS DISTINCT FROM v_workspace_id
       OR v_user_id IS NULL OR p_recipient_reference IS NULL
       OR upper(p_recipient_reference) !~ '^PTLR-[A-F0-9]{24}$' THEN RETURN; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships AS membership
        WHERE membership.workspace_id = p_workspace_id
          AND membership.user_id = v_user_id
          AND membership.membership_status = 'active'
    ) THEN RETURN; END IF;
    RETURN QUERY
    SELECT entity.recipient_entity_id, entity.recipient_reference, entity.legal_name,
           entity.institution_type, entity.jurisdiction, entity.registry_authority,
           entity.external_registry_reference
    FROM public.ttl_ptl_recipient_entities_v2 AS entity
    WHERE entity.recipient_reference = upper(p_recipient_reference)
    LIMIT 1;
END;
$function$;



-- Final concurrency guards: hold active membership rows while exact lookup,
-- internal grant issuance and successful-access event recording are evaluated.
CREATE OR REPLACE FUNCTION public.ttl_ptl_lookup_recipient_entity_by_reference_v2(
    p_workspace_id integer,
    p_recipient_reference text
)
RETURNS TABLE (
    recipient_entity_id uuid,
    recipient_reference varchar,
    legal_name varchar,
    institution_type varchar,
    jurisdiction varchar,
    registry_authority varchar,
    external_registry_reference varchar
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '3s'
AS $function$
DECLARE
    v_user_id integer;
    v_workspace_id integer;
    v_membership_id integer;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN RETURN; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN RETURN; END IF;

    v_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR v_workspace_id IS NULL
       OR p_workspace_id IS DISTINCT FROM v_workspace_id
       OR v_user_id IS NULL OR p_recipient_reference IS NULL
       OR upper(p_recipient_reference) !~ '^PTLR-[A-F0-9]{24}$' THEN RETURN; END IF;

    SELECT membership.id INTO v_membership_id
      FROM public.workspace_memberships AS membership
     WHERE membership.workspace_id = p_workspace_id
       AND membership.user_id = v_user_id
       AND membership.membership_status = 'active'
     FOR SHARE OF membership;
    IF NOT FOUND THEN RETURN; END IF;

    RETURN QUERY
    SELECT entity.recipient_entity_id, entity.recipient_reference, entity.legal_name,
           entity.institution_type, entity.jurisdiction, entity.registry_authority,
           entity.external_registry_reference
      FROM public.ttl_ptl_recipient_entities_v2 AS entity
     WHERE entity.recipient_reference = upper(p_recipient_reference)
     LIMIT 1;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_lifecycle_state text;
    v_audience_class text;
    v_recipient_reference text;
    v_membership_id integer;
BEGIN
    IF NEW.audience_class = 'INTERNAL_USER' THEN
        IF NEW.recipient_registration_id IS NOT NULL OR NEW.purpose_code <> 'INTERNAL_OVERSIGHT' THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_MUST_USE_WORKSPACE_MEMBERSHIP_BINDING';
        END IF;
        SELECT membership.id INTO v_membership_id
          FROM public.workspace_memberships AS membership
         WHERE membership.workspace_id = NEW.workspace_id
           AND membership.membership_status = 'active'
           AND encode(sha256(convert_to(
                'TTL-INTERNAL-USER:' || membership.workspace_id::text || ':' || membership.user_id::text,
                'UTF8')), 'hex') = NEW.recipient_reference_sha256
         FOR SHARE OF membership;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.recipient_registration_id IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_REQUIRED_FOR_NEW_GRANT';
    END IF;
    SELECT registration.lifecycle_state, registration.audience_class, recipient_entity.recipient_reference
      INTO v_lifecycle_state, v_audience_class, v_recipient_reference
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
      JOIN public.ttl_ptl_recipient_entities_v2 AS recipient_entity
        ON recipient_entity.recipient_entity_id = registration.recipient_entity_id
     WHERE registration.workspace_id = NEW.workspace_id
       AND registration.registration_id = NEW.recipient_registration_id
     FOR SHARE OF registration;
    IF NOT FOUND OR v_lifecycle_state <> 'VERIFIED' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_NOT_VERIFIED';
    END IF;
    IF v_audience_class IS DISTINCT FROM NEW.audience_class THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_AUDIENCE_MISMATCH';
    END IF;
    IF NEW.recipient_reference_sha256 IS DISTINCT FROM encode(
        sha256(convert_to(v_recipient_reference, 'UTF8')), 'hex'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_CANONICAL_REFERENCE_HASH_MISMATCH';
    END IF;
    IF NOT (
        (NEW.audience_class = 'ALLOCATOR' AND NEW.purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'REGULATOR' AND NEW.purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'INDEPENDENT_AUDITOR' AND NEW.purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'MANAGEMENT_REPRESENTATIVE' AND NEW.purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS'))
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_AUDIENCE_PURPOSE_MISMATCH';
    END IF;
    RETURN NEW;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_grant_registration_id uuid;
    v_grant_publication_id uuid;
    v_grant_reference_hash text;
    v_grant_audience_class text;
    v_purpose_code text;
    v_lifecycle_state text;
    v_registration_version integer;
    v_registration_audience text;
    v_recipient_reference text;
    v_membership_id integer;
BEGIN
    SELECT grant_row.recipient_registration_id, grant_row.publication_id, grant_row.recipient_reference_sha256,
           grant_row.audience_class, grant_row.purpose_code
      INTO v_grant_registration_id, v_grant_publication_id, v_grant_reference_hash, v_grant_audience_class, v_purpose_code
      FROM public.ttl_ptl_recipient_grants_v2 AS grant_row
     WHERE grant_row.workspace_id = NEW.workspace_id
       AND grant_row.grant_id = NEW.grant_id
     FOR SHARE OF grant_row;
    IF NOT FOUND
       OR NEW.recipient_reference_sha256 IS DISTINCT FROM v_grant_reference_hash
       OR NEW.audience_class IS DISTINCT FROM v_grant_audience_class
       OR NEW.purpose_code IS DISTINCT FROM v_purpose_code THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_ACCESS_EVENT_GRANT_BINDING_INVALID';
    END IF;

    IF NEW.audience_class = 'INTERNAL_USER' THEN
        IF NEW.recipient_registration_id IS NOT NULL
           OR v_grant_registration_id IS NOT NULL
           OR NEW.purpose_code <> 'INTERNAL_OVERSIGHT' THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACCESS_EVENT_MEMBERSHIP_BINDING_INVALID';
        END IF;
        SELECT membership.id INTO v_membership_id
          FROM public.workspace_memberships AS membership
         WHERE membership.workspace_id = NEW.workspace_id
           AND membership.membership_status = 'active'
           AND encode(sha256(convert_to(
                'TTL-INTERNAL-USER:' || membership.workspace_id::text || ':' || membership.user_id::text,
                'UTF8')), 'hex') = NEW.recipient_reference_sha256
         FOR SHARE OF membership;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACCESS_EVENT_MEMBERSHIP_BINDING_INVALID';
        END IF;
        RETURN NEW;
    END IF;

    SELECT registration.lifecycle_state, registration.version_number, registration.audience_class, recipient_entity.recipient_reference
      INTO v_lifecycle_state, v_registration_version, v_registration_audience, v_recipient_reference
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
      JOIN public.ttl_ptl_recipient_entities_v2 AS recipient_entity
        ON recipient_entity.recipient_entity_id = registration.recipient_entity_id
     WHERE registration.workspace_id = NEW.workspace_id
       AND registration.registration_id = v_grant_registration_id
     FOR SHARE OF registration;
    IF NOT FOUND
       OR NEW.recipient_registration_id IS DISTINCT FROM v_grant_registration_id
       OR v_grant_registration_id IS NULL
       OR v_lifecycle_state <> 'VERIFIED'
       OR v_registration_audience IS DISTINCT FROM v_grant_audience_class
       OR v_recipient_reference IS NULL
       OR NOT EXISTS (
            SELECT 1
            FROM public.ttl_ptl_publication_governance_events_v2 AS issued
            WHERE issued.workspace_id = NEW.workspace_id
              AND issued.publication_id = v_grant_publication_id
              AND issued.recipient_grant_id = NEW.grant_id
              AND issued.event_type = 'RECIPIENT_GRANT_ISSUED'
              AND issued.event_payload->>'recipient_registration_id' = v_grant_registration_id::text
              AND issued.event_payload->>'registration_version' = v_registration_version::text
       )
       OR NEW.recipient_reference_sha256 IS DISTINCT FROM encode(
            sha256(convert_to(v_recipient_reference, 'UTF8')), 'hex'
       ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_ACCESS_EVENT_REGISTRATION_BINDING_INVALID';
    END IF;
    RETURN NEW;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text, text) TO ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_ptl_lookup_recipient_entity_by_reference_v2(integer, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_lookup_recipient_entity_by_reference_v2(integer, text) TO ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2() FROM PUBLIC;

-- Recipient grant and revocation writes are installed through the controlled
-- SECURITY DEFINER functions in 007_phase2_controlled_grant_writers_apply.sql.
-- This resolver migration does not retain direct runtime INSERT privileges.
REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grants_v2 FROM ttl_app_runtime;
REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grant_events_v2 FROM ttl_app_runtime;

COMMENT ON COLUMN public.ttl_ptl_recipient_grants_v2.recipient_registration_id IS
    'Nullable for historical legacy grants and INTERNAL_USER workspace membership grants; every new external grant requires a verified workspace recipient registration.';
COMMENT ON COLUMN public.ttl_ptl_recipient_access_events_v2.recipient_registration_id IS
    'Workspace registration bound to successful external-recipient access; never stores plaintext recipient references or bearer tokens.';
COMMENT ON COLUMN public.ttl_ptl_workspace_recipient_registrations_v2.evidence_version IS
    'Exact canonical Evidence Registry evidence_version used for independent recipient identity verification.';
COMMENT ON COLUMN public.ttl_ptl_workspace_recipient_events_v2.evidence_version IS
    'Exact canonical Evidence Registry evidence_version captured in the immutable recipient lifecycle event.';
COMMENT ON FUNCTION public.ttl_ptl_lookup_recipient_entity_by_reference_v2(integer, text) IS
    'Exact opaque-reference lookup for one active authenticated workspace member. It returns only the exact match and is not a searchable global directory.';

COMMIT;
