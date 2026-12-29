-- PTL Recipient File Redemption Diagnostic Codes v1
-- Adds internal-only denial reason codes to the SECURITY DEFINER redemption
-- function. Public responses remain generic and no bearer material is logged.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';

DO $preflight$
DECLARE
    v_owner text;
    v_security_definer boolean;
BEGIN
    IF current_database()<>'neondb'
       OR current_user<>'neondb_owner'
       OR session_user<>'neondb_owner'
       OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REDEMPTION_DIAGNOSTIC_WRONG_TARGET_OR_OPERATOR';
    END IF;

    SELECT pg_get_userbyid(p.proowner), p.prosecdef
      INTO v_owner, v_security_definer
      FROM pg_proc p
     WHERE p.oid='public.ttl_ptl_consume_recipient_file_grant_v2(text,text)'::regprocedure;
    IF v_owner IS DISTINCT FROM 'ttl_ptl_file_access_definer'
       OR v_security_definer IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'PTL recipient redemption preflight failed: unexpected function owner or SECURITY DEFINER state';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime',
        'public.ttl_ptl_consume_recipient_file_grant_v2(text,text)','EXECUTE') THEN
        RAISE EXCEPTION 'PTL recipient redemption preflight failed: runtime EXECUTE grant missing';
    END IF;
END;
$preflight$;

SET LOCAL ROLE ttl_ptl_file_access_definer;

CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(p_recipient_file_token text, p_recipient_reference text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_request_id uuid;
    v_grant_id uuid;
    v_registration_id uuid;
    v_artifact_id uuid;
    v_artifact_version integer;
    v_artifact_type varchar(48);
    v_request_status varchar(24);
    v_publication_review_id uuid;
    v_token_sha256 text;
    v_recipient_reference_sha256 text;
    v_verified boolean;
    v_grant_consumed_at timestamptz;
    v_grant_revoked_at timestamptz;
    v_grant_expires_at timestamptz;
BEGIN
    IF session_user<>'ttl_app_runtime' OR current_user='ttl_app_runtime'
       OR p_recipient_file_token IS NULL
       OR length(p_recipient_file_token) NOT BETWEEN 40 AND 256
       OR p_recipient_file_token<>btrim(p_recipient_file_token)
       OR p_recipient_reference IS NULL
       OR upper(btrim(p_recipient_reference)) !~ '^PTLR-[A-F0-9]{24}$' THEN
        RETURN jsonb_build_object('_ptl_denial_code','CALLER_OR_CREDENTIAL_FORMAT_INVALID');
    END IF;
    v_token_sha256:=encode(sha256(convert_to(p_recipient_file_token,'UTF8')),'hex');
    v_recipient_reference_sha256:=encode(sha256(convert_to(upper(btrim(p_recipient_reference)),'UTF8')),'hex');

    SELECT workspace_id,request_id,grant_id,consumed_at,revoked_at,expires_at
      INTO v_workspace_id,v_request_id,v_grant_id,
           v_grant_consumed_at,v_grant_revoked_at,v_grant_expires_at
      FROM public.ttl_ptl_artifact_access_grants_v2
     WHERE token_sha256=v_token_sha256;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('_ptl_denial_code','TOKEN_DIGEST_NOT_FOUND');
    END IF;
    IF v_grant_consumed_at IS NOT NULL
       OR v_grant_revoked_at IS NOT NULL
       OR v_grant_expires_at<=statement_timestamp() THEN
        RETURN jsonb_build_object('_ptl_denial_code','GRANT_TERMINAL_OR_EXPIRED');
    END IF;

    SELECT recipient_registration_id,artifact_id,artifact_version,artifact_type,
           request_status,publication_review_id
      INTO v_registration_id,v_artifact_id,v_artifact_version,v_artifact_type,
           v_request_status,v_publication_review_id
      FROM public.ttl_ptl_artifact_access_requests_v2
     WHERE workspace_id=v_workspace_id AND request_id=v_request_id
       AND request_status='DIRECT_AUTHORIZED'
       AND publication_review_id IS NOT NULL
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('_ptl_denial_code','REQUEST_NOT_DIRECT_AUTHORIZED');
    END IF;

    SELECT true INTO v_verified
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 rr
      JOIN public.ttl_ptl_recipient_entities_v2 e ON e.recipient_entity_id=rr.recipient_entity_id
     WHERE rr.workspace_id=v_workspace_id AND rr.registration_id=v_registration_id
       AND rr.audience_class='ALLOCATOR'
       AND encode(sha256(convert_to(e.recipient_reference,'UTF8')),'hex')=v_recipient_reference_sha256
       AND rr.lifecycle_state='VERIFIED' AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
       AND rr.verified_by_user_id IS NOT NULL
       AND rr.verified_by_user_id<>rr.created_by_user_id
       AND rr.verified_at IS NOT NULL
       AND (
            (
                rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
                AND rr.evidence_source_type='EVIDENCE_REGISTRY'
                AND rr.evidence_reference IS NOT NULL
                AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
            )
            OR
            (
                rr.identity_assurance_level='APPROVER_ATTESTED'
                AND rr.evidence_source_type='APPROVER_ATTESTATION'
                AND rr.evidence_reference ~ '^[0-9a-f]{64}$'
                AND rr.evidence_sha256=rr.evidence_reference
                AND rr.evidence_version=rr.version_number
                AND EXISTS (
                    SELECT 1
                      FROM public.ttl_ptl_workspace_recipient_events_v2 attestation
                     WHERE attestation.workspace_id=rr.workspace_id
                       AND attestation.registration_id=rr.registration_id
                       AND attestation.event_type='GRANT_ATTESTED'
                       AND attestation.new_state='VERIFIED'
                       AND attestation.actor_user_id=rr.verified_by_user_id
                       AND attestation.actor_user_id<>rr.created_by_user_id
                       AND attestation.evidence_source_type='APPROVER_ATTESTATION'
                       AND attestation.evidence_reference=rr.evidence_reference
                       AND attestation.evidence_version=rr.version_number
                       AND attestation.evidence_sha256=rr.evidence_sha256
                )
            )
       )
     FOR UPDATE OF rr;
    IF v_verified IS DISTINCT FROM true THEN
        RETURN jsonb_build_object('_ptl_denial_code','RECIPIENT_REFERENCE_OR_ATTESTATION_MISMATCH');
    END IF;

    UPDATE public.ttl_ptl_artifact_access_grants_v2
       SET consumed_at=statement_timestamp()
     WHERE workspace_id=v_workspace_id AND request_id=v_request_id AND grant_id=v_grant_id
       AND token_sha256=v_token_sha256
       AND consumed_at IS NULL AND revoked_at IS NULL
       AND expires_at>statement_timestamp();
    IF NOT FOUND THEN
        RETURN jsonb_build_object('_ptl_denial_code','GRANT_REDEMPTION_RACE');
    END IF;

    INSERT INTO public.ttl_ptl_artifact_access_events_v2(
        event_id,workspace_id,request_id,grant_id,event_sequence,event_type,
        actor_user_id,event_payload,previous_event_sha256,event_sha256
    ) VALUES (gen_random_uuid(),v_workspace_id,v_request_id,v_grant_id,1,
              'DOWNLOAD_CONSUMED',NULL,'{}'::jsonb,NULL,repeat('0',64));

    PERFORM set_config('ttl.user_id','',true);
    PERFORM set_config('ttl.api_client_id','',true);
    PERFORM set_config('ttl.workspace_id',v_workspace_id::text,true);
    RETURN jsonb_build_object(
        'workspace_id',v_workspace_id,'request_id',v_request_id,'grant_id',v_grant_id,
        'artifact_id',v_artifact_id,'artifact_version',v_artifact_version,
        'artifact_type',v_artifact_type,'recipient_registration_id',v_registration_id,
        'publication_review_id',v_publication_review_id
    );
END;
$function$;

REVOKE ALL PRIVILEGES ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) TO ttl_app_runtime;
COMMENT ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) IS
'Consumes one-time recipient file capabilities atomically. Internal denial JSON uses _ptl_denial_code and must never be returned to external clients or include bearer values.';

