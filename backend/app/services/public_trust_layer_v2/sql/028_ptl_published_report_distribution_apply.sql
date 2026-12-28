-- PTL published-report private distribution upgrade.
-- Keeps the existing three-gate report publication lifecycle authoritative.
-- New distribution grants bind to the exact approved/published report review
-- and artifact version; legacy request records remain read-only history.
BEGIN;

-- Confirm the already-provisioned migration role and grant the narrow FK
-- privilege before switching away from the schema owner.
DO $preflight$
BEGIN
    IF current_setting('transaction_read_only')='on'
       OR to_regrole('ttl_ptl_file_access_definer') IS NULL
       OR NOT pg_has_role(session_user,'ttl_ptl_file_access_definer','SET')
       OR EXISTS (
          SELECT 1 FROM pg_roles
           WHERE rolname='ttl_ptl_file_access_definer'
             AND (rolcanlogin OR rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole)
       ) THEN
        RAISE EXCEPTION 'PTL_DISTRIBUTION_DEFINER_ROLE_INVALID';
    END IF;
    GRANT REFERENCES ON TABLE public.ttl_ptl_report_publication_reviews_v2
        TO ttl_ptl_file_access_definer;
    GRANT SELECT ON TABLE
        public.ttl_ptl_report_publication_reviews_v2,
        public.ttl_ptl_report_publication_review_events_v2,
        public.ttl_public_report_registry_events_v2,
        public.ttl_ptl_artifacts_v2
        TO ttl_ptl_file_access_definer;
    -- Existing report-review listing reads registry events as ttl_app_runtime.
    -- The table already has a workspace-scoped SELECT policy.
    GRANT SELECT ON TABLE public.ttl_public_report_registry_events_v2 TO ttl_app_runtime;

    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname='public'
         AND tablename='ttl_ptl_report_publication_reviews_v2'
         AND policyname='ttl_ptl_distribution_definer_review_read_v2'
    ) THEN
        EXECUTE 'CREATE POLICY ttl_ptl_distribution_definer_review_read_v2
                 ON public.ttl_ptl_report_publication_reviews_v2
                 FOR SELECT TO ttl_ptl_file_access_definer
                 USING (workspace_id=NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname='public'
         AND tablename='ttl_ptl_report_publication_review_events_v2'
         AND policyname='ttl_ptl_distribution_definer_review_event_read_v2'
    ) THEN
        EXECUTE 'CREATE POLICY ttl_ptl_distribution_definer_review_event_read_v2
                 ON public.ttl_ptl_report_publication_review_events_v2
                 FOR SELECT TO ttl_ptl_file_access_definer
                 USING (workspace_id=NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname='public'
         AND tablename='ttl_public_report_registry_events_v2'
         AND policyname='ttl_ptl_distribution_definer_registry_event_read_v2'
    ) THEN
        EXECUTE 'CREATE POLICY ttl_ptl_distribution_definer_registry_event_read_v2
                 ON public.ttl_public_report_registry_events_v2
                 FOR SELECT TO ttl_ptl_file_access_definer
                 USING (workspace_id=NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies WHERE schemaname='public'
         AND tablename='ttl_ptl_artifacts_v2'
         AND policyname='ttl_ptl_distribution_definer_artifact_read_v2'
    ) THEN
        EXECUTE 'CREATE POLICY ttl_ptl_distribution_definer_artifact_read_v2
                 ON public.ttl_ptl_artifacts_v2
                 FOR SELECT TO ttl_ptl_file_access_definer
                 USING (workspace_id=NULLIF(current_setting(''ttl.workspace_id'',true),'''')::integer)';
    END IF;
END;
$preflight$;

SET LOCAL ROLE ttl_ptl_file_access_definer;

DO $guard$
BEGIN
    IF current_user<>'ttl_ptl_file_access_definer'
       OR NOT EXISTS (
          SELECT 1 FROM pg_roles
           WHERE rolname=current_user AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
       ) THEN
        RAISE EXCEPTION 'PTL_DISTRIBUTION_DEFINER_ROLE_INVALID';
    END IF;
    IF to_regclass('public.ttl_ptl_report_publication_reviews_v2') IS NULL
       OR to_regclass('public.ttl_ptl_report_publication_review_events_v2') IS NULL
       OR to_regclass('public.ttl_public_report_registry_events_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifact_access_requests_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifact_access_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifact_access_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_DISTRIBUTION_REQUIRED_PARENT_MISSING';
    END IF;
END;
$guard$;

ALTER TABLE public.ttl_ptl_artifact_access_requests_v2
    ADD COLUMN publication_review_id uuid;

ALTER TABLE public.ttl_ptl_artifact_access_requests_v2
    ADD CONSTRAINT fk_ptl_file_request_publication_review_v2
    FOREIGN KEY (workspace_id,publication_review_id)
    REFERENCES public.ttl_ptl_report_publication_reviews_v2(workspace_id,review_id)
    ON DELETE RESTRICT;

ALTER TABLE public.ttl_ptl_artifact_access_requests_v2
    DROP CONSTRAINT ttl_ptl_artifact_access_requests_v2_request_status_check;
ALTER TABLE public.ttl_ptl_artifact_access_requests_v2
    ADD CONSTRAINT ttl_ptl_artifact_access_requests_v2_request_status_check
    CHECK (request_status IN ('PENDING_APPROVAL','APPROVED','REJECTED','CANCELLED','DIRECT_AUTHORIZED'));

ALTER TABLE public.ttl_ptl_artifact_access_requests_v2
    ADD CONSTRAINT ck_ptl_file_request_direct_publication_binding_v2
    CHECK (
      request_status<>'DIRECT_AUTHORIZED'
      OR (publication_review_id IS NOT NULL AND approver_user_id IS NULL AND decided_at IS NULL)
    );

CREATE INDEX ix_ptl_file_request_publication_review_v2
    ON public.ttl_ptl_artifact_access_requests_v2(workspace_id,publication_review_id,created_at DESC)
    WHERE publication_review_id IS NOT NULL;

ALTER TABLE public.ttl_ptl_artifact_access_events_v2
    DROP CONSTRAINT ttl_ptl_artifact_access_events_v2_event_type_check;
ALTER TABLE public.ttl_ptl_artifact_access_events_v2
    ADD CONSTRAINT ttl_ptl_artifact_access_events_v2_event_type_check
    CHECK (event_type IN (
      'REQUESTED','APPROVED','REJECTED','CANCELLED',
      'DISTRIBUTION_AUTHORIZED','GRANT_ISSUED','GRANT_REVOKED','DOWNLOAD_CONSUMED'
    ));

-- New direct-distribution requests must be backed by the already completed
-- disclosure review, publication authorization and live public PUBLISHED event.
-- All request rows become immutable audit records. Direct distribution
-- starts DIRECT_AUTHORIZED and is never advanced through a second approval.
CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_guard_v2()
RETURNS trigger LANGUAGE plpgsql SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_DELETE_FORBIDDEN';
    END IF;
    RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_RECORD_IMMUTABLE';
END;
$fn$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path='pg_catalog','public' AS $fn$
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
           AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
           AND rr.verified_by_user_id IS NOT NULL
           AND rr.verified_by_user_id<>rr.created_by_user_id
           AND rr.verified_at IS NOT NULL
           AND rr.evidence_source_type='EVIDENCE_REGISTRY'
           AND rr.evidence_reference IS NOT NULL
           AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_RECIPIENT_NOT_VERIFIED'; END IF;
    RETURN NEW;
END;
$fn$;

-- Distribution authorizations start their own access-audit chain, but do not
-- create a second report-review or approval stage.
CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_event_prepare_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path='pg_catalog','public' AS $fn$
DECLARE
    v_status varchar(24);
    v_requester integer;
    v_approver integer;
    v_review_id uuid;
    v_prev_seq integer;
    v_prev_hash varchar(64);
    v_existing boolean;
    v_grant_request uuid;
    v_grant_consumed timestamptz;
    v_grant_revoked timestamptz;
    v_doc jsonb;
BEGIN
    SELECT request_status,requester_user_id,approver_user_id,publication_review_id
      INTO v_status,v_requester,v_approver,v_review_id
      FROM public.ttl_ptl_artifact_access_requests_v2
     WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
     FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_EVENT_REQUEST_NOT_FOUND'; END IF;

    IF NEW.workspace_id IS DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')
       ::integer AND NEW.event_type<>'DOWNLOAD_CONSUMED' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_EVENT_WORKSPACE_CONTEXT_INVALID';
    END IF;

    IF NEW.event_type='REQUESTED' THEN
        IF v_status<>'PENDING_APPROVAL' OR NEW.actor_user_id IS DISTINCT FROM v_requester
           OR NEW.actor_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
           OR NEW.grant_id IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_REQUEST_EVENT_STATE_MISMATCH';
        END IF;
    ELSIF NEW.event_type='DISTRIBUTION_AUTHORIZED' THEN
        IF v_status<>'DIRECT_AUTHORIZED' OR v_review_id IS NULL
           OR NEW.actor_user_id IS DISTINCT FROM v_requester
           OR NEW.actor_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
           OR NEW.grant_id IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_DISTRIBUTION_AUTHORIZATION_EVENT_STATE_MISMATCH';
        END IF;
    ELSIF NEW.event_type IN ('APPROVED','REJECTED') THEN
        IF v_status<>NEW.event_type OR NEW.actor_user_id IS NULL
           OR NEW.actor_user_id IS DISTINCT FROM v_approver
           OR NEW.actor_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
           OR NEW.actor_user_id=v_requester OR NEW.grant_id IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_DECISION_EVENT_STATE_MISMATCH';
        END IF;
    ELSIF NEW.event_type='GRANT_ISSUED' THEN
        IF NOT (
            (v_status='APPROVED' AND v_approver IS NOT NULL AND NEW.actor_user_id=v_approver)
            OR (v_status='DIRECT_AUTHORIZED' AND v_review_id IS NOT NULL AND NEW.actor_user_id=v_requester)
        ) OR NEW.actor_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')
          ::integer OR NEW.grant_id IS NULL THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_ISSUED_EVENT_STATE_MISMATCH';
        END IF;
        SELECT request_id INTO v_grant_request
          FROM public.ttl_ptl_artifact_access_grants_v2
         WHERE workspace_id=NEW.workspace_id AND grant_id=NEW.grant_id;
        IF v_grant_request IS DISTINCT FROM NEW.request_id THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_EVENT_BINDING_MISMATCH';
        END IF;
    ELSIF NEW.event_type='GRANT_REVOKED' THEN
        IF NEW.grant_id IS NULL OR NEW.actor_user_id IS NULL
           OR NEW.actor_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_REVOKE_EVENT_ACTOR_REQUIRED';
        END IF;
        SELECT request_id,revoked_at INTO v_grant_request,v_grant_revoked
          FROM public.ttl_ptl_artifact_access_grants_v2
         WHERE workspace_id=NEW.workspace_id AND grant_id=NEW.grant_id;
        IF v_grant_request IS DISTINCT FROM NEW.request_id OR v_grant_revoked IS NULL THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_REVOKE_EVENT_STATE_MISMATCH';
        END IF;
    ELSIF NEW.event_type='DOWNLOAD_CONSUMED' THEN
        IF NEW.grant_id IS NULL OR NEW.actor_user_id IS NOT NULL THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_CONSUMPTION_EVENT_SHAPE_INVALID';
        END IF;
        SELECT request_id,consumed_at INTO v_grant_request,v_grant_consumed
          FROM public.ttl_ptl_artifact_access_grants_v2
         WHERE workspace_id=NEW.workspace_id AND grant_id=NEW.grant_id;
        IF v_grant_request IS DISTINCT FROM NEW.request_id OR v_grant_consumed IS NULL THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_CONSUMPTION_EVENT_STATE_MISMATCH';
        END IF;
    ELSIF NEW.event_type='CANCELLED' THEN
        IF v_status<>'CANCELLED' OR NEW.actor_user_id IS DISTINCT FROM v_requester
           OR NEW.actor_user_id IS DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer THEN
            RAISE EXCEPTION 'PTL_FILE_ACCESS_CANCELLATION_EVENT_STATE_MISMATCH';
        END IF;
    END IF;

    SELECT event_sequence,event_sha256 INTO v_prev_seq,v_prev_hash
      FROM public.ttl_ptl_artifact_access_events_v2
     WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
     ORDER BY event_sequence DESC LIMIT 1;
    v_existing := v_prev_seq IS NOT NULL;

    IF NEW.event_type IN ('REQUESTED','DISTRIBUTION_AUTHORIZED') AND v_existing THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_INITIAL_EVENT_ALREADY_EXISTS';
    END IF;
    IF NEW.event_type IN ('APPROVED','REJECTED','CANCELLED')
       AND EXISTS (
           SELECT 1 FROM public.ttl_ptl_artifact_access_events_v2
            WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
              AND event_type IN ('APPROVED','REJECTED','CANCELLED')
       ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_DECISION_EVENT_ALREADY_EXISTS';
    END IF;
    IF NEW.event_type='DISTRIBUTION_AUTHORIZED' AND EXISTS (
        SELECT 1 FROM public.ttl_ptl_artifact_access_events_v2
         WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
           AND event_type='DISTRIBUTION_AUTHORIZED'
    ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_AUTHORIZATION_ALREADY_RECORDED'; END IF;
    IF NEW.event_type='GRANT_ISSUED' AND EXISTS (
        SELECT 1 FROM public.ttl_ptl_artifact_access_events_v2
         WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
           AND event_type='GRANT_ISSUED'
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_ISSUE_EVENT_ALREADY_EXISTS'; END IF;
    IF NEW.event_type='GRANT_REVOKED' AND EXISTS (
        SELECT 1 FROM public.ttl_ptl_artifact_access_events_v2
         WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
           AND grant_id=NEW.grant_id AND event_type='GRANT_REVOKED'
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_REVOKE_EVENT_ALREADY_EXISTS'; END IF;
    IF NEW.event_type='DOWNLOAD_CONSUMED' AND EXISTS (
        SELECT 1 FROM public.ttl_ptl_artifact_access_events_v2
         WHERE workspace_id=NEW.workspace_id AND request_id=NEW.request_id
           AND grant_id=NEW.grant_id AND event_type='DOWNLOAD_CONSUMED'
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_CONSUMPTION_EVENT_ALREADY_EXISTS'; END IF;

    NEW.event_sequence:=coalesce(v_prev_seq,0)+1;
    NEW.previous_event_sha256:=v_prev_hash;
    NEW.created_at:=clock_timestamp();
    v_doc:=jsonb_build_object(
        'event_id',NEW.event_id,'workspace_id',NEW.workspace_id,
        'request_id',NEW.request_id,'grant_id',NEW.grant_id,
        'event_sequence',NEW.event_sequence,'event_type',NEW.event_type,
        'actor_user_id',NEW.actor_user_id,'event_payload',NEW.event_payload,
        'previous_event_sha256',NEW.previous_event_sha256,'created_at',NEW.created_at
    );
    NEW.event_sha256:=encode(sha256(convert_to(v_doc::text,'UTF8')),'hex');
    RETURN NEW;
END;
$fn$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path='pg_catalog','public' AS $fn$
BEGIN
    IF NEW.expires_at<=clock_timestamp()
       OR NEW.expires_at>NEW.created_at+interval '15 minutes' THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_EXPIRY_OUT_OF_POLICY';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.ttl_ptl_artifact_access_requests_v2 r
          JOIN public.ttl_ptl_workspace_recipient_registrations_v2 rr
            ON rr.workspace_id=r.workspace_id AND rr.registration_id=r.recipient_registration_id
         WHERE r.workspace_id=NEW.workspace_id AND r.request_id=NEW.request_id
           AND rr.audience_class='ALLOCATOR' AND rr.lifecycle_state='VERIFIED'
           AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
           AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
           AND rr.verified_by_user_id IS NOT NULL
           AND rr.verified_by_user_id<>rr.created_by_user_id
           AND rr.verified_at IS NOT NULL
           AND rr.evidence_source_type='EVIDENCE_REGISTRY'
           AND rr.evidence_reference IS NOT NULL
           AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
           AND (
             (r.request_status='APPROVED'
              AND r.approver_user_id IS NOT NULL
              AND r.approver_user_id<>r.requester_user_id
              AND r.approver_user_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
              AND r.workspace_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer)
             OR
             (r.request_status='DIRECT_AUTHORIZED'
              AND r.publication_review_id IS NOT NULL
              AND r.requester_user_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.user_id',true),'')::integer
              AND r.workspace_id IS NOT DISTINCT FROM NULLIF(current_setting('ttl.workspace_id',true),'')::integer
              AND EXISTS (
                 SELECT 1 FROM public.ttl_ptl_report_publication_reviews_v2 pr
                  WHERE pr.workspace_id=r.workspace_id AND pr.review_id=r.publication_review_id
                    AND pr.ptl_artifact_id=r.artifact_id
                    AND pr.ptl_artifact_version=r.artifact_version
                    AND pr.report_type='ALLOCATOR_DUE_DILIGENCE_REPORT'
                    AND EXISTS (
                      SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
                       WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='PUBLISHED'
                    )
                    AND NOT EXISTS (
                      SELECT 1 FROM public.ttl_public_report_registry_events_v2 p
                       WHERE p.workspace_id=pr.workspace_id AND p.report_id=pr.public_report_id AND p.event_type='REVOKED'
                    )
              ))
           )
    ) THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_GRANT_REQUIRES_VALID_PUBLISHED_REPORT_AND_VERIFIED_RECIPIENT'; END IF;
    RETURN NEW;
END;
$fn$;

CREATE OR REPLACE FUNCTION public.ttl_ptl_verify_recipient_file_access_event_chain_v2(
    p_workspace_id integer,p_request_id uuid
)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '3s'
AS $function$
DECLARE
    v_event record;
    v_expected_sequence integer := 1;
    v_previous_hash varchar(64) := NULL;
    v_document jsonb;
    v_expected_hash text;
    v_seen boolean := false;
BEGIN
    IF session_user<>'ttl_app_runtime' OR current_user='ttl_app_runtime'
       OR p_workspace_id IS NULL OR p_request_id IS NULL
       OR NULLIF(current_setting('ttl.workspace_id',true),'')::integer IS DISTINCT FROM p_workspace_id THEN
        RETURN false;
    END IF;
    FOR v_event IN
        SELECT event_id,workspace_id,request_id,grant_id,event_sequence,event_type,
               actor_user_id,event_payload,previous_event_sha256,event_sha256,created_at
          FROM public.ttl_ptl_artifact_access_events_v2
         WHERE workspace_id=p_workspace_id AND request_id=p_request_id
         ORDER BY event_sequence
    LOOP
        v_seen:=true;
        IF v_event.event_sequence<>v_expected_sequence
           OR v_event.previous_event_sha256 IS DISTINCT FROM v_previous_hash THEN RETURN false; END IF;
        IF v_expected_sequence=1 AND v_event.event_type NOT IN ('REQUESTED','DISTRIBUTION_AUTHORIZED') THEN RETURN false; END IF;
        v_document:=jsonb_build_object(
            'event_id',v_event.event_id,'workspace_id',v_event.workspace_id,
            'request_id',v_event.request_id,'grant_id',v_event.grant_id,
            'event_sequence',v_event.event_sequence,'event_type',v_event.event_type,
            'actor_user_id',v_event.actor_user_id,'event_payload',v_event.event_payload,
            'previous_event_sha256',v_event.previous_event_sha256,'created_at',v_event.created_at
        );
        v_expected_hash:=encode(sha256(convert_to(v_document::text,'UTF8')),'hex');
        IF v_expected_hash<>v_event.event_sha256 THEN RETURN false; END IF;
        v_previous_hash:=v_event.event_sha256;
        v_expected_sequence:=v_expected_sequence+1;
    END LOOP;
    RETURN v_seen;
END;
$function$;

-- The bearer resolver still checks the exact registered recipient and active
-- one-time grant. Direct grants additionally carry an immutable publication
-- review binding, which the API re-verifies against the full hash chain before
-- private bytes are read and committed.
CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2(
    p_recipient_file_token text,p_recipient_reference text
)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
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
       AND request_status IN ('APPROVED','DIRECT_AUTHORIZED')
     FOR UPDATE;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF v_request_status='DIRECT_AUTHORIZED' AND v_publication_review_id IS NULL THEN RETURN NULL; END IF;

    SELECT true INTO v_verified
      FROM public.ttl_ptl_workspace_recipient_registrations_v2 rr
      JOIN public.ttl_ptl_recipient_entities_v2 e ON e.recipient_entity_id=rr.recipient_entity_id
     WHERE rr.workspace_id=v_workspace_id AND rr.registration_id=v_registration_id
       AND rr.audience_class='ALLOCATOR'
       AND encode(sha256(convert_to(e.recipient_reference,'UTF8')),'hex')=v_recipient_reference_sha256
       AND rr.lifecycle_state='VERIFIED' AND rr.suspended_at IS NULL AND rr.revoked_at IS NULL
       AND rr.identity_assurance_level IN ('DOCUMENTED','REGISTRY_CONFIRMED')
       AND rr.verified_by_user_id IS NOT NULL
       AND rr.verified_by_user_id<>rr.created_by_user_id
       AND rr.verified_at IS NOT NULL
       AND rr.evidence_source_type='EVIDENCE_REGISTRY'
       AND rr.evidence_reference IS NOT NULL
       AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'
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

COMMIT;
