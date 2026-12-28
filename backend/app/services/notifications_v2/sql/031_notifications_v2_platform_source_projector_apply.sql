-- NOTIFICATIONS V2 / PLATFORM SOURCE PROJECTOR / 031 — ADDITIVE APPLY
-- Extends the existing durable source outbox, immutable recipient snapshots and
-- projector to support platform grants. Workspace membership resolution, leases,
-- fencing, retries, and projection remain in the same worker and tables.

BEGIN;
SET LOCAL lock_timeout='10s';
SET LOCAL statement_timeout='60s';
SET LOCAL search_path TO pg_catalog,public;

DO $platform_projector_guard$
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_APPLY_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles
     WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)
  ) THEN
    RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_PROJECTOR_OWNER_MUST_BYPASS_RLS';
  END IF;
END
$platform_projector_guard$;

LOCK TABLE public.ttl_notification_source_event_outbox_v2 IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.ttl_notification_source_event_recipients_v2 IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.ttl_feedback_events_v1 IN SHARE ROW EXCLUSIVE MODE;

ALTER TABLE public.ttl_notification_source_event_outbox_v2
  ADD COLUMN scope_kind varchar(16) NOT NULL DEFAULT 'WORKSPACE';
ALTER TABLE public.ttl_notification_source_event_outbox_v2
  ALTER COLUMN workspace_id DROP NOT NULL;

ALTER TABLE public.ttl_notification_source_event_recipients_v2
  ADD COLUMN scope_kind varchar(16) NOT NULL DEFAULT 'WORKSPACE',
  ADD COLUMN platform_access_grant_id uuid NULL,
  ADD COLUMN platform_grant_version integer NULL;
ALTER TABLE public.ttl_notification_source_event_recipients_v2
  ALTER COLUMN workspace_id DROP NOT NULL,
  ALTER COLUMN membership_id DROP NOT NULL,
  ALTER COLUMN membership_version DROP NOT NULL;

ALTER TABLE public.ttl_notification_source_event_outbox_v2
  DROP CONSTRAINT ck_ttl_notification_source_event_actor_v2,
  DROP CONSTRAINT ck_ttl_notification_source_event_domain_type_v2,
  DROP CONSTRAINT ck_ttl_notification_source_event_recipient_policy_pair_v2,
  DROP CONSTRAINT ck_ttl_notification_source_event_recipient_policy_v2,
  DROP CONSTRAINT ck_ttl_notification_source_event_visibility_v2;

ALTER TABLE public.ttl_notification_source_event_outbox_v2
  ADD CONSTRAINT ck_ttl_notification_source_event_scope_v2 CHECK (
    (scope_kind='WORKSPACE' AND workspace_id IS NOT NULL AND visibility_class='WORKSPACE_INTERNAL')
    OR
    (scope_kind='PLATFORM' AND workspace_id IS NULL AND visibility_class='PLATFORM_INTERNAL')
  ),
  ADD CONSTRAINT ck_ttl_notification_source_event_actor_v2 CHECK (
    (source_domain='feedback_centre' AND source_event_type='FEEDBACK_SUBMITTED'
      AND actor_kind='SERVICE' AND actor_id='feedback_centre_notification_publisher')
    OR
    (source_domain='market_environment' AND actor_kind='SERVICE' AND actor_id='market_environment_worker')
    OR
    (source_domain='administration' AND source_event_type='EVIDENCE_REQUEST_SUBMISSION_RECEIVED'
      AND actor_kind='SERVICE' AND actor_id='administration_iean_submission_service')
    OR
    (source_domain='administration'
      AND source_event_type IN ('EVIDENCE_SUBMISSION_REVIEWED','WORKSPACE_INVITATION_ACCEPTED',
        'WORKSPACE_MEMBER_LIFECYCLE_CHANGED','WORKSPACE_ACCESS_PROFILE_ASSIGNED','ELEVATED_PERMISSION_DECISION_RECORDED')
      AND actor_kind='INTERNAL_USER' AND actor_id ~ '^[1-9][0-9]{0,9}$')
  ),
  ADD CONSTRAINT ck_ttl_notification_source_event_domain_type_v2 CHECK (
    (scope_kind='PLATFORM' AND source_domain='feedback_centre' AND source_event_type='FEEDBACK_SUBMITTED')
    OR
    (scope_kind='WORKSPACE' AND source_domain='market_environment'
      AND source_event_type IN ('MARKET_ENVIRONMENT_ACQUISITION_COMPLETED','MARKET_ENVIRONMENT_ACQUISITION_FAILED'))
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration'
      AND source_event_type IN ('EVIDENCE_REQUEST_SUBMISSION_RECEIVED','EVIDENCE_SUBMISSION_REVIEWED',
        'WORKSPACE_INVITATION_ACCEPTED','WORKSPACE_MEMBER_LIFECYCLE_CHANGED',
        'WORKSPACE_ACCESS_PROFILE_ASSIGNED','ELEVATED_PERMISSION_DECISION_RECORDED'))
  ),
  ADD CONSTRAINT ck_ttl_notification_source_event_recipient_policy_pair_v2 CHECK (
    (scope_kind='PLATFORM' AND source_domain='feedback_centre'
      AND source_event_type='FEEDBACK_SUBMITTED'
      AND recipient_policy_key='active_feedback_triage_grants')
    OR
    (scope_kind='WORKSPACE' AND source_domain='market_environment'
      AND source_event_type IN ('MARKET_ENVIRONMENT_ACQUISITION_COMPLETED','MARKET_ENVIRONMENT_ACQUISITION_FAILED')
      AND recipient_policy_key='original_requester')
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration' AND source_event_type='EVIDENCE_REQUEST_SUBMISSION_RECEIVED'
      AND recipient_policy_key='request_owner_or_assigned_reviewer')
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration' AND source_event_type='EVIDENCE_SUBMISSION_REVIEWED'
      AND recipient_policy_key='request_owner_or_designated_internal_owner')
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration' AND source_event_type='WORKSPACE_INVITATION_ACCEPTED'
      AND recipient_policy_key='original_inviter_or_active_admin')
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration' AND source_event_type='WORKSPACE_MEMBER_LIFECYCLE_CHANGED'
      AND recipient_policy_key='active_workspace_admin_or_affected_member')
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration' AND source_event_type='WORKSPACE_ACCESS_PROFILE_ASSIGNED'
      AND recipient_policy_key='affected_member')
    OR
    (scope_kind='WORKSPACE' AND source_domain='administration' AND source_event_type='ELEVATED_PERMISSION_DECISION_RECORDED'
      AND recipient_policy_key='original_requester')
  ),
  ADD CONSTRAINT ck_ttl_notification_source_event_recipient_policy_v2 CHECK (
    recipient_policy_key IN ('request_owner_or_assigned_reviewer','request_owner_or_designated_internal_owner',
      'original_inviter_or_active_admin','active_workspace_admin_or_affected_member','affected_member',
      'original_requester','active_feedback_triage_grants')
  );

ALTER TABLE public.ttl_notification_source_event_recipients_v2
  DROP CONSTRAINT ck_ttl_notification_source_recipient_user_v2,
  DROP CONSTRAINT ck_ttl_notification_source_recipient_policy_v2,
  ADD CONSTRAINT ck_ttl_notification_source_recipient_scope_v2 CHECK (
    (scope_kind='WORKSPACE' AND workspace_id IS NOT NULL
      AND membership_id IS NOT NULL AND membership_id>0
      AND membership_version IS NOT NULL AND membership_version>0
      AND platform_access_grant_id IS NULL AND platform_grant_version IS NULL
      AND resolver_policy_key IN ('request_owner','assigned_reviewer','designated_internal_owner',
        'designated_active_member_admin','original_inviter','affected_member','original_requester'))
    OR
    (scope_kind='PLATFORM' AND workspace_id IS NULL
      AND membership_id IS NULL AND membership_version IS NULL
      AND platform_access_grant_id IS NOT NULL AND platform_grant_version IS NOT NULL AND platform_grant_version>0
      AND resolver_policy_key='active_feedback_triage_grant'
      AND resolver_version='feedback_platform_grants_v1'
      AND resolution_method='active_feedback_triage_grant'
      AND access_assignment_id IS NULL AND access_scope_assignment_id IS NULL
      AND domain_access_grant_id IS NULL AND elevated_permission_grant_id IS NULL)
  ),
  ADD CONSTRAINT ck_ttl_notification_source_recipient_user_v2 CHECK (recipient_user_id>0),
  ADD CONSTRAINT ck_ttl_notification_source_recipient_policy_v2 CHECK (
    resolver_policy_key IN ('request_owner','assigned_reviewer','designated_internal_owner',
      'designated_active_member_admin','original_inviter','affected_member','original_requester',
      'active_feedback_triage_grant')
  );

