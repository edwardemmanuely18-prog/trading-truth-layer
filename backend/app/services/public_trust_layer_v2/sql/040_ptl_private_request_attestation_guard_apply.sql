-- PTL private distribution request-guard attestation parity.
-- Adds read-only access to the immutable recipient event ledger for the isolated
-- file-access SECURITY DEFINER role and aligns request insertion with grant issuance.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='30s';

DO $preflight$
DECLARE v_owner text; v_definer boolean;
BEGIN
 IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF to_regclass('public.ttl_ptl_artifact_access_requests_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NULL
    OR to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NULL THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_REQUIRED_RELATION_MISSING';
 END IF;
 SELECT pg_get_userbyid(p.proowner),p.prosecdef
   INTO v_owner, v_definer
   FROM pg_proc p
  WHERE p.oid='public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure;
 IF v_owner IS DISTINCT FROM 'ttl_ptl_file_access_definer' OR NOT v_definer THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_FUNCTION_OWNERSHIP_INVALID';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_ptl_artifact_access_requests_v2'::regclass
      AND t.tgfoid='public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure
      AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
 ) THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_TRIGGER_MISSING';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_roles
    WHERE rolname='ttl_ptl_file_access_definer'
      AND rolcanlogin IS FALSE AND rolsuper IS FALSE AND rolbypassrls IS FALSE
 ) OR pg_has_role('ttl_app_runtime','ttl_ptl_file_access_definer','MEMBER') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_DEFINER_ROLE_INVALID';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_class c
    WHERE c.oid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
      AND c.relrowsecurity AND c.relforcerowsecurity
      AND pg_get_userbyid(c.relowner)='neondb_owner'
 ) THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_EVENT_TABLE_RLS_INVALID';
 END IF;
 IF NOT pg_has_role('neondb_owner','ttl_ptl_file_access_definer','SET') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_CANNOT_SET_DEFINER';
 END IF;
END;
$preflight$;

GRANT SELECT ON TABLE public.ttl_ptl_workspace_recipient_events_v2
 TO ttl_ptl_file_access_definer;

DO $policy$
BEGIN
 IF EXISTS (
   SELECT 1 FROM pg_policies
    WHERE schemaname='public'
      AND tablename='ttl_ptl_workspace_recipient_events_v2'
      AND policyname='ttl_ptl_file_consumer_event_read_v2'
 ) THEN
   IF NOT EXISTS (
     SELECT 1 FROM pg_policies
      WHERE schemaname='public'
        AND tablename='ttl_ptl_workspace_recipient_events_v2'
        AND policyname='ttl_ptl_file_consumer_event_read_v2'
        AND cmd='SELECT'
        AND 'ttl_ptl_file_access_definer'=ANY(roles)
        AND qual ILIKE '%CURRENT_USER%'
        AND qual ILIKE '%ttl_ptl_file_access_definer%'
   ) THEN
     RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_EXISTING_EVENT_POLICY_MISMATCH';
   END IF;
 ELSE
   CREATE POLICY ttl_ptl_file_consumer_event_read_v2
     ON public.ttl_ptl_workspace_recipient_events_v2
     FOR SELECT TO ttl_ptl_file_access_definer
     USING (current_user='ttl_ptl_file_access_definer');
 END IF;
END;
$policy$;

