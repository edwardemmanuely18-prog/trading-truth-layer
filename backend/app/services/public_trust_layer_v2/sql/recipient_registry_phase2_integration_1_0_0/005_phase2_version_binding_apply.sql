-- TTL PTL Recipient Registry Phase 2.1 — additive resolver/ACL correction.
-- No table rows or registration history are modified.
BEGIN;
DO $apply$
DECLARE v_owner text; v_security_definer boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_APPLY_WRONG_TARGET_OR_OPERATOR';
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_grant_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_APPLY_REQUIRED_TABLE_MISSING';
    END IF;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef INTO v_owner, v_security_definer
      FROM pg_proc p WHERE p.oid=to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF NOT FOUND OR v_owner <> 'neondb_owner' OR v_security_definer IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_1_APPLY_RESOLVER_OWNER_OR_SECURITY_MODE_INVALID';
    END IF;
END;
$apply$;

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

-- Controlled recipient writer migration 007 removes all direct runtime INSERT; this resolver migration does not grant recipient-table writes.
REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grants_v2 FROM ttl_app_runtime;
REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grant_events_v2 FROM ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text, text) TO ttl_app_runtime;
COMMENT ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text, text) IS
    'External recipient grants are bound to the exact immutable registration version recorded at issuance; INTERNAL_USER grants remain active-membership bound.';
COMMIT;