ALTER TABLE public.ttl_notification_source_event_recipients_v2
  ADD CONSTRAINT fk_ttl_notification_source_recipient_event_global_v2
    FOREIGN KEY (source_outbox_event_id)
    REFERENCES public.ttl_notification_source_event_outbox_v2(source_outbox_event_id)
    ON DELETE RESTRICT,
  ADD CONSTRAINT fk_ttl_notification_source_recipient_user_v2
    FOREIGN KEY (recipient_user_id) REFERENCES public.users(id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_ttl_notification_source_recipient_platform_grant_v2
    FOREIGN KEY (platform_access_grant_id)
    REFERENCES public.ttl_feedback_platform_access_grants_v1(grant_id) ON DELETE RESTRICT;

CREATE UNIQUE INDEX uq_ttl_notification_source_event_platform_idempotency_v2
  ON public.ttl_notification_source_event_outbox_v2(source_domain,source_event_id)
  WHERE scope_kind='PLATFORM';
CREATE UNIQUE INDEX uq_ttl_notification_source_event_platform_key_v2
  ON public.ttl_notification_source_event_outbox_v2(source_domain,idempotency_key)
  WHERE scope_kind='PLATFORM';
CREATE UNIQUE INDEX uq_ttl_notification_source_recipient_platform_user_v2
  ON public.ttl_notification_source_event_recipients_v2(source_outbox_event_id,recipient_user_id)
  WHERE scope_kind='PLATFORM';

-- Scope-aware snapshot sealing triggers: the workspace branch retains its exact
-- membership binding and platform rows use immutable grant UUID + row_version.
CREATE OR REPLACE FUNCTION public.ttl_notifications_source_event_envelope_guard_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    IF TG_OP='DELETE' THEN RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_IMMUTABLE'; END IF;
    IF ROW(NEW.source_outbox_event_id,NEW.scope_kind,NEW.workspace_id,NEW.source_domain,NEW.source_event_id,NEW.idempotency_key,
           NEW.schema_version,NEW.source_event_type,NEW.source_entity_type,NEW.source_entity_id,NEW.occurred_at,
           NEW.actor_kind,NEW.actor_id,NEW.severity,NEW.visibility_class,NEW.correlation_id,NEW.causation_id,
           NEW.safe_context_json,NEW.payload_sha256,NEW.recipient_policy_key,NEW.resolver_version,
           NEW.recipient_snapshot_sha256,NEW.recipient_snapshot_count,NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.source_outbox_event_id,OLD.scope_kind,OLD.workspace_id,OLD.source_domain,OLD.source_event_id,OLD.idempotency_key,
           OLD.schema_version,OLD.source_event_type,OLD.source_entity_type,OLD.source_entity_id,OLD.occurred_at,
           OLD.actor_kind,OLD.actor_id,OLD.severity,OLD.visibility_class,OLD.correlation_id,OLD.causation_id,
           OLD.safe_context_json,OLD.payload_sha256,OLD.recipient_policy_key,OLD.resolver_version,
           OLD.recipient_snapshot_sha256,OLD.recipient_snapshot_count,OLD.created_at) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_ENVELOPE_IMMUTABLE';
    END IF;

    -- A real recipient INSERT may advance the snapshot counter by exactly one.
    -- It cannot be combined with sealing, projection state, or any other mutation.
    IF NEW.recipient_snapshot_inserted_count IS DISTINCT FROM OLD.recipient_snapshot_inserted_count THEN
        IF OLD.recipient_snapshot_sealed_at IS NOT NULL OR NEW.recipient_snapshot_sealed_at IS NOT NULL
           OR OLD.projection_status<>'PENDING' OR NEW.projection_status<>'PENDING'
           OR NEW.recipient_snapshot_inserted_count<>OLD.recipient_snapshot_inserted_count+1
           OR ROW(NEW.projection_status,NEW.recipient_snapshot_sealed_at,NEW.attempt_count,NEW.max_attempts,
                  NEW.next_attempt_at,NEW.lease_owner,NEW.lease_token,NEW.lease_expires_at,NEW.fencing_token,
                  NEW.last_attempt_at,NEW.last_failure_code,NEW.projected_recipient_count,
                  NEW.suppressed_recipient_count,NEW.processed_recipient_count,
                  NEW.last_projected_recipient_user_id,NEW.projected_at,NEW.terminal_at,NEW.updated_at)
              IS DISTINCT FROM
              ROW(OLD.projection_status,OLD.recipient_snapshot_sealed_at,OLD.attempt_count,OLD.max_attempts,
                  OLD.next_attempt_at,OLD.lease_owner,OLD.lease_token,OLD.lease_expires_at,OLD.fencing_token,
                  OLD.last_attempt_at,OLD.last_failure_code,OLD.projected_recipient_count,
                  OLD.suppressed_recipient_count,OLD.processed_recipient_count,
                  OLD.last_projected_recipient_user_id,OLD.projected_at,OLD.terminal_at,OLD.updated_at) THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_SNAPSHOT_COUNTER_TRANSITION_INVALID';
        END IF;
    END IF;

    -- Recipient snapshot sealing is the sole permitted one-time source-side mutation.
    -- The inserted counter and all projection state must remain unchanged.
    IF NEW.recipient_snapshot_sealed_at IS DISTINCT FROM OLD.recipient_snapshot_sealed_at THEN
        IF OLD.recipient_snapshot_sealed_at IS NOT NULL OR NEW.recipient_snapshot_sealed_at IS NULL
           OR NEW.recipient_snapshot_inserted_count IS DISTINCT FROM OLD.recipient_snapshot_inserted_count
           OR ROW(NEW.projection_status,NEW.attempt_count,NEW.max_attempts,NEW.next_attempt_at,
                  NEW.lease_owner,NEW.lease_token,NEW.lease_expires_at,NEW.fencing_token,
                  NEW.last_attempt_at,NEW.last_failure_code,NEW.projected_recipient_count,
                  NEW.suppressed_recipient_count,NEW.processed_recipient_count,
                  NEW.last_projected_recipient_user_id,NEW.projected_at,NEW.terminal_at,NEW.updated_at)
              IS DISTINCT FROM
              ROW(OLD.projection_status,OLD.attempt_count,OLD.max_attempts,OLD.next_attempt_at,
                  OLD.lease_owner,OLD.lease_token,OLD.lease_expires_at,OLD.fencing_token,
                  OLD.last_attempt_at,OLD.last_failure_code,OLD.projected_recipient_count,
                  OLD.suppressed_recipient_count,OLD.processed_recipient_count,
                  OLD.last_projected_recipient_user_id,OLD.projected_at,OLD.terminal_at,OLD.updated_at) THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_SNAPSHOT_SEAL_TRANSITION_INVALID';
        END IF;
    END IF;
    RETURN NEW;
END;
$function$

CREATE OR REPLACE FUNCTION public.ttl_notifications_source_recipient_binding_guard_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_expected_count integer;
    v_inserted_count integer;
    v_scope_kind varchar(16);
    v_sealed_at timestamptz;
    v_projection_status varchar(24);
    v_event_resolver_version varchar(64);
BEGIN
    IF TG_OP='UPDATE' OR TG_OP='DELETE' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_SNAPSHOT_IMMUTABLE';
    END IF;
    IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_OPERATION_INVALID';
    END IF;

    -- Lock the parent before FK/assignment checks. This serializes all snapshot writes per event.
    -- Counting all prior recipient rows on every insert would be O(n^2); the separate AFTER INSERT
    -- trigger advances a transactional counter only for rows that actually survive ON CONFLICT.
    SELECT e.recipient_snapshot_count,e.recipient_snapshot_inserted_count,
           e.recipient_snapshot_sealed_at,e.projection_status,e.resolver_version,e.scope_kind
      INTO v_expected_count,v_inserted_count,v_sealed_at,v_projection_status,v_event_resolver_version,v_scope_kind
      FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.scope_kind=NEW.scope_kind
       AND e.workspace_id IS NOT DISTINCT FROM NEW.workspace_id
       AND e.source_outbox_event_id=NEW.source_outbox_event_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_EVENT_BINDING_INVALID' USING ERRCODE='23503';
    END IF;
    IF v_sealed_at IS NOT NULL OR v_projection_status<>'PENDING' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_SNAPSHOT_ALREADY_SEALED' USING ERRCODE='55000';
    END IF;
    IF v_inserted_count>=v_expected_count THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_SNAPSHOT_COUNT_EXCEEDED' USING ERRCODE='22023';
    END IF;
    IF NEW.resolver_version IS DISTINCT FROM v_event_resolver_version THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_RESOLVER_VERSION_MISMATCH' USING ERRCODE='23514';
    END IF;

    IF v_scope_kind='PLATFORM' THEN
        IF NEW.workspace_id IS NOT NULL
           OR NEW.membership_id IS NOT NULL
           OR NEW.membership_version IS NOT NULL
           OR NEW.platform_access_grant_id IS NULL
           OR NEW.platform_grant_version IS NULL
           OR NEW.platform_grant_version<=0
           OR NEW.resolver_policy_key IS DISTINCT FROM 'active_feedback_triage_grant'
           OR NEW.resolver_version IS DISTINCT FROM 'feedback_platform_grants_v1'
           OR NEW.resolution_method IS DISTINCT FROM 'active_feedback_triage_grant'
           OR NEW.access_assignment_id IS NOT NULL
           OR NEW.access_scope_assignment_id IS NOT NULL
           OR NEW.domain_access_grant_id IS NOT NULL
           OR NEW.elevated_permission_grant_id IS NOT NULL THEN
            RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_RECIPIENT_SNAPSHOT_INVALID' USING ERRCODE='23514';
        END IF;
        PERFORM 1
          FROM public.ttl_feedback_platform_access_grants_v1 g
          JOIN public.users u ON u.id=g.user_id
         WHERE g.grant_id=NEW.platform_access_grant_id
           AND g.user_id=NEW.recipient_user_id
           AND g.row_version=NEW.platform_grant_version
           AND g.capability_code='feedback.triage'
           AND g.grant_status='ACTIVE'
           AND g.effective_from<=transaction_timestamp()
           AND (g.expires_at IS NULL OR g.expires_at>transaction_timestamp())
           AND g.revoked_at IS NULL
           AND u.email_verified IS TRUE
         FOR SHARE OF g,u;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_RECIPIENT_GRANT_BINDING_INVALID' USING ERRCODE='23503';
        END IF;
        RETURN NEW;
    END IF;

    IF v_scope_kind IS DISTINCT FROM 'WORKSPACE'
       OR NEW.workspace_id IS NULL
       OR NEW.platform_access_grant_id IS NOT NULL
       OR NEW.platform_grant_version IS NOT NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_SCOPE_BINDING_INVALID' USING ERRCODE='23514';
    END IF;

    PERFORM 1 FROM public.workspace_memberships m
     WHERE m.id=NEW.membership_id AND m.workspace_id=NEW.workspace_id
       AND m.user_id=NEW.recipient_user_id AND m.membership_version=NEW.membership_version
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_MEMBERSHIP_BINDING_INVALID' USING ERRCODE='23503';
    END IF;

    IF (NEW.access_assignment_id IS NULL AND NEW.access_scope_assignment_id IS NULL
        AND NEW.domain_access_grant_id IS NULL AND NEW.elevated_permission_grant_id IS NULL) THEN
        RETURN NEW;
    END IF;
    IF NEW.access_assignment_id IS NULL OR NEW.access_scope_assignment_id IS NULL
       OR NEW.domain_access_grant_id IS NULL OR NEW.elevated_permission_grant_id IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_AUTHORIZATION_BINDING_INCOMPLETE' USING ERRCODE='23514';
    END IF;

    PERFORM 1 FROM public.workspace_member_access_assignments a
     WHERE a.id=NEW.access_assignment_id AND a.workspace_id=NEW.workspace_id
       AND a.membership_id=NEW.membership_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_ASSIGNMENT_BINDING_INVALID' USING ERRCODE='23503';
    END IF;

    PERFORM 1 FROM public.workspace_access_scope_assignments s
     WHERE s.id=NEW.access_scope_assignment_id AND s.workspace_id=NEW.workspace_id
       AND s.assignment_id=NEW.access_assignment_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_SCOPE_BINDING_INVALID' USING ERRCODE='23503';
    END IF;

    PERFORM 1 FROM public.workspace_domain_access_grants g
     WHERE g.id=NEW.domain_access_grant_id AND g.workspace_id=NEW.workspace_id
       AND g.assignment_id=NEW.access_assignment_id
       AND g.scope_assignment_id=NEW.access_scope_assignment_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_DOMAIN_GRANT_BINDING_INVALID' USING ERRCODE='23503';
    END IF;

    PERFORM 1 FROM public.workspace_elevated_permission_grants eg
     WHERE eg.id=NEW.elevated_permission_grant_id AND eg.workspace_id=NEW.workspace_id
       AND eg.assignment_id=NEW.access_assignment_id
       AND eg.scope_assignment_id=NEW.access_scope_assignment_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_ELEVATED_GRANT_BINDING_INVALID' USING ERRCODE='23503';
    END IF;
    RETURN NEW;
END;
$function$

CREATE OR REPLACE FUNCTION public.ttl_notifications_source_recipient_progress_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE v_new_count integer;
BEGIN
    UPDATE public.ttl_notification_source_event_outbox_v2 e
       SET recipient_snapshot_inserted_count=e.recipient_snapshot_inserted_count+1
     WHERE e.scope_kind=NEW.scope_kind
       AND e.workspace_id IS NOT DISTINCT FROM NEW.workspace_id
       AND e.source_outbox_event_id=NEW.source_outbox_event_id
       AND e.recipient_snapshot_sealed_at IS NULL
       AND e.projection_status='PENDING'
       AND e.recipient_snapshot_inserted_count<e.recipient_snapshot_count
     RETURNING e.recipient_snapshot_inserted_count INTO v_new_count;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_SNAPSHOT_COUNT_EXCEEDED' USING ERRCODE='22023';
    END IF;
    RETURN NULL;
END;
$function$


CREATE OR REPLACE FUNCTION public.ttl_notifications_platform_grant_is_current_v2(
  p_grant_id uuid,p_recipient_user_id integer,p_row_version integer
) RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
  SELECT session_user IN ('ttl_notifications_source_projector_worker','neondb_owner')
     AND p_grant_id IS NOT NULL
     AND p_recipient_user_id>0
     AND p_row_version>0
     AND EXISTS (
       SELECT 1
         FROM public.ttl_feedback_platform_access_grants_v1 g
         JOIN public.users u ON u.id=g.user_id
        WHERE g.grant_id=p_grant_id
          AND g.user_id=p_recipient_user_id
          AND g.row_version=p_row_version
          AND g.capability_code='feedback.triage'
          AND g.grant_status='ACTIVE'
          AND g.effective_from<=transaction_timestamp()
          AND (g.expires_at IS NULL OR g.expires_at>transaction_timestamp())
          AND g.revoked_at IS NULL
          AND u.email_verified IS TRUE
          AND NULLIF(current_setting('ttl.user_id',true),'')::integer=p_recipient_user_id
     )
$function$;
ALTER FUNCTION public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_platform_grant_is_current_v2(uuid,integer,integer)
  TO ttl_notifications_source_projector;

-- SECURITY DEFINER append snapshots only currently active, unrevoked, verified
-- feedback.triage grants; it never includes customer-entered content or workspace ID.
CREATE OR REPLACE FUNCTION public.ttl_notifications_feedback_append_submission_v2(
    p_feedback_id uuid,
    p_event_id uuid,
    p_occurred_at timestamptz
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '15s'
AS $function$
DECLARE
    v_item record;
    v_event record;
    v_grant record;
    v_source_event_id varchar(128);
    v_outbox_id uuid;
    v_existing public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_existing_hash varchar(64);
    v_existing_snapshot_hash varchar(64);
    v_resolved_at timestamptz := pg_catalog.clock_timestamp();
    v_resolved_at_text text;
    v_occurred_at_text text;
    v_recipient_material jsonb;
    v_snapshot_material jsonb := '[]'::jsonb;
    v_recipient_rows jsonb := '[]'::jsonb;
    v_recipient_hash varchar(64);
    v_snapshot_hash varchar(64);
    v_envelope jsonb;
    v_payload_hash varchar(64);
    v_recipient_count integer := 0;
BEGIN
    IF current_user<>'neondb_owner' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_APPEND_OWNER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_feedback_id IS NULL OR p_event_id IS NULL OR p_occurred_at IS NULL THEN
        RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_APPEND_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT i.feedback_id,i.workspace_id,i.submitter_user_id,i.public_reference,
           i.feedback_type_code,i.workflow_status
      INTO v_item
      FROM public.ttl_feedback_items_v1 i
     WHERE i.feedback_id=p_feedback_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_FEEDBACK_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    SELECT e.event_id,e.feedback_id,e.workspace_id,e.event_code,e.actor_user_id,
           e.actor_kind,e.visibility_class,e.occurred_at
      INTO v_event
      FROM public.ttl_feedback_events_v1 e
     WHERE e.event_id=p_event_id
       AND e.feedback_id=p_feedback_id
       AND e.workspace_id=v_item.workspace_id
       AND e.event_code='SUBMITTED'
       AND e.actor_kind='CUSTOMER'
       AND e.actor_user_id=v_item.submitter_user_id
       AND e.visibility_class='CUSTOMER_VISIBLE'
       AND e.occurred_at=p_occurred_at
     FOR SHARE;
    IF NOT FOUND OR v_item.workflow_status<>'RECEIVED' THEN
        RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_CANONICAL_SUBMISSION_EVENT_INVALID' USING ERRCODE='23514';
    END IF;

    v_source_event_id := 'feedback-submitted:' || p_event_id::text;

    -- Idempotent replay returns the original sealed recipient snapshot. It must
    -- not re-resolve the current grant set, which may have changed since submit.
    SELECT * INTO v_existing
      FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.scope_kind='PLATFORM'
       AND e.workspace_id IS NULL
       AND e.source_domain='feedback_centre'
       AND e.source_event_id=v_source_event_id
     FOR UPDATE;
    IF v_existing.source_outbox_event_id IS NOT NULL THEN
        IF v_existing.idempotency_key IS DISTINCT FROM v_source_event_id
           OR v_existing.schema_version IS DISTINCT FROM 1
           OR v_existing.source_event_type IS DISTINCT FROM 'FEEDBACK_SUBMITTED'
           OR v_existing.source_entity_type IS DISTINCT FROM 'feedback_item'
           OR v_existing.source_entity_id IS DISTINCT FROM p_feedback_id::text
           OR v_existing.occurred_at IS DISTINCT FROM p_occurred_at
           OR v_existing.actor_kind IS DISTINCT FROM 'SERVICE'
           OR v_existing.actor_id IS DISTINCT FROM 'feedback_centre_notification_publisher'
           OR v_existing.severity IS DISTINCT FROM 'INFO'
           OR v_existing.visibility_class IS DISTINCT FROM 'PLATFORM_INTERNAL'
           OR v_existing.correlation_id IS DISTINCT FROM p_feedback_id::text
           OR v_existing.causation_id IS DISTINCT FROM p_event_id::text
           OR v_existing.safe_context_json IS DISTINCT FROM '{}'::jsonb
           OR v_existing.recipient_policy_key IS DISTINCT FROM 'active_feedback_triage_grants'
           OR v_existing.resolver_version IS DISTINCT FROM 'feedback_platform_grants_v1'
           OR v_existing.recipient_snapshot_sealed_at IS NULL
           OR v_existing.recipient_snapshot_inserted_count IS DISTINCT FROM v_existing.recipient_snapshot_count
           OR v_existing.payload_sha256 !~ '^[0-9a-f]{64}
    v_occurred_at_text := pg_catalog.to_char(p_occurred_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

    -- security/privacy submissions enter the durable projector with an empty
    -- recipient snapshot. They are terminally SUPPRESSED and never enter triage.
    IF v_item.feedback_type_code IS DISTINCT FROM 'security_privacy' THEN
        FOR v_grant IN
            SELECT g.grant_id,g.user_id,g.row_version
              FROM public.ttl_feedback_platform_access_grants_v1 g
              JOIN public.users u ON u.id=g.user_id
             WHERE g.capability_code='feedback.triage'
               AND g.grant_status='ACTIVE'
               AND g.effective_from<=v_resolved_at
               AND (g.expires_at IS NULL OR g.expires_at>v_resolved_at)
               AND g.revoked_at IS NULL
               AND u.email_verified IS TRUE
             ORDER BY g.user_id,g.grant_id
             FOR SHARE OF g,u
        LOOP
            v_recipient_material := pg_catalog.jsonb_build_object(
                'scope_kind','PLATFORM',
                'source_event_id',v_source_event_id,
                'recipient_user_id',v_grant.user_id,
                'platform_access_grant_id',v_grant.grant_id,
                'platform_grant_version',v_grant.row_version,
                'resolver_policy_key','active_feedback_triage_grant',
                'resolver_version','feedback_platform_grants_v1',
                'resolution_method','active_feedback_triage_grant',
                'resolved_at_utc',v_resolved_at_text,
                'snapshot_hash_version','postgresql_jsonb_text_sha256_v1'
            );
            v_recipient_hash := pg_catalog.encode(
                pg_catalog.sha256(pg_catalog.convert_to(v_recipient_material::text,'UTF8')),'hex'
            );
            v_snapshot_material := v_snapshot_material || pg_catalog.jsonb_build_array(v_recipient_material);
            v_recipient_rows := v_recipient_rows || pg_catalog.jsonb_build_array(
                pg_catalog.jsonb_build_object(
                    'recipient_user_id',v_grant.user_id,
                    'platform_access_grant_id',v_grant.grant_id,
                    'platform_grant_version',v_grant.row_version,
                    'resolver_policy_key','active_feedback_triage_grant',
                    'resolver_version','feedback_platform_grants_v1',
                    'resolution_method','active_feedback_triage_grant',
                    'snapshot_sha256',v_recipient_hash
                )
            );
            v_recipient_count:=v_recipient_count+1;
        END LOOP;
    END IF;

    v_snapshot_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_snapshot_material::text,'UTF8')),'hex'
    );
    v_envelope := pg_catalog.jsonb_build_object(
        'scope_kind','PLATFORM',
        'workspace_id',NULL,
        'source_domain','feedback_centre',
        'source_event_id',v_source_event_id,
        'idempotency_key',v_source_event_id,
        'schema_version',1,
        'source_event_type','FEEDBACK_SUBMITTED',
        'source_entity_type','feedback_item',
        'source_entity_id',p_feedback_id::text,
        'occurred_at_utc',v_occurred_at_text,
        'actor_kind','SERVICE',
        'actor_id','feedback_centre_notification_publisher',
        'severity','INFO',
        'visibility_class','PLATFORM_INTERNAL',
        'correlation_id',p_feedback_id::text,
        'causation_id',p_event_id::text,
        'safe_context_json','{}'::jsonb,
        'recipient_policy_key','active_feedback_triage_grants',
        'resolver_version','feedback_platform_grants_v1',
        'recipient_snapshot_sha256',v_snapshot_hash,
        'recipient_snapshot_count',v_recipient_count,
        'canonicalization_version','postgresql_jsonb_text_sha256_v1'
    );
    v_payload_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_envelope::text,'UTF8')),'hex'
    );

    INSERT INTO public.ttl_notification_source_event_outbox_v2 (
        scope_kind,workspace_id,source_domain,source_event_id,idempotency_key,
        schema_version,source_event_type,source_entity_type,source_entity_id,occurred_at,
        actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
        safe_context_json,payload_sha256,recipient_policy_key,resolver_version,
        recipient_snapshot_sha256,recipient_snapshot_count
    ) VALUES (
        'PLATFORM',NULL,'feedback_centre',v_source_event_id,v_source_event_id,
        1,'FEEDBACK_SUBMITTED','feedback_item',p_feedback_id::text,p_occurred_at,
        'SERVICE','feedback_centre_notification_publisher','INFO','PLATFORM_INTERNAL',
        p_feedback_id::text,p_event_id::text,'{}'::jsonb,v_payload_hash,
        'active_feedback_triage_grants','feedback_platform_grants_v1',
        v_snapshot_hash,v_recipient_count
    )
    ON CONFLICT (source_domain,source_event_id) WHERE scope_kind='PLATFORM' DO NOTHING
    RETURNING source_outbox_event_id INTO v_outbox_id;

    IF v_outbox_id IS NULL THEN
        SELECT e.source_outbox_event_id,e.payload_sha256,e.recipient_snapshot_sha256
          INTO v_outbox_id,v_existing_hash,v_existing_snapshot_hash
          FROM public.ttl_notification_source_event_outbox_v2 e
         WHERE e.scope_kind='PLATFORM'
           AND e.workspace_id IS NULL
           AND e.source_domain='feedback_centre'
           AND e.source_event_id=v_source_event_id
         FOR UPDATE;
        IF v_outbox_id IS NULL
           OR v_existing_hash IS DISTINCT FROM v_payload_hash
           OR v_existing_snapshot_hash IS DISTINCT FROM v_snapshot_hash THEN
            RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_SOURCE_EVENT_IDEMPOTENCY_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_outbox_id;
    END IF;

    INSERT INTO public.ttl_notification_source_event_recipients_v2 (
        scope_kind,workspace_id,source_outbox_event_id,recipient_user_id,
        membership_id,membership_version,resolver_policy_key,resolver_version,
        resolution_method,resolution_provenance_json,platform_access_grant_id,
        platform_grant_version,resolved_at,snapshot_sha256
    )
    SELECT
        'PLATFORM',NULL,v_outbox_id,r.recipient_user_id,
        NULL,NULL,r.resolver_policy_key,r.resolver_version,r.resolution_method,
        '{}'::jsonb,r.platform_access_grant_id,r.platform_grant_version,
        v_resolved_at,r.snapshot_sha256
      FROM pg_catalog.jsonb_to_recordset(v_recipient_rows) AS r(
          recipient_user_id integer,
          platform_access_grant_id uuid,
          platform_grant_version integer,
          resolver_policy_key varchar,
          resolver_version varchar,
          resolution_method varchar,
          snapshot_sha256 varchar
      );

    PERFORM public.ttl_notifications_source_event_seal_recipient_snapshot_v2(v_outbox_id);
    RETURN v_outbox_id;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_feedback_after_submission_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '15s'
