-- TTL Notifications 02B-04C IEAN source publishers.
-- ADDITIVE ONLY: creates four new functions and grants narrowly scoped EXECUTE.
-- It does not alter or replace existing tables, constraints, triggers, RLS policies,
-- role attributes, role memberships, Notification projector functions, or source data.
-- Execute once, as neondb_owner, after the matching read-only preflight passes.

BEGIN;

DO $preflight$
DECLARE
    v_constraint text;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_WRONG_DATABASE: expected neondb, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_OWNER_ROLE_REQUIRED';
    END IF;
    IF to_regclass('public.iean_submissions') IS NULL
       OR to_regclass('public.iean_evidence_requests') IS NULL
       OR to_regclass('public.iean_submission_sessions') IS NULL
       OR to_regclass('public.iean_invitations') IS NULL
       OR to_regclass('public.audit_events') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL
       OR to_regclass('public.ttl_notification_source_event_outbox_v2') IS NULL
       OR to_regclass('public.ttl_notification_source_event_recipients_v2') IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_REQUIRED_TABLE_MISSING';
    END IF;
    -- Fail closed if any source column used by the publishers differs from the
    -- inspected IEAN/audit/membership contract. These checks are metadata-only.
    IF EXISTS (
        SELECT 1
          FROM (VALUES
            ('iean_submissions','submission_id'),('iean_submissions','request_id'),
            ('iean_submissions','participant_id'),('iean_submissions','status'),
            ('iean_submissions','canonicalization_state'),('iean_submissions','canonical_evidence_id'),
            ('iean_submissions','updated_at'),('iean_submissions','artifact_metadata_json'),
            ('iean_evidence_requests','request_id'),('iean_evidence_requests','workspace_id'),
            ('iean_evidence_requests','requested_by_user_id'),('iean_evidence_requests','participant_id'),
            ('iean_evidence_requests','status'),
            ('iean_submission_sessions','session_id'),('iean_submission_sessions','invitation_id'),
            ('iean_submission_sessions','participant_id'),('iean_submission_sessions','status'),
            ('iean_submission_sessions','completed_at'),
            ('iean_invitations','invitation_id'),('iean_invitations','request_id'),
            ('iean_invitations','participant_id'),
            ('audit_events','id'),('audit_events','provenance_scope'),('audit_events','workspace_id'),
            ('audit_events','event_type'),('audit_events','entity_type'),('audit_events','entity_id'),
            ('audit_events','actor_id'),('audit_events','new_state'),('audit_events','created_at'),
            ('workspace_memberships','id'),('workspace_memberships','workspace_id'),
            ('workspace_memberships','user_id'),('workspace_memberships','membership_version'),
            ('workspace_memberships','membership_status'),
            ('ttl_notification_source_event_outbox_v2','source_outbox_event_id'),
            ('ttl_notification_source_event_outbox_v2','workspace_id'),
            ('ttl_notification_source_event_outbox_v2','source_domain'),
            ('ttl_notification_source_event_outbox_v2','source_event_id'),
            ('ttl_notification_source_event_outbox_v2','idempotency_key'),
            ('ttl_notification_source_event_outbox_v2','schema_version'),
            ('ttl_notification_source_event_outbox_v2','source_event_type'),
            ('ttl_notification_source_event_outbox_v2','source_entity_type'),
            ('ttl_notification_source_event_outbox_v2','source_entity_id'),
            ('ttl_notification_source_event_outbox_v2','occurred_at'),
            ('ttl_notification_source_event_outbox_v2','actor_kind'),
            ('ttl_notification_source_event_outbox_v2','actor_id'),
            ('ttl_notification_source_event_outbox_v2','severity'),
            ('ttl_notification_source_event_outbox_v2','visibility_class'),
            ('ttl_notification_source_event_outbox_v2','correlation_id'),
            ('ttl_notification_source_event_outbox_v2','causation_id'),
            ('ttl_notification_source_event_outbox_v2','safe_context_json'),
            ('ttl_notification_source_event_outbox_v2','payload_sha256'),
            ('ttl_notification_source_event_outbox_v2','recipient_policy_key'),
            ('ttl_notification_source_event_outbox_v2','resolver_version'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_sha256'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_count'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_inserted_count'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_sealed_at'),
            ('ttl_notification_source_event_outbox_v2','projection_status'),
            ('ttl_notification_source_event_recipients_v2','workspace_id'),
            ('ttl_notification_source_event_recipients_v2','source_outbox_event_id'),
            ('ttl_notification_source_event_recipients_v2','recipient_user_id'),
            ('ttl_notification_source_event_recipients_v2','membership_id'),
            ('ttl_notification_source_event_recipients_v2','membership_version'),
            ('ttl_notification_source_event_recipients_v2','resolver_policy_key'),
            ('ttl_notification_source_event_recipients_v2','resolver_version'),
            ('ttl_notification_source_event_recipients_v2','resolution_method'),
            ('ttl_notification_source_event_recipients_v2','resolution_provenance_json'),
            ('ttl_notification_source_event_recipients_v2','resolved_at'),
            ('ttl_notification_source_event_recipients_v2','snapshot_sha256')
          ) AS required(table_name,column_name)
         WHERE NOT EXISTS (
             SELECT 1 FROM information_schema.columns c
              WHERE c.table_schema='public'
                AND c.table_name=required.table_name
                AND c.column_name=required.column_name
         )
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_REQUIRED_SOURCE_COLUMN_MISSING';
    END IF;
    IF NOT has_table_privilege('neondb_owner','public.iean_submissions','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_evidence_requests','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_submission_sessions','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_invitations','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.audit_events','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_memberships','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR NOT has_function_privilege('neondb_owner','public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)','EXECUTE')
       OR NOT has_function_privilege('neondb_owner','public.ttl_notifications_source_projector_assert_caller_v2()','EXECUTE')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR NOT has_schema_privilege('neondb_owner','public','USAGE')
       OR NOT has_schema_privilege('ttl_app_runtime','public','USAGE')
       OR NOT has_schema_privilege('ttl_notifications_source_projector','public','USAGE')
       OR NOT has_schema_privilege('neondb_owner','public','CREATE')
       OR has_schema_privilege('ttl_app_runtime','public','CREATE')
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL
       OR to_regprocedure('pg_catalog.pg_input_is_valid(text,text)') IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_DEFINER_PRIVILEGE_OR_RUNTIME_FUNCTION_CONTRACT_MISMATCH';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin AND NOT rolbypassrls)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector' AND NOT rolcanlogin AND NOT rolbypassrls)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector_worker' AND NOT rolcanlogin AND NOT rolbypassrls)
       OR NOT pg_has_role('ttl_notifications_source_projector_worker','ttl_notifications_source_projector','MEMBER') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_RUNTIME_ROLE_STATE_UNEXPECTED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
           AND c.relrowsecurity AND c.relforcerowsecurity
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_recipients_v2'
           AND c.relrowsecurity AND c.relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_SOURCE_TABLE_RLS_STATE_UNEXPECTED';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','UPDATE') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_DIRECT_APP_TABLE_PRIVILEGES_UNEXPECTED';
    END IF;
    IF to_regprocedure('public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)') IS NULL
       OR to_regprocedure('public.ttl_notifications_source_projector_assert_caller_v2()') IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_REQUIRED_TRUSTED_HELPER_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public'
           AND p.proname IN (
               'ttl_notifications_iean_append_event_internal_v2',
               'ttl_notifications_iean_append_submission_v2',
               'ttl_notifications_iean_append_review_v2',
               'ttl_notifications_iean_reconcile_v2'
           )
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_NEW_FUNCTION_NAME_ALREADY_EXISTS_STOP_AND_REVIEW';
    END IF;

    SELECT pg_get_constraintdef(con.oid)
      INTO v_constraint
      FROM pg_constraint con
      JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
       AND con.conname='ck_ttl_notification_source_event_domain_type_v2';
    IF v_constraint IS NULL
       OR position('EVIDENCE_REQUEST_SUBMISSION_RECEIVED' IN v_constraint)=0
       OR position('EVIDENCE_SUBMISSION_REVIEWED' IN v_constraint)=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_EXISTING_EVENT_TYPE_CONSTRAINT_MISMATCH';
    END IF;
    SELECT pg_get_constraintdef(con.oid)
      INTO v_constraint
      FROM pg_constraint con
      JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
       AND con.conname='ck_ttl_notification_source_event_actor_v2';
    IF v_constraint IS NULL
       OR position('administration_iean_submission_service' IN v_constraint)=0
       OR position('INTERNAL_USER' IN v_constraint)=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_EXISTING_ACTOR_CONSTRAINT_MISMATCH';
    END IF;
    SELECT pg_get_constraintdef(con.oid)
      INTO v_constraint
      FROM pg_constraint con
      JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
       AND con.conname='ck_ttl_notification_source_event_recipient_policy_pair_v2';
    IF v_constraint IS NULL
       OR position('request_owner_or_assigned_reviewer' IN v_constraint)=0
       OR position('request_owner_or_designated_internal_owner' IN v_constraint)=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_EXISTING_RECIPIENT_POLICY_CONSTRAINT_MISMATCH';
    END IF;
