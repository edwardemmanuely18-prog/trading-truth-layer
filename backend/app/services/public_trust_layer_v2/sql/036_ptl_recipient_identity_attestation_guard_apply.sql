-- PTL recipient identity-attestation guard alignment.
-- Reconciles the existing atomic APPROVER_ATTESTED grant path with live grant and access gates.
-- This migration does not rewrite existing grants or recipient registrations.

BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
DO $apply_guard$
BEGIN
 IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_APPLY_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
    OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE)
    OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_ROLE_SECURITY_INVALID';
 END IF;
 IF to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NULL
    OR to_regclass('public.ttl_ptl_recipient_grants_v2') IS NULL
    OR to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL
    OR to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NULL THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_REQUIRED_RELATION_MISSING';
 END IF;
 IF to_regprocedure('public.ttl_ptl_issue_recipient_grant_v2(uuid,integer,uuid,integer,uuid,text,text,text,text,uuid,integer,text,uuid,text,integer,text,timestamptz)') IS NULL
    OR to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL
    OR to_regprocedure('public.ttl_ptl_recipient_require_verified_grant_registration_v2()') IS NULL
    OR to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()') IS NULL THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_FUNCTION_MISSING';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger t
      WHERE t.tgrelid='public.ttl_ptl_recipient_grants_v2'::regclass
        AND t.tgfoid='public.ttl_ptl_recipient_require_verified_grant_registration_v2()'::regprocedure
        AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal)
    OR NOT EXISTS (SELECT 1 FROM pg_trigger t
      WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
        AND t.tgfoid='public.ttl_ptl_recipient_access_event_registration_guard_v2()'::regprocedure
        AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_TRIGGER_MISSING_OR_DISABLED';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
     AND conname='ck_ttl_ptl_recipient_registration_assurance_v2' AND convalidated
     AND pg_get_constraintdef(oid) LIKE '%APPROVER_ATTESTED%')
    OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
     AND conname='ck_ttl_ptl_recipient_event_type_v2' AND convalidated
     AND pg_get_constraintdef(oid) LIKE '%GRANT_ATTESTED%') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_ATTESTATION_CONSTRAINT_MISSING';
 END IF;
 IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','UPDATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','DELETE') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_UNSAFE_RUNTIME_DML';
 END IF;
END;
$apply_guard$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_lifecycle_state text;
    v_audience_class text;
    v_recipient_reference text;
    v_assurance_level text;
    v_suspended_at timestamptz;
    v_revoked_at timestamptz;
    v_membership_id integer;
    v_registration_version integer;
    v_created_by integer;
    v_verified_by integer;
    v_verified_at timestamptz;
    v_evidence_source text;
    v_evidence_reference text;
    v_evidence_version integer;
    v_evidence_sha text;
