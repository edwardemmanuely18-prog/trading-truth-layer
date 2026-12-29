-- PTL private distribution: attested recipients and 60-minute capabilities.
-- Function/constraint-only change. Existing recipients, requests, grants and tokens are untouched.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';
DO $preflight$
BEGIN
 IF current_database()<>'neondb'
    OR current_user<>'neondb_owner'
    OR session_user<>'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF to_regclass('public.ttl_ptl_artifact_access_grants_v2') IS NULL
    OR to_regclass('public.ttl_ptl_artifact_access_requests_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NULL
    OR to_regclass('public.ttl_ptl_recipient_entities_v2') IS NULL
    OR to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NULL THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_REQUIRED_RELATION_MISSING';
 END IF;
 IF to_regprocedure('public.ttl_ptl_file_access_grant_insert_guard_v2()') IS NULL
    OR to_regprocedure('public.ttl_ptl_consume_recipient_file_grant_v2(text,text)') IS NULL THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_FUNCTION_MISSING';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_trigger t
   WHERE t.tgrelid='public.ttl_ptl_artifact_access_grants_v2'::regclass
     AND t.tgfoid='public.ttl_ptl_file_access_grant_insert_guard_v2()'::regprocedure
     AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
 ) THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_GRANT_TRIGGER_MISSING';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint
   WHERE conrelid='public.ttl_ptl_artifact_access_grants_v2'::regclass
     AND conname='ck_ptl_file_grant_expiry_v2' AND convalidated
     AND pg_get_constraintdef(oid) LIKE '%00:15:00%') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_EXPECTED_EXPIRY_CONSTRAINT_MISSING';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE)
    OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE)
    OR pg_has_role('ttl_app_runtime','neondb_owner','MEMBER') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_ROLE_SECURITY_INVALID';
 END IF;
END;
$preflight$;

ALTER TABLE public.ttl_ptl_artifact_access_grants_v2
 DROP CONSTRAINT ck_ptl_file_grant_expiry_v2;
