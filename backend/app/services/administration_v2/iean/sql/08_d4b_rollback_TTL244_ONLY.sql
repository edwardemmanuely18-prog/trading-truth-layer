-- D4B rollback. DESTRUCTIVE TO D4B FUNCTION CHANGES ONLY; manual approval required.
-- Restores exact D4A SQL function bodies from the captured D4A source baseline and drops D4B helpers.
BEGIN;
DO $guard$
BEGIN
    IF current_database()<>'ttl244_acceptance' THEN RAISE EXCEPTION 'D4B_WRONG_DATABASE'; END IF;
    IF current_user<>'neondb_owner' THEN RAISE EXCEPTION 'D4B_OWNER_ROLE_REQUIRED'; END IF;
    IF to_regprocedure('public.ttl_iean_assert_external_request_reservation_v2(integer,character varying)') IS NULL
       OR to_regprocedure('public.ttl_iean_commit_external_request_usage_v2(integer,character varying,uuid,uuid,uuid,timestamp with time zone)') IS NULL THEN
        RAISE EXCEPTION 'D4B_HELPERS_NOT_INSTALLED';
    END IF;
    IF EXISTS (SELECT 1 FROM public.ttl_iean_invitation_delivery_outbox_v2)
       OR EXISTS (SELECT 1 FROM public.ttl_usage_reservations_v2 WHERE quota_key='quota.iean.external_requests.monthly')
       OR EXISTS (SELECT 1 FROM public.ttl_usage_events_v2 WHERE quota_key='quota.iean.external_requests.monthly') THEN
        RAISE EXCEPTION 'D4B_ACTIVITY_EXISTS_ROLLBACK_REFUSED';
    END IF;
    IF pg_get_functiondef('public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text)'::regprocedure)
       NOT LIKE '%ttl_iean_assert_external_request_reservation_v2%'
       OR pg_get_functiondef('public.ttl_iean_claim_next_invitation_delivery_v2(text,integer)')
       NOT LIKE '%iean_usage_reservation_missing_or_expired%'
       OR pg_get_functiondef('public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text)'::regprocedure)
       NOT LIKE '%ttl_iean_commit_external_request_usage_v2%' THEN
        RAISE EXCEPTION 'D4B_FUNCTIONS_NOT_IN_EXPECTED_STATE';
    END IF;
END;
$guard$;