BEGIN
    IF NEW.audience_class = 'INTERNAL_USER' THEN
        IF NEW.recipient_registration_id IS NOT NULL
           OR NEW.purpose_code <> 'INTERNAL_OVERSIGHT' THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_MUST_USE_WORKSPACE_MEMBERSHIP_BINDING' USING ERRCODE='55000';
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
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED' USING ERRCODE='55000';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.recipient_registration_id IS NULL THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_REQUIRED_FOR_NEW_GRANT' USING ERRCODE='55000';
    END IF;

    SELECT registration.lifecycle_state,
           registration.audience_class,
           recipient_entity.recipient_reference,
           registration.identity_assurance_level,
           registration.suspended_at,
           registration.revoked_at,
           registration.version_number,
           registration.created_by_user_id,
           registration.verified_by_user_id,
           registration.verified_at,
           registration.evidence_source_type,
           registration.evidence_reference,
           registration.evidence_version,
           registration.evidence_sha256
      INTO v_lifecycle_state, v_audience_class, v_recipient_reference,
           v_assurance_level, v_suspended_at, v_revoked_at,
           v_registration_version, v_created_by, v_verified_by, v_verified_at,
           v_evidence_source, v_evidence_reference, v_evidence_version, v_evidence_sha
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 AS registration
      JOIN public.ttl_ptl_recipient_entities_v2 AS recipient_entity
        ON recipient_entity.recipient_entity_id = registration.recipient_entity_id
     WHERE registration.workspace_id = NEW.workspace_id
       AND registration.registration_id = NEW.recipient_registration_id
     FOR SHARE OF registration;

    IF NOT FOUND
       OR v_lifecycle_state <> 'VERIFIED'
       OR v_suspended_at IS NOT NULL
       OR v_revoked_at IS NOT NULL
       OR v_assurance_level NOT IN ('DOCUMENTED','REGISTRY_CONFIRMED','APPROVER_ATTESTED')
       OR v_verified_by IS NULL
       OR v_verified_by = v_created_by
       OR v_verified_at IS NULL
       OR v_evidence_reference IS NULL
       OR v_evidence_version IS NULL OR v_evidence_version < 1
       OR v_evidence_sha IS NULL OR v_evidence_sha !~ '^[0-9a-f]{64}$'
       OR (v_assurance_level = 'APPROVER_ATTESTED' AND (
            v_evidence_source IS DISTINCT FROM 'APPROVER_ATTESTATION'
            OR v_evidence_reference !~ '^[0-9a-f]{64}$'
            OR v_evidence_sha IS DISTINCT FROM v_evidence_reference
            OR v_evidence_version IS DISTINCT FROM v_registration_version
            OR NOT EXISTS (
                SELECT 1
                  FROM public.ttl_ptl_workspace_recipient_events_v2 AS attestation
                 WHERE attestation.workspace_id = NEW.workspace_id
                   AND attestation.registration_id = NEW.recipient_registration_id
                   AND attestation.event_type = 'GRANT_ATTESTED'
                   AND attestation.new_state = 'VERIFIED'
                   AND attestation.actor_user_id = v_verified_by
                   AND attestation.evidence_source_type = 'APPROVER_ATTESTATION'
                   AND attestation.evidence_reference = v_evidence_reference
                   AND attestation.evidence_version = v_registration_version
                   AND attestation.evidence_sha256 = v_evidence_sha
            )
       ))
       OR (v_assurance_level <> 'APPROVER_ATTESTED'
           AND v_evidence_source NOT IN ('EVIDENCE_REGISTRY','DOCUMENTARY_EVIDENCE')) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_NOT_VERIFIED' USING ERRCODE='55000';
    END IF;
    IF v_audience_class IS DISTINCT FROM NEW.audience_class THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_AUDIENCE_MISMATCH' USING ERRCODE='55000';
    END IF;
    IF NEW.recipient_reference_sha256 IS DISTINCT FROM encode(
        sha256(convert_to(v_recipient_reference, 'UTF8')), 'hex'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_CANONICAL_REFERENCE_HASH_MISMATCH' USING ERRCODE='55000';
    END IF;
    IF NOT (
        (NEW.audience_class = 'ALLOCATOR' AND NEW.purpose_code IN ('ALLOCATOR_DUE_DILIGENCE','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'REGULATOR' AND NEW.purpose_code IN ('REGULATORY_REQUEST','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'INDEPENDENT_AUDITOR' AND NEW.purpose_code IN ('INDEPENDENT_AUDIT','LEGAL_PROCESS'))
        OR (NEW.audience_class = 'MANAGEMENT_REPRESENTATIVE' AND NEW.purpose_code IN ('INTERNAL_OVERSIGHT','MANAGEMENT_RESPONSE','LEGAL_PROCESS'))
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REGISTRATION_AUDIENCE_PURPOSE_MISMATCH' USING ERRCODE='55000';
    END IF;
    RETURN NEW;
END;
$function$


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
    v_assurance_level text;
    v_registration_version integer;
    v_suspended_at timestamptz;
    v_revoked_at timestamptz;
    v_membership_id integer;
    v_created_by integer;
    v_verified_by integer;
    v_verified_at timestamptz;
    v_evidence_source text;
    v_evidence_reference text;
    v_evidence_version integer;
    v_evidence_sha text;
BEGIN
    SELECT grant_row.recipient_registration_id,
           grant_row.recipient_reference_sha256,
           grant_row.audience_class,
           grant_row.purpose_code
      INTO v_grant_registration_id, v_grant_reference_hash,
           v_grant_audience_class, v_purpose_code
      FROM public.ttl_ptl_recipient_grants_v2 AS grant_row
     WHERE grant_row.workspace_id = NEW.workspace_id
       AND grant_row.grant_id = NEW.grant_id
     FOR SHARE OF grant_row;

    IF NOT FOUND
       OR NEW.recipient_reference_sha256 IS DISTINCT FROM v_grant_reference_hash
       OR NEW.audience_class IS DISTINCT FROM v_grant_audience_class
       OR NEW.purpose_code IS DISTINCT FROM v_purpose_code THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_ACCESS_EVENT_GRANT_BINDING_INVALID' USING ERRCODE='55000';
    END IF;

    IF NEW.audience_class = 'INTERNAL_USER' THEN
        IF NEW.recipient_registration_id IS NOT NULL
           OR v_grant_registration_id IS NOT NULL
           OR NEW.purpose_code <> 'INTERNAL_OVERSIGHT' THEN
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACCESS_EVENT_MEMBERSHIP_BINDING_INVALID' USING ERRCODE='55000';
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
            RAISE EXCEPTION 'PTL_INTERNAL_USER_ACCESS_EVENT_MEMBERSHIP_BINDING_INVALID' USING ERRCODE='55000';
        END IF;
        RETURN NEW;
    END IF;

    SELECT registration.lifecycle_state,
           registration.audience_class,
           recipient_entity.recipient_reference,
           registration.identity_assurance_level,
           registration.version_number,
           registration.suspended_at,
           registration.revoked_at,
           registration.created_by_user_id,
           registration.verified_by_user_id,
           registration.verified_at,
           registration.evidence_source_type,
           registration.evidence_reference,
           registration.evidence_version,
           registration.evidence_sha256
      INTO v_lifecycle_state, v_registration_audience, v_recipient_reference,
           v_assurance_level, v_registration_version, v_suspended_at, v_revoked_at,
           v_created_by, v_verified_by, v_verified_at,
           v_evidence_source, v_evidence_reference, v_evidence_version, v_evidence_sha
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
       OR v_suspended_at IS NOT NULL
       OR v_revoked_at IS NOT NULL
       OR v_assurance_level NOT IN ('DOCUMENTED','REGISTRY_CONFIRMED','APPROVER_ATTESTED')
       OR v_registration_audience IS DISTINCT FROM v_grant_audience_class
       OR v_recipient_reference IS NULL
       OR NEW.recipient_reference_sha256 IS DISTINCT FROM encode(
            sha256(convert_to(v_recipient_reference, 'UTF8')), 'hex'
       )
       OR v_created_by IS NULL
       OR v_verified_by IS NULL OR v_verified_by = v_created_by
       OR v_verified_at IS NULL
       OR v_evidence_reference IS NULL
       OR v_evidence_version IS NULL OR v_evidence_version < 1
       OR v_evidence_sha IS NULL OR v_evidence_sha !~ '^[0-9a-f]{64}$'
       OR (v_assurance_level = 'APPROVER_ATTESTED' AND (
            v_evidence_source IS DISTINCT FROM 'APPROVER_ATTESTATION'
            OR v_evidence_reference !~ '^[0-9a-f]{64}$'
            OR v_evidence_sha IS DISTINCT FROM v_evidence_reference
       ))
       OR (v_assurance_level <> 'APPROVER_ATTESTED'
           AND v_evidence_source NOT IN ('EVIDENCE_REGISTRY','DOCUMENTARY_EVIDENCE'))
       OR NOT EXISTS (
            SELECT 1
              FROM public.ttl_ptl_publication_governance_events_v2 AS issued
             WHERE issued.workspace_id = NEW.workspace_id
               AND issued.publication_id = (
                   SELECT g.publication_id
                     FROM public.ttl_ptl_recipient_grants_v2 AS g
                    WHERE g.workspace_id = NEW.workspace_id
                      AND g.grant_id = NEW.grant_id
               )
               AND issued.recipient_grant_id = NEW.grant_id
               AND issued.event_type = 'RECIPIENT_GRANT_ISSUED'
               AND issued.event_payload->>'recipient_registration_id' = v_grant_registration_id::text
               AND issued.event_payload->>'registration_version' = v_registration_version::text
               AND (
                    v_assurance_level <> 'APPROVER_ATTESTED'
                    OR EXISTS (
                        SELECT 1
                          FROM public.ttl_ptl_workspace_recipient_events_v2 AS attestation
                         WHERE attestation.workspace_id = NEW.workspace_id
                           AND attestation.registration_id = v_grant_registration_id
                           AND attestation.event_id::text = issued.event_payload->>'recipient_attestation_event_id'
                           AND attestation.event_type = 'GRANT_ATTESTED'
                           AND attestation.new_state = 'VERIFIED'
                           AND attestation.actor_user_id = issued.actor_user_id
                           AND attestation.evidence_source_type = 'APPROVER_ATTESTATION'
                           AND attestation.evidence_reference = issued.event_payload->>'recipient_attestation_sha256'
                           AND attestation.evidence_version = v_registration_version
                           AND attestation.evidence_sha256 = issued.event_payload->>'recipient_attestation_sha256'
                    )
               )
       ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_ACCESS_EVENT_REGISTRATION_BINDING_INVALID' USING ERRCODE='55000';
    END IF;
    RETURN NEW;
END;
$function$


CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2(p_token_sha256 text, p_recipient_reference_sha256 text DEFAULT NULL::text)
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
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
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
           SELECT 1
             FROM public.ttl_ptl_recipient_grant_events_v2 AS revoke_event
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
            AND registration.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED','APPROVER_ATTESTED')
            AND registration.audience_class = grant_row.audience_class
            AND registration.verified_by_user_id IS NOT NULL
            AND registration.verified_by_user_id <> registration.created_by_user_id
            AND registration.verified_at IS NOT NULL
            AND registration.evidence_reference IS NOT NULL
            AND registration.evidence_version IS NOT NULL AND registration.evidence_version >= 1
            AND registration.evidence_sha256 ~ '^[0-9a-f]{64}$'
            AND recipient_entity.recipient_reference IS NOT NULL
            AND grant_row.recipient_registration_id IS NOT NULL
            AND grant_row.recipient_reference_sha256 = encode(
                sha256(convert_to(recipient_entity.recipient_reference, 'UTF8')), 'hex'
            )
            AND (
                (
                    registration.identity_assurance_level = 'APPROVER_ATTESTED'
                    AND registration.evidence_source_type = 'APPROVER_ATTESTATION'
                    AND registration.evidence_reference ~ '^[0-9a-f]{64}$'
                    AND registration.evidence_sha256 = registration.evidence_reference
                    AND registration.evidence_version = registration.version_number
                    AND EXISTS (
                        SELECT 1
                          FROM public.ttl_ptl_publication_governance_events_v2 AS attested_issue
                          JOIN public.ttl_ptl_workspace_recipient_events_v2 AS attestation
                            ON attestation.event_id::text = attested_issue.event_payload->>'recipient_attestation_event_id'
                         WHERE attested_issue.workspace_id = grant_row.workspace_id
                           AND attested_issue.publication_id = grant_row.publication_id
                           AND attested_issue.recipient_grant_id = grant_row.grant_id
                           AND attested_issue.event_type = 'RECIPIENT_GRANT_ISSUED'
                           AND attested_issue.actor_user_id = attestation.actor_user_id
                           AND attested_issue.event_payload->>'recipient_attestation_sha256' = attestation.evidence_reference
                           AND attestation.workspace_id = grant_row.workspace_id
                           AND attestation.registration_id = registration.registration_id
                           AND attestation.event_type = 'GRANT_ATTESTED'
                           AND attestation.new_state = 'VERIFIED'
                           AND attestation.evidence_source_type = 'APPROVER_ATTESTATION'
                           AND attestation.evidence_version = registration.version_number
                           AND attestation.evidence_sha256 = attested_issue.event_payload->>'recipient_attestation_sha256'
                    )
                )
                OR (
                    registration.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
                    AND registration.evidence_source_type IN ('EVIDENCE_REGISTRY','DOCUMENTARY_EVIDENCE')
                )
            )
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
$function$


COMMENT ON FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2() IS
 'Allows external grants only for active VERIFIED registrations supported by immutable DOCUMENTED, REGISTRY_CONFIRMED, or valid APPPROVER_ATTESTATED identity assurance; maker-checker and GRANT_ATTESTED evidence are mandatory.';
COMMENT ON FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2() IS
 'Validates successful recipient access against the exact immutable grant issue event and, for APPPROVER_ATTESTED registrations, the exact disclosure-bound GRANT_ATTESTED event.';
COMMENT ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) IS
 'Resolves recipient bearer access for current publications and active registrations; supports exact APPROVER_ATTESTED grants only when the immutable issue event binds the exact grant attestation event.';

COMMIT;