AS $function$
BEGIN
    IF NEW.event_code='SUBMITTED'
       AND NEW.actor_kind='CUSTOMER'
       AND NEW.visibility_class='CUSTOMER_VISIBLE' THEN
        PERFORM public.ttl_notifications_feedback_append_submission_v2(
            NEW.feedback_id,NEW.event_id,NEW.occurred_at
        );
    END IF;
    RETURN NEW;
END;
$function$;


ALTER FUNCTION public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_source_projector_worker,ttl_notifications_dispatcher_worker;

ALTER FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  OWNER TO neondb_owner;
CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(p_source_outbox_event_id uuid, p_lease_token uuid, p_fencing_token bigint, p_batch_size integer DEFAULT 100)
 RETURNS TABLE(recipient_snapshots jsonb, recipient_batch_count integer, recipient_batch_last_user_id integer, recipient_snapshot_count integer, processed_recipient_count integer)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_event public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_batch jsonb;
    v_count integer;
    v_last_user_id integer;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_size IS NULL OR p_batch_size NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_SIZE_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_event FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.source_outbox_event_id=p_source_outbox_event_id
       AND e.projection_status='PROCESSING' AND e.lease_owner=session_user::text
       AND e.lease_token=p_lease_token AND e.fencing_token=p_fencing_token
       AND e.lease_expires_at>now() AND e.recipient_snapshot_sealed_at IS NOT NULL
     FOR SHARE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT '[]'::jsonb,0,NULL::integer,0,0;
        RETURN;
    END IF;

    SELECT COALESCE(jsonb_agg(jsonb_build_object(
               'recipient_snapshot_id',q.recipient_snapshot_id,
               'recipient_user_id',q.recipient_user_id,
               'platform_access_grant_id',q.platform_access_grant_id,
               'platform_grant_version',q.platform_grant_version,
               'membership_id',q.membership_id,
               'membership_version',q.membership_version,
               'resolver_policy_key',q.resolver_policy_key,
               'resolver_version',q.resolver_version,
               'resolution_method',q.resolution_method,
               'resolution_provenance_json',q.resolution_provenance_json,
               'access_assignment_id',q.access_assignment_id,
               'access_scope_assignment_id',q.access_scope_assignment_id,
               'domain_access_grant_id',q.domain_access_grant_id,
               'elevated_permission_grant_id',q.elevated_permission_grant_id,
               'resolved_at',q.resolved_at,
               'snapshot_sha256',q.snapshot_sha256
           ) ORDER BY q.recipient_user_id),'[]'::jsonb),
           count(*)::integer,max(q.recipient_user_id)
      INTO v_batch,v_count,v_last_user_id
      FROM (
          SELECT r.* FROM public.ttl_notification_source_event_recipients_v2 r
           WHERE r.scope_kind=v_event.scope_kind
             AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
             AND (v_event.last_projected_recipient_user_id IS NULL
                  OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
           ORDER BY r.recipient_user_id
           LIMIT p_batch_size
      ) q;
    RETURN QUERY SELECT v_batch,v_count,v_last_user_id,v_event.recipient_snapshot_count,v_event.processed_recipient_count;
END;
$function$

ALTER FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  OWNER TO neondb_owner;

CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_project_v2(p_source_outbox_event_id uuid, p_lease_token uuid, p_fencing_token bigint, p_authorized_recipient_user_ids integer[], p_batch_size integer, p_batch_last_recipient_user_id integer)
 RETURNS TABLE(result_code text, created_inbox_count integer, existing_inbox_count integer, suppressed_recipient_count integer, processed_recipient_count integer, remaining_recipient_count integer)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '20s'
AS $function$
DECLARE
    v_event public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_receipt_id uuid;
    v_existing_hash varchar(64);
    v_recipient public.ttl_notification_source_event_recipients_v2%ROWTYPE;
    v_membership_id integer;
    v_membership_version integer;
    v_membership_status text;
    v_platform_grant_id uuid;
    v_platform_grant_version integer;
    v_assignment_id bigint;
    v_scope_assignment_id bigint;
    v_domain_grant_id bigint;
    v_elevated_grant_id bigint;
    v_workspace_notifications boolean;
    v_workspace_in_app boolean;
    v_user_in_app boolean;
    v_title text;
    v_summary text;
    v_rows integer;
    v_created integer:=0;
    v_existing integer:=0;
    v_suppressed integer:=0;
    v_authorized_count integer;
    v_page_count integer;
    v_page_last_user_id integer;
    v_processed_total integer;
    v_projected_total integer;
    v_suppressed_total integer;
    v_remaining integer;
    v_result text;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_size IS NULL OR p_batch_size NOT BETWEEN 1 AND 100
       OR p_authorized_recipient_user_ids IS NULL
       OR cardinality(p_authorized_recipient_user_ids)>p_batch_size THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_INPUT_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT count(DISTINCT u.user_id) INTO v_authorized_count
      FROM unnest(p_authorized_recipient_user_ids) AS u(user_id);
    IF cardinality(p_authorized_recipient_user_ids)<>v_authorized_count THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_AUTHORIZED_RECIPIENT_SET_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_event FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.source_outbox_event_id=p_source_outbox_event_id
       AND e.projection_status='PROCESSING' AND e.lease_owner=session_user::text
       AND e.lease_token=p_lease_token AND e.fencing_token=p_fencing_token
       AND e.lease_expires_at>now() AND e.recipient_snapshot_sealed_at IS NOT NULL
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'STALE_OR_EXPIRED_LEASE'::text,0,0,0,0,0;
        RETURN;
    END IF;

    -- Recompute the current keyset page under the event-row lock. The supplied page end
    -- must match exactly, preventing stale or forged cursor advancement.
    SELECT count(*)::integer,max(q.recipient_user_id)
      INTO v_page_count,v_page_last_user_id
      FROM (
          SELECT r.recipient_user_id
            FROM public.ttl_notification_source_event_recipients_v2 r
           WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
             AND (v_event.last_projected_recipient_user_id IS NULL
                  OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
           ORDER BY r.recipient_user_id
           LIMIT p_batch_size
      ) q;
    IF v_page_last_user_id IS DISTINCT FROM p_batch_last_recipient_user_id THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_CURSOR_STALE' USING ERRCODE='40001';
    END IF;
    IF v_page_count=0 AND cardinality(p_authorized_recipient_user_ids)<>0 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_HAS_NO_RECIPIENTS' USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(p_authorized_recipient_user_ids) a(user_id)
        WHERE NOT EXISTS (
            SELECT 1 FROM public.ttl_notification_source_event_recipients_v2 r
            WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
              AND (v_event.last_projected_recipient_user_id IS NULL
                   OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
              AND v_page_last_user_id IS NOT NULL AND r.recipient_user_id<=v_page_last_user_id
              AND r.recipient_user_id=a.user_id
        )
    ) THEN RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_RECIPIENT_NOT_IN_CURRENT_BATCH' USING ERRCODE='42501'; END IF;

    IF EXISTS (
        SELECT 1 FROM public.ttl_notification_source_event_recipients_v2 r
        WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
          AND r.recipient_user_id>(COALESCE(v_event.last_projected_recipient_user_id,0))
          AND (v_page_last_user_id IS NULL OR r.recipient_user_id<=v_page_last_user_id)
          AND (NOT (
            (v_event.scope_kind='PLATFORM' AND v_event.source_domain='feedback_centre'
             AND v_event.source_event_type='FEEDBACK_SUBMITTED'
             AND v_event.recipient_policy_key='active_feedback_triage_grants'
             AND r.resolver_policy_key='active_feedback_triage_grant') OR
            (v_event.scope_kind='WORKSPACE' AND v_event.recipient_policy_key='request_owner' AND r.resolver_policy_key='request_owner') OR
            (v_event.recipient_policy_key='request_owner_or_assigned_reviewer' AND r.resolver_policy_key IN ('request_owner','assigned_reviewer')) OR
            (v_event.recipient_policy_key='request_owner_or_designated_internal_owner' AND r.resolver_policy_key IN ('request_owner','designated_internal_owner')) OR
            (v_event.recipient_policy_key='original_inviter_or_active_admin' AND r.resolver_policy_key IN ('original_inviter','designated_active_member_admin')) OR
            (v_event.recipient_policy_key='active_workspace_admin' AND r.resolver_policy_key='designated_active_member_admin') OR
            (v_event.recipient_policy_key='active_workspace_admin_or_affected_member' AND r.resolver_policy_key IN ('designated_active_member_admin','affected_member')) OR
            (v_event.recipient_policy_key='affected_member' AND r.resolver_policy_key='affected_member') OR
            (v_event.recipient_policy_key='original_requester' AND r.resolver_policy_key='original_requester')
          ) OR r.resolver_version IS DISTINCT FROM v_event.resolver_version)
    ) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_POLICY_MISMATCH' USING ERRCODE='23514';
    END IF;

    INSERT INTO public.ttl_notification_event_receipts_v2 (
        scope_kind,workspace_id,source_domain,source_event_id,schema_version,source_event_type,
        source_entity_type,source_entity_id,occurred_at,actor_kind,actor_id,severity,
        visibility_class,correlation_id,causation_id,safe_context_json,payload_sha256
    ) VALUES (
        v_event.scope_kind,v_event.workspace_id,v_event.source_domain,v_event.source_event_id,
        v_event.schema_version,v_event.source_event_type,v_event.source_entity_type,
        v_event.source_entity_id,v_event.occurred_at,v_event.actor_kind,v_event.actor_id,
        v_event.severity,v_event.visibility_class,v_event.correlation_id,v_event.causation_id,
        v_event.safe_context_json,v_event.payload_sha256
    ) ON CONFLICT DO NOTHING
      RETURNING receipt_id INTO v_receipt_id;
    IF v_receipt_id IS NULL THEN
        SELECT r.receipt_id,r.payload_sha256 INTO v_receipt_id,v_existing_hash
          FROM public.ttl_notification_event_receipts_v2 r
         WHERE r.scope_kind=v_event.scope_kind
           AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
           AND r.source_domain=v_event.source_domain
           AND r.source_event_id=v_event.source_event_id;
        IF v_existing_hash IS DISTINCT FROM v_event.payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_IDEMPOTENCY_PAYLOAD_CONFLICT' USING ERRCODE='23505';
        END IF;
    END IF;

    CASE v_event.source_event_type
      WHEN 'MARKET_ENVIRONMENT_ACQUISITION_COMPLETED' THEN
        v_title:='Market data acquisition completed'; v_summary:='The requested market data acquisition completed successfully.';
      WHEN 'MARKET_ENVIRONMENT_ACQUISITION_FAILED' THEN
        v_title:='Market data acquisition failed'; v_summary:='The requested market data acquisition failed. Review the acquisition record for details.';
      WHEN 'EVIDENCE_REQUEST_SUBMISSION_RECEIVED' THEN
        v_title:='Evidence submission received'; v_summary:='A submitted evidence item was canonicalized and registered.';
      WHEN 'EVIDENCE_SUBMISSION_REVIEWED' THEN
        v_title:='Evidence submission reviewed'; v_summary:='An internal evidence submission review was recorded.';
      WHEN 'WORKSPACE_INVITATION_ACCEPTED' THEN
        v_title:='Workspace invitation accepted'; v_summary:='A workspace invitation was accepted and access was activated.';
      WHEN 'WORKSPACE_MEMBER_LIFECYCLE_CHANGED' THEN
        v_title:='Workspace membership changed'; v_summary:='A workspace membership lifecycle change was recorded.';
      WHEN 'WORKSPACE_ACCESS_PROFILE_ASSIGNED' THEN
        v_title:='Workspace access profile updated'; v_summary:='A workspace access profile assignment was recorded.';
      WHEN 'ELEVATED_PERMISSION_DECISION_RECORDED' THEN
        v_title:='Elevated permission decision recorded'; v_summary:='An elevated permission request received a decision.';
      WHEN 'FEEDBACK_SUBMITTED' THEN
        v_title:='New customer feedback submitted';
        v_summary:='New customer feedback is awaiting triage.';
      ELSE RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_TYPE_NOT_PROJECTABLE' USING ERRCODE='22023';
    END CASE;

    FOR v_recipient IN
        SELECT r.* FROM public.ttl_notification_source_event_recipients_v2 r
        WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
          AND (v_event.last_projected_recipient_user_id IS NULL
               OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
          AND v_page_last_user_id IS NOT NULL
          AND r.recipient_user_id<=v_page_last_user_id
        ORDER BY r.recipient_user_id
    LOOP
        IF NOT (v_recipient.recipient_user_id=ANY(p_authorized_recipient_user_ids)) THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;
        IF v_event.scope_kind='PLATFORM' THEN
            SELECT g.grant_id,g.row_version
              INTO v_platform_grant_id,v_platform_grant_version
              FROM public.ttl_feedback_platform_access_grants_v1 g
              JOIN public.users u ON u.id=g.user_id
              JOIN public.ttl_feedback_items_v1 f
                ON f.feedback_id::text=v_event.source_entity_id
             WHERE g.grant_id=v_recipient.platform_access_grant_id
               AND g.user_id=v_recipient.recipient_user_id
               AND g.row_version=v_recipient.platform_grant_version
               AND g.capability_code='feedback.triage'
               AND g.grant_status='ACTIVE'
               AND g.effective_from<=transaction_timestamp()
               AND (g.expires_at IS NULL OR g.expires_at>transaction_timestamp())
               AND g.revoked_at IS NULL
               AND u.email_verified IS TRUE
               AND f.feedback_type_code IS DISTINCT FROM 'security_privacy'
             FOR SHARE OF g,u;
            IF v_platform_grant_id IS NULL
               OR v_platform_grant_id IS DISTINCT FROM v_recipient.platform_access_grant_id
               OR v_platform_grant_version IS DISTINCT FROM v_recipient.platform_grant_version THEN
                v_suppressed:=v_suppressed+1;
                CONTINUE;
            END IF;

            INSERT INTO public.ttl_notifications_inbox_v2 (
                scope_kind,workspace_id,receipt_id,recipient_user_id,template_key,
                title_text,summary_text,in_app_visible,recipient_state
            ) VALUES (
                'PLATFORM',NULL,v_receipt_id,v_recipient.recipient_user_id,'platform_notice_v1',
                v_title,v_summary,true,'UNREAD'
            ) ON CONFLICT (receipt_id,recipient_user_id) WHERE scope_kind='PLATFORM' DO NOTHING;
            GET DIAGNOSTICS v_rows=ROW_COUNT;
            IF v_rows=1 THEN v_created:=v_created+1; ELSE v_existing:=v_existing+1; END IF;
            CONTINUE;
        END IF;

        SELECT m.id,m.membership_version,m.membership_status
          INTO v_membership_id,v_membership_version,v_membership_status
          FROM public.workspace_memberships m
         WHERE m.workspace_id=v_event.workspace_id AND m.user_id=v_recipient.recipient_user_id
         FOR SHARE OF m;
        IF NOT FOUND OR v_membership_status<>'active'
           OR v_membership_id IS DISTINCT FROM v_recipient.membership_id
           OR v_membership_version IS DISTINCT FROM v_recipient.membership_version THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;

        IF v_recipient.resolver_policy_key='designated_active_member_admin' THEN
            SELECT a.id,s.id,g.id,eg.id
              INTO v_assignment_id,v_scope_assignment_id,v_domain_grant_id,v_elevated_grant_id
              FROM public.workspace_member_access_assignments a
              JOIN public.workspace_access_scope_assignments s
                ON s.assignment_id=a.id AND s.id=v_recipient.access_scope_assignment_id
              JOIN public.workspace_domain_access_grants g
                ON g.assignment_id=a.id AND g.scope_assignment_id=s.id AND g.id=v_recipient.domain_access_grant_id
              JOIN public.workspace_elevated_permission_grants eg
                ON eg.assignment_id=a.id AND eg.scope_assignment_id=s.id AND eg.id=v_recipient.elevated_permission_grant_id
             WHERE a.id=v_recipient.access_assignment_id AND a.workspace_id=v_event.workspace_id
               AND a.membership_id=v_recipient.membership_id AND a.status='active'
               AND (a.starts_at IS NULL OR a.starts_at<=now()) AND (a.expires_at IS NULL OR a.expires_at>now())
               AND s.workspace_id=v_event.workspace_id AND s.scope_kind='workspace'
               AND s.resource_kind IS NULL AND s.resource_id IS NULL
               AND (s.effective_at IS NULL OR s.effective_at<=now()) AND (s.expires_at IS NULL OR s.expires_at>now())
               AND g.workspace_id=v_event.workspace_id AND g.domain_key='administration'
               AND g.access_level IN ('read_only','operating') AND g.status='active'
               AND (g.expires_at IS NULL OR g.expires_at>now())
               AND eg.workspace_id=v_event.workspace_id AND eg.domain_key='administration'
               AND eg.action_key='administer' AND eg.status='active'
               AND (eg.effective_at IS NULL OR eg.effective_at<=now()) AND (eg.expires_at IS NULL OR eg.expires_at>now())
             FOR SHARE OF a,s,g,eg;
            IF v_assignment_id IS NULL
               OR v_assignment_id IS DISTINCT FROM v_recipient.access_assignment_id
               OR v_scope_assignment_id IS DISTINCT FROM v_recipient.access_scope_assignment_id
               OR v_domain_grant_id IS DISTINCT FROM v_recipient.domain_access_grant_id
               OR v_elevated_grant_id IS DISTINCT FROM v_recipient.elevated_permission_grant_id THEN
                v_suppressed:=v_suppressed+1; CONTINUE;
            END IF;
        END IF;

        SELECT COALESCE(p.notifications_enabled,true),COALESCE(p.in_app_enabled,true)
          INTO v_workspace_notifications,v_workspace_in_app
          FROM public.ttl_workspace_notification_policies_v2 p
         WHERE p.workspace_id=v_event.workspace_id
         FOR SHARE OF p;
        IF NOT FOUND THEN v_workspace_notifications:=true; v_workspace_in_app:=true; END IF;
        SELECT COALESCE(p.in_app_enabled,true) INTO v_user_in_app
          FROM public.ttl_user_notification_preferences_v2 p
         WHERE p.workspace_id=v_event.workspace_id AND p.user_id=v_recipient.recipient_user_id
         FOR SHARE OF p;
        IF NOT FOUND THEN v_user_in_app:=true; END IF;
        IF NOT v_workspace_notifications OR NOT v_workspace_in_app OR NOT v_user_in_app THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;

        INSERT INTO public.ttl_notifications_inbox_v2 (
            workspace_id,receipt_id,recipient_user_id,template_key,title_text,summary_text,in_app_visible,recipient_state
        ) VALUES (
            v_event.workspace_id,v_receipt_id,v_recipient.recipient_user_id,'workspace_notice_v1',v_title,v_summary,true,'UNREAD'
        ) ON CONFLICT (workspace_id,receipt_id,recipient_user_id) DO NOTHING;
        GET DIAGNOSTICS v_rows=ROW_COUNT;
        IF v_rows=1 THEN v_created:=v_created+1; ELSE v_existing:=v_existing+1; END IF;
    END LOOP;


    v_processed_total:=v_event.processed_recipient_count+v_page_count;
    v_projected_total:=v_event.projected_recipient_count+v_created+v_existing;
    v_suppressed_total:=v_event.suppressed_recipient_count+v_suppressed;
    IF v_processed_total>v_event.recipient_snapshot_count
       OR v_processed_total<>v_projected_total+v_suppressed_total THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_PROGRESS_ACCOUNTING_INVALID' USING ERRCODE='23514';
    END IF;
    v_remaining:=v_event.recipient_snapshot_count-v_processed_total;

    IF v_remaining=0 THEN
        v_result:=CASE WHEN v_projected_total>0 THEN 'PROJECTED' ELSE 'SUPPRESSED' END;
        UPDATE public.ttl_notification_source_event_outbox_v2
           SET projection_status=v_result,
               processed_recipient_count=v_processed_total,
               last_projected_recipient_user_id=COALESCE(v_page_last_user_id,last_projected_recipient_user_id),
               projected_recipient_count=v_projected_total,
               suppressed_recipient_count=v_suppressed_total,
               projected_at=now(),terminal_at=now(),
               lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=now()
         WHERE source_outbox_event_id=v_event.source_outbox_event_id;
    ELSE
        IF v_page_count=0 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_SNAPSHOT_CURSOR_GAP' USING ERRCODE='23514';
        END IF;
        v_result:='MORE_REMAINING';
        UPDATE public.ttl_notification_source_event_outbox_v2
           SET processed_recipient_count=v_processed_total,
               last_projected_recipient_user_id=v_page_last_user_id,
               projected_recipient_count=v_projected_total,
               suppressed_recipient_count=v_suppressed_total,
               updated_at=now()
         WHERE source_outbox_event_id=v_event.source_outbox_event_id;
    END IF;
    RETURN QUERY SELECT v_result,v_created,v_existing,v_suppressed,v_processed_total,v_remaining;
END;
$function$

ALTER FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  OWNER TO neondb_owner;

DROP TRIGGER IF EXISTS trg_ttl_notifications_after_feedback_submission_v2
  ON public.ttl_feedback_events_v1;
DROP TRIGGER IF EXISTS trg_ttl_notifications_feedback_after_submission_v2
  ON public.ttl_feedback_events_v1;
CREATE TRIGGER trg_ttl_notifications_feedback_after_submission_v2
AFTER INSERT ON public.ttl_feedback_events_v1
FOR EACH ROW
WHEN (NEW.event_code='SUBMITTED' AND NEW.actor_kind='CUSTOMER'
  AND NEW.visibility_class='CUSTOMER_VISIBLE')
EXECUTE FUNCTION public.ttl_notifications_feedback_after_submission_v2();

REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  TO ttl_notifications_source_projector;
REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  TO ttl_notifications_source_projector;

COMMIT;

           OR v_existing.recipient_snapshot_sha256 !~ '^[0-9a-f]{64}
    v_occurred_at_text := pg_catalog.to_char(p_occurred_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

    -- security/privacy submissions enter the durable projector with an empty
    -- recipient snapshot. They are terminally SUPPRESSED and never enter triage.
    IF v_item.feedback_type_code IS DISTINCT FROM 'security_privacy' THEN
        FOR v_grant IN
            SELECT g.grant_id,g.user_id,g.row_version
              FROM public.ttl_feedback_platform_access_grants_v1 g
              JOIN public.users u ON u.id=g.user_id
             WHERE g.capability_code='feedback.triage'
               AND g.grant_status='ACTIVE'
               AND g.effective_from<=v_resolved_at
               AND (g.expires_at IS NULL OR g.expires_at>v_resolved_at)
               AND g.revoked_at IS NULL
               AND u.email_verified IS TRUE
             ORDER BY g.user_id,g.grant_id
             FOR SHARE OF g,u
        LOOP
            v_recipient_material := pg_catalog.jsonb_build_object(
                'scope_kind','PLATFORM',
                'source_event_id',v_source_event_id,
                'recipient_user_id',v_grant.user_id,
                'platform_access_grant_id',v_grant.grant_id,
                'platform_grant_version',v_grant.row_version,
                'resolver_policy_key','active_feedback_triage_grant',
                'resolver_version','feedback_platform_grants_v1',
                'resolution_method','active_feedback_triage_grant',
                'resolved_at_utc',v_resolved_at_text,
                'snapshot_hash_version','postgresql_jsonb_text_sha256_v1'
            );
            v_recipient_hash := pg_catalog.encode(
                pg_catalog.sha256(pg_catalog.convert_to(v_recipient_material::text,'UTF8')),'hex'
            );
            v_snapshot_material := v_snapshot_material || pg_catalog.jsonb_build_array(v_recipient_material);
            v_recipient_rows := v_recipient_rows || pg_catalog.jsonb_build_array(
                pg_catalog.jsonb_build_object(
                    'recipient_user_id',v_grant.user_id,
                    'platform_access_grant_id',v_grant.grant_id,
                    'platform_grant_version',v_grant.row_version,
                    'resolver_policy_key','active_feedback_triage_grant',
                    'resolver_version','feedback_platform_grants_v1',
                    'resolution_method','active_feedback_triage_grant',
                    'snapshot_sha256',v_recipient_hash
                )
            );
            v_recipient_count:=v_recipient_count+1;
        END LOOP;
    END IF;

    v_snapshot_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_snapshot_material::text,'UTF8')),'hex'
    );
    v_envelope := pg_catalog.jsonb_build_object(
        'scope_kind','PLATFORM',
        'workspace_id',NULL,
        'source_domain','feedback_centre',
        'source_event_id',v_source_event_id,
        'idempotency_key',v_source_event_id,
        'schema_version',1,
        'source_event_type','FEEDBACK_SUBMITTED',
        'source_entity_type','feedback_item',
        'source_entity_id',p_feedback_id::text,
        'occurred_at_utc',v_occurred_at_text,
        'actor_kind','SERVICE',
        'actor_id','feedback_centre_notification_publisher',
        'severity','INFO',
        'visibility_class','PLATFORM_INTERNAL',
        'correlation_id',p_feedback_id::text,
        'causation_id',p_event_id::text,
        'safe_context_json','{}'::jsonb,
        'recipient_policy_key','active_feedback_triage_grants',
        'resolver_version','feedback_platform_grants_v1',
        'recipient_snapshot_sha256',v_snapshot_hash,
        'recipient_snapshot_count',v_recipient_count,
        'canonicalization_version','postgresql_jsonb_text_sha256_v1'
    );
    v_payload_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_envelope::text,'UTF8')),'hex'
    );

    INSERT INTO public.ttl_notification_source_event_outbox_v2 (
        scope_kind,workspace_id,source_domain,source_event_id,idempotency_key,
        schema_version,source_event_type,source_entity_type,source_entity_id,occurred_at,
        actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
        safe_context_json,payload_sha256,recipient_policy_key,resolver_version,
        recipient_snapshot_sha256,recipient_snapshot_count
    ) VALUES (
        'PLATFORM',NULL,'feedback_centre',v_source_event_id,v_source_event_id,
        1,'FEEDBACK_SUBMITTED','feedback_item',p_feedback_id::text,p_occurred_at,
        'SERVICE','feedback_centre_notification_publisher','INFO','PLATFORM_INTERNAL',
        p_feedback_id::text,p_event_id::text,'{}'::jsonb,v_payload_hash,
        'active_feedback_triage_grants','feedback_platform_grants_v1',
        v_snapshot_hash,v_recipient_count
    )
    ON CONFLICT (source_domain,source_event_id) WHERE scope_kind='PLATFORM' DO NOTHING
    RETURNING source_outbox_event_id INTO v_outbox_id;

    IF v_outbox_id IS NULL THEN
        SELECT e.source_outbox_event_id,e.payload_sha256,e.recipient_snapshot_sha256
          INTO v_outbox_id,v_existing_hash,v_existing_snapshot_hash
          FROM public.ttl_notification_source_event_outbox_v2 e
         WHERE e.scope_kind='PLATFORM'
           AND e.workspace_id IS NULL
           AND e.source_domain='feedback_centre'
           AND e.source_event_id=v_source_event_id
         FOR UPDATE;
        IF v_outbox_id IS NULL
           OR v_existing_hash IS DISTINCT FROM v_payload_hash
           OR v_existing_snapshot_hash IS DISTINCT FROM v_snapshot_hash THEN
            RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_SOURCE_EVENT_IDEMPOTENCY_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_outbox_id;
    END IF;

    INSERT INTO public.ttl_notification_source_event_recipients_v2 (
        scope_kind,workspace_id,source_outbox_event_id,recipient_user_id,
        membership_id,membership_version,resolver_policy_key,resolver_version,
        resolution_method,resolution_provenance_json,platform_access_grant_id,
        platform_grant_version,resolved_at,snapshot_sha256
    )
    SELECT
        'PLATFORM',NULL,v_outbox_id,r.recipient_user_id,
        NULL,NULL,r.resolver_policy_key,r.resolver_version,r.resolution_method,
        '{}'::jsonb,r.platform_access_grant_id,r.platform_grant_version,
        v_resolved_at,r.snapshot_sha256
      FROM pg_catalog.jsonb_to_recordset(v_recipient_rows) AS r(
          recipient_user_id integer,
          platform_access_grant_id uuid,
          platform_grant_version integer,
          resolver_policy_key varchar,
          resolver_version varchar,
          resolution_method varchar,
          snapshot_sha256 varchar
      );

    PERFORM public.ttl_notifications_source_event_seal_recipient_snapshot_v2(v_outbox_id);
    RETURN v_outbox_id;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_feedback_after_submission_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '15s'
