-- TTL PTL D08 controlled recipient grant writers 1.0.0.
-- Adds narrowly scoped SECURITY DEFINER writers, then removes direct runtime INSERT
-- on recipient grant rows and revocation events. Existing rows and event history are untouched.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
DO $apply_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_APPLY_WRONG_TARGET_OR_OPERATOR';
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grant_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_entities_v2') IS NULL
       OR to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL
       OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_APPLY_REQUIRED_RELATION_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE)
       OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_APPLY_ROLE_SECURITY_INVALID';
    END IF;
    IF to_regprocedure('public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamp with time zone)') IS NOT NULL
       OR to_regprocedure('public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text)') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_APPLY_FUNCTION_EXISTS_RECONCILE_BEFORE_REAPPLY';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_recipient_grants_v2'::regclass
                   AND conname='fk_ttl_ptl_grant_registration_workspace_v2' AND convalidated) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_APPLY_REGISTRATION_BINDING_FK_NOT_VALIDATED';
    END IF;
END;
$apply_guard$;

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

ALTER FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) TO ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2() FROM PUBLIC;

CREATE FUNCTION public.ttl_ptl_issue_recipient_grant_v2(
    p_grant_id uuid,
    p_workspace_id integer,
    p_publication_id uuid,
    p_publication_version integer,
    p_disclosure_snapshot_id uuid,
    p_disclosure_sha256 text,
    p_audience_class text,
    p_purpose_code text,
    p_recipient_reference_sha256 text,
    p_recipient_registration_id uuid,
    p_registration_version integer,
    p_token_sha256 text,
    p_actor_user_id integer,
    p_request_fingerprint text,
    p_expires_at timestamptz
)
RETURNS TABLE(grant_id uuid, created_at timestamptz, created boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $issue$
DECLARE
    v_context_workspace integer;
    v_context_actor integer;
    v_publication_state text;
    v_publication_version integer;
    v_publication_audience text;
    v_publication_purpose text;
    v_valid_from timestamptz;
    v_valid_to timestamptz;
    v_source_profile_version integer;
    v_subject_status text;
    v_subject_version integer;
    v_snapshot_sha text;
    v_snapshot_audience text;
    v_snapshot_purpose text;
    v_snapshot_policy text;
    v_snapshot_payload jsonb;
    v_permitted_fields jsonb;
    v_registration_version integer;
    v_registration_audience text;
    v_registration_state text;
    v_identity_assurance text;
    v_created_by integer;
    v_verified_by integer;
    v_verified_at timestamptz;
    v_suspended_at timestamptz;
    v_revoked_at timestamptz;
    v_evidence_source text;
    v_evidence_reference text;
    v_evidence_version integer;
    v_evidence_sha text;
    v_recipient_reference text;
    v_internal_user_id integer;
    v_existing_grant_id uuid;
    v_existing_created_at timestamptz;
    v_existing_event_payload jsonb;
    v_existing_event_snapshot uuid;
    v_existing_publication_id uuid;
    v_existing_publication_version integer;
    v_existing_snapshot_id uuid;
    v_existing_disclosure_sha text;
    v_existing_audience text;
    v_existing_purpose text;
    v_existing_recipient_sha text;
    v_existing_registration_id uuid;
    v_existing_expires_at timestamptz;
    v_inserted_grant_id uuid;
    v_inserted_created_at timestamptz;
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_WRONG_NEON_BRANCH_OR_PROJECT' USING ERRCODE='42501';
    END IF;
    v_context_workspace := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_context_actor := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR p_actor_user_id IS NULL OR p_grant_id IS NULL
       OR v_context_workspace IS DISTINCT FROM p_workspace_id
       OR v_context_actor IS DISTINCT FROM p_actor_user_id THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_VERIFIED_CONTEXT_MISMATCH' USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships membership
        JOIN public.users u ON u.id=membership.user_id
        WHERE membership.workspace_id=p_workspace_id AND membership.user_id=p_actor_user_id
          AND membership.membership_status='active' AND u.email_verified IS TRUE
    ) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_ACTIVE_VERIFIED_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_recipient_reference_sha256 IS NULL OR p_recipient_reference_sha256 !~ '^[0-9a-f]{64}$'
       OR p_disclosure_sha256 IS NULL OR p_disclosure_sha256 !~ '^[0-9a-f]{64}$'
       OR p_request_fingerprint IS NULL OR p_request_fingerprint !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= statement_timestamp() THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_INPUT_INVALID' USING ERRCODE='22023';
    END IF;
    IF NOT (
        (p_audience_class='ALLOCATOR' AND p_purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS'))
        OR (p_audience_class='REGULATOR' AND p_purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS'))
        OR (p_audience_class='INDEPENDENT_AUDITOR' AND p_purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS'))
        OR (p_audience_class='MANAGEMENT_REPRESENTATIVE' AND p_purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS'))
        OR (p_audience_class='INTERNAL_USER' AND p_purpose_code='INTERNAL_OVERSIGHT')
    ) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_AUDIENCE_PURPOSE_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT publication.lifecycle_state, publication.publication_version,
           publication.audience_class, publication.purpose_code,
           publication.valid_from, publication.valid_to,
           publication.source_profile_version, subject.profile_status, subject.version
      INTO v_publication_state, v_publication_version, v_publication_audience,
           v_publication_purpose, v_valid_from, v_valid_to,
           v_source_profile_version, v_subject_status, v_subject_version
      FROM public.ttl_ptl_publications_v2 publication
      JOIN public.ttl_ptl_subjects_v2 subject
        ON subject.workspace_id=publication.workspace_id AND subject.subject_id=publication.subject_id
     WHERE publication.workspace_id=p_workspace_id AND publication.publication_id=p_publication_id
     FOR UPDATE OF publication, subject;
    IF NOT FOUND OR v_publication_state <> 'PUBLISHED'
       OR v_publication_version IS DISTINCT FROM p_publication_version
       OR v_publication_audience IS DISTINCT FROM p_audience_class
       OR v_publication_purpose IS DISTINCT FROM p_purpose_code
       OR v_subject_status IS DISTINCT FROM 'ACTIVE'
       OR v_source_profile_version IS NULL OR v_source_profile_version IS DISTINCT FROM v_subject_version
       OR (v_valid_from IS NOT NULL AND v_valid_from > statement_timestamp())
       OR (v_valid_to IS NOT NULL AND v_valid_to <= statement_timestamp())
       OR (v_valid_to IS NOT NULL AND p_expires_at > v_valid_to) THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_PUBLICATION_NOT_CURRENT_OR_VALID' USING ERRCODE='55000';
    END IF;

    SELECT disclosure.disclosure_sha256, disclosure.audience_class, disclosure.purpose_code,
           disclosure.policy_version, disclosure.disclosure_payload, disclosure.permitted_fields
      INTO v_snapshot_sha, v_snapshot_audience, v_snapshot_purpose,
           v_snapshot_policy, v_snapshot_payload, v_permitted_fields
      FROM public.ttl_ptl_publication_disclosure_snapshots_v2 disclosure
     WHERE disclosure.workspace_id=p_workspace_id
       AND disclosure.publication_id=p_publication_id
       AND disclosure.snapshot_id=p_disclosure_snapshot_id
       AND disclosure.publication_version=p_publication_version
     FOR SHARE;
    IF NOT FOUND OR v_snapshot_sha IS DISTINCT FROM p_disclosure_sha256
       OR v_snapshot_audience IS DISTINCT FROM p_audience_class
       OR v_snapshot_purpose IS DISTINCT FROM p_purpose_code
       OR v_snapshot_policy IS DISTINCT FROM 'PTL-DISCLOSURE-2026.1'
       OR jsonb_typeof(v_permitted_fields) IS DISTINCT FROM 'array'
       OR v_snapshot_payload->'disclosure'->>'policy_version' IS DISTINCT FROM 'PTL-DISCLOSURE-2026.1'
       OR v_snapshot_payload->'disclosure'->>'audience_class' IS DISTINCT FROM p_audience_class
       OR v_snapshot_payload->'disclosure'->>'purpose_code' IS DISTINCT FROM p_purpose_code THEN
        RAISE EXCEPTION 'PTL_D08_WRITER_DISCLOSURE_SNAPSHOT_BINDING_INVALID' USING ERRCODE='55000';
    END IF;

    IF p_audience_class='INTERNAL_USER' THEN
        IF p_recipient_registration_id IS NOT NULL OR p_registration_version IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_D08_WRITER_INTERNAL_USER_MUST_NOT_USE_REGISTRY' USING ERRCODE='22023';
        END IF;
        SELECT membership.user_id INTO v_internal_user_id
          FROM public.workspace_memberships membership
         WHERE membership.workspace_id=p_workspace_id
           AND membership.membership_status='active'
           AND encode(sha256(convert_to(
               'TTL-INTERNAL-USER:' || membership.workspace_id::text || ':' || membership.user_id::text,
               'UTF8')), 'hex')=p_recipient_reference_sha256
         FOR SHARE OF membership;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_D08_WRITER_INTERNAL_ACTIVE_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
        END IF;
    ELSE
        SELECT registration.version_number, registration.audience_class, registration.lifecycle_state,
               registration.identity_assurance_level, registration.created_by_user_id,
               registration.verified_by_user_id, registration.verified_at,
               registration.suspended_at, registration.revoked_at,
               registration.evidence_source_type, registration.evidence_reference,
               registration.evidence_version, registration.evidence_sha256,
               entity.recipient_reference
          INTO v_registration_version, v_registration_audience, v_registration_state,
               v_identity_assurance, v_created_by, v_verified_by, v_verified_at,
               v_suspended_at, v_revoked_at, v_evidence_source, v_evidence_reference,
               v_evidence_version, v_evidence_sha, v_recipient_reference
          FROM public.ttl_ptl_workspace_recipient_registrations_v2 registration
          JOIN public.ttl_ptl_recipient_entities_v2 entity
            ON entity.recipient_entity_id=registration.recipient_entity_id
         WHERE registration.workspace_id=p_workspace_id
           AND registration.registration_id=p_recipient_registration_id
         FOR SHARE OF registration;
        IF p_recipient_registration_id IS NULL OR p_registration_version IS NULL
           OR NOT FOUND OR v_registration_version IS DISTINCT FROM p_registration_version
           OR v_registration_audience IS DISTINCT FROM p_audience_class
           OR v_registration_state IS DISTINCT FROM 'VERIFIED'
           OR v_identity_assurance IS NULL
           OR v_identity_assurance NOT IN ('DOCUMENTED','REGISTRY_CONFIRMED')
           OR v_verified_by IS NULL OR v_verified_by=v_created_by OR v_verified_at IS NULL
           OR v_suspended_at IS NOT NULL OR v_revoked_at IS NOT NULL
           OR v_evidence_source IS DISTINCT FROM 'EVIDENCE_REGISTRY' OR v_evidence_reference IS NULL
           OR v_evidence_version IS NULL OR v_evidence_version < 1
           OR v_evidence_sha IS NULL OR v_evidence_sha !~ '^[0-9a-f]{64}$'
           OR v_recipient_reference IS NULL
           OR p_recipient_reference_sha256 IS DISTINCT FROM encode(sha256(convert_to(v_recipient_reference,'UTF8')),'hex') THEN
            RAISE EXCEPTION 'PTL_D08_WRITER_EXTERNAL_REGISTRATION_BINDING_INVALID' USING ERRCODE='55000';
        END IF;
    END IF;

    -- Serialize the same canonical request so a concurrent retry cannot create
    -- a second grant before the first transaction appends its immutable issue event.
    PERFORM pg_advisory_xact_lock(hashtextextended(
        p_workspace_id::text || ':' || p_publication_id::text || ':' || p_request_fingerprint, 0));
    SELECT governance_event.recipient_grant_id, governance_event.event_payload, governance_event.disclosure_snapshot_id
      INTO v_existing_grant_id, v_existing_event_payload, v_existing_event_snapshot
      FROM public.ttl_ptl_publication_governance_events_v2 AS governance_event
     WHERE governance_event.workspace_id=p_workspace_id
       AND governance_event.publication_id=p_publication_id
       AND governance_event.event_type='RECIPIENT_GRANT_ISSUED'
       AND governance_event.event_payload->>'request_fingerprint'=p_request_fingerprint
     ORDER BY governance_event.event_sequence DESC
     LIMIT 1;
    IF FOUND THEN
        IF v_existing_grant_id IS NULL
           OR v_existing_event_snapshot IS DISTINCT FROM p_disclosure_snapshot_id
           OR v_existing_event_payload->>'request_fingerprint' IS DISTINCT FROM p_request_fingerprint
           OR v_existing_event_payload->>'recipient_reference_sha256' IS DISTINCT FROM p_recipient_reference_sha256
           OR v_existing_event_payload->>'recipient_registration_id' IS DISTINCT FROM p_recipient_registration_id::text
           OR v_existing_event_payload->>'registration_version' IS DISTINCT FROM p_registration_version::text
           OR v_existing_event_payload->>'recipient_binding_kind' IS DISTINCT FROM (CASE WHEN p_audience_class='INTERNAL_USER' THEN 'INTERNAL_USER' ELSE 'EXTERNAL_INSTITUTION' END) THEN
            RAISE EXCEPTION 'PTL_D08_WRITER_PRIOR_ISSUE_EVENT_BINDING_MISMATCH' USING ERRCODE='55000';
        END IF;
        SELECT existing_gr.created_at, existing_gr.publication_id, existing_gr.publication_version,
               existing_gr.disclosure_snapshot_id, existing_gr.disclosure_sha256,
               existing_gr.audience_class, existing_gr.purpose_code,
               existing_gr.recipient_reference_sha256, existing_gr.recipient_registration_id,
               existing_gr.expires_at
          INTO v_existing_created_at, v_existing_publication_id, v_existing_publication_version,
               v_existing_snapshot_id, v_existing_disclosure_sha, v_existing_audience,
               v_existing_purpose, v_existing_recipient_sha, v_existing_registration_id,
               v_existing_expires_at
          FROM public.ttl_ptl_recipient_grants_v2 existing_gr
         WHERE existing_gr.workspace_id=p_workspace_id
           AND existing_gr.grant_id=v_existing_grant_id
         FOR SHARE OF existing_gr;
        IF NOT FOUND
           OR v_existing_publication_id IS DISTINCT FROM p_publication_id
           OR v_existing_publication_version IS DISTINCT FROM p_publication_version
           OR v_existing_snapshot_id IS DISTINCT FROM p_disclosure_snapshot_id
           OR v_existing_disclosure_sha IS DISTINCT FROM p_disclosure_sha256
           OR v_existing_audience IS DISTINCT FROM p_audience_class
           OR v_existing_purpose IS DISTINCT FROM p_purpose_code
           OR v_existing_recipient_sha IS DISTINCT FROM p_recipient_reference_sha256
           OR v_existing_registration_id IS DISTINCT FROM p_recipient_registration_id
           OR v_existing_expires_at IS DISTINCT FROM p_expires_at THEN
            RAISE EXCEPTION 'PTL_D08_WRITER_PRIOR_ISSUE_GRANT_BINDING_MISMATCH' USING ERRCODE='55000';
        END IF;
        grant_id := v_existing_grant_id;
        created_at := v_existing_created_at;
        created := false;
        RETURN NEXT;
        RETURN;
    END IF;

    INSERT INTO public.ttl_ptl_recipient_grants_v2 (
        grant_id, workspace_id, publication_id, publication_version,
        disclosure_snapshot_id, disclosure_sha256, audience_class, purpose_code,
        recipient_reference_sha256, recipient_registration_id, token_sha256,
        issued_by_user_id, expires_at
    ) VALUES (
        p_grant_id, p_workspace_id, p_publication_id, p_publication_version,
        p_disclosure_snapshot_id, p_disclosure_sha256, p_audience_class, p_purpose_code,
        p_recipient_reference_sha256, p_recipient_registration_id, p_token_sha256,
        p_actor_user_id, p_expires_at
    ) RETURNING ttl_ptl_recipient_grants_v2.grant_id,
                ttl_ptl_recipient_grants_v2.created_at
         INTO v_inserted_grant_id, v_inserted_created_at;

    grant_id := v_inserted_grant_id;
    created_at := v_inserted_created_at;
    created := true;
    RETURN NEXT;
END;
$issue$;

CREATE FUNCTION public.ttl_ptl_revoke_recipient_grant_v2(
    p_workspace_id integer,
    p_grant_id uuid,
    p_actor_user_id integer,
    p_reason text
)
RETURNS TABLE(event_id uuid, created_at timestamptz, created boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $revoke$
DECLARE
    v_context_workspace integer;
    v_context_actor integer;
    v_publication_id uuid;
    v_existing_event_id uuid;
    v_existing_created_at timestamptz;
    v_existing_reason text;
    v_event_id uuid;
    v_created_at timestamptz;
    v_reason text := left(btrim(coalesce(p_reason,'')),2000);
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_D08_REVOKE_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_D08_REVOKE_WRONG_NEON_BRANCH_OR_PROJECT' USING ERRCODE='42501';
    END IF;
    v_context_workspace := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
    v_context_actor := NULLIF(current_setting('ttl.user_id', true), '')::integer;
    IF p_workspace_id IS NULL OR p_grant_id IS NULL OR p_actor_user_id IS NULL
       OR v_context_workspace IS DISTINCT FROM p_workspace_id
       OR v_context_actor IS DISTINCT FROM p_actor_user_id THEN
        RAISE EXCEPTION 'PTL_D08_REVOKE_VERIFIED_CONTEXT_MISMATCH' USING ERRCODE='42501';
    END IF;
    IF char_length(v_reason) < 1 THEN
        RAISE EXCEPTION 'PTL_D08_REVOKE_REASON_REQUIRED' USING ERRCODE='22023';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships membership
        JOIN public.users u ON u.id=membership.user_id
        WHERE membership.workspace_id=p_workspace_id AND membership.user_id=p_actor_user_id
          AND membership.membership_status='active' AND u.email_verified IS TRUE
    ) THEN
        RAISE EXCEPTION 'PTL_D08_REVOKE_ACTIVE_VERIFIED_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;

    SELECT grant_row.publication_id INTO v_publication_id
      FROM public.ttl_ptl_recipient_grants_v2 grant_row
     WHERE grant_row.workspace_id=p_workspace_id AND grant_row.grant_id=p_grant_id
     FOR UPDATE OF grant_row;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'PTL_D08_REVOKE_GRANT_NOT_FOUND_IN_WORKSPACE' USING ERRCODE='P0002';
    END IF;

    SELECT grant_event.event_id, grant_event.created_at, grant_event.reason
      INTO v_existing_event_id, v_existing_created_at, v_existing_reason
      FROM public.ttl_ptl_recipient_grant_events_v2 grant_event
     WHERE grant_event.workspace_id=p_workspace_id AND grant_event.grant_id=p_grant_id
       AND grant_event.event_type='REVOKED'
     LIMIT 1;
    IF FOUND THEN
        IF v_existing_reason IS DISTINCT FROM v_reason THEN
            RAISE EXCEPTION 'PTL_D08_REVOKE_CONFLICTING_REPLAY' USING ERRCODE='55000';
        END IF;
        event_id := v_existing_event_id;
        created_at := v_existing_created_at;
        created := false;
        RETURN NEXT;
        RETURN;
    END IF;

    INSERT INTO public.ttl_ptl_recipient_grant_events_v2 (
        workspace_id, grant_id, event_type, reason, actor_user_id
    ) VALUES (
        p_workspace_id, p_grant_id, 'REVOKED', v_reason, p_actor_user_id
    ) RETURNING ttl_ptl_recipient_grant_events_v2.event_id,
                ttl_ptl_recipient_grant_events_v2.created_at
         INTO v_event_id, v_created_at;

    event_id := v_event_id;
    created_at := v_created_at;
    created := true;
    RETURN NEXT;
END;
$revoke$;

ALTER FUNCTION public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz) OWNER TO neondb_owner;
ALTER FUNCTION public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text) OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text) TO ttl_app_runtime;

-- Remove the runtime's broad and column-level direct write paths. The two
-- SECURITY DEFINER functions above are the only new grant/revocation writers.
REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grants_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE INSERT (grant_id, workspace_id, publication_id, publication_version,
    disclosure_snapshot_id, disclosure_sha256, audience_class, purpose_code,
    recipient_reference_sha256, recipient_registration_id, token_sha256,
    issued_by_user_id, expires_at, created_at)
    ON TABLE public.ttl_ptl_recipient_grants_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grant_events_v2 FROM PUBLIC, ttl_app_runtime;
REVOKE INSERT (event_id, workspace_id, grant_id, event_type, reason, actor_user_id, created_at)
    ON TABLE public.ttl_ptl_recipient_grant_events_v2 FROM PUBLIC, ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,integer,text,timestamptz) IS
    'Workspace/actor-bound SECURITY DEFINER writer for recipient grants. Revalidates publication, disclosure, active membership, exact verified registration version and idempotent issuance before insert.';
COMMENT ON FUNCTION public.ttl_ptl_revoke_recipient_grant_v2(integer,uuid,integer,text) IS
    'Workspace/actor-bound SECURITY DEFINER writer for immutable recipient grant revocation events; serializes conflicting retries and never updates/deletes existing rows.';
COMMIT;