END;
$preflight$;

-- Private, owner-only implementation. It derives the request owner membership
-- inside the database and appends the immutable event + recipient snapshot + seal
-- in one transaction. No user identity or recipient value comes from HTTP input.
CREATE FUNCTION public.ttl_notifications_iean_append_event_internal_v2(
    p_workspace_id integer,
    p_source_event_id character varying,
    p_idempotency_key character varying,
    p_event_type character varying,
    p_source_entity_id character varying,
    p_occurred_at timestamp with time zone,
    p_actor_kind character varying,
    p_actor_id character varying,
    p_severity character varying,
    p_correlation_id character varying,
    p_causation_id character varying,
    p_recipient_policy_key character varying,
    p_request_owner_user_id integer
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_resolver_version varchar(64) := 'iean_request_owner_v1';
    v_membership_id integer;
    v_membership_version integer;
    v_recipient_user_id integer;
    v_recipient_count integer := 0;
    v_resolution_method varchar(64);
    v_resolved_at timestamptz := clock_timestamp();
    v_resolved_at_text text;
    v_recipient_material jsonb;
    v_snapshot_material jsonb := '[]'::jsonb;
    v_recipient_hash varchar(64);
    v_snapshot_hash varchar(64);
    v_occurred_at_text text;
    v_envelope jsonb;
    v_payload_hash varchar(64);
    v_outbox_event_id uuid;
    v_existing public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_existing_by_key public.ttl_notification_source_event_outbox_v2%ROWTYPE;
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_INTERNAL_CALLER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_workspace_id IS NULL OR p_workspace_id<=0
       OR p_source_event_id IS NULL OR length(btrim(p_source_event_id)) NOT BETWEEN 1 AND 128
       OR p_idempotency_key IS NULL OR p_idempotency_key !~ '^[A-Za-z0-9._:-]{1,160}$'
       OR p_source_entity_id IS NULL OR length(btrim(p_source_entity_id)) NOT BETWEEN 1 AND 128
       OR p_occurred_at IS NULL
       OR p_correlation_id IS NULL OR length(btrim(p_correlation_id)) NOT BETWEEN 1 AND 128
       OR p_causation_id IS NULL OR length(btrim(p_causation_id)) NOT BETWEEN 1 AND 128
       OR p_request_owner_user_id IS NOT NULL AND p_request_owner_user_id<=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_SOURCE_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    IF p_event_type='EVIDENCE_REQUEST_SUBMISSION_RECEIVED' THEN
        IF p_actor_kind IS DISTINCT FROM 'SERVICE'
           OR p_actor_id IS DISTINCT FROM 'administration_iean_submission_service'
           OR p_severity IS DISTINCT FROM 'INFO'
           OR p_recipient_policy_key IS DISTINCT FROM 'request_owner_or_assigned_reviewer' THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_REGISTRATION_ENVELOPE_INVALID' USING ERRCODE='23514';
        END IF;
    ELSIF p_event_type='EVIDENCE_SUBMISSION_REVIEWED' THEN
        IF p_actor_kind IS DISTINCT FROM 'INTERNAL_USER'
           OR p_severity IS NULL OR p_severity NOT IN ('INFO','LOW','MEDIUM')
           OR p_recipient_policy_key IS DISTINCT FROM 'request_owner_or_designated_internal_owner' THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_ENVELOPE_INVALID' USING ERRCODE='23514';
        END IF;
        -- Validate syntax before the separate bounded cast; do not place a CASE
        -- expression with THEN inside a PL/pgSQL IF condition.
        IF COALESCE(p_actor_id,'') !~ '^[1-9][0-9]{0,9}$' THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_ACTOR_ID_INVALID' USING ERRCODE='23514';
        END IF;
        IF p_actor_id::bigint>2147483647 THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_ACTOR_ID_INVALID' USING ERRCODE='23514';
        END IF;
    ELSE
        RAISE EXCEPTION 'IEAN_NOTIFICATION_EVENT_TYPE_UNSUPPORTED' USING ERRCODE='22023';
    END IF;

    -- Exact source identity and idempotency-key replay returns the first sealed
    -- event even if the request owner's membership changes after that event.
    SELECT * INTO v_existing
      FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.workspace_id=p_workspace_id AND e.source_domain='administration'
       AND e.source_event_id=p_source_event_id
     FOR UPDATE;
    SELECT * INTO v_existing_by_key
      FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.workspace_id=p_workspace_id AND e.source_domain='administration'
       AND e.idempotency_key=p_idempotency_key
     FOR UPDATE;
    IF v_existing.source_outbox_event_id IS NOT NULL
       OR v_existing_by_key.source_outbox_event_id IS NOT NULL THEN
        IF v_existing.source_outbox_event_id IS NULL
           OR v_existing_by_key.source_outbox_event_id IS NULL
           OR v_existing.source_outbox_event_id IS DISTINCT FROM v_existing_by_key.source_outbox_event_id
           OR v_existing.source_event_id IS DISTINCT FROM p_source_event_id
           OR v_existing.idempotency_key IS DISTINCT FROM p_idempotency_key
           OR v_existing.source_domain IS DISTINCT FROM 'administration'
           OR v_existing.schema_version IS DISTINCT FROM 1
           OR v_existing.source_event_type IS DISTINCT FROM p_event_type
           OR v_existing.source_entity_type IS DISTINCT FROM 'iean_submission'
           OR v_existing.source_entity_id IS DISTINCT FROM p_source_entity_id
           OR v_existing.occurred_at IS DISTINCT FROM p_occurred_at
           OR v_existing.actor_kind IS DISTINCT FROM p_actor_kind
           OR v_existing.actor_id IS DISTINCT FROM p_actor_id
           OR v_existing.severity IS DISTINCT FROM p_severity
           OR v_existing.visibility_class IS DISTINCT FROM 'WORKSPACE_INTERNAL'
           OR v_existing.correlation_id IS DISTINCT FROM p_correlation_id
           OR v_existing.causation_id IS DISTINCT FROM p_causation_id
           OR v_existing.safe_context_json IS DISTINCT FROM '{}'::jsonb
           OR v_existing.recipient_policy_key IS DISTINCT FROM p_recipient_policy_key
           OR v_existing.resolver_version IS DISTINCT FROM v_resolver_version
           OR v_existing.recipient_snapshot_sealed_at IS NULL
           OR v_existing.recipient_snapshot_inserted_count IS DISTINCT FROM v_existing.recipient_snapshot_count
           OR v_existing.payload_sha256 !~ '^[0-9a-f]{64}$'
           OR v_existing.recipient_snapshot_sha256 !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_SOURCE_EVENT_IDEMPOTENCY_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_existing.source_outbox_event_id;
    END IF;

    v_resolved_at_text := pg_catalog.to_char(v_resolved_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    v_occurred_at_text := pg_catalog.to_char(p_occurred_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

    -- Recipient resolution is intentionally request-owner-only. IEANEvidenceRequest
    -- has requested_by_user_id but no authoritative assigned-reviewer/owner field.
    IF p_request_owner_user_id IS NOT NULL THEN
        SELECT m.id,m.membership_version
          INTO v_membership_id,v_membership_version
          FROM public.workspace_memberships m
         WHERE m.workspace_id=p_workspace_id
           AND m.user_id=p_request_owner_user_id
           AND m.membership_status='active'
         FOR SHARE;
        IF FOUND THEN
            v_recipient_user_id := p_request_owner_user_id;
            v_recipient_count := 1;
            v_resolution_method := 'active_request_owner_membership';
            v_recipient_material := pg_catalog.jsonb_build_object(
                'workspace_id',p_workspace_id,
                'source_event_id',p_source_event_id,
                'recipient_user_id',v_recipient_user_id,
                'membership_id',v_membership_id,
                'membership_version',v_membership_version,
                'resolver_policy_key','request_owner',
                'resolver_version',v_resolver_version,
                'resolution_method',v_resolution_method,
                'resolved_at_utc',v_resolved_at_text,
                'snapshot_hash_version','postgresql_jsonb_text_sha256_v1');
            v_recipient_hash := pg_catalog.encode(
                pg_catalog.sha256(pg_catalog.convert_to(v_recipient_material::text,'UTF8')),'hex');
            v_snapshot_material := pg_catalog.jsonb_build_array(v_recipient_material);
        END IF;
    END IF;

    v_snapshot_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_snapshot_material::text,'UTF8')),'hex');
    v_envelope := pg_catalog.jsonb_build_object(
        'workspace_id',p_workspace_id,
        'source_domain','administration',
        'source_event_id',p_source_event_id,
        'idempotency_key',p_idempotency_key,
        'schema_version',1,
        'source_event_type',p_event_type,
        'source_entity_type','iean_submission',
        'source_entity_id',p_source_entity_id,
        'occurred_at_utc',v_occurred_at_text,
        'actor_kind',p_actor_kind,
        'actor_id',p_actor_id,
        'severity',p_severity,
        'visibility_class','WORKSPACE_INTERNAL',
        'correlation_id',p_correlation_id,
        'causation_id',p_causation_id,
        'safe_context_json','{}'::jsonb,
        'recipient_policy_key',p_recipient_policy_key,
        'resolver_version',v_resolver_version,
        'recipient_snapshot_sha256',v_snapshot_hash,
        'recipient_snapshot_count',v_recipient_count,
        'canonicalization_version','postgresql_jsonb_text_sha256_v1');
    v_payload_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_envelope::text,'UTF8')),'hex');

    INSERT INTO public.ttl_notification_source_event_outbox_v2 (
        workspace_id,source_domain,source_event_id,idempotency_key,schema_version,
        source_event_type,source_entity_type,source_entity_id,occurred_at,
        actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
        safe_context_json,payload_sha256,recipient_policy_key,resolver_version,
        recipient_snapshot_sha256,recipient_snapshot_count)
    VALUES (
        p_workspace_id,'administration',p_source_event_id,p_idempotency_key,1,
        p_event_type,'iean_submission',p_source_entity_id,p_occurred_at,
        p_actor_kind,p_actor_id,p_severity,'WORKSPACE_INTERNAL',p_correlation_id,p_causation_id,
        '{}'::jsonb,v_payload_hash,p_recipient_policy_key,v_resolver_version,
        v_snapshot_hash,v_recipient_count)
    ON CONFLICT DO NOTHING
    RETURNING source_outbox_event_id INTO v_outbox_event_id;

    IF v_outbox_event_id IS NULL THEN
        SELECT * INTO v_existing
          FROM public.ttl_notification_source_event_outbox_v2 e
         WHERE e.workspace_id=p_workspace_id AND e.source_domain='administration'
           AND e.source_event_id=p_source_event_id
         FOR UPDATE;
        SELECT * INTO v_existing_by_key
          FROM public.ttl_notification_source_event_outbox_v2 e
         WHERE e.workspace_id=p_workspace_id AND e.source_domain='administration'
           AND e.idempotency_key=p_idempotency_key
         FOR UPDATE;
        IF v_existing.source_outbox_event_id IS NULL
           OR v_existing_by_key.source_outbox_event_id IS NULL
           OR v_existing.source_outbox_event_id IS DISTINCT FROM v_existing_by_key.source_outbox_event_id
           OR v_existing.workspace_id IS DISTINCT FROM p_workspace_id
           OR v_existing.source_domain IS DISTINCT FROM 'administration'
           OR v_existing.source_event_id IS DISTINCT FROM p_source_event_id
           OR v_existing.idempotency_key IS DISTINCT FROM p_idempotency_key
           OR v_existing.schema_version IS DISTINCT FROM 1
           OR v_existing.source_event_type IS DISTINCT FROM p_event_type
           OR v_existing.source_entity_type IS DISTINCT FROM 'iean_submission'
           OR v_existing.source_entity_id IS DISTINCT FROM p_source_entity_id
           OR v_existing.occurred_at IS DISTINCT FROM p_occurred_at
           OR v_existing.actor_kind IS DISTINCT FROM p_actor_kind
           OR v_existing.actor_id IS DISTINCT FROM p_actor_id
           OR v_existing.severity IS DISTINCT FROM p_severity
           OR v_existing.visibility_class IS DISTINCT FROM 'WORKSPACE_INTERNAL'
           OR v_existing.correlation_id IS DISTINCT FROM p_correlation_id
           OR v_existing.causation_id IS DISTINCT FROM p_causation_id
           OR v_existing.safe_context_json IS DISTINCT FROM '{}'::jsonb
           OR v_existing.recipient_policy_key IS DISTINCT FROM p_recipient_policy_key
           OR v_existing.resolver_version IS DISTINCT FROM v_resolver_version
           OR v_existing.recipient_snapshot_sealed_at IS NULL
           OR v_existing.recipient_snapshot_inserted_count IS DISTINCT FROM v_existing.recipient_snapshot_count
           OR v_existing.payload_sha256 !~ '^[0-9a-f]{64}$'
           OR v_existing.recipient_snapshot_sha256 !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_SOURCE_EVENT_CONCURRENT_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_existing.source_outbox_event_id;
    END IF;

    IF v_recipient_count=1 THEN
        INSERT INTO public.ttl_notification_source_event_recipients_v2 (
            workspace_id,source_outbox_event_id,recipient_user_id,membership_id,membership_version,
            resolver_policy_key,resolver_version,resolution_method,resolution_provenance_json,
            resolved_at,snapshot_sha256)
        VALUES (
            p_workspace_id,v_outbox_event_id,v_recipient_user_id,v_membership_id,v_membership_version,
            'request_owner',v_resolver_version,v_resolution_method,'{}'::jsonb,
            v_resolved_at,v_recipient_hash);
    END IF;

    PERFORM public.ttl_notifications_source_event_seal_recipient_snapshot_v2(v_outbox_event_id);
    RETURN v_outbox_event_id;