CREATE OR REPLACE FUNCTION public.ttl_iean_issue_invitation_v2(
    p_workspace_id integer,
    p_request_id character varying,
    p_issued_by_user_id integer,
    p_invitation_id character varying,
    p_token_hash character varying,
    p_expires_at timestamp with time zone,
    p_recipient_email_sha256 character varying,
    p_recipient_email_ciphertext text,
    p_invitation_token_ciphertext text
) RETURNS TABLE (
    result_code text,
    expires_at timestamp with time zone,
    delivery_state text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_user_id integer;
    v_participant_id varchar(64);
    v_participant public.external_participants%ROWTYPE;
    v_request public.iean_evidence_requests%ROWTYPE;
    v_prior public.iean_invitations%ROWTYPE;
    v_grant record;
    v_metadata jsonb;
    v_now timestamptz := clock_timestamp();
    v_expires_at timestamptz;
    v_delivery_state text := 'MANUAL_DELIVERY_REQUIRED';
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'D4A_API_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_workspace_id IS NULL OR p_workspace_id<=0 OR p_issued_by_user_id IS NULL OR p_issued_by_user_id<=0
       OR p_request_id IS NULL OR length(btrim(p_request_id)) NOT BETWEEN 1 AND 64
       OR p_invitation_id IS NULL OR p_invitation_id !~ '^INV-[A-F0-9]{32}$'
       OR p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL THEN
        RAISE EXCEPTION 'D4A_INVITATION_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;
    v_workspace_id := NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
    v_user_id := NULLIF(current_setting('ttl.user_id',true),'')::integer;
    IF v_workspace_id IS DISTINCT FROM p_workspace_id OR v_user_id IS DISTINCT FROM p_issued_by_user_id THEN
        RAISE EXCEPTION 'D4A_VERIFIED_WORKSPACE_ACTOR_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.workspace_memberships m
         WHERE m.workspace_id=p_workspace_id AND m.user_id=p_issued_by_user_id
           AND lower(m.membership_status)='active'
    ) THEN
        RAISE EXCEPTION 'D4A_ACTIVE_WORKSPACE_MEMBERSHIP_REQUIRED' USING ERRCODE='42501';
    END IF;

    -- Preserve the existing lock order: participant -> request -> invitation -> session.
    SELECT r.participant_id INTO v_participant_id
      FROM public.iean_evidence_requests r
     WHERE r.workspace_id=p_workspace_id AND r.request_id=p_request_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'D4A_IEAN_REQUEST_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    SELECT p.* INTO v_participant
      FROM public.external_participants p
     WHERE p.workspace_id=p_workspace_id AND p.participant_id=v_participant_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'D4A_IEAN_PARTICIPANT_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    SELECT r.* INTO v_request
      FROM public.iean_evidence_requests r
     WHERE r.workspace_id=p_workspace_id AND r.request_id=p_request_id
     FOR UPDATE;
    IF NOT FOUND OR v_request.participant_id IS DISTINCT FROM v_participant.participant_id THEN
        RAISE EXCEPTION 'D4A_IEAN_REQUEST_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_participant.status <> 'ACTIVE' THEN
        RAISE EXCEPTION 'D4A_EXTERNAL_PARTICIPANT_NOT_ACTIVE' USING ERRCODE='42501';
    END IF;
    IF v_request.expires_at <= v_now THEN
        IF v_request.status NOT IN ('CANCELLED','REVOKED','EXPIRED','REGISTERED','DECLINED','FAILED') THEN
            v_request.status := 'EXPIRED';
            v_request.updated_at := v_now;
            v_request.revision := v_request.revision + 1;
            UPDATE public.iean_evidence_requests
               SET status='EXPIRED', updated_at=v_now, revision=revision+1
             WHERE id=v_request.id;
        END IF;
        RETURN QUERY SELECT 'REQUEST_EXPIRED'::text, v_request.expires_at, 'NOT_DISPATCHED'::text;
        RETURN;
    END IF;
    IF v_request.status NOT IN ('AUTHORIZED','ISSUED') THEN
        RAISE EXCEPTION 'D4A_REQUEST_STATE_NOT_ISSUABLE: %', v_request.status USING ERRCODE='55000';
    END IF;
    IF p_expires_at <= v_now OR p_expires_at > v_request.expires_at THEN
        RAISE EXCEPTION 'D4A_INVITATION_EXPIRY_INVALID' USING ERRCODE='22023';
    END IF;

    IF coalesce(nullif(btrim(v_participant.email),''),'') = '' THEN
        IF p_recipient_email_sha256 IS NOT NULL OR p_recipient_email_ciphertext IS NOT NULL OR p_invitation_token_ciphertext IS NOT NULL THEN
            RAISE EXCEPTION 'D4A_MANUAL_DELIVERY_ENVELOPE_MUST_BE_EMPTY' USING ERRCODE='22023';
        END IF;
        v_delivery_state := 'MANUAL_DELIVERY_REQUIRED';
    ELSE
        IF p_recipient_email_sha256 IS NULL OR p_recipient_email_sha256 !~ '^[0-9a-f]{64}$'
           OR p_recipient_email_ciphertext IS NULL OR length(p_recipient_email_ciphertext) NOT BETWEEN 64 AND 4096
           OR p_invitation_token_ciphertext IS NULL OR length(p_invitation_token_ciphertext) NOT BETWEEN 64 AND 4096
           OR encode(pg_catalog.sha256(convert_to(lower(btrim(v_participant.email)),'UTF8')),'hex') <> p_recipient_email_sha256 THEN
            RAISE EXCEPTION 'D4A_RECIPIENT_ENVELOPE_MISMATCH' USING ERRCODE='22023';
        END IF;
        v_delivery_state := 'QUEUED';
    END IF;

    FOR v_prior IN
        SELECT i.* FROM public.iean_invitations i
         WHERE i.request_id=p_request_id
           AND i.status IN ('ISSUED','ACCEPTED')
         ORDER BY i.invitation_id ASC
         FOR UPDATE
    LOOP
        UPDATE public.iean_invitations
           SET status='REVOKED', revoked_at=v_now
         WHERE id=v_prior.id AND status IN ('ISSUED','ACCEPTED');
        UPDATE public.iean_submission_sessions
           SET status='REVOKED', revoked_at=v_now
         WHERE invitation_id=v_prior.invitation_id AND status='ACTIVE';

        FOR v_grant IN
            SELECT g.grant_id, g.metadata_json
              FROM public.authorization_v2_grants g
             WHERE g.workspace_id=p_workspace_id AND g.status='active'
        LOOP
            v_metadata := '{}'::jsonb;
            IF v_grant.metadata_json IS NOT NULL THEN
                BEGIN
                    v_metadata := v_grant.metadata_json::jsonb;
                EXCEPTION WHEN others THEN
                    v_metadata := '{}'::jsonb;
                END;
            END IF;
            IF v_metadata->>'invitation_id' = v_prior.invitation_id THEN
                UPDATE public.authorization_v2_grants
                   SET status='revoked', revoked_at=v_now,
                       revoked_by_kind='internal_user', revoked_by_id=p_issued_by_user_id::text,
                       revocation_reason='Invitation superseded', updated_at=v_now
                 WHERE grant_id=v_grant.grant_id AND workspace_id=p_workspace_id AND status='active';
            END IF;
        END LOOP;
    END LOOP;

    INSERT INTO public.iean_invitations (
        invitation_id, request_id, participant_id, issued_by_user_id,
        token_hash, status, issued_at, expires_at
    ) VALUES (
        p_invitation_id, v_request.request_id, v_participant.participant_id,
        p_issued_by_user_id, p_token_hash, 'ISSUED', v_now, p_expires_at
    );

    UPDATE public.iean_evidence_requests
       SET status='ISSUED', issued_at=coalesce(issued_at,v_now),
           updated_at=v_now, revision=revision+1
     WHERE id=v_request.id;

    INSERT INTO public.authorization_v2_grants (
        grant_id, workspace_id, principal_kind, principal_id, capability,
        resource_kind, resource_id, scope_kind, claim_id, claim_version,
        evidence_class, request_id, submission_id, scope_resource_kind,
        scope_resource_id, issued_at, effective_at, expires_at, status,
        issued_by_kind, issued_by_id, reason, metadata_json, created_at, updated_at
    )
    SELECT
        'IEAN-GRANT-' || upper(replace(gen_random_uuid()::text,'-','')),
        p_workspace_id, 'external_participant', v_participant.participant_id,
        capability_name, 'iean_request', v_request.request_id, 'request',
        v_request.claim_id, v_request.claim_version, v_request.evidence_class,
        v_request.request_id, NULL, NULL, NULL, v_now, v_now, p_expires_at,
        'active', 'internal_user', p_issued_by_user_id::text,
        'Scoped IEAN invitation authorization',
        jsonb_build_object(
            'authorization_surface','IEAN',
            'invitation_id',p_invitation_id,
            'request_id',v_request.request_id,
            'participant_id',v_participant.participant_id
        )::text,
        v_now, v_now
      FROM (VALUES ('iean.submission.create'),('iean.submission.read')) AS caps(capability_name);

    IF v_delivery_state='QUEUED' THEN
        INSERT INTO public.ttl_iean_invitation_delivery_outbox_v2 (
            workspace_id, request_id, invitation_id, participant_id,
            recipient_email_sha256, recipient_email_ciphertext,
            invitation_token_ciphertext, delivery_status, next_attempt_at,
            created_at, updated_at
        ) VALUES (
            p_workspace_id, v_request.request_id, p_invitation_id, v_participant.participant_id,
            p_recipient_email_sha256, p_recipient_email_ciphertext,
            p_invitation_token_ciphertext, 'PENDING', v_now, v_now, v_now
        );
    END IF;

    RETURN QUERY SELECT 'ISSUED'::text, p_expires_at, v_delivery_state;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_iean_claim_next_invitation_delivery_v2(
    p_worker_id text,
    p_lease_seconds integer
) RETURNS TABLE (
    dispatch_id uuid,
    workspace_id integer,
    request_id varchar,
    invitation_id varchar,
    attempt_id uuid,
    lease_token uuid,
    recipient_email_sha256 varchar,
    recipient_email_ciphertext text,
    invitation_token_ciphertext text,
    expires_at timestamp with time zone
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_row public.ttl_iean_invitation_delivery_outbox_v2%ROWTYPE;
    v_attempt_id uuid;
    v_lease_token uuid;
    v_attempt_number smallint;
    v_now timestamptz := clock_timestamp();
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker' THEN
        RAISE EXCEPTION 'D4A_DISPATCHER_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_worker_id IS NULL OR p_worker_id !~ '^[A-Za-z0-9._:-]{1,120}$'
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 600 THEN
        RAISE EXCEPTION 'D4A_DISPATCH_CLAIM_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    -- Fail closed on any request/participant/invitation that is no longer
    -- eligible. Update/lock the outbox first, then its attempt rows; the same
    -- lock order is used by completion and lifecycle triggers.
    WITH cancelled AS (
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2 d
           SET delivery_status='FAILED_FINAL',
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               last_error_type='invitation_source_not_eligible',
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               updated_at=v_now
          FROM public.iean_invitations i
          JOIN public.iean_evidence_requests r
            ON r.request_id=i.request_id
          JOIN public.external_participants p
            ON p.workspace_id=r.workspace_id AND p.participant_id=i.participant_id
         WHERE i.invitation_id=d.invitation_id AND i.request_id=d.request_id
           AND i.participant_id=d.participant_id
           AND r.request_id=d.request_id AND r.workspace_id=d.workspace_id
           AND p.workspace_id=d.workspace_id AND p.participant_id=d.participant_id
           AND (i.status<>'ISSUED' OR r.status<>'ISSUED' OR upper(p.status)<>'ACTIVE'
                OR i.expires_at<=v_now OR r.expires_at<=v_now)
           AND d.delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')
         RETURNING d.workspace_id, d.dispatch_id, d.attempts
    )
    UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
       SET attempt_status='ABANDONED', completed_at=v_now,
           error_type='invitation_source_not_eligible'
      FROM cancelled c
     WHERE a.workspace_id=c.workspace_id AND a.dispatch_id=c.dispatch_id
       AND a.attempt_number=c.attempts AND a.attempt_status='STARTED';

    -- The same audit handling applies if the last permitted lease expires.
    WITH exhausted AS (
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2 d
           SET delivery_status='FAILED_FINAL',
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL,
               last_error_type='max_attempts_exhausted', updated_at=v_now
         WHERE d.attempts>=d.max_attempts
           AND (
                d.delivery_status IN ('PENDING','RETRY_SCHEDULED')
                OR (d.delivery_status='PROCESSING' AND d.lease_expires_at<=v_now)
           )
         RETURNING d.workspace_id, d.dispatch_id, d.attempts
    )
    UPDATE public.ttl_iean_invitation_delivery_attempts_v2 a
       SET attempt_status='ABANDONED', completed_at=v_now,
           error_type='max_attempts_exhausted'
      FROM exhausted e
     WHERE a.workspace_id=e.workspace_id AND a.dispatch_id=e.dispatch_id
       AND a.attempt_number=e.attempts AND a.attempt_status='STARTED';

    SELECT d.* INTO v_row
      FROM public.ttl_iean_invitation_delivery_outbox_v2 d
      JOIN public.iean_invitations i ON i.invitation_id=d.invitation_id
     JOIN public.iean_evidence_requests r
       ON r.request_id=d.request_id AND r.workspace_id=d.workspace_id
     JOIN public.external_participants p
       ON p.workspace_id=d.workspace_id AND p.participant_id=d.participant_id
     WHERE d.attempts<d.max_attempts
       AND i.status='ISSUED' AND r.status='ISSUED' AND upper(p.status)='ACTIVE'
       AND i.expires_at>v_now AND r.expires_at>v_now
       AND d.next_attempt_at<=v_now
       AND (
            d.delivery_status IN ('PENDING','RETRY_SCHEDULED')
            OR (d.delivery_status='PROCESSING' AND d.lease_expires_at<=v_now)
       )
     ORDER BY d.next_attempt_at, d.created_at, d.dispatch_id
     LIMIT 1
     FOR UPDATE OF d SKIP LOCKED;
    IF NOT FOUND THEN
        RETURN;
    END IF;

    IF v_row.delivery_status='PROCESSING' THEN
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='ABANDONED', completed_at=v_now,
               error_type='worker_lease_expired'
         WHERE workspace_id=v_row.workspace_id AND dispatch_id=v_row.dispatch_id
           AND attempt_number=v_row.attempts AND attempt_status='STARTED';
    END IF;

    v_attempt_number := v_row.attempts + 1;
    v_attempt_id := gen_random_uuid();
    v_lease_token := gen_random_uuid();

    UPDATE public.ttl_iean_invitation_delivery_outbox_v2
       SET delivery_status='PROCESSING', attempts=v_attempt_number,
           lease_owner=p_worker_id, lease_token=v_lease_token,
           lease_expires_at=v_now + make_interval(secs=>p_lease_seconds),
           updated_at=v_now
     WHERE dispatch_id=v_row.dispatch_id;

    INSERT INTO public.ttl_iean_invitation_delivery_attempts_v2 (
        attempt_id, workspace_id, dispatch_id, attempt_number,
        lease_token, worker_id, provider, attempt_status, started_at
    ) VALUES (
        v_attempt_id, v_row.workspace_id, v_row.dispatch_id, v_attempt_number,
        v_lease_token, p_worker_id, 'RESEND', 'STARTED', v_now
    );

    RETURN QUERY SELECT v_row.dispatch_id, v_row.workspace_id, v_row.request_id,
        v_row.invitation_id, v_attempt_id, v_lease_token,
        v_row.recipient_email_sha256, v_row.recipient_email_ciphertext,
        v_row.invitation_token_ciphertext,
        (SELECT i.expires_at FROM public.iean_invitations i WHERE i.invitation_id=v_row.invitation_id);
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_iean_complete_invitation_delivery_v2(
    p_dispatch_id uuid,
    p_attempt_id uuid,
    p_lease_token uuid,
    p_result_code text,
    p_provider_message_id text,
    p_provider_status_code integer,
    p_error_type text
) RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_row public.ttl_iean_invitation_delivery_outbox_v2%ROWTYPE;
    v_attempt public.ttl_iean_invitation_delivery_attempts_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
    v_next_status text;
    v_delay_seconds integer;
BEGIN
    IF session_user <> 'ttl_notifications_dispatcher_worker' THEN
        RAISE EXCEPTION 'D4A_DISPATCHER_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_dispatch_id IS NULL OR p_attempt_id IS NULL OR p_lease_token IS NULL
       OR p_result_code NOT IN ('ACCEPTED_BY_PROVIDER','RETRYABLE_FAILURE','PERMANENT_FAILURE')
       OR (p_provider_message_id IS NOT NULL AND p_provider_message_id !~ '^[A-Za-z0-9._:-]{1,128}$')
       OR (p_provider_status_code IS NOT NULL AND p_provider_status_code NOT BETWEEN 100 AND 599)
       OR (p_error_type IS NOT NULL AND p_error_type !~ '^[a-z0-9_]{1,80}$') THEN
        RAISE EXCEPTION 'D4A_DISPATCH_COMPLETION_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT d.* INTO v_row
      FROM public.ttl_iean_invitation_delivery_outbox_v2 d
     WHERE d.dispatch_id=p_dispatch_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    IF v_row.delivery_status='ACCEPTED_BY_PROVIDER' THEN
        RETURN true;
    END IF;
    IF v_row.delivery_status<>'PROCESSING' OR v_row.lease_token IS DISTINCT FROM p_lease_token THEN
        RETURN false;
    END IF;

    SELECT a.* INTO v_attempt
      FROM public.ttl_iean_invitation_delivery_attempts_v2 a
     WHERE a.attempt_id=p_attempt_id AND a.workspace_id=v_row.workspace_id
       AND a.dispatch_id=v_row.dispatch_id AND a.lease_token=p_lease_token
       AND a.attempt_status='STARTED'
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN false;
    END IF;

    IF p_result_code='ACCEPTED_BY_PROVIDER' THEN
        v_next_status := 'ACCEPTED_BY_PROVIDER';
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2
           SET delivery_status=v_next_status, accepted_at=coalesce(accepted_at,v_now),
               provider_message_id=p_provider_message_id,
               provider_status_code=p_provider_status_code, last_error_type=NULL,
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=v_now
         WHERE dispatch_id=v_row.dispatch_id;
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='ACCEPTED_BY_PROVIDER', provider_message_id=p_provider_message_id,
               provider_status_code=p_provider_status_code, error_type=NULL, completed_at=v_now
         WHERE attempt_id=p_attempt_id;
    ELSIF p_result_code='PERMANENT_FAILURE' OR v_row.attempts>=v_row.max_attempts THEN
        v_next_status := 'FAILED_FINAL';
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2
           SET delivery_status=v_next_status, provider_status_code=p_provider_status_code,
               last_error_type=coalesce(p_error_type,'provider_permanent_failure'),
               recipient_email_sha256=NULL, recipient_email_ciphertext=NULL,
               invitation_token_ciphertext=NULL,
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=v_now
         WHERE dispatch_id=v_row.dispatch_id;
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='PERMANENT_FAILURE', provider_status_code=p_provider_status_code,
               error_type=coalesce(p_error_type,'provider_permanent_failure'), completed_at=v_now
         WHERE attempt_id=p_attempt_id;
    ELSE
        v_next_status := 'RETRY_SCHEDULED';
        v_delay_seconds := least(3600, (15 * power(2, greatest(0,v_row.attempts-1)))::integer);
        UPDATE public.ttl_iean_invitation_delivery_outbox_v2
           SET delivery_status=v_next_status, next_attempt_at=v_now + make_interval(secs=>v_delay_seconds),
               provider_status_code=p_provider_status_code,
               last_error_type=coalesce(p_error_type,'provider_transient_failure'),
               lease_owner=NULL, lease_token=NULL, lease_expires_at=NULL, updated_at=v_now
         WHERE dispatch_id=v_row.dispatch_id;
        UPDATE public.ttl_iean_invitation_delivery_attempts_v2
           SET attempt_status='RETRYABLE_FAILURE', provider_status_code=p_provider_status_code,
               error_type=coalesce(p_error_type,'provider_transient_failure'), completed_at=v_now
         WHERE attempt_id=p_attempt_id;
    END IF;
    RETURN true;
END;
$function$;

DROP FUNCTION public.ttl_iean_assert_external_request_reservation_v2(integer,character varying);
DROP FUNCTION public.ttl_iean_commit_external_request_usage_v2(integer,character varying,uuid,uuid,uuid,timestamp with time zone);
COMMIT;