ALTER TABLE public.ttl_ptl_artifact_access_grants_v2
 ADD CONSTRAINT ck_ptl_file_grant_expiry_v2
 CHECK (expires_at>created_at AND expires_at<=created_at+interval '60 minutes');

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    IF NEW.expires_at<=clock_timestamp()
       OR NEW.expires_at>NEW.created_at+interval '60 minutes' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_EXPIRY_OUT_OF_POLICY';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.ttl_ptl_artifact_access_requests_v2 r
          JOIN public.ttl_ptl_workspace_recipient_registrations_v2 rr
            ON rr.workspace_id=r.workspace_id AND rr.registration_id=r.recipient_registration_id
          JOIN public.ttl_ptl_report_publication_reviews_v2 pr
            ON pr.workspace_id=r.workspace_id AND pr.review_id=r.publication_review_id
         WHERE r.workspace_id=NEW.workspace_id AND r.request_id=NEW.request_id
           AND r.request_status='DIRECT_AUTHORIZED'
           AND r.publication_review_id IS NOT NULL
           AND r.requester_user_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
           AND r.workspace_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer
           AND pr.ptl_artifact_id=r.artifact_id
           AND pr.ptl_artifact_version=r.artifact_version
           AND pr.report_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
           AND rr.audience_class='ALLOCATOR'
           AND rr.lifecycle_state='VERIFIED'
           AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
           AND rr.verified_by_user_id IS NOT NULL
           AND rr.verified_by_user_id<>rr.created_by_user_id
           AND rr.verified_at IS NOT NULL
           AND (
                (
                    rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
                    AND rr.evidence_source_type='EVIDENCE_REGISTRY'
                    AND rr.evidence_reference IS NOT NULL
                    AND rr.evidence_sha256 ~ '^[0-9a-f]{64}           AND EXISTS (
             SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
              WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='PUBLISHED'
           )
           AND NOT EXISTS (
             SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
              WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='REVOKED'
           )
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_REQUIRES_PUBLISHED_REPORT_AND_VERIFIED_RECIPIENT'; END IF;
    RETURN NEW;
END;
$function$

                )
                OR
                (
                    rr.identity_assurance_level='APPROVER_ATTESTED'
                    AND rr.evidence_source_type='APPROVER_ATTESTATION'
                    AND rr.evidence_reference ~ '^[0-9a-f]{64}$'
                    AND EXISTS (
             SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
              WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='PUBLISHED'
           )
           AND NOT EXISTS (
             SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
              WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='REVOKED'
           )
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_REQUIRES_PUBLISHED_REPORT_AND_VERIFIED_RECIPIENT'; END IF;
    RETURN NEW;
END;
$function$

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
           AND EXISTS (
             SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
              WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='PUBLISHED'
           )
           AND NOT EXISTS (
             SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
              WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='REVOKED'
           )
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_REQUIRES_PUBLISHED_REPORT_AND_VERIFIED_RECIPIENT'; END IF;
    RETURN NEW;
END;
$function$;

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
BEGIN
    IF session_user<>'ttl_app_runtime' OR current_user='ttl_app_runtime'
       OR p_recipient_file_token IS NULL
       OR length(p_recipient_file_token) NOT BETWEEN 40 AND 256
       OR p_recipient_file_token<>btrim(p_recipient_file_token)
       OR p_recipient_reference IS NULL
       OR upper(btrim(p_recipient_reference)) !~ '^PTLR-[A-F0-9]{24}$' THEN
        RETURN NULL;
    END IF;
    v_token_sha256:=encode(sha256(convert_to(p_recipient_file_token,'UTF8')),'hex');
    v_recipient_reference_sha256:=encode(sha256(convert_to(upper(btrim(p_recipient_reference)),'UTF8')),'hex');

    SELECT workspace_id,request_id,grant_id
      INTO v_workspace_id,v_request_id,v_grant_id
      FROM public.ttl_ptl_artifact_access_grants_v2
     WHERE token_sha256=v_token_sha256
       AND consumed_at IS NULL AND revoked_at IS NULL
       AND expires_at>statement_timestamp();
    IF NOT FOUND THEN RETURN NULL; END IF;

    SELECT recipient_registration_id,artifact_id,artifact_version,artifact_type,
           request_status,publication_review_id
      INTO v_registration_id,v_artifact_id,v_artifact_version,v_artifact_type,
           v_request_status,v_publication_review_id
      FROM public.ttl_ptl_artifact_access_requests_v2
     WHERE workspace_id=v_workspace_id AND request_id=v_request_id
       AND request_status='DIRECT_AUTHORIZED'
       AND publication_review_id IS NOT NULL
     FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;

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
                AND rr.evidence_sha256 ~ '^[0-9a-f]{64}     FOR UPDATE OF rr;
    IF v_verified IS DISTINCT FROM true THEN RETURN NULL; END IF;

    UPDATE public.ttl_ptl_artifact_access_grants_v2
       SET consumed_at=statement_timestamp()
     WHERE workspace_id=v_workspace_id AND request_id=v_request_id AND grant_id=v_grant_id
       AND token_sha256=v_token_sha256
       AND consumed_at IS NULL AND revoked_at IS NULL
       AND expires_at>statement_timestamp();
    IF NOT FOUND THEN RETURN NULL; END IF;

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
$function$

            )
            OR
            (
                rr.identity_assurance_level='APPROVER_ATTESTED'
                AND rr.evidence_source_type='APPROVER_ATTESTATION'
                AND rr.evidence_reference ~ '^[0-9a-f]{64}$'
     FOR UPDATE OF rr;
    IF v_verified IS DISTINCT FROM true THEN RETURN NULL; END IF;

    UPDATE public.ttl_ptl_artifact_access_grants_v2
       SET consumed_at=statement_timestamp()
     WHERE workspace_id=v_workspace_id AND request_id=v_request_id AND grant_id=v_grant_id
       AND token_sha256=v_token_sha256
       AND consumed_at IS NULL AND revoked_at IS NULL
       AND expires_at>statement_timestamp();
    IF NOT FOUND THEN RETURN NULL; END IF;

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
$function$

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
    IF v_verified IS DISTINCT FROM true THEN RETURN NULL; END IF;

    UPDATE public.ttl_ptl_artifact_access_grants_v2
       SET consumed_at=statement_timestamp()
     WHERE workspace_id=v_workspace_id AND request_id=v_request_id AND grant_id=v_grant_id
       AND token_sha256=v_token_sha256
       AND consumed_at IS NULL AND revoked_at IS NULL
       AND expires_at>statement_timestamp();
    IF NOT FOUND THEN RETURN NULL; END IF;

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

COMMENT ON FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2() IS
 'Allows exact published-report private grants up to 60 minutes for active allocator registrations verified by documented/registry evidence or a matching immutable maker-checker GRANT_ATTESTED event.';
COMMENT ON FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(text,text) IS
 'Consumes one-time recipient file capabilities atomically; accepts documented/registry-confirmed evidence or the exact active APPROVER_ATTESTED registration event.';
COMMIT;