AS $function$
BEGIN
    IF NEW.event_code='SUBMITTED'
       AND NEW.actor_kind='CUSTOMER'
       AND NEW.visibility_class='CUSTOMER_VISIBLE' THEN
        PERFORM public.ttl_notifications_feedback_append_submission_v2(
            NEW.feedback_id,NEW.event_id,NEW.occurred_at
        );
    END IF;
    RETURN NEW;
END;
$function$;


ALTER FUNCTION public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_source_projector_worker,ttl_notifications_dispatcher_worker;

ALTER FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  OWNER TO neondb_owner;
CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(p_source_outbox_event_id uuid, p_lease_token uuid, p_fencing_token bigint, p_batch_size integer DEFAULT 100)
 RETURNS TABLE(recipient_snapshots jsonb, recipient_batch_count integer, recipient_batch_last_user_id integer, recipient_snapshot_count integer, processed_recipient_count integer)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_event public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_batch jsonb;
    v_count integer;
    v_last_user_id integer;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_size IS NULL OR p_batch_size NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_SIZE_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_event FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.source_outbox_event_id=p_source_outbox_event_id
       AND e.projection_status='PROCESSING' AND e.lease_owner=session_user::text
       AND e.lease_token=p_lease_token AND e.fencing_token=p_fencing_token
       AND e.lease_expires_at>now() AND e.recipient_snapshot_sealed_at IS NOT NULL
     FOR SHARE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT '[]'::jsonb,0,NULL::integer,0,0;
        RETURN;
    END IF;

    SELECT COALESCE(jsonb_agg(jsonb_build_object(
               'recipient_snapshot_id',q.recipient_snapshot_id,
               'recipient_user_id',q.recipient_user_id,
               'platform_access_grant_id',q.platform_access_grant_id,
               'platform_grant_version',q.platform_grant_version,
               'membership_id',q.membership_id,
               'membership_version',q.membership_version,
               'resolver_policy_key',q.resolver_policy_key,
               'resolver_version',q.resolver_version,
               'resolution_method',q.resolution_method,
               'resolution_provenance_json',q.resolution_provenance_json,
               'access_assignment_id',q.access_assignment_id,
               'access_scope_assignment_id',q.access_scope_assignment_id,
               'domain_access_grant_id',q.domain_access_grant_id,
               'elevated_permission_grant_id',q.elevated_permission_grant_id,
               'resolved_at',q.resolved_at,
               'snapshot_sha256',q.snapshot_sha256
           ) ORDER BY q.recipient_user_id),'[]'::jsonb),
           count(*)::integer,max(q.recipient_user_id)
      INTO v_batch,v_count,v_last_user_id
      FROM (
          SELECT r.* FROM public.ttl_notification_source_event_recipients_v2 r
           WHERE r.scope_kind=v_event.scope_kind
             AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
             AND (v_event.last_projected_recipient_user_id IS NULL
                  OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
           ORDER BY r.recipient_user_id
           LIMIT p_batch_size
      ) q;
    RETURN QUERY SELECT v_batch,v_count,v_last_user_id,v_event.recipient_snapshot_count,v_event.processed_recipient_count;
END;
$function$

ALTER FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  OWNER TO neondb_owner;

CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_project_v2(p_source_outbox_event_id uuid, p_lease_token uuid, p_fencing_token bigint, p_authorized_recipient_user_ids integer[], p_batch_size integer, p_batch_last_recipient_user_id integer)
 RETURNS TABLE(result_code text, created_inbox_count integer, existing_inbox_count integer, suppressed_recipient_count integer, processed_recipient_count integer, remaining_recipient_count integer)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '20s'
AS $function$
DECLARE
    v_event public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_receipt_id uuid;
    v_existing_hash varchar(64);
    v_recipient public.ttl_notification_source_event_recipients_v2%ROWTYPE;
    v_membership_id integer;
    v_membership_version integer;
    v_membership_status text;
    v_platform_grant_id uuid;
    v_platform_grant_version integer;
    v_assignment_id bigint;
    v_scope_assignment_id bigint;
    v_domain_grant_id bigint;
    v_elevated_grant_id bigint;
    v_workspace_notifications boolean;
    v_workspace_in_app boolean;
    v_user_in_app boolean;
    v_title text;
    v_summary text;
    v_rows integer;
    v_created integer:=0;
    v_existing integer:=0;
    v_suppressed integer:=0;
    v_authorized_count integer;
    v_page_count integer;
    v_page_last_user_id integer;
    v_processed_total integer;
    v_projected_total integer;
    v_suppressed_total integer;
    v_remaining integer;
    v_result text;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_size IS NULL OR p_batch_size NOT BETWEEN 1 AND 100
       OR p_authorized_recipient_user_ids IS NULL
       OR cardinality(p_authorized_recipient_user_ids)>p_batch_size THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_INPUT_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT count(DISTINCT u.user_id) INTO v_authorized_count
      FROM unnest(p_authorized_recipient_user_ids) AS u(user_id);
    IF cardinality(p_authorized_recipient_user_ids)<>v_authorized_count THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_AUTHORIZED_RECIPIENT_SET_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_event FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.source_outbox_event_id=p_source_outbox_event_id
       AND e.projection_status='PROCESSING' AND e.lease_owner=session_user::text
       AND e.lease_token=p_lease_token AND e.fencing_token=p_fencing_token
       AND e.lease_expires_at>now() AND e.recipient_snapshot_sealed_at IS NOT NULL
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'STALE_OR_EXPIRED_LEASE'::text,0,0,0,0,0;
        RETURN;
    END IF;

    -- Recompute the current keyset page under the event-row lock. The supplied page end
    -- must match exactly, preventing stale or forged cursor advancement.
    SELECT count(*)::integer,max(q.recipient_user_id)
      INTO v_page_count,v_page_last_user_id
      FROM (
          SELECT r.recipient_user_id
            FROM public.ttl_notification_source_event_recipients_v2 r
           WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
             AND (v_event.last_projected_recipient_user_id IS NULL
                  OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
           ORDER BY r.recipient_user_id
           LIMIT p_batch_size
      ) q;
    IF v_page_last_user_id IS DISTINCT FROM p_batch_last_recipient_user_id THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_CURSOR_STALE' USING ERRCODE='40001';
    END IF;
    IF v_page_count=0 AND cardinality(p_authorized_recipient_user_ids)<>0 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_HAS_NO_RECIPIENTS' USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(p_authorized_recipient_user_ids) a(user_id)
        WHERE NOT EXISTS (
            SELECT 1 FROM public.ttl_notification_source_event_recipients_v2 r
            WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
              AND (v_event.last_projected_recipient_user_id IS NULL
                   OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
              AND v_page_last_user_id IS NOT NULL AND r.recipient_user_id<=v_page_last_user_id
              AND r.recipient_user_id=a.user_id
        )
    ) THEN RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_RECIPIENT_NOT_IN_CURRENT_BATCH' USING ERRCODE='42501'; END IF;

    IF EXISTS (
        SELECT 1 FROM public.ttl_notification_source_event_recipients_v2 r
        WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
          AND r.recipient_user_id>(COALESCE(v_event.last_projected_recipient_user_id,0))
          AND (v_page_last_user_id IS NULL OR r.recipient_user_id<=v_page_last_user_id)
          AND (NOT (
            (v_event.scope_kind='PLATFORM' AND v_event.source_domain='feedback_centre'
             AND v_event.source_event_type='FEEDBACK_SUBMITTED'
             AND v_event.recipient_policy_key='active_feedback_triage_grants'
             AND r.resolver_policy_key='active_feedback_triage_grant') OR
            (v_event.scope_kind='WORKSPACE' AND v_event.recipient_policy_key='request_owner' AND r.resolver_policy_key='request_owner') OR
            (v_event.recipient_policy_key='request_owner_or_assigned_reviewer' AND r.resolver_policy_key IN ('request_owner','assigned_reviewer')) OR
            (v_event.recipient_policy_key='request_owner_or_designated_internal_owner' AND r.resolver_policy_key IN ('request_owner','designated_internal_owner')) OR
            (v_event.recipient_policy_key='original_inviter_or_active_admin' AND r.resolver_policy_key IN ('original_inviter','designated_active_member_admin')) OR
            (v_event.recipient_policy_key='active_workspace_admin' AND r.resolver_policy_key='designated_active_member_admin') OR
            (v_event.recipient_policy_key='active_workspace_admin_or_affected_member' AND r.resolver_policy_key IN ('designated_active_member_admin','affected_member')) OR
            (v_event.recipient_policy_key='affected_member' AND r.resolver_policy_key='affected_member') OR
            (v_event.recipient_policy_key='original_requester' AND r.resolver_policy_key='original_requester')
          ) OR r.resolver_version IS DISTINCT FROM v_event.resolver_version)
    ) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_POLICY_MISMATCH' USING ERRCODE='23514';
    END IF;

    INSERT INTO public.ttl_notification_event_receipts_v2 (
        scope_kind,workspace_id,source_domain,source_event_id,schema_version,source_event_type,
        source_entity_type,source_entity_id,occurred_at,actor_kind,actor_id,severity,
        visibility_class,correlation_id,causation_id,safe_context_json,payload_sha256
    ) VALUES (
        v_event.scope_kind,v_event.workspace_id,v_event.source_domain,v_event.source_event_id,
        v_event.schema_version,v_event.source_event_type,v_event.source_entity_type,
        v_event.source_entity_id,v_event.occurred_at,v_event.actor_kind,v_event.actor_id,
        v_event.severity,v_event.visibility_class,v_event.correlation_id,v_event.causation_id,
        v_event.safe_context_json,v_event.payload_sha256
    ) ON CONFLICT DO NOTHING
      RETURNING receipt_id INTO v_receipt_id;
    IF v_receipt_id IS NULL THEN
        SELECT r.receipt_id,r.payload_sha256 INTO v_receipt_id,v_existing_hash
          FROM public.ttl_notification_event_receipts_v2 r
         WHERE r.scope_kind=v_event.scope_kind
           AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
           AND r.source_domain=v_event.source_domain
           AND r.source_event_id=v_event.source_event_id;
        IF v_existing_hash IS DISTINCT FROM v_event.payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_IDEMPOTENCY_PAYLOAD_CONFLICT' USING ERRCODE='23505';
        END IF;
    END IF;

    CASE v_event.source_event_type
      WHEN 'MARKET_ENVIRONMENT_ACQUISITION_COMPLETED' THEN
        v_title:='Market data acquisition completed'; v_summary:='The requested market data acquisition completed successfully.';
      WHEN 'MARKET_ENVIRONMENT_ACQUISITION_FAILED' THEN
        v_title:='Market data acquisition failed'; v_summary:='The requested market data acquisition failed. Review the acquisition record for details.';
      WHEN 'EVIDENCE_REQUEST_SUBMISSION_RECEIVED' THEN
        v_title:='Evidence submission received'; v_summary:='A submitted evidence item was canonicalized and registered.';
      WHEN 'EVIDENCE_SUBMISSION_REVIEWED' THEN
        v_title:='Evidence submission reviewed'; v_summary:='An internal evidence submission review was recorded.';
      WHEN 'WORKSPACE_INVITATION_ACCEPTED' THEN
        v_title:='Workspace invitation accepted'; v_summary:='A workspace invitation was accepted and access was activated.';
      WHEN 'WORKSPACE_MEMBER_LIFECYCLE_CHANGED' THEN
        v_title:='Workspace membership changed'; v_summary:='A workspace membership lifecycle change was recorded.';
      WHEN 'WORKSPACE_ACCESS_PROFILE_ASSIGNED' THEN
        v_title:='Workspace access profile updated'; v_summary:='A workspace access profile assignment was recorded.';
      WHEN 'ELEVATED_PERMISSION_DECISION_RECORDED' THEN
        v_title:='Elevated permission decision recorded'; v_summary:='An elevated permission request received a decision.';
      WHEN 'FEEDBACK_SUBMITTED' THEN
        v_title:='New customer feedback submitted';
        v_summary:='New customer feedback is awaiting triage.';
      ELSE RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_TYPE_NOT_PROJECTABLE' USING ERRCODE='22023';
    END CASE;

    FOR v_recipient IN
        SELECT r.* FROM public.ttl_notification_source_event_recipients_v2 r
        WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
          AND (v_event.last_projected_recipient_user_id IS NULL
               OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
          AND v_page_last_user_id IS NOT NULL
          AND r.recipient_user_id<=v_page_last_user_id
        ORDER BY r.recipient_user_id
    LOOP
        IF NOT (v_recipient.recipient_user_id=ANY(p_authorized_recipient_user_ids)) THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;
        IF v_event.scope_kind='PLATFORM' THEN
            SELECT g.grant_id,g.row_version
              INTO v_platform_grant_id,v_platform_grant_version
              FROM public.ttl_feedback_platform_access_grants_v1 g
              JOIN public.users u ON u.id=g.user_id
              JOIN public.ttl_feedback_items_v1 f
                ON f.feedback_id::text=v_event.source_entity_id
             WHERE g.grant_id=v_recipient.platform_access_grant_id
               AND g.user_id=v_recipient.recipient_user_id
               AND g.row_version=v_recipient.platform_grant_version
               AND g.capability_code='feedback.triage'
               AND g.grant_status='ACTIVE'
               AND g.effective_from<=transaction_timestamp()
               AND (g.expires_at IS NULL OR g.expires_at>transaction_timestamp())
               AND g.revoked_at IS NULL
               AND u.email_verified IS TRUE
               AND f.feedback_type_code IS DISTINCT FROM 'security_privacy'
             FOR SHARE OF g,u;
            IF v_platform_grant_id IS NULL
               OR v_platform_grant_id IS DISTINCT FROM v_recipient.platform_access_grant_id
               OR v_platform_grant_version IS DISTINCT FROM v_recipient.platform_grant_version THEN
                v_suppressed:=v_suppressed+1;
                CONTINUE;
            END IF;

            INSERT INTO public.ttl_notifications_inbox_v2 (
                scope_kind,workspace_id,receipt_id,recipient_user_id,template_key,
                title_text,summary_text,in_app_visible,recipient_state
            ) VALUES (
                'PLATFORM',NULL,v_receipt_id,v_recipient.recipient_user_id,'platform_notice_v1',
                v_title,v_summary,true,'UNREAD'
            ) ON CONFLICT (receipt_id,recipient_user_id) WHERE scope_kind='PLATFORM' DO NOTHING;
            GET DIAGNOSTICS v_rows=ROW_COUNT;
            IF v_rows=1 THEN v_created:=v_created+1; ELSE v_existing:=v_existing+1; END IF;
            CONTINUE;
        END IF;

        SELECT m.id,m.membership_version,m.membership_status
          INTO v_membership_id,v_membership_version,v_membership_status
          FROM public.workspace_memberships m
         WHERE m.workspace_id=v_event.workspace_id AND m.user_id=v_recipient.recipient_user_id
         FOR SHARE OF m;
        IF NOT FOUND OR v_membership_status<>'active'
           OR v_membership_id IS DISTINCT FROM v_recipient.membership_id
           OR v_membership_version IS DISTINCT FROM v_recipient.membership_version THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;

        IF v_recipient.resolver_policy_key='designated_active_member_admin' THEN
            SELECT a.id,s.id,g.id,eg.id
              INTO v_assignment_id,v_scope_assignment_id,v_domain_grant_id,v_elevated_grant_id
              FROM public.workspace_member_access_assignments a
              JOIN public.workspace_access_scope_assignments s
                ON s.assignment_id=a.id AND s.id=v_recipient.access_scope_assignment_id
              JOIN public.workspace_domain_access_grants g
                ON g.assignment_id=a.id AND g.scope_assignment_id=s.id AND g.id=v_recipient.domain_access_grant_id
              JOIN public.workspace_elevated_permission_grants eg
                ON eg.assignment_id=a.id AND eg.scope_assignment_id=s.id AND eg.id=v_recipient.elevated_permission_grant_id
             WHERE a.id=v_recipient.access_assignment_id AND a.workspace_id=v_event.workspace_id
               AND a.membership_id=v_recipient.membership_id AND a.status='active'
               AND (a.starts_at IS NULL OR a.starts_at<=now()) AND (a.expires_at IS NULL OR a.expires_at>now())
               AND s.workspace_id=v_event.workspace_id AND s.scope_kind='workspace'
               AND s.resource_kind IS NULL AND s.resource_id IS NULL
               AND (s.effective_at IS NULL OR s.effective_at<=now()) AND (s.expires_at IS NULL OR s.expires_at>now())
               AND g.workspace_id=v_event.workspace_id AND g.domain_key='administration'
               AND g.access_level IN ('read_only','operating') AND g.status='active'
               AND (g.expires_at IS NULL OR g.expires_at>now())
               AND eg.workspace_id=v_event.workspace_id AND eg.domain_key='administration'
               AND eg.action_key='administer' AND eg.status='active'
               AND (eg.effective_at IS NULL OR eg.effective_at<=now()) AND (eg.expires_at IS NULL OR eg.expires_at>now())
             FOR SHARE OF a,s,g,eg;
            IF v_assignment_id IS NULL
               OR v_assignment_id IS DISTINCT FROM v_recipient.access_assignment_id
               OR v_scope_assignment_id IS DISTINCT FROM v_recipient.access_scope_assignment_id
               OR v_domain_grant_id IS DISTINCT FROM v_recipient.domain_access_grant_id
               OR v_elevated_grant_id IS DISTINCT FROM v_recipient.elevated_permission_grant_id THEN
                v_suppressed:=v_suppressed+1; CONTINUE;
            END IF;
        END IF;

        SELECT COALESCE(p.notifications_enabled,true),COALESCE(p.in_app_enabled,true)
          INTO v_workspace_notifications,v_workspace_in_app
          FROM public.ttl_workspace_notification_policies_v2 p
         WHERE p.workspace_id=v_event.workspace_id
         FOR SHARE OF p;
        IF NOT FOUND THEN v_workspace_notifications:=true; v_workspace_in_app:=true; END IF;
        SELECT COALESCE(p.in_app_enabled,true) INTO v_user_in_app
          FROM public.ttl_user_notification_preferences_v2 p
         WHERE p.workspace_id=v_event.workspace_id AND p.user_id=v_recipient.recipient_user_id
         FOR SHARE OF p;
        IF NOT FOUND THEN v_user_in_app:=true; END IF;
        IF NOT v_workspace_notifications OR NOT v_workspace_in_app OR NOT v_user_in_app THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;

        INSERT INTO public.ttl_notifications_inbox_v2 (
            workspace_id,receipt_id,recipient_user_id,template_key,title_text,summary_text,in_app_visible,recipient_state
        ) VALUES (
            v_event.workspace_id,v_receipt_id,v_recipient.recipient_user_id,'workspace_notice_v1',v_title,v_summary,true,'UNREAD'
        ) ON CONFLICT (workspace_id,receipt_id,recipient_user_id) DO NOTHING;
        GET DIAGNOSTICS v_rows=ROW_COUNT;
        IF v_rows=1 THEN v_created:=v_created+1; ELSE v_existing:=v_existing+1; END IF;
    END LOOP;


    v_processed_total:=v_event.processed_recipient_count+v_page_count;
    v_projected_total:=v_event.projected_recipient_count+v_created+v_existing;
    v_suppressed_total:=v_event.suppressed_recipient_count+v_suppressed;
    IF v_processed_total>v_event.recipient_snapshot_count
       OR v_processed_total<>v_projected_total+v_suppressed_total THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_PROGRESS_ACCOUNTING_INVALID' USING ERRCODE='23514';
    END IF;
    v_remaining:=v_event.recipient_snapshot_count-v_processed_total;

    IF v_remaining=0 THEN
        v_result:=CASE WHEN v_projected_total>0 THEN 'PROJECTED' ELSE 'SUPPRESSED' END;
        UPDATE public.ttl_notification_source_event_outbox_v2
           SET projection_status=v_result,
               processed_recipient_count=v_processed_total,
               last_projected_recipient_user_id=COALESCE(v_page_last_user_id,last_projected_recipient_user_id),
               projected_recipient_count=v_projected_total,
               suppressed_recipient_count=v_suppressed_total,
               projected_at=now(),terminal_at=now(),
               lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=now()
         WHERE source_outbox_event_id=v_event.source_outbox_event_id;
    ELSE
        IF v_page_count=0 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_SNAPSHOT_CURSOR_GAP' USING ERRCODE='23514';
        END IF;
        v_result:='MORE_REMAINING';
        UPDATE public.ttl_notification_source_event_outbox_v2
           SET processed_recipient_count=v_processed_total,
               last_projected_recipient_user_id=v_page_last_user_id,
               projected_recipient_count=v_projected_total,
               suppressed_recipient_count=v_suppressed_total,
               updated_at=now()
         WHERE source_outbox_event_id=v_event.source_outbox_event_id;
    END IF;
    RETURN QUERY SELECT v_result,v_created,v_existing,v_suppressed,v_processed_total,v_remaining;
END;
$function$

ALTER FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  OWNER TO neondb_owner;

DROP TRIGGER IF EXISTS trg_ttl_notifications_after_feedback_submission_v2
  ON public.ttl_feedback_events_v1;
DROP TRIGGER IF EXISTS trg_ttl_notifications_feedback_after_submission_v2
  ON public.ttl_feedback_events_v1;
CREATE TRIGGER trg_ttl_notifications_feedback_after_submission_v2
AFTER INSERT ON public.ttl_feedback_events_v1
FOR EACH ROW
WHEN (NEW.event_code='SUBMITTED' AND NEW.actor_kind='CUSTOMER'
  AND NEW.visibility_class='CUSTOMER_VISIBLE')
EXECUTE FUNCTION public.ttl_notifications_feedback_after_submission_v2();

REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  TO ttl_notifications_source_projector;
REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  TO ttl_notifications_source_projector;

COMMIT;
 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_SOURCE_EVENT_IDEMPOTENCY_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_existing.source_outbox_event_id;
    END IF;

    v_resolved_at_text := pg_catalog.to_char(v_resolved_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    v_occurred_at_text := pg_catalog.to_char(p_occurred_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

    -- security/privacy submissions enter the durable projector with an empty
    -- recipient snapshot. They are terminally SUPPRESSED and never enter triage.
    IF v_item.feedback_type_code IS DISTINCT FROM 'security_privacy' THEN
        FOR v_grant IN
            SELECT g.grant_id,g.user_id,g.row_version
              FROM public.ttl_feedback_platform_access_grants_v1 g
              JOIN public.users u ON u.id=g.user_id
             WHERE g.capability_code='feedback.triage'
               AND g.grant_status='ACTIVE'
               AND g.effective_from<=v_resolved_at
               AND (g.expires_at IS NULL OR g.expires_at>v_resolved_at)
               AND g.revoked_at IS NULL
               AND u.email_verified IS TRUE
             ORDER BY g.user_id,g.grant_id
             FOR SHARE OF g,u
        LOOP
            v_recipient_material := pg_catalog.jsonb_build_object(
                'scope_kind','PLATFORM',
                'source_event_id',v_source_event_id,
                'recipient_user_id',v_grant.user_id,
                'platform_access_grant_id',v_grant.grant_id,
                'platform_grant_version',v_grant.row_version,
                'resolver_policy_key','active_feedback_triage_grant',
                'resolver_version','feedback_platform_grants_v1',
                'resolution_method','active_feedback_triage_grant',
                'resolved_at_utc',v_resolved_at_text,
                'snapshot_hash_version','postgresql_jsonb_text_sha256_v1'
            );
            v_recipient_hash := pg_catalog.encode(
                pg_catalog.sha256(pg_catalog.convert_to(v_recipient_material::text,'UTF8')),'hex'
            );
            v_snapshot_material := v_snapshot_material || pg_catalog.jsonb_build_array(v_recipient_material);
            v_recipient_rows := v_recipient_rows || pg_catalog.jsonb_build_array(
                pg_catalog.jsonb_build_object(
                    'recipient_user_id',v_grant.user_id,
                    'platform_access_grant_id',v_grant.grant_id,
                    'platform_grant_version',v_grant.row_version,
                    'resolver_policy_key','active_feedback_triage_grant',
                    'resolver_version','feedback_platform_grants_v1',
                    'resolution_method','active_feedback_triage_grant',
                    'snapshot_sha256',v_recipient_hash
                )
            );
            v_recipient_count:=v_recipient_count+1;
        END LOOP;
    END IF;

    v_snapshot_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_snapshot_material::text,'UTF8')),'hex'
    );
    v_envelope := pg_catalog.jsonb_build_object(
        'scope_kind','PLATFORM',
        'workspace_id',NULL,
        'source_domain','feedback_centre',
        'source_event_id',v_source_event_id,
        'idempotency_key',v_source_event_id,
        'schema_version',1,
        'source_event_type','FEEDBACK_SUBMITTED',
        'source_entity_type','feedback_item',
        'source_entity_id',p_feedback_id::text,
        'occurred_at_utc',v_occurred_at_text,
        'actor_kind','SERVICE',
        'actor_id','feedback_centre_notification_publisher',
        'severity','INFO',
        'visibility_class','PLATFORM_INTERNAL',
        'correlation_id',p_feedback_id::text,
        'causation_id',p_event_id::text,
        'safe_context_json','{}'::jsonb,
        'recipient_policy_key','active_feedback_triage_grants',
        'resolver_version','feedback_platform_grants_v1',
        'recipient_snapshot_sha256',v_snapshot_hash,
        'recipient_snapshot_count',v_recipient_count,
        'canonicalization_version','postgresql_jsonb_text_sha256_v1'
    );
    v_payload_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_envelope::text,'UTF8')),'hex'
    );

    INSERT INTO public.ttl_notification_source_event_outbox_v2 (
        scope_kind,workspace_id,source_domain,source_event_id,idempotency_key,
        schema_version,source_event_type,source_entity_type,source_entity_id,occurred_at,
        actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
        safe_context_json,payload_sha256,recipient_policy_key,resolver_version,
        recipient_snapshot_sha256,recipient_snapshot_count
    ) VALUES (
        'PLATFORM',NULL,'feedback_centre',v_source_event_id,v_source_event_id,
        1,'FEEDBACK_SUBMITTED','feedback_item',p_feedback_id::text,p_occurred_at,
        'SERVICE','feedback_centre_notification_publisher','INFO','PLATFORM_INTERNAL',
        p_feedback_id::text,p_event_id::text,'{}'::jsonb,v_payload_hash,
        'active_feedback_triage_grants','feedback_platform_grants_v1',
        v_snapshot_hash,v_recipient_count
    )
    ON CONFLICT (source_domain,source_event_id) WHERE scope_kind='PLATFORM' DO NOTHING
    RETURNING source_outbox_event_id INTO v_outbox_id;

    IF v_outbox_id IS NULL THEN
        SELECT e.source_outbox_event_id,e.payload_sha256,e.recipient_snapshot_sha256
          INTO v_outbox_id,v_existing_hash,v_existing_snapshot_hash
          FROM public.ttl_notification_source_event_outbox_v2 e
         WHERE e.scope_kind='PLATFORM'
           AND e.workspace_id IS NULL
           AND e.source_domain='feedback_centre'
           AND e.source_event_id=v_source_event_id
         FOR UPDATE;
        IF v_outbox_id IS NULL
           OR v_existing_hash IS DISTINCT FROM v_payload_hash
           OR v_existing_snapshot_hash IS DISTINCT FROM v_snapshot_hash THEN
            RAISE EXCEPTION 'NOTIFICATIONS_PLATFORM_SOURCE_EVENT_IDEMPOTENCY_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_outbox_id;
    END IF;

    INSERT INTO public.ttl_notification_source_event_recipients_v2 (
        scope_kind,workspace_id,source_outbox_event_id,recipient_user_id,
        membership_id,membership_version,resolver_policy_key,resolver_version,
        resolution_method,resolution_provenance_json,platform_access_grant_id,
        platform_grant_version,resolved_at,snapshot_sha256
    )
    SELECT
        'PLATFORM',NULL,v_outbox_id,r.recipient_user_id,
        NULL,NULL,r.resolver_policy_key,r.resolver_version,r.resolution_method,
        '{}'::jsonb,r.platform_access_grant_id,r.platform_grant_version,
        v_resolved_at,r.snapshot_sha256
      FROM pg_catalog.jsonb_to_recordset(v_recipient_rows) AS r(
          recipient_user_id integer,
          platform_access_grant_id uuid,
          platform_grant_version integer,
          resolver_policy_key varchar,
          resolver_version varchar,
          resolution_method varchar,
          snapshot_sha256 varchar
      );

    PERFORM public.ttl_notifications_source_event_seal_recipient_snapshot_v2(v_outbox_id);
    RETURN v_outbox_id;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_feedback_after_submission_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '15s'
