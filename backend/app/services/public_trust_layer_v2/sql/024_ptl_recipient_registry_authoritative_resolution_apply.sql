-- PTL D09 recipient registry enforcement — additive control-plane function + resolver hardening.
-- No tables or existing records are inserted, updated, deleted or truncated.
BEGIN;

DO $apply_guard$
DECLARE
    v_resolver oid;
    v_def text;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_APPLY_TARGET_OR_ROLE_MISMATCH';
    END IF;
    v_resolver := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_resolver IS NULL THEN RAISE EXCEPTION 'PTL_D09_REGISTRY_APPLY_RECIPIENT_RESOLVER_MISSING'; END IF;
    SELECT pg_get_functiondef(v_resolver) INTO v_def;
    IF position('ttl_ptl_workspace_recipient_registrations_v2' in v_def) > 0 THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_APPLY_RESOLVER_ALREADY_REGISTRY_BOUND';
    END IF;
    IF NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_resolver)
       OR pg_get_userbyid((SELECT proowner FROM pg_proc WHERE oid=v_resolver)) <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_APPLY_RESOLVER_SECURITY_CONTRACT_MISMATCH';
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
    v_snapshot_id uuid;
    v_publication_version integer;
    v_audience_class varchar(32);
    v_purpose_code varchar(64);
    v_recipient_reference_sha256 varchar(64);
BEGIN
    IF session_user <> 'ttl_app_runtime' OR current_user <> 'neondb_owner' THEN RETURN NULL; END IF;
    IF current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN RETURN NULL; END IF;
    IF p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_recipient_reference_sha256 IS NULL OR p_recipient_reference_sha256 !~ '^[0-9a-f]{64}$' THEN RETURN NULL; END IF;

    PERFORM set_config('ttl.ptl08_definer_access','true',true);

    SELECT d.disclosure_payload,g.workspace_id,g.publication_id,g.grant_id,g.disclosure_snapshot_id,
           g.publication_version,g.audience_class,g.purpose_code,g.recipient_reference_sha256
      INTO v_payload,v_workspace_id,v_publication_id,v_grant_id,v_snapshot_id,
           v_publication_version,v_audience_class,v_purpose_code,v_recipient_reference_sha256
      FROM public.ttl_ptl_recipient_grants_v2 g
      JOIN public.ttl_ptl_publications_v2 p
        ON p.workspace_id=g.workspace_id AND p.publication_id=g.publication_id
      JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 d
        ON d.workspace_id=g.workspace_id AND d.snapshot_id=g.disclosure_snapshot_id
       AND d.disclosure_sha256=g.disclosure_sha256
      JOIN public.ttl_ptl_subjects_v2 s
        ON s.workspace_id=p.workspace_id AND s.subject_id=p.subject_id
      JOIN public.ttl_ptl_recipient_entities_v2 e
        ON encode(sha256(convert_to(e.recipient_reference,'UTF8')),'hex')=g.recipient_reference_sha256
      JOIN public.ttl_ptl_workspace_recipient_registrations_v2 rr
        ON rr.recipient_entity_id=e.recipient_entity_id
       AND rr.workspace_id=g.workspace_id
       AND rr.audience_class=g.audience_class
      JOIN public.ttl_ptl_publication_governance_events_v2 issued
        ON issued.workspace_id=g.workspace_id
       AND issued.publication_id=g.publication_id
       AND issued.recipient_grant_id=g.grant_id
       AND issued.event_type='RECIPIENT_GRANT_ISSUED'
       AND issued.event_payload->>'registration_id'=rr.registration_id::text
       AND issued.event_payload->>'registration_version'=rr.version_number::text
       AND rr.lifecycle_state='VERIFIED'
       AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
       AND rr.verified_by_user_id IS NOT NULL
       AND rr.verified_by_user_id <> rr.created_by_user_id
       AND rr.verified_at IS NOT NULL
       AND rr.evidence_source_type IS NOT NULL
       AND rr.evidence_reference IS NOT NULL
       AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
       AND rr.suspended_at IS NULL
       AND rr.revoked_at IS NULL
     WHERE g.token_sha256=p_token_sha256
       AND g.expires_at>statement_timestamp()
       AND p.lifecycle_state='PUBLISHED'
       AND (p.valid_from IS NULL OR p.valid_from<=statement_timestamp())
       AND (p.valid_to IS NULL OR p.valid_to>statement_timestamp())
       AND p.publication_version=g.publication_version
       AND p.audience_class=g.audience_class
       AND p.purpose_code=g.purpose_code
       AND d.publication_version=g.publication_version
       AND d.audience_class=g.audience_class
       AND d.purpose_code=g.purpose_code
       AND p.source_profile_version=s.version
       AND s.profile_status='ACTIVE'
       AND g.audience_class IN ('ALLOCATOR','REGULATOR','INDEPENDENT_AUDITOR','MANAGEMENT_REPRESENTATIVE','INTERNAL_USER')
       AND g.recipient_reference_sha256=p_recipient_reference_sha256
       AND NOT EXISTS (
            SELECT 1 FROM public.ttl_ptl_recipient_grant_events_v2 r
             WHERE r.workspace_id=g.workspace_id
               AND r.grant_id=g.grant_id
               AND r.event_type='REVOKED'
       )
     LIMIT 1;

    IF v_payload IS NOT NULL THEN
        INSERT INTO public.ttl_ptl_recipient_access_events_v2 (
            workspace_id,publication_id,grant_id,disclosure_snapshot_id,
            publication_version,audience_class,purpose_code,recipient_reference_sha256
        ) VALUES (
            v_workspace_id,v_publication_id,v_grant_id,v_snapshot_id,
            v_publication_version,v_audience_class,v_purpose_code,v_recipient_reference_sha256
        );
    END IF;

    PERFORM set_config('ttl.ptl08_definer_access','',true);
    RETURN v_payload;
END;
$function$;

REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_resolve_recipient_access_v2(text,text) TO ttl_app_runtime;

COMMIT;