SET LOCAL ROLE ttl_ptl_file_access_definer;
CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    IF NEW.requester_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
       OR NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_CREATION_CONTEXT_INVALID';
    END IF;

    IF NEW.request_status='PENDING_APPROVAL' THEN
        -- The independent file-approval queue is retired. Existing rows remain
        -- append-only history; no new pending requests may enter the system.
        RAISE EXCEPTION 'PTL_LEGACY_FILE_ACCESS_REQUEST_CREATION_RETIRED';
    ELSIF NEW.request_status='DIRECT_AUTHORIZED' THEN
        IF NEW.publication_review_id IS NULL OR NEW.approver_user_id IS NOT NULL
           OR NEW.decided_at IS NOT NULL OR NEW.decision_reason IS NOT NULL
           OR NEW.artifact_type<>'ALLOCATOR_DUE_DILIGENCE_REPORT' THEN
            RAISE EXCEPTION 'PTL_DIRECT_DISTRIBUTION_REQUEST_SHAPE_INVALID';
        END IF;
        IF NOT EXISTS (
            SELECT 1
              FROM public.ttl_ptl_report_publication_reviews_v2 r
              JOIN public.ttl_ptl_report_publication_review_events_v2 e1
                ON e1.workspace_id=r.workspace_id AND e1.review_id=r.review_id AND e1.event_sequence=1
              JOIN public.ttl_ptl_report_publication_review_events_v2 e2
                ON e2.workspace_id=r.workspace_id AND e2.review_id=r.review_id AND e2.event_sequence=2
              JOIN public.ttl_ptl_report_publication_review_events_v2 e3
                ON e3.workspace_id=r.workspace_id AND e3.review_id=r.review_id AND e3.event_sequence=3
              JOIN public.ttl_ptl_artifacts_v2 a
                ON a.workspace_id=r.workspace_id
               AND a.artifact_id=r.ptl_artifact_id
               AND a.artifact_version=r.ptl_artifact_version
             WHERE r.workspace_id=NEW.workspace_id
               AND r.review_id=NEW.publication_review_id
               AND r.source_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
               AND r.report_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
               AND r.ptl_artifact_id=NEW.artifact_id
               AND r.ptl_artifact_version=NEW.artifact_version
               AND r.source_classification=a.classification
               AND r.integrity_artifact_id=a.integrity_artifact_id
               AND r.integrity_artifact_version=a.integrity_artifact_version
               AND r.integrity_manifest_sha256=a.integrity_manifest_sha256
               AND e1.event_type='SUBMITTED'
               AND e1.actor_user_id=r.submitted_by_user_id
               AND e2.event_type='DECISION_RECORDED'
               AND e2.approval_stage='DISCLOSURE_REVIEW'
               AND e2.decision='APPROVED'
               AND e3.event_type='DECISION_RECORDED'
               AND e3.approval_stage='PUBLICATION_AUTHORIZATION'
               AND e3.decision='APPROVED'
               AND e2.actor_user_id<>r.submitted_by_user_id
               AND e3.actor_user_id<>r.submitted_by_user_id
               AND e3.actor_user_id<>e2.actor_user_id
               AND NEW.requester_user_id<>r.submitted_by_user_id
               AND NEW.requester_user_id<>e2.actor_user_id
               AND NEW.requester_user_id<>e3.actor_user_id
               AND (SELECT count(*) FROM public.ttl_ptl_report_publication_review_events_v2 ev
                     WHERE ev.workspace_id=r.workspace_id AND ev.review_id=r.review_id)=3
               AND EXISTS (
                   SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
                    WHERE p.workspace_id=r.workspace_id
                      AND p.report_id=r.public_report_id AND p.event_type='PUBLISHED'
               )
               AND NOT EXISTS (
                   SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
                    WHERE p.workspace_id=r.workspace_id
                      AND p.report_id=r.public_report_id AND p.event_type='REVOKED'
               )
               AND a.artifact_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
               AND a.intended_audience='ALLOCATOR'
               AND a.purpose_code='ALLOCATOR_DUE_DILIGENCE'
               AND a.classification IN ('CONFIDENTIAL','RESTRICTED')
               AND a.artifact_status='GENERATED_INTERNAL_PREVIEW'
               AND a.publication_authorized IS FALSE
               AND a.external_access_enabled IS FALSE
               AND a.media_type='application/pdf'
               AND lower(a.file_name) LIKE '%.pdf'
               AND a.integrity_artifact_id IS NOT NULL
               AND a.integrity_manifest_sha256 ~ '^[0-9a-f]{64}$'
        ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_REQUIRES_EXACT_ACTIVE_PUBLISHED_REPORT'; END IF;
    ELSE
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_STATUS_UNSUPPORTED';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.ttl_ptl_workspace_recipient_registrations_v2 rr
         WHERE rr.workspace_id=NEW.workspace_id
           AND rr.registration_id=NEW.recipient_registration_id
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
                    AND rr.evidence_sha256 ~ '^[0-9a-f]{64}
    RETURN NEW;
END;
$function$
                )
                OR
                (
                    rr.identity_assurance_level='APPROVER_ATTESTED'
                    AND rr.evidence_source_type='APPROVER_ATTESTATION'
                    AND rr.evidence_reference ~ '^[0-9a-f]{64}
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
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_RECIPIENT_NOT_VERIFIED'; END IF;
    RETURN NEW;
END;
$function$;
COMMENT ON FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2() IS
 'Authorizes direct private report requests only for active allocator registrations with documented registry evidence or an exact independent immutable GRANT_ATTESTED event. Legacy pending requests remain retired.';
RESET ROLE;

COMMIT;