RESET ROLE;

DO $postcheck$
DECLARE
    v_owner text;
    v_security_definer boolean;
    v_definition text;
BEGIN
    IF current_database()<>'neondb'
       OR current_user<>'neondb_owner'
       OR session_user<>'neondb_owner'
       OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
       OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_REDEMPTION_DIAGNOSTIC_WRONG_TARGET_OR_OPERATOR';
    END IF;

    SELECT pg_get_userbyid(p.proowner), p.prosecdef, pg_get_functiondef(p.oid)
      INTO v_owner, v_security_definer, v_definition
      FROM pg_proc p
     WHERE p.oid='public.ttl_ptl_consume_recipient_file_grant_v2(text,text)'::regprocedure;
    IF v_owner IS DISTINCT FROM 'ttl_ptl_file_access_definer'
       OR v_security_definer IS DISTINCT FROM true
       OR NOT (v_definition LIKE '%TOKEN_DIGEST_NOT_FOUND%'
            AND v_definition LIKE '%GRANT_TERMINAL_OR_EXPIRED%'
            AND v_definition LIKE '%REQUEST_NOT_DIRECT_AUTHORIZED%'
            AND v_definition LIKE '%RECIPIENT_REFERENCE_OR_ATTESTATION_MISMATCH%'
            AND v_definition LIKE '%GRANT_REDEMPTION_RACE%') THEN
        RAISE EXCEPTION 'PTL recipient redemption postcheck failed';
    END IF;
END;
$postcheck$;

COMMIT;