AS $function$
BEGIN
    IF NEW.event_code='SUBMITTED'
       AND NEW.actor_kind='CUSTOMER'
       AND NEW.visibility_class='CUSTOMER_VISIBLE' THEN
        PERFORM public.ttl_notifications_feedback_append_submission_v2(
            NEW.feedback_id,NEW.event_id,NEW.occurred_at
        );
    END IF;
    RETURN NEW;
END;
$function$;


ALTER FUNCTION public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_notifications_feedback_append_submission_v2(uuid,uuid,timestamptz)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_source_projector_worker,ttl_notifications_dispatcher_worker;

ALTER FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  OWNER TO neondb_owner;
CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(p_source_outbox_event_id uuid, p_lease_token uuid, p_fencing_token bigint, p_batch_size integer DEFAULT 100)
 RETURNS TABLE(recipient_snapshots jsonb, recipient_batch_count integer, recipient_batch_last_user_id integer, recipient_snapshot_count integer, processed_recipient_count integer)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_event public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_batch jsonb;
    v_count integer;
    v_last_user_id integer;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_size IS NULL OR p_batch_size NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_SIZE_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_event FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.source_outbox_event_id=p_source_outbox_event_id
       AND e.projection_status='PROCESSING' AND e.lease_owner=session_user::text
       AND e.lease_token=p_lease_token AND e.fencing_token=p_fencing_token
       AND e.lease_expires_at>now() AND e.recipient_snapshot_sealed_at IS NOT NULL
     FOR SHARE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT '[]'::jsonb,0,NULL::integer,0,0;
        RETURN;
    END IF;

    SELECT COALESCE(jsonb_agg(jsonb_build_object(
               'recipient_snapshot_id',q.recipient_snapshot_id,
               'recipient_user_id',q.recipient_user_id,
               'platform_access_grant_id',q.platform_access_grant_id,
               'platform_grant_version',q.platform_grant_version,
               'membership_id',q.membership_id,
               'membership_version',q.membership_version,
               'resolver_policy_key',q.resolver_policy_key,
               'resolver_version',q.resolver_version,
               'resolution_method',q.resolution_method,
               'resolution_provenance_json',q.resolution_provenance_json,
               'access_assignment_id',q.access_assignment_id,
               'access_scope_assignment_id',q.access_scope_assignment_id,
               'domain_access_grant_id',q.domain_access_grant_id,
               'elevated_permission_grant_id',q.elevated_permission_grant_id,
               'resolved_at',q.resolved_at,
               'snapshot_sha256',q.snapshot_sha256
           ) ORDER BY q.recipient_user_id),'[]'::jsonb),
           count(*)::integer,max(q.recipient_user_id)
      INTO v_batch,v_count,v_last_user_id
      FROM (
          SELECT r.* FROM public.ttl_notification_source_event_recipients_v2 r
           WHERE r.scope_kind=v_event.scope_kind
             AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
             AND (v_event.last_projected_recipient_user_id IS NULL
                  OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
           ORDER BY r.recipient_user_id
           LIMIT p_batch_size
      ) q;
    RETURN QUERY SELECT v_batch,v_count,v_last_user_id,v_event.recipient_snapshot_count,v_event.processed_recipient_count;
END;
$function$

ALTER FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  OWNER TO neondb_owner;

CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_project_v2(p_source_outbox_event_id uuid, p_lease_token uuid, p_fencing_token bigint, p_authorized_recipient_user_ids integer[], p_batch_size integer, p_batch_last_recipient_user_id integer)
 RETURNS TABLE(result_code text, created_inbox_count integer, existing_inbox_count integer, suppressed_recipient_count integer, processed_recipient_count integer, remaining_recipient_count integer)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '20s'
AS $function$
DECLARE
    v_event public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_receipt_id uuid;
    v_existing_hash varchar(64);
    v_recipient public.ttl_notification_source_event_recipients_v2%ROWTYPE;
    v_membership_id integer;
    v_membership_version integer;
    v_membership_status text;
    v_platform_grant_id uuid;
    v_platform_grant_version integer;
    v_assignment_id bigint;
    v_scope_assignment_id bigint;
    v_domain_grant_id bigint;
    v_elevated_grant_id bigint;
    v_workspace_notifications boolean;
    v_workspace_in_app boolean;
    v_user_in_app boolean;
    v_title text;
    v_summary text;
    v_rows integer;
    v_created integer:=0;
    v_existing integer:=0;
    v_suppressed integer:=0;
    v_authorized_count integer;
    v_page_count integer;
    v_page_last_user_id integer;
    v_processed_total integer;
    v_projected_total integer;
    v_suppressed_total integer;
    v_remaining integer;
    v_result text;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_size IS NULL OR p_batch_size NOT BETWEEN 1 AND 100
       OR p_authorized_recipient_user_ids IS NULL
       OR cardinality(p_authorized_recipient_user_ids)>p_batch_size THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_INPUT_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT count(DISTINCT u.user_id) INTO v_authorized_count
      FROM unnest(p_authorized_recipient_user_ids) AS u(user_id);
    IF cardinality(p_authorized_recipient_user_ids)<>v_authorized_count THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_AUTHORIZED_RECIPIENT_SET_INVALID' USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_event FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.source_outbox_event_id=p_source_outbox_event_id
       AND e.projection_status='PROCESSING' AND e.lease_owner=session_user::text
       AND e.lease_token=p_lease_token AND e.fencing_token=p_fencing_token
       AND e.lease_expires_at>now() AND e.recipient_snapshot_sealed_at IS NOT NULL
     FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'STALE_OR_EXPIRED_LEASE'::text,0,0,0,0,0;
        RETURN;
    END IF;

    -- Recompute the current keyset page under the event-row lock. The supplied page end
    -- must match exactly, preventing stale or forged cursor advancement.
    SELECT count(*)::integer,max(q.recipient_user_id)
      INTO v_page_count,v_page_last_user_id
      FROM (
          SELECT r.recipient_user_id
            FROM public.ttl_notification_source_event_recipients_v2 r
           WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
             AND (v_event.last_projected_recipient_user_id IS NULL
                  OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
           ORDER BY r.recipient_user_id
           LIMIT p_batch_size
      ) q;
    IF v_page_last_user_id IS DISTINCT FROM p_batch_last_recipient_user_id THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_CURSOR_STALE' USING ERRCODE='40001';
    END IF;
    IF v_page_count=0 AND cardinality(p_authorized_recipient_user_ids)<>0 THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_HAS_NO_RECIPIENTS' USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(p_authorized_recipient_user_ids) a(user_id)
        WHERE NOT EXISTS (
            SELECT 1 FROM public.ttl_notification_source_event_recipients_v2 r
            WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
              AND (v_event.last_projected_recipient_user_id IS NULL
                   OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
              AND v_page_last_user_id IS NOT NULL AND r.recipient_user_id<=v_page_last_user_id
              AND r.recipient_user_id=a.user_id
        )
    ) THEN RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_RECIPIENT_NOT_IN_CURRENT_BATCH' USING ERRCODE='42501'; END IF;

    IF EXISTS (
        SELECT 1 FROM public.ttl_notification_source_event_recipients_v2 r
        WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
          AND r.recipient_user_id>(COALESCE(v_event.last_projected_recipient_user_id,0))
          AND (v_page_last_user_id IS NULL OR r.recipient_user_id<=v_page_last_user_id)
          AND (NOT (
            (v_event.scope_kind='PLATFORM' AND v_event.source_domain='feedback_centre'
             AND v_event.source_event_type='FEEDBACK_SUBMITTED'
             AND v_event.recipient_policy_key='active_feedback_triage_grants'
             AND r.resolver_policy_key='active_feedback_triage_grant') OR
            (v_event.scope_kind='WORKSPACE' AND v_event.recipient_policy_key='request_owner' AND r.resolver_policy_key='request_owner') OR
            (v_event.recipient_policy_key='request_owner_or_assigned_reviewer' AND r.resolver_policy_key IN ('request_owner','assigned_reviewer')) OR
            (v_event.recipient_policy_key='request_owner_or_designated_internal_owner' AND r.resolver_policy_key IN ('request_owner','designated_internal_owner')) OR
            (v_event.recipient_policy_key='original_inviter_or_active_admin' AND r.resolver_policy_key IN ('original_inviter','designated_active_member_admin')) OR
            (v_event.recipient_policy_key='active_workspace_admin' AND r.resolver_policy_key='designated_active_member_admin') OR
            (v_event.recipient_policy_key='active_workspace_admin_or_affected_member' AND r.resolver_policy_key IN ('designated_active_member_admin','affected_member')) OR
            (v_event.recipient_policy_key='affected_member' AND r.resolver_policy_key='affected_member') OR
            (v_event.recipient_policy_key='original_requester' AND r.resolver_policy_key='original_requester')
          ) OR r.resolver_version IS DISTINCT FROM v_event.resolver_version)
    ) THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_RECIPIENT_POLICY_MISMATCH' USING ERRCODE='23514';
    END IF;

    INSERT INTO public.ttl_notification_event_receipts_v2 (
        scope_kind,workspace_id,source_domain,source_event_id,schema_version,source_event_type,
        source_entity_type,source_entity_id,occurred_at,actor_kind,actor_id,severity,
        visibility_class,correlation_id,causation_id,safe_context_json,payload_sha256
    ) VALUES (
        v_event.scope_kind,v_event.workspace_id,v_event.source_domain,v_event.source_event_id,
        v_event.schema_version,v_event.source_event_type,v_event.source_entity_type,
        v_event.source_entity_id,v_event.occurred_at,v_event.actor_kind,v_event.actor_id,
        v_event.severity,v_event.visibility_class,v_event.correlation_id,v_event.causation_id,
        v_event.safe_context_json,v_event.payload_sha256
    ) ON CONFLICT DO NOTHING
      RETURNING receipt_id INTO v_receipt_id;
    IF v_receipt_id IS NULL THEN
        SELECT r.receipt_id,r.payload_sha256 INTO v_receipt_id,v_existing_hash
          FROM public.ttl_notification_event_receipts_v2 r
         WHERE r.scope_kind=v_event.scope_kind
           AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
           AND r.source_domain=v_event.source_domain
           AND r.source_event_id=v_event.source_event_id;
        IF v_existing_hash IS DISTINCT FROM v_event.payload_sha256 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_IDEMPOTENCY_PAYLOAD_CONFLICT' USING ERRCODE='23505';
        END IF;
    END IF;

    CASE v_event.source_event_type
      WHEN 'MARKET_ENVIRONMENT_ACQUISITION_COMPLETED' THEN
        v_title:='Market data acquisition completed'; v_summary:='The requested market data acquisition completed successfully.';
      WHEN 'MARKET_ENVIRONMENT_ACQUISITION_FAILED' THEN
        v_title:='Market data acquisition failed'; v_summary:='The requested market data acquisition failed. Review the acquisition record for details.';
      WHEN 'EVIDENCE_REQUEST_SUBMISSION_RECEIVED' THEN
        v_title:='Evidence submission received'; v_summary:='A submitted evidence item was canonicalized and registered.';
      WHEN 'EVIDENCE_SUBMISSION_REVIEWED' THEN
        v_title:='Evidence submission reviewed'; v_summary:='An internal evidence submission review was recorded.';
      WHEN 'WORKSPACE_INVITATION_ACCEPTED' THEN
        v_title:='Workspace invitation accepted'; v_summary:='A workspace invitation was accepted and access was activated.';
      WHEN 'WORKSPACE_MEMBER_LIFECYCLE_CHANGED' THEN
        v_title:='Workspace membership changed'; v_summary:='A workspace membership lifecycle change was recorded.';
      WHEN 'WORKSPACE_ACCESS_PROFILE_ASSIGNED' THEN
        v_title:='Workspace access profile updated'; v_summary:='A workspace access profile assignment was recorded.';
      WHEN 'ELEVATED_PERMISSION_DECISION_RECORDED' THEN
        v_title:='Elevated permission decision recorded'; v_summary:='An elevated permission request received a decision.';
      WHEN 'FEEDBACK_SUBMITTED' THEN
        v_title:='New customer feedback submitted';
        v_summary:='New customer feedback is awaiting triage.';
      ELSE RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_EVENT_TYPE_NOT_PROJECTABLE' USING ERRCODE='22023';
    END CASE;

    FOR v_recipient IN
        SELECT r.* FROM public.ttl_notification_source_event_recipients_v2 r
        WHERE r.scope_kind=v_event.scope_kind AND r.workspace_id IS NOT DISTINCT FROM v_event.workspace_id
             AND r.source_outbox_event_id=v_event.source_outbox_event_id
          AND (v_event.last_projected_recipient_user_id IS NULL
               OR r.recipient_user_id>v_event.last_projected_recipient_user_id)
          AND v_page_last_user_id IS NOT NULL
          AND r.recipient_user_id<=v_page_last_user_id
        ORDER BY r.recipient_user_id
    LOOP
        IF NOT (v_recipient.recipient_user_id=ANY(p_authorized_recipient_user_ids)) THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;
        IF v_event.scope_kind='PLATFORM' THEN
            SELECT g.grant_id,g.row_version
              INTO v_platform_grant_id,v_platform_grant_version
              FROM public.ttl_feedback_platform_access_grants_v1 g
              JOIN public.users u ON u.id=g.user_id
              JOIN public.ttl_feedback_items_v1 f
                ON f.feedback_id::text=v_event.source_entity_id
             WHERE g.grant_id=v_recipient.platform_access_grant_id
               AND g.user_id=v_recipient.recipient_user_id
               AND g.row_version=v_recipient.platform_grant_version
               AND g.capability_code='feedback.triage'
               AND g.grant_status='ACTIVE'
               AND g.effective_from<=transaction_timestamp()
               AND (g.expires_at IS NULL OR g.expires_at>transaction_timestamp())
               AND g.revoked_at IS NULL
               AND u.email_verified IS TRUE
               AND f.feedback_type_code IS DISTINCT FROM 'security_privacy'
             FOR SHARE OF g,u;
            IF v_platform_grant_id IS NULL
               OR v_platform_grant_id IS DISTINCT FROM v_recipient.platform_access_grant_id
               OR v_platform_grant_version IS DISTINCT FROM v_recipient.platform_grant_version THEN
                v_suppressed:=v_suppressed+1;
                CONTINUE;
            END IF;

            INSERT INTO public.ttl_notifications_inbox_v2 (
                scope_kind,workspace_id,receipt_id,recipient_user_id,template_key,
                title_text,summary_text,in_app_visible,recipient_state
            ) VALUES (
                'PLATFORM',NULL,v_receipt_id,v_recipient.recipient_user_id,'platform_notice_v1',
                v_title,v_summary,true,'UNREAD'
            ) ON CONFLICT (receipt_id,recipient_user_id) WHERE scope_kind='PLATFORM' DO NOTHING;
            GET DIAGNOSTICS v_rows=ROW_COUNT;
            IF v_rows=1 THEN v_created:=v_created+1; ELSE v_existing:=v_existing+1; END IF;
            CONTINUE;
        END IF;

        SELECT m.id,m.membership_version,m.membership_status
          INTO v_membership_id,v_membership_version,v_membership_status
          FROM public.workspace_memberships m
         WHERE m.workspace_id=v_event.workspace_id AND m.user_id=v_recipient.recipient_user_id
         FOR SHARE OF m;
        IF NOT FOUND OR v_membership_status<>'active'
           OR v_membership_id IS DISTINCT FROM v_recipient.membership_id
           OR v_membership_version IS DISTINCT FROM v_recipient.membership_version THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;

        IF v_recipient.resolver_policy_key='designated_active_member_admin' THEN
            SELECT a.id,s.id,g.id,eg.id
              INTO v_assignment_id,v_scope_assignment_id,v_domain_grant_id,v_elevated_grant_id
              FROM public.workspace_member_access_assignments a
              JOIN public.workspace_access_scope_assignments s
                ON s.assignment_id=a.id AND s.id=v_recipient.access_scope_assignment_id
              JOIN public.workspace_domain_access_grants g
                ON g.assignment_id=a.id AND g.scope_assignment_id=s.id AND g.id=v_recipient.domain_access_grant_id
              JOIN public.workspace_elevated_permission_grants eg
                ON eg.assignment_id=a.id AND eg.scope_assignment_id=s.id AND eg.id=v_recipient.elevated_permission_grant_id
             WHERE a.id=v_recipient.access_assignment_id AND a.workspace_id=v_event.workspace_id
               AND a.membership_id=v_recipient.membership_id AND a.status='active'
               AND (a.starts_at IS NULL OR a.starts_at<=now()) AND (a.expires_at IS NULL OR a.expires_at>now())
               AND s.workspace_id=v_event.workspace_id AND s.scope_kind='workspace'
               AND s.resource_kind IS NULL AND s.resource_id IS NULL
               AND (s.effective_at IS NULL OR s.effective_at<=now()) AND (s.expires_at IS NULL OR s.expires_at>now())
               AND g.workspace_id=v_event.workspace_id AND g.domain_key='administration'
               AND g.access_level IN ('read_only','operating') AND g.status='active'
               AND (g.expires_at IS NULL OR g.expires_at>now())
               AND eg.workspace_id=v_event.workspace_id AND eg.domain_key='administration'
               AND eg.action_key='administer' AND eg.status='active'
               AND (eg.effective_at IS NULL OR eg.effective_at<=now()) AND (eg.expires_at IS NULL OR eg.expires_at>now())
             FOR SHARE OF a,s,g,eg;
            IF v_assignment_id IS NULL
               OR v_assignment_id IS DISTINCT FROM v_recipient.access_assignment_id
               OR v_scope_assignment_id IS DISTINCT FROM v_recipient.access_scope_assignment_id
               OR v_domain_grant_id IS DISTINCT FROM v_recipient.domain_access_grant_id
               OR v_elevated_grant_id IS DISTINCT FROM v_recipient.elevated_permission_grant_id THEN
                v_suppressed:=v_suppressed+1; CONTINUE;
            END IF;
        END IF;

        SELECT COALESCE(p.notifications_enabled,true),COALESCE(p.in_app_enabled,true)
          INTO v_workspace_notifications,v_workspace_in_app
          FROM public.ttl_workspace_notification_policies_v2 p
         WHERE p.workspace_id=v_event.workspace_id
         FOR SHARE OF p;
        IF NOT FOUND THEN v_workspace_notifications:=true; v_workspace_in_app:=true; END IF;
        SELECT COALESCE(p.in_app_enabled,true) INTO v_user_in_app
          FROM public.ttl_user_notification_preferences_v2 p
         WHERE p.workspace_id=v_event.workspace_id AND p.user_id=v_recipient.recipient_user_id
         FOR SHARE OF p;
        IF NOT FOUND THEN v_user_in_app:=true; END IF;
        IF NOT v_workspace_notifications OR NOT v_workspace_in_app OR NOT v_user_in_app THEN
            v_suppressed:=v_suppressed+1; CONTINUE;
        END IF;

        INSERT INTO public.ttl_notifications_inbox_v2 (
            workspace_id,receipt_id,recipient_user_id,template_key,title_text,summary_text,in_app_visible,recipient_state
        ) VALUES (
            v_event.workspace_id,v_receipt_id,v_recipient.recipient_user_id,'workspace_notice_v1',v_title,v_summary,true,'UNREAD'
        ) ON CONFLICT (workspace_id,receipt_id,recipient_user_id) DO NOTHING;
        GET DIAGNOSTICS v_rows=ROW_COUNT;
        IF v_rows=1 THEN v_created:=v_created+1; ELSE v_existing:=v_existing+1; END IF;
    END LOOP;


    v_processed_total:=v_event.processed_recipient_count+v_page_count;
    v_projected_total:=v_event.projected_recipient_count+v_created+v_existing;
    v_suppressed_total:=v_event.suppressed_recipient_count+v_suppressed;
    IF v_processed_total>v_event.recipient_snapshot_count
       OR v_processed_total<>v_projected_total+v_suppressed_total THEN
        RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_PROGRESS_ACCOUNTING_INVALID' USING ERRCODE='23514';
    END IF;
    v_remaining:=v_event.recipient_snapshot_count-v_processed_total;

    IF v_remaining=0 THEN
        v_result:=CASE WHEN v_projected_total>0 THEN 'PROJECTED' ELSE 'SUPPRESSED' END;
        UPDATE public.ttl_notification_source_event_outbox_v2
           SET projection_status=v_result,
               processed_recipient_count=v_processed_total,
               last_projected_recipient_user_id=COALESCE(v_page_last_user_id,last_projected_recipient_user_id),
               projected_recipient_count=v_projected_total,
               suppressed_recipient_count=v_suppressed_total,
               projected_at=now(),terminal_at=now(),
               lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=now()
         WHERE source_outbox_event_id=v_event.source_outbox_event_id;
    ELSE
        IF v_page_count=0 THEN
            RAISE EXCEPTION 'NOTIFICATIONS_SOURCE_PROJECTOR_SNAPSHOT_CURSOR_GAP' USING ERRCODE='23514';
        END IF;
        v_result:='MORE_REMAINING';
        UPDATE public.ttl_notification_source_event_outbox_v2
           SET processed_recipient_count=v_processed_total,
               last_projected_recipient_user_id=v_page_last_user_id,
               projected_recipient_count=v_projected_total,
               suppressed_recipient_count=v_suppressed_total,
               updated_at=now()
         WHERE source_outbox_event_id=v_event.source_outbox_event_id;
    END IF;
    RETURN QUERY SELECT v_result,v_created,v_existing,v_suppressed,v_processed_total,v_remaining;
END;
$function$

ALTER FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  OWNER TO neondb_owner;

DROP TRIGGER IF EXISTS trg_ttl_notifications_after_feedback_submission_v2
  ON public.ttl_feedback_events_v1;
DROP TRIGGER IF EXISTS trg_ttl_notifications_feedback_after_submission_v2
  ON public.ttl_feedback_events_v1;
CREATE TRIGGER trg_ttl_notifications_feedback_after_submission_v2
AFTER INSERT ON public.ttl_feedback_events_v1
FOR EACH ROW
WHEN (NEW.event_code='SUBMITTED' AND NEW.actor_kind='CUSTOMER'
  AND NEW.visibility_class='CUSTOMER_VISIBLE')
EXECUTE FUNCTION public.ttl_notifications_feedback_after_submission_v2();

REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)
  TO ttl_notifications_source_projector;
REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  FROM PUBLIC,ttl_app_runtime,ttl_notifications_dispatcher_worker;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)
  TO ttl_notifications_source_projector;

COMMIT;