END;
$function$;

-- External-session publisher. A normal API login may call this only while the
-- exact IEAN request/session/participant scope is active; internal workspace
-- identity is absent in this external flow. The row itself must already be fully
-- canonicalized and the request registered.
CREATE FUNCTION public.ttl_notifications_iean_append_submission_v2(
    p_submission_id character varying
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_request_id varchar(64);
    v_submission_id varchar(64);
    v_participant_id varchar(64);
    v_requester_user_id integer;
    v_submission_status varchar(64);
    v_canonicalization_state varchar(64);
    v_canonical_evidence_id varchar(128);
    v_submission_occurred_at timestamptz;
    v_request_status varchar(48);
    v_session_id varchar(64);
    v_session_status varchar(32);
    v_session_completed_at timestamptz;
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','neondb_owner') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_APP_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF p_submission_id IS NULL OR length(btrim(p_submission_id)) NOT BETWEEN 1 AND 64 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_SUBMISSION_ID_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT r.workspace_id,r.request_id,s.submission_id,s.participant_id,
           r.requested_by_user_id,s.status,s.canonicalization_state,s.canonical_evidence_id,
           s.updated_at,r.status,(s.artifact_metadata_json #>> '{iean,session_id}'),
           ss.status,ss.completed_at
      INTO v_workspace_id,v_request_id,v_submission_id,v_participant_id,
           v_requester_user_id,v_submission_status,v_canonicalization_state,v_canonical_evidence_id,
           v_submission_occurred_at,v_request_status,v_session_id,
           v_session_status,v_session_completed_at
      FROM public.iean_submissions s
      JOIN public.iean_evidence_requests r
        ON r.request_id=s.request_id AND r.workspace_id>0
       AND r.participant_id=s.participant_id
      JOIN public.iean_submission_sessions ss
        ON ss.session_id=(s.artifact_metadata_json #>> '{iean,session_id}')
       AND ss.participant_id=s.participant_id
      JOIN public.iean_invitations i
        ON i.invitation_id=ss.invitation_id
       AND i.request_id=r.request_id
       AND i.participant_id=s.participant_id
     WHERE s.submission_id=p_submission_id
     FOR SHARE OF s,r,ss,i;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_REGISTERED_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_submission_status IS DISTINCT FROM 'CANONICALIZED'
       OR v_canonicalization_state IS DISTINCT FROM 'REGISTERED'
       OR NULLIF(btrim(v_canonical_evidence_id),'') IS NULL
       OR v_request_status IS DISTINCT FROM 'REGISTERED'
       OR v_session_status IS DISTINCT FROM 'COMPLETED'
       OR v_session_completed_at IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_SOURCE_NOT_CANONICALLY_REGISTERED' USING ERRCODE='55000';
    END IF;

    IF session_user='ttl_app_runtime' THEN
        IF NULLIF(current_setting('ttl.user_id',true),'') IS NOT NULL
           OR NULLIF(current_setting('ttl.workspace_id',true),'') IS NOT NULL
           OR NULLIF(current_setting('ttl.iean_request_id',true),'') IS DISTINCT FROM v_request_id
           OR NULLIF(current_setting('ttl.iean_session_id',true),'') IS DISTINCT FROM v_session_id
           OR NULLIF(current_setting('ttl.iean_participant_id',true),'') IS DISTINCT FROM v_participant_id THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_EXTERNAL_SCOPE_MISMATCH' USING ERRCODE='42501';
        END IF;
    END IF;

    RETURN public.ttl_notifications_iean_append_event_internal_v2(
        v_workspace_id,
        'iean-submission:'||v_submission_id,
        'iean-submission:'||v_submission_id,
        'EVIDENCE_REQUEST_SUBMISSION_RECEIVED',
        v_submission_id,
        v_submission_occurred_at,
        'SERVICE',
        'administration_iean_submission_service',
        'INFO',
        v_request_id,
        v_submission_id,
        'request_owner_or_assigned_reviewer',
        v_requester_user_id);
END;
$function$;

-- Internal review publisher. It accepts only the returned ID of an immutable,
-- committed audit row matching the IEAN submission/workspace and a finite review
-- disposition. The notification body never receives the reviewer note.
CREATE FUNCTION public.ttl_notifications_iean_append_review_v2(
    p_audit_event_id integer
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_request_id varchar(64);
    v_submission_id varchar(64);
    v_requester_user_id integer;
    v_audit_scope varchar(24);
    v_audit_workspace_id varchar(64);
    v_audit_event_type varchar;
    v_audit_entity_type varchar;
    v_audit_entity_id varchar;
    v_actor_id varchar(128);
    v_decision text;
    v_severity varchar(16);
    v_occurred_at timestamptz;
    v_context_workspace_id text;
    v_context_user_id text;
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','neondb_owner') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_APP_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF p_audit_event_id IS NULL OR p_audit_event_id<=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_AUDIT_ID_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT r.workspace_id,r.request_id,s.submission_id,r.requested_by_user_id,
           a.provenance_scope,a.workspace_id,a.event_type,a.entity_type,a.entity_id,
           a.actor_id,CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                       THEN a.new_state::jsonb->>'decision' ELSE NULL END,a.created_at
      INTO v_workspace_id,v_request_id,v_submission_id,v_requester_user_id,
           v_audit_scope,v_audit_workspace_id,v_audit_event_type,v_audit_entity_type,
           v_audit_entity_id,v_actor_id,v_decision,v_occurred_at
      FROM public.audit_events a
      JOIN public.iean_submissions s ON s.submission_id=a.entity_id
      JOIN public.iean_evidence_requests r
        ON r.request_id=s.request_id AND r.workspace_id>0
       AND r.participant_id=s.participant_id
     WHERE a.id=p_audit_event_id
     FOR SHARE OF a,s,r;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_AUDIT_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_audit_scope IS DISTINCT FROM 'WORKSPACE'
       OR v_audit_workspace_id IS DISTINCT FROM v_workspace_id::text
       OR v_audit_event_type IS DISTINCT FROM 'iean_submission_reviewed'
       OR v_audit_entity_type IS DISTINCT FROM 'iean_submission'
       OR v_audit_entity_id IS DISTINCT FROM v_submission_id
       OR v_decision IS NULL
       OR v_decision NOT IN ('ACCEPTED','REJECTED','MORE_INFORMATION_REQUIRED') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_AUDIT_BINDING_INVALID' USING ERRCODE='23514';
    END IF;
    IF COALESCE(v_actor_id,'') !~ '^[1-9][0-9]{0,9}$' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_AUDIT_ACTOR_ID_INVALID' USING ERRCODE='23514';
    END IF;
    IF v_actor_id::bigint>2147483647 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_AUDIT_ACTOR_ID_INVALID' USING ERRCODE='23514';
    END IF;

    -- Review disposition is audit content, not a notification-severity policy.
    v_severity := 'INFO';

    IF session_user='ttl_app_runtime' THEN
        v_context_workspace_id := NULLIF(current_setting('ttl.workspace_id',true),'');
        v_context_user_id := NULLIF(current_setting('ttl.user_id',true),'');
        IF v_context_workspace_id IS DISTINCT FROM v_workspace_id::text
           OR v_context_user_id IS DISTINCT FROM v_actor_id THEN
            RAISE EXCEPTION 'IEAN_NOTIFICATION_REVIEW_ACTOR_SCOPE_MISMATCH' USING ERRCODE='42501';
        END IF;
    END IF;

    RETURN public.ttl_notifications_iean_append_event_internal_v2(
        v_workspace_id,
        'iean-review-audit:'||p_audit_event_id::text,
        'iean-review-audit:'||p_audit_event_id::text,
        'EVIDENCE_SUBMISSION_REVIEWED',
        v_submission_id,
        v_occurred_at,
        'INTERNAL_USER',
        v_actor_id,
        v_severity,
        v_request_id,
        'iean-review-audit:'||p_audit_event_id::text,
        'request_owner_or_designated_internal_owner',
        v_requester_user_id);
END;
$function$;

-- Dormant reconciliation entry point for the future source-projector application
-- process. It may repair missed app-side appends, but it does not start or activate
-- that process and it never changes source IEAN/audit records.
CREATE FUNCTION public.ttl_notifications_iean_reconcile_v2(
    p_batch_limit integer DEFAULT 50
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '15s'
AS $function$
DECLARE
    v_row record;
    v_scanned integer := 0;
    v_appended integer := 0;
    v_failed integer := 0;
    v_remaining integer;
    v_severity varchar(16);
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_limit IS NULL OR p_batch_limit NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATION_RECONCILIATION_LIMIT_INVALID' USING ERRCODE='22023';
    END IF;

    FOR v_row IN
        SELECT s.submission_id,r.workspace_id,r.request_id,r.requested_by_user_id,
               s.updated_at AS occurred_at
          FROM public.iean_submissions s
          JOIN public.iean_evidence_requests r
            ON r.request_id=s.request_id AND r.workspace_id>0
           AND r.participant_id=s.participant_id
          JOIN public.iean_submission_sessions ss
            ON ss.session_id=(s.artifact_metadata_json #>> '{iean,session_id}')
           AND ss.participant_id=s.participant_id
          JOIN public.iean_invitations i
            ON i.invitation_id=ss.invitation_id
           AND i.request_id=r.request_id
           AND i.participant_id=s.participant_id
         WHERE s.status='CANONICALIZED'
           AND s.canonicalization_state='REGISTERED'
           AND NULLIF(btrim(s.canonical_evidence_id),'') IS NOT NULL
           AND r.status='REGISTERED'
           AND ss.status='COMPLETED'
           AND ss.completed_at IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM public.ttl_notification_source_event_outbox_v2 e
                WHERE e.workspace_id=r.workspace_id AND e.source_domain='administration'
                  AND e.source_event_id='iean-submission:'||s.submission_id)
         ORDER BY s.updated_at,s.submission_id
         LIMIT p_batch_limit
         FOR UPDATE OF s SKIP LOCKED
    LOOP
        v_scanned := v_scanned+1;
        BEGIN
            PERFORM public.ttl_notifications_iean_append_event_internal_v2(
                v_row.workspace_id,
                'iean-submission:'||v_row.submission_id,
                'iean-submission:'||v_row.submission_id,
                'EVIDENCE_REQUEST_SUBMISSION_RECEIVED',
                v_row.submission_id,
                v_row.occurred_at,
                'SERVICE',
                'administration_iean_submission_service',
                'INFO',
                v_row.request_id,
                v_row.submission_id,
                'request_owner_or_assigned_reviewer',
                v_row.requested_by_user_id);
            v_appended := v_appended+1;
        EXCEPTION WHEN OTHERS THEN
            v_failed := v_failed+1;
        END;
    END LOOP;

    v_remaining := p_batch_limit-v_scanned;
    IF v_remaining>0 THEN
        FOR v_row IN
            SELECT a.id,r.workspace_id AS workspace_id,a.actor_id,
                   a.created_at AS occurred_at,s.submission_id,r.request_id,r.requested_by_user_id
              FROM public.audit_events a
              JOIN public.iean_submissions s ON s.submission_id=a.entity_id
              JOIN public.iean_evidence_requests r
                ON r.request_id=s.request_id AND r.workspace_id>0
               AND r.participant_id=s.participant_id
             WHERE a.provenance_scope='WORKSPACE'
               AND a.workspace_id ~ '^[1-9][0-9]{0,9}$'
               AND a.workspace_id=r.workspace_id::text
               AND a.event_type='iean_submission_reviewed'
               AND a.entity_type='iean_submission'
               AND a.entity_id=s.submission_id
               AND COALESCE(a.actor_id,'') ~ '^[1-9][0-9]{0,9}$'
               AND CASE WHEN pg_catalog.pg_input_is_valid(a.new_state,'jsonb')
                        THEN (a.new_state::jsonb->>'decision') IN ('ACCEPTED','REJECTED','MORE_INFORMATION_REQUIRED')
                        ELSE false END
               AND NOT EXISTS (
                   SELECT 1 FROM public.ttl_notification_source_event_outbox_v2 e
                    WHERE e.workspace_id=r.workspace_id AND e.source_domain='administration'
                      AND e.source_event_id='iean-review-audit:'||a.id::text)
             ORDER BY a.created_at,a.id
             LIMIT v_remaining
             FOR UPDATE OF a SKIP LOCKED
        LOOP
            v_scanned := v_scanned+1;
            -- Keep severity neutral; the decision remains in the authoritative audit row.
            v_severity := 'INFO';
            BEGIN
                PERFORM public.ttl_notifications_iean_append_event_internal_v2(
                    v_row.workspace_id,
                    'iean-review-audit:'||v_row.id::text,
                    'iean-review-audit:'||v_row.id::text,
                    'EVIDENCE_SUBMISSION_REVIEWED',
                    v_row.submission_id,
                    v_row.occurred_at,
                    'INTERNAL_USER',
                    v_row.actor_id,
                    v_severity,
                    v_row.request_id,
                    'iean-review-audit:'||v_row.id::text,
                    'request_owner_or_designated_internal_owner',
                    v_row.requested_by_user_id);
                v_appended := v_appended+1;
            EXCEPTION WHEN OTHERS THEN
                v_failed := v_failed+1;
            END;
        END LOOP;
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'batch_limit',p_batch_limit,
        'scanned',v_scanned,
        'appended_or_already_present',v_appended,
        'failed',v_failed,
        'source_domain','administration',
        'registration_event_type','EVIDENCE_REQUEST_SUBMISSION_RECEIVED',
        'review_event_type','EVIDENCE_SUBMISSION_REVIEWED');
END;
$function$;

-- Remove default PUBLIC execution and grant only the required application entry
-- points. The shared append helper remains owner-only. Reconciliation is granted
-- to the existing source-projector group; its worker role remains NOLOGIN.
REVOKE ALL ON FUNCTION public.ttl_notifications_iean_append_event_internal_v2(
    integer,character varying,character varying,character varying,character varying,
    timestamp with time zone,character varying,character varying,character varying,
    character varying,character varying,character varying,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_iean_append_submission_v2(character varying) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_iean_append_review_v2(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_iean_reconcile_v2(integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_notifications_iean_append_submission_v2(character varying)
    TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_iean_append_review_v2(integer)
    TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_iean_reconcile_v2(integer)
    TO ttl_notifications_source_projector;

COMMIT;
