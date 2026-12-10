-- TTL Notifications 02B-04D — Workspace Membership / Roles source publishers.
-- ADDITIVE ONLY: creates private SQL helpers, four typed append entry points, and
-- one bounded/dormant reconciliation entry point. No table, constraint, index,
-- trigger, RLS policy, role attribute, role membership, grant matrix, or source row
-- is changed. Run only on the dedicated Notifications acceptance branch after the
-- read-only preflight has passed. Apply as neondb_owner.

BEGIN;

DO $apply_preconditions$
DECLARE
    v_constraint text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION '02B_04D_EXPECTED_NEONDB_AS_NEONDB_OWNER';
    END IF;
    IF to_regclass('public.workspace_invites') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL
       OR to_regclass('public.workspace_member_access_assignments') IS NULL
       OR to_regclass('public.workspace_access_scope_assignments') IS NULL
       OR to_regclass('public.workspace_domain_access_grants') IS NULL
       OR to_regclass('public.workspace_elevated_permission_grants') IS NULL
       OR to_regclass('public.workspace_founder_bootstraps_v2') IS NULL
       OR to_regclass('public.audit_events') IS NULL
       OR to_regclass('public.ttl_notification_source_event_outbox_v2') IS NULL
       OR to_regclass('public.ttl_notification_source_event_recipients_v2') IS NULL THEN
        RAISE EXCEPTION '02B_04D_REQUIRED_SOURCE_OR_NOTIFICATION_TABLE_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)') IS NULL
       OR to_regprocedure('public.ttl_notifications_source_projector_assert_caller_v2()') IS NULL
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL
       OR to_regprocedure('pg_catalog.pg_input_is_valid(text,text)') IS NULL THEN
        RAISE EXCEPTION '02B_04D_TRUSTED_HELPER_OR_HASH_FUNCTION_MISSING';
    END IF;

    SELECT pg_get_constraintdef(c.oid)
      INTO v_constraint
      FROM pg_constraint c
     WHERE c.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND c.conname='ck_ttl_notification_source_event_domain_type_v2';
    IF v_constraint IS NULL
       OR position('WORKSPACE_INVITATION_ACCEPTED' IN v_constraint)=0
       OR position('WORKSPACE_MEMBER_LIFECYCLE_CHANGED' IN v_constraint)=0
       OR position('WORKSPACE_ACCESS_PROFILE_ASSIGNED' IN v_constraint)=0
       OR position('ELEVATED_PERMISSION_DECISION_RECORDED' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_EXISTING_EVENT_TYPE_CONSTRAINT_MISMATCH';
    END IF;

    SELECT pg_get_constraintdef(c.oid)
      INTO v_constraint
      FROM pg_constraint c
     WHERE c.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND c.conname='ck_ttl_notification_source_event_actor_v2';
    IF v_constraint IS NULL OR position('INTERNAL_USER' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_EXISTING_ACTOR_CONSTRAINT_MISMATCH';
    END IF;

    SELECT pg_get_constraintdef(c.oid)
      INTO v_constraint
      FROM pg_constraint c
     WHERE c.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND c.conname='ck_ttl_notification_source_event_recipient_policy_pair_v2';
    IF v_constraint IS NULL
       OR position('original_inviter_or_active_admin' IN v_constraint)=0
       OR position('active_workspace_admin_or_affected_member' IN v_constraint)=0
       OR position('affected_member' IN v_constraint)=0
       OR position('original_requester' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_EXISTING_RECIPIENT_POLICY_CONSTRAINT_MISMATCH';
    END IF;

    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','UPDATE') THEN
        RAISE EXCEPTION '02B_04D_APP_RUNTIME_HAS_UNEXPECTED_DIRECT_OUTBOX_PRIVILEGES';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public'
           AND p.proname IN (
               'ttl_notifications_administration_active_admin_recipients_v2',
               'ttl_notifications_administration_append_event_internal_v2',
               'ttl_notifications_administration_append_invitation_accepted_v2',
               'ttl_notifications_administration_append_membership_lifecycle_v2',
               'ttl_notifications_administration_append_access_profile_assigned',
               'ttl_notifications_administration_append_elevated_permission_dec',
               'ttl_notifications_administration_reconcile_v2'
           )
    ) THEN
        RAISE EXCEPTION '02B_04D_FUNCTION_NAME_COLLISION_STOP_AND_REVIEW';
    END IF;
END;
$apply_preconditions$;

-- The active administrator resolver mirrors Authorization V2's fail-closed
-- workspace capability path. Legacy WorkspaceMembership.role is not consulted,
-- except for the exact, independently verified founder-bootstrap exception.
CREATE FUNCTION public.ttl_notifications_administration_active_admin_recipients_v2(
    p_workspace_id integer
) RETURNS jsonb
LANGUAGE sql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
    WITH eligible AS (
        SELECT DISTINCT
               m.user_id,
               m.id AS membership_id,
               m.membership_version
          FROM public.workspace_memberships m
          JOIN public.workspace_member_access_assignments a
            ON a.membership_id=m.id
           AND a.workspace_id=m.workspace_id
         WHERE m.workspace_id=p_workspace_id
           AND m.membership_status='active'
           AND a.status='active'
           AND (a.starts_at IS NULL OR a.starts_at<=pg_catalog.now())
           AND (a.expires_at IS NULL OR a.expires_at>pg_catalog.now())
           AND EXISTS (
                SELECT 1
                  FROM public.workspace_domain_access_grants d
                  JOIN public.workspace_access_scope_assignments s
                    ON s.id=d.scope_assignment_id
                   AND s.assignment_id=d.assignment_id
                   AND s.workspace_id=d.workspace_id
                 WHERE d.assignment_id=a.id
                   AND d.workspace_id=m.workspace_id
                   AND d.domain_key='administration'
                   AND d.status='active'
                   AND d.access_level IN ('read_only','operating')
                   AND (d.expires_at IS NULL OR d.expires_at>pg_catalog.now())
                   AND s.scope_kind='workspace'
                   AND (s.domain_key IS NULL OR s.domain_key='' OR s.domain_key='administration')
                   AND (s.effective_at IS NULL OR s.effective_at<=pg_catalog.now())
                   AND (s.expires_at IS NULL OR s.expires_at>pg_catalog.now())
                   AND (
                       SELECT pg_catalog.count(DISTINCT d2.access_level)
                         FROM public.workspace_domain_access_grants d2
                         JOIN public.workspace_access_scope_assignments s2
                           ON s2.id=d2.scope_assignment_id
                          AND s2.assignment_id=d2.assignment_id
                          AND s2.workspace_id=d2.workspace_id
                        WHERE d2.assignment_id=a.id
                          AND d2.workspace_id=m.workspace_id
                          AND d2.domain_key='administration'
                          AND d2.status='active'
                          AND (d2.expires_at IS NULL OR d2.expires_at>pg_catalog.now())
                          AND s2.scope_kind='workspace'
                          AND (s2.domain_key IS NULL OR s2.domain_key='' OR s2.domain_key='administration')
                          AND (s2.effective_at IS NULL OR s2.effective_at<=pg_catalog.now())
                          AND (s2.expires_at IS NULL OR s2.expires_at>pg_catalog.now())
                   )=1
                   AND EXISTS (
                       SELECT 1
                         FROM public.workspace_elevated_permission_grants e
                         JOIN public.workspace_access_scope_assignments es
                           ON es.id=e.scope_assignment_id
                          AND es.assignment_id=e.assignment_id
                          AND es.workspace_id=e.workspace_id
                         LEFT JOIN public.workspace_founder_bootstraps_v2 fb
                           ON fb.id=e.founder_bootstrap_id
                        WHERE e.assignment_id=a.id
                          AND e.workspace_id=m.workspace_id
                          AND e.domain_key='administration'
                          AND e.action_key='administer'
                          AND e.status='active'
                          AND (e.effective_at IS NULL OR e.effective_at<=pg_catalog.now())
                          AND (e.expires_at IS NULL OR e.expires_at>pg_catalog.now())
                          AND es.scope_kind='workspace'
                          AND (es.domain_key IS NULL OR es.domain_key='' OR es.domain_key='administration')
                          AND (es.effective_at IS NULL OR es.effective_at<=pg_catalog.now())
                          AND (es.expires_at IS NULL OR es.expires_at>pg_catalog.now())
                          AND (
                              (
                                  e.founder_bootstrap_id IS NULL
                                  AND e.requested_by_user_id IS NOT NULL
                                  AND e.approved_by_user_id IS NOT NULL
                                  AND e.approved_by_user_id<>e.requested_by_user_id
                                  AND e.granted_by_user_id=e.approved_by_user_id
                                  AND e.decided_by_user_id=e.approved_by_user_id
                                  AND e.decided_at IS NOT NULL
                                  AND pg_catalog.length(pg_catalog.btrim(COALESCE(e.decision_reason,'')))>=10
                              )
                              OR
                              (
                                  e.founder_bootstrap_id IS NOT NULL
                                  AND fb.id=e.founder_bootstrap_id
                                  AND fb.workspace_id=m.workspace_id
                                  AND fb.membership_id=m.id
                                  AND fb.founder_user_id=m.user_id
                                  AND pg_catalog.lower(pg_catalog.btrim(COALESCE(m.role,'')))='owner'
                                  AND a.baseline_code='workspace_owner_v2'
                                  AND fb.assignment_id=a.id
                                  AND fb.assignment_version=a.assignment_version
                                  AND e.requested_by_user_id=fb.founder_user_id
                                  AND e.granted_by_user_id=fb.founder_user_id
                                  AND e.decided_by_user_id=fb.founder_user_id
                                  AND e.approved_by_user_id IS NULL
                                  AND e.decided_at IS NOT NULL
                                  AND pg_catalog.left(
                                      COALESCE(e.decision_reason,''),
                                      pg_catalog.length('founder_bootstrap_v1:'||fb.bootstrap_key||':')
                                  )='founder_bootstrap_v1:'||fb.bootstrap_key||':'
                                  AND CASE
                                      WHEN pg_catalog.pg_input_is_valid(fb.permission_manifest_json,'jsonb')
                                      THEN fb.permission_manifest_json::jsonb
                                           @> '[{"action":"administer","domain":"administration"}]'::jsonb
                                      ELSE false
                                  END
                              )
                          )
                   )
           )
    )
    SELECT COALESCE(
        pg_catalog.jsonb_agg(
            pg_catalog.jsonb_build_object(
                'recipient_user_id',e.user_id,
                'membership_id',e.membership_id,
                'membership_version',e.membership_version,
                'resolution_method','active_workspace_admin_assignment'
            )
            ORDER BY e.user_id
        ),
        '[]'::jsonb
    )
    FROM eligible e;
$function$;

-- Owner-only append engine. Source wrappers pass recipient JSON created by
-- authoritative database queries, never from request fields. The engine locks
-- each membership, computes recipient and whole-snapshot hashes, inserts the
-- outbox envelope and recipients, then seals the complete snapshot atomically.
CREATE FUNCTION public.ttl_notifications_administration_append_event_internal_v2(
    p_workspace_id integer,
    p_source_event_id character varying,
    p_idempotency_key character varying,
    p_event_type character varying,
    p_source_entity_type character varying,
    p_source_entity_id character varying,
    p_occurred_at timestamp with time zone,
    p_actor_id integer,
    p_severity character varying,
    p_correlation_id character varying,
    p_causation_id character varying,
    p_recipient_policy_key character varying,
    p_recipients jsonb
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_resolver_version varchar(64) := 'administration_membership_roles_v1';
    v_resolved_at timestamptz := pg_catalog.clock_timestamp();
    v_resolved_at_text text;
    v_occurred_at_text text;
    v_rec record;
    v_membership_id integer;
    v_membership_version integer;
    v_resolver_policy_key varchar(64);
    v_seen_users integer[] := ARRAY[]::integer[];
    v_recipient_count integer := 0;
    v_recipient_material jsonb;
    v_recipient_rows jsonb := '[]'::jsonb;
    v_snapshot_material jsonb := '[]'::jsonb;
    v_recipient_hash varchar(64);
    v_snapshot_hash varchar(64);
    v_envelope jsonb;
    v_payload_hash varchar(64);
    v_outbox_event_id uuid;
    v_existing public.ttl_notification_source_event_outbox_v2%ROWTYPE;
    v_existing_by_key public.ttl_notification_source_event_outbox_v2%ROWTYPE;
BEGIN
    IF current_user<>'neondb_owner' THEN
        RAISE EXCEPTION '02B_04D_INTERNAL_APPEND_OWNER_REQUIRED' USING ERRCODE='42501';
    END IF;
    IF p_workspace_id IS NULL OR p_workspace_id<=0
       OR p_actor_id IS NULL OR p_actor_id<=0
       OR p_source_event_id IS NULL OR pg_catalog.length(pg_catalog.btrim(p_source_event_id)) NOT BETWEEN 1 AND 128
       OR p_idempotency_key IS NULL OR p_idempotency_key !~ '^[A-Za-z0-9._:-]{1,160}$'
       OR p_source_entity_type IS NULL OR p_source_entity_type !~ '^[a-z][a-z0-9_.-]{0,95}$'
       OR p_source_entity_id IS NULL OR pg_catalog.length(pg_catalog.btrim(p_source_entity_id)) NOT BETWEEN 1 AND 128
       OR p_occurred_at IS NULL
       OR p_severity IS DISTINCT FROM 'INFO'
       OR p_correlation_id IS NULL OR pg_catalog.length(pg_catalog.btrim(p_correlation_id)) NOT BETWEEN 1 AND 128
       OR p_causation_id IS NULL OR pg_catalog.length(pg_catalog.btrim(p_causation_id)) NOT BETWEEN 1 AND 128
       OR p_recipients IS NULL OR pg_catalog.jsonb_typeof(p_recipients)<>'array' THEN
        RAISE EXCEPTION '02B_04D_APPEND_ARGUMENT_INVALID' USING ERRCODE='22023';
    END IF;

    IF p_event_type='WORKSPACE_INVITATION_ACCEPTED' THEN
        IF p_source_entity_type IS DISTINCT FROM 'workspace_invite'
           OR p_recipient_policy_key IS DISTINCT FROM 'original_inviter_or_active_admin' THEN
            RAISE EXCEPTION '02B_04D_INVITATION_ENVELOPE_INVALID' USING ERRCODE='23514';
        END IF;
    ELSIF p_event_type='WORKSPACE_MEMBER_LIFECYCLE_CHANGED' THEN
        IF p_source_entity_type IS DISTINCT FROM 'workspace_membership'
           OR p_recipient_policy_key IS DISTINCT FROM 'active_workspace_admin_or_affected_member' THEN
            RAISE EXCEPTION '02B_04D_MEMBERSHIP_ENVELOPE_INVALID' USING ERRCODE='23514';
        END IF;
    ELSIF p_event_type='WORKSPACE_ACCESS_PROFILE_ASSIGNED' THEN
        IF p_source_entity_type IS DISTINCT FROM 'workspace_member_access_assignment'
           OR p_recipient_policy_key IS DISTINCT FROM 'affected_member' THEN
            RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_ENVELOPE_INVALID' USING ERRCODE='23514';
        END IF;
    ELSIF p_event_type='ELEVATED_PERMISSION_DECISION_RECORDED' THEN
        IF p_source_entity_type IS DISTINCT FROM 'workspace_elevated_permission_grant'
           OR p_recipient_policy_key IS DISTINCT FROM 'original_requester' THEN
            RAISE EXCEPTION '02B_04D_ELEVATED_DECISION_ENVELOPE_INVALID' USING ERRCODE='23514';
        END IF;
    ELSE
        RAISE EXCEPTION '02B_04D_EVENT_TYPE_UNSUPPORTED' USING ERRCODE='22023';
    END IF;

    -- A replay returns the original sealed snapshot, even when membership,
    -- assignment, or administrator state has changed since the first append.
    SELECT * INTO v_existing
      FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.workspace_id=p_workspace_id
       AND e.source_domain='administration'
       AND e.source_event_id=p_source_event_id
     FOR UPDATE;
    SELECT * INTO v_existing_by_key
      FROM public.ttl_notification_source_event_outbox_v2 e
     WHERE e.workspace_id=p_workspace_id
       AND e.source_domain='administration'
       AND e.idempotency_key=p_idempotency_key
     FOR UPDATE;

    IF v_existing.source_outbox_event_id IS NOT NULL
       OR v_existing_by_key.source_outbox_event_id IS NOT NULL THEN
        IF v_existing.source_outbox_event_id IS NULL
           OR v_existing_by_key.source_outbox_event_id IS NULL
           OR v_existing.source_outbox_event_id IS DISTINCT FROM v_existing_by_key.source_outbox_event_id
           OR v_existing.source_event_id IS DISTINCT FROM p_source_event_id
           OR v_existing.idempotency_key IS DISTINCT FROM p_idempotency_key
           OR v_existing.workspace_id IS DISTINCT FROM p_workspace_id
           OR v_existing.source_domain IS DISTINCT FROM 'administration'
           OR v_existing.schema_version IS DISTINCT FROM 1
           OR v_existing.source_event_type IS DISTINCT FROM p_event_type
           OR v_existing.source_entity_type IS DISTINCT FROM p_source_entity_type
           OR v_existing.source_entity_id IS DISTINCT FROM p_source_entity_id
           OR v_existing.occurred_at IS DISTINCT FROM p_occurred_at
           OR v_existing.actor_kind IS DISTINCT FROM 'INTERNAL_USER'
           OR v_existing.actor_id IS DISTINCT FROM p_actor_id::text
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
            RAISE EXCEPTION '02B_04D_IDEMPOTENCY_CONFLICT' USING ERRCODE='23505';
        END IF;
        RETURN v_existing.source_outbox_event_id;
    END IF;

    v_resolved_at_text := pg_catalog.to_char(v_resolved_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    v_occurred_at_text := pg_catalog.to_char(p_occurred_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');

    FOR v_rec IN
        SELECT x.recipient_user_id,x.membership_id,x.membership_version,x.resolution_method
          FROM pg_catalog.jsonb_to_recordset(p_recipients) AS x(
              recipient_user_id integer,
              membership_id integer,
              membership_version integer,
              resolution_method text
          )
         ORDER BY x.recipient_user_id
    LOOP
        IF v_rec.recipient_user_id IS NULL OR v_rec.recipient_user_id<=0
           OR v_rec.membership_id IS NULL OR v_rec.membership_id<=0
           OR v_rec.membership_version IS NULL OR v_rec.membership_version<=0
           OR v_rec.resolution_method IS NULL
           OR v_rec.resolution_method !~ '^[a-z][a-z0-9_]{0,63}$' THEN
            RAISE EXCEPTION '02B_04D_RECIPIENT_ROW_INVALID' USING ERRCODE='23514';
        END IF;
        IF v_rec.recipient_user_id=ANY(v_seen_users) THEN
            RAISE EXCEPTION '02B_04D_DUPLICATE_RECIPIENT_USER' USING ERRCODE='23514';
        END IF;
        v_seen_users := pg_catalog.array_append(v_seen_users,v_rec.recipient_user_id);

        -- The outbox stores the event-level policy; the recipient row stores the
        -- specific resolver branch that admitted this exact recipient. The
        -- resolution_method values below are emitted only by the typed database
        -- wrappers above, never accepted from an API/request payload.
        v_resolver_policy_key := CASE
            WHEN p_event_type='WORKSPACE_INVITATION_ACCEPTED'
             AND p_recipient_policy_key='original_inviter_or_active_admin'
             AND v_rec.resolution_method='active_original_inviter_membership'
                THEN 'original_inviter'
            WHEN p_event_type IN ('WORKSPACE_INVITATION_ACCEPTED','WORKSPACE_MEMBER_LIFECYCLE_CHANGED')
             AND p_recipient_policy_key IN ('original_inviter_or_active_admin','active_workspace_admin_or_affected_member')
             AND v_rec.resolution_method='active_workspace_admin_assignment'
                THEN 'designated_active_member_admin'
            WHEN p_event_type IN ('WORKSPACE_MEMBER_LIFECYCLE_CHANGED','WORKSPACE_ACCESS_PROFILE_ASSIGNED')
             AND p_recipient_policy_key IN ('active_workspace_admin_or_affected_member','affected_member')
             AND v_rec.resolution_method='affected_member_membership'
                THEN 'affected_member'
            WHEN p_event_type='ELEVATED_PERMISSION_DECISION_RECORDED'
             AND p_recipient_policy_key='original_requester'
             AND v_rec.resolution_method='original_requester_membership'
                THEN 'original_requester'
            ELSE NULL
        END;
        IF v_resolver_policy_key IS NULL THEN
            RAISE EXCEPTION '02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID' USING ERRCODE='23514';
        END IF;

        SELECT m.id,m.membership_version
          INTO v_membership_id,v_membership_version
          FROM public.workspace_memberships m
         WHERE m.id=v_rec.membership_id
           AND m.workspace_id=p_workspace_id
           AND m.user_id=v_rec.recipient_user_id
           AND m.membership_version=v_rec.membership_version
         FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION '02B_04D_RECIPIENT_MEMBERSHIP_BINDING_MISMATCH' USING ERRCODE='23514';
        END IF;

        v_recipient_material := pg_catalog.jsonb_build_object(
            'workspace_id',p_workspace_id,
            'source_event_id',p_source_event_id,
            'recipient_user_id',v_rec.recipient_user_id,
            'membership_id',v_membership_id,
            'membership_version',v_membership_version,
            'resolver_policy_key',v_resolver_policy_key,
            'resolver_version',v_resolver_version,
            'resolution_method',v_rec.resolution_method,
            'resolved_at_utc',v_resolved_at_text,
            'snapshot_hash_version','postgresql_jsonb_text_sha256_v1'
        );
        v_recipient_hash := pg_catalog.encode(
            pg_catalog.sha256(pg_catalog.convert_to(v_recipient_material::text,'UTF8')),'hex');
        v_snapshot_material := v_snapshot_material || pg_catalog.jsonb_build_array(v_recipient_material);
        v_recipient_rows := v_recipient_rows || pg_catalog.jsonb_build_array(
            pg_catalog.jsonb_build_object(
                'recipient_user_id',v_rec.recipient_user_id,
                'membership_id',v_membership_id,
                'membership_version',v_membership_version,
                'resolver_policy_key',v_resolver_policy_key,
                'resolver_version',v_resolver_version,
                'resolution_method',v_rec.resolution_method,
                'snapshot_sha256',v_recipient_hash
            )
        );
        v_recipient_count := v_recipient_count+1;
    END LOOP;

    IF v_recipient_count=0 THEN
        RAISE EXCEPTION '02B_04D_RECIPIENT_SNAPSHOT_EMPTY' USING ERRCODE='23514';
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
        'source_entity_type',p_source_entity_type,
        'source_entity_id',p_source_entity_id,
        'occurred_at_utc',v_occurred_at_text,
        'actor_kind','INTERNAL_USER',
        'actor_id',p_actor_id::text,
        'severity',p_severity,
        'visibility_class','WORKSPACE_INTERNAL',
        'correlation_id',p_correlation_id,
        'causation_id',p_causation_id,
        'safe_context_json','{}'::jsonb,
        'recipient_policy_key',p_recipient_policy_key,
        'resolver_version',v_resolver_version,
        'recipient_snapshot_sha256',v_snapshot_hash,
        'recipient_snapshot_count',v_recipient_count,
        'canonicalization_version','postgresql_jsonb_text_sha256_v1'
    );
    v_payload_hash := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(v_envelope::text,'UTF8')),'hex');

    INSERT INTO public.ttl_notification_source_event_outbox_v2 (
        workspace_id,source_domain,source_event_id,idempotency_key,schema_version,
        source_event_type,source_entity_type,source_entity_id,occurred_at,
        actor_kind,actor_id,severity,visibility_class,correlation_id,causation_id,
        safe_context_json,payload_sha256,recipient_policy_key,resolver_version,
        recipient_snapshot_sha256,recipient_snapshot_count
    ) VALUES (
        p_workspace_id,'administration',p_source_event_id,p_idempotency_key,1,
        p_event_type,p_source_entity_type,p_source_entity_id,p_occurred_at,
        'INTERNAL_USER',p_actor_id::text,p_severity,'WORKSPACE_INTERNAL',
        p_correlation_id,p_causation_id,'{}'::jsonb,v_payload_hash,
        p_recipient_policy_key,v_resolver_version,v_snapshot_hash,v_recipient_count
    )
    ON CONFLICT DO NOTHING
    RETURNING source_outbox_event_id INTO v_outbox_event_id;

    IF v_outbox_event_id IS NULL THEN
        RAISE EXCEPTION '02B_04D_CONCURRENT_APPEND_CONFLICT_RETRY' USING ERRCODE='40001';
    END IF;

    INSERT INTO public.ttl_notification_source_event_recipients_v2 (
        workspace_id,source_outbox_event_id,recipient_user_id,membership_id,membership_version,
        resolver_policy_key,resolver_version,resolution_method,resolution_provenance_json,
        resolved_at,snapshot_sha256
    )
    SELECT
        p_workspace_id,
        v_outbox_event_id,
        r.recipient_user_id,
        r.membership_id,
        r.membership_version,
        r.resolver_policy_key,
        r.resolver_version,
        r.resolution_method,
        '{}'::jsonb,
        v_resolved_at,
        r.snapshot_sha256
      FROM pg_catalog.jsonb_to_recordset(v_recipient_rows) AS r(
          recipient_user_id integer,
          membership_id integer,
          membership_version integer,
          resolver_policy_key character varying,
          resolver_version character varying,
          resolution_method character varying,
          snapshot_sha256 character varying
      );

    PERFORM public.ttl_notifications_source_event_seal_recipient_snapshot_v2(v_outbox_event_id);
    RETURN v_outbox_event_id;
END;
$function$;

-- Invitation acceptance is sourced from the canonical accepted-invite audit row.
-- The wrapper also requires that the second-stage V2 access activation has left
-- an active or post-acceptance assignment bound to the accepted member.
CREATE FUNCTION public.ttl_notifications_administration_append_invitation_accepted_v2(
    p_invite_id integer
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_workspace_id integer;
    v_inviter_user_id integer;
    v_accepted_by_user_id integer;
    v_accepted_at timestamptz;
    v_audit_event_id integer;
    v_actor_id integer;
    v_occurred_at timestamptz;
    v_new_state text;
    v_recipients jsonb;
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','neondb_owner','ttl_notifications_source_projector','ttl_notifications_source_projector_worker') THEN
        RAISE EXCEPTION '02B_04D_APP_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF p_invite_id IS NULL OR p_invite_id<=0 THEN
        RAISE EXCEPTION '02B_04D_INVITE_ID_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT i.workspace_id,i.invited_by_user_id,i.accepted_by_user_id,i.accepted_at,
           a.id,a.actor_id,a.created_at,a.new_state
      INTO v_workspace_id,v_inviter_user_id,v_accepted_by_user_id,v_accepted_at,
           v_audit_event_id,v_actor_id,v_occurred_at,v_new_state
      FROM public.workspace_invites i
      JOIN public.audit_events a
        ON a.provenance_scope='WORKSPACE'
       AND a.workspace_id=i.workspace_id::text
       AND a.event_type='workspace_invite_accepted'
       AND a.entity_type='workspace_invite'
       AND a.entity_id=i.id::text
       AND a.actor_id=i.accepted_by_user_id::text
     WHERE i.id=p_invite_id
       AND i.status='accepted'
       AND i.accepted_by_user_id IS NOT NULL
       AND i.accepted_at IS NOT NULL
     ORDER BY a.created_at,a.id
     LIMIT 1
     FOR SHARE OF i;

    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_ACCEPTED_INVITATION_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_accepted_by_user_id IS NULL OR v_accepted_by_user_id<=0
       OR v_actor_id IS NULL OR v_actor_id<=0
       OR v_actor_id IS DISTINCT FROM v_accepted_by_user_id
       OR v_accepted_at IS NULL
       OR v_occurred_at IS NULL
       OR NOT pg_catalog.pg_input_is_valid(v_new_state,'jsonb') THEN
        RAISE EXCEPTION '02B_04D_ACCEPTED_INVITATION_AUDIT_INVALID' USING ERRCODE='23514';
    END IF;
    IF (v_new_state::jsonb->>'status') IS DISTINCT FROM 'accepted'
       OR (v_new_state::jsonb->>'accepted_by_user_id') IS DISTINCT FROM v_accepted_by_user_id::text THEN
        RAISE EXCEPTION '02B_04D_ACCEPTED_INVITATION_AUDIT_STATE_MISMATCH' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.workspace_memberships m
         WHERE m.workspace_id=v_workspace_id
           AND m.user_id=v_accepted_by_user_id
           AND (
               EXISTS (
                   SELECT 1 FROM public.workspace_member_access_assignments aa
                    WHERE aa.workspace_id=m.workspace_id
                      AND aa.membership_id=m.id
                      AND aa.status='active'
                      AND aa.created_by_user_id=v_inviter_user_id
               )
               OR EXISTS (
                   SELECT 1 FROM public.workspace_member_access_assignments aa
                    WHERE aa.workspace_id=m.workspace_id
                      AND aa.membership_id=m.id
                      AND aa.created_by_user_id=v_inviter_user_id
                      AND aa.created_at>=v_accepted_at
               )
           )
    ) THEN
        RAISE EXCEPTION '02B_04D_V2_INVITATION_ACCESS_ACTIVATION_NOT_FOUND' USING ERRCODE='55000';
    END IF;

    IF session_user='ttl_app_runtime' THEN
        IF NULLIF(current_setting('ttl.workspace_id',true),'') IS DISTINCT FROM v_workspace_id::text
           OR NULLIF(current_setting('ttl.user_id',true),'') IS DISTINCT FROM v_actor_id::text THEN
            RAISE EXCEPTION '02B_04D_INVITATION_RLS_CONTEXT_MISMATCH' USING ERRCODE='42501';
        END IF;
    END IF;

    SELECT CASE
        WHEN EXISTS (
            SELECT 1 FROM public.workspace_memberships m
             WHERE m.workspace_id=v_workspace_id
               AND m.user_id=v_inviter_user_id
               AND m.membership_status='active'
        )
        THEN (
            SELECT pg_catalog.jsonb_build_array(
                pg_catalog.jsonb_build_object(
                    'recipient_user_id',m.user_id,
                    'membership_id',m.id,
                    'membership_version',m.membership_version,
                    'resolution_method','active_original_inviter_membership'
                )
            )
              FROM public.workspace_memberships m
             WHERE m.workspace_id=v_workspace_id
               AND m.user_id=v_inviter_user_id
               AND m.membership_status='active'
        )
        ELSE public.ttl_notifications_administration_active_admin_recipients_v2(v_workspace_id)
    END
      INTO v_recipients;

    RETURN public.ttl_notifications_administration_append_event_internal_v2(
        v_workspace_id,
        'workspace-invite-accepted:'||p_invite_id::text,
        'workspace-invite-accepted:'||p_invite_id::text,
        'WORKSPACE_INVITATION_ACCEPTED',
        'workspace_invite',
        p_invite_id::text,
        v_occurred_at,
        v_actor_id,
        'INFO',
        'workspace:'||v_workspace_id::text||':invite:'||p_invite_id::text,
        'audit:'||v_audit_event_id::text,
        'original_inviter_or_active_admin',
        COALESCE(v_recipients,'[]'::jsonb)
    );
END;
$function$;

-- A lifecycle notification is bound to the immutable audit row. Recipients are
-- all currently valid workspace administrators plus the affected membership.
CREATE FUNCTION public.ttl_notifications_administration_append_membership_lifecycle_v2(
    p_audit_event_id integer
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_workspace_id_text text;
    v_actor_id_text text;
    v_membership_id_text text;
    v_workspace_id integer;
    v_actor_id integer;
    v_membership_id integer;
    v_user_id integer;
    v_occurred_at timestamptz;
    v_new_state text;
    v_admins jsonb;
    v_affected jsonb;
    v_recipients jsonb;
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','neondb_owner','ttl_notifications_source_projector','ttl_notifications_source_projector_worker') THEN
        RAISE EXCEPTION '02B_04D_APP_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF p_audit_event_id IS NULL OR p_audit_event_id<=0 THEN
        RAISE EXCEPTION '02B_04D_AUDIT_EVENT_ID_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT a.workspace_id,a.actor_id,a.entity_id,a.created_at,a.new_state
      INTO v_workspace_id_text,v_actor_id_text,v_membership_id_text,v_occurred_at,v_new_state
      FROM public.audit_events a
     WHERE a.id=p_audit_event_id
       AND a.provenance_scope='WORKSPACE'
       AND a.event_type='workspace_membership_lifecycle_changed'
       AND a.entity_type='workspace_membership'
     FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_MEMBERSHIP_LIFECYCLE_AUDIT_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_workspace_id_text IS NULL OR v_workspace_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_workspace_id_text,'integer')
       OR v_actor_id_text IS NULL OR v_actor_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_actor_id_text,'integer')
       OR v_membership_id_text IS NULL OR v_membership_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_membership_id_text,'integer')
       OR v_occurred_at IS NULL
       OR NOT pg_catalog.pg_input_is_valid(v_new_state,'jsonb') THEN
        RAISE EXCEPTION '02B_04D_MEMBERSHIP_LIFECYCLE_AUDIT_INVALID' USING ERRCODE='23514';
    END IF;
    v_workspace_id := v_workspace_id_text::integer;
    v_actor_id := v_actor_id_text::integer;
    v_membership_id := v_membership_id_text::integer;
    IF v_new_state::jsonb->>'membership_status' IS NULL
       OR v_new_state::jsonb->>'membership_status' NOT IN ('active','suspended','revoked')
       OR NOT pg_catalog.pg_input_is_valid(v_new_state::jsonb->>'membership_version','integer')
       OR (v_new_state::jsonb->>'membership_version')::integer<=0 THEN
        RAISE EXCEPTION '02B_04D_MEMBERSHIP_LIFECYCLE_STATE_INVALID' USING ERRCODE='23514';
    END IF;

    SELECT m.user_id
      INTO v_user_id
      FROM public.workspace_memberships m
     WHERE m.id=v_membership_id
       AND m.workspace_id=v_workspace_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_AFFECTED_MEMBERSHIP_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    IF session_user='ttl_app_runtime' THEN
        IF NULLIF(current_setting('ttl.workspace_id',true),'') IS DISTINCT FROM v_workspace_id::text
           OR NULLIF(current_setting('ttl.user_id',true),'') IS DISTINCT FROM v_actor_id::text THEN
            RAISE EXCEPTION '02B_04D_MEMBERSHIP_RLS_CONTEXT_MISMATCH' USING ERRCODE='42501';
        END IF;
    END IF;

    v_admins := public.ttl_notifications_administration_active_admin_recipients_v2(v_workspace_id);
    SELECT pg_catalog.jsonb_build_object(
        'recipient_user_id',m.user_id,
        'membership_id',m.id,
        'membership_version',m.membership_version,
        'resolution_method','affected_member_membership'
    ) INTO v_affected
      FROM public.workspace_memberships m
     WHERE m.id=v_membership_id
       AND m.workspace_id=v_workspace_id;

    SELECT COALESCE(pg_catalog.jsonb_agg(x.value ORDER BY (x.value->>'recipient_user_id')::integer),'[]'::jsonb)
      INTO v_recipients
      FROM pg_catalog.jsonb_array_elements(COALESCE(v_admins,'[]'::jsonb)) AS x(value)
     WHERE (x.value->>'recipient_user_id')::integer<>v_user_id;
    v_recipients := COALESCE(v_recipients,'[]'::jsonb)||pg_catalog.jsonb_build_array(v_affected);

    RETURN public.ttl_notifications_administration_append_event_internal_v2(
        v_workspace_id,
        'workspace-membership-lifecycle-audit:'||p_audit_event_id::text,
        'workspace-membership-lifecycle-audit:'||p_audit_event_id::text,
        'WORKSPACE_MEMBER_LIFECYCLE_CHANGED',
        'workspace_membership',
        v_membership_id::text,
        v_occurred_at,
        v_actor_id,
        'INFO',
        'workspace:'||v_workspace_id::text||':membership:'||v_membership_id::text,
        'audit:'||p_audit_event_id::text,
        'active_workspace_admin_or_affected_member',
        v_recipients
    );
END;
$function$;

-- The role assignment route appends its workspace audit record in the same
-- transaction as the new profile assignment. The wrapper validates that binding
-- and resolves only the affected membership as the recipient.
CREATE FUNCTION public.ttl_notifications_administration_append_access_profile_assigned(
    p_audit_event_id integer
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_workspace_id_text text;
    v_actor_id_text text;
    v_assignment_id_text text;
    v_workspace_id integer;
    v_actor_id integer;
    v_assignment_id bigint;
    v_membership_id integer;
    v_user_id integer;
    v_occurred_at timestamptz;
    v_new_state text;
    v_recipients jsonb;
    v_assignment_version integer;
    v_profile_version_id bigint;
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','neondb_owner','ttl_notifications_source_projector','ttl_notifications_source_projector_worker') THEN
        RAISE EXCEPTION '02B_04D_APP_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF p_audit_event_id IS NULL OR p_audit_event_id<=0 THEN
        RAISE EXCEPTION '02B_04D_AUDIT_EVENT_ID_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT a.workspace_id,a.actor_id,a.entity_id,a.created_at,a.new_state
      INTO v_workspace_id_text,v_actor_id_text,v_assignment_id_text,v_occurred_at,v_new_state
      FROM public.audit_events a
     WHERE a.id=p_audit_event_id
       AND a.provenance_scope='WORKSPACE'
       AND a.event_type='workspace_access_profile_assigned'
       AND a.entity_type='workspace_member_access_assignment'
     FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_AUDIT_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_workspace_id_text IS NULL OR v_workspace_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_workspace_id_text,'integer')
       OR v_actor_id_text IS NULL OR v_actor_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_actor_id_text,'integer')
       OR v_assignment_id_text IS NULL OR v_assignment_id_text !~ '^[1-9][0-9]{0,18}$'
       OR NOT pg_catalog.pg_input_is_valid(v_assignment_id_text,'bigint')
       OR v_occurred_at IS NULL
       OR NOT pg_catalog.pg_input_is_valid(v_new_state,'jsonb') THEN
        RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_AUDIT_INVALID' USING ERRCODE='23514';
    END IF;
    v_workspace_id := v_workspace_id_text::integer;
    v_actor_id := v_actor_id_text::integer;
    v_assignment_id := v_assignment_id_text::bigint;
    IF NOT pg_catalog.pg_input_is_valid(v_new_state::jsonb->>'assignment_version','integer')
       OR NOT pg_catalog.pg_input_is_valid(v_new_state::jsonb->>'profile_version_id','bigint')
       OR (v_new_state::jsonb->>'assignment_id') IS DISTINCT FROM v_assignment_id::text
       OR (v_new_state::jsonb->>'assignment_status') IS DISTINCT FROM 'active' THEN
        RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_AUDIT_STATE_INVALID' USING ERRCODE='23514';
    END IF;
    v_assignment_version := (v_new_state::jsonb->>'assignment_version')::integer;
    v_profile_version_id := (v_new_state::jsonb->>'profile_version_id')::bigint;
    IF v_assignment_version<=0 OR v_profile_version_id<=0 THEN
        RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_AUDIT_VERSION_INVALID' USING ERRCODE='23514';
    END IF;

    SELECT aa.membership_id,m.user_id
      INTO v_membership_id,v_user_id
      FROM public.workspace_member_access_assignments aa
      JOIN public.workspace_memberships m
        ON m.id=aa.membership_id
       AND m.workspace_id=aa.workspace_id
     WHERE aa.id=v_assignment_id
       AND aa.workspace_id=v_workspace_id
       AND aa.membership_id IS NOT NULL
       AND aa.assignment_source='profile'
       AND aa.assignment_version=v_assignment_version
       AND aa.profile_version_id=v_profile_version_id
       AND aa.created_by_user_id=v_actor_id
       AND (v_new_state::jsonb->>'membership_id')=aa.membership_id::text
     FOR SHARE OF aa,m;
    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_ASSIGNMENT_SOURCE_MISMATCH' USING ERRCODE='23514';
    END IF;

    IF session_user='ttl_app_runtime' THEN
        IF NULLIF(current_setting('ttl.workspace_id',true),'') IS DISTINCT FROM v_workspace_id::text
           OR NULLIF(current_setting('ttl.user_id',true),'') IS DISTINCT FROM v_actor_id::text THEN
            RAISE EXCEPTION '02B_04D_ACCESS_PROFILE_RLS_CONTEXT_MISMATCH' USING ERRCODE='42501';
        END IF;
    END IF;

    SELECT pg_catalog.jsonb_build_array(
        pg_catalog.jsonb_build_object(
            'recipient_user_id',m.user_id,
            'membership_id',m.id,
            'membership_version',m.membership_version,
            'resolution_method','affected_member_membership'
        )
    ) INTO v_recipients
      FROM public.workspace_memberships m
     WHERE m.id=v_membership_id
       AND m.workspace_id=v_workspace_id;

    RETURN public.ttl_notifications_administration_append_event_internal_v2(
        v_workspace_id,
        'workspace-access-profile-audit:'||p_audit_event_id::text,
        'workspace-access-profile-audit:'||p_audit_event_id::text,
        'WORKSPACE_ACCESS_PROFILE_ASSIGNED',
        'workspace_member_access_assignment',
        v_assignment_id::text,
        v_occurred_at,
        v_actor_id,
        'INFO',
        'workspace:'||v_workspace_id::text||':membership:'||v_membership_id::text,
        'audit:'||p_audit_event_id::text,
        'affected_member',
        COALESCE(v_recipients,'[]'::jsonb)
    );
END;
$function$;

-- Elevated approval, rejection, and revocation are distinct source events
-- keyed by immutable audit-event IDs. The requester is resolved from the grant,
-- never from the HTTP request, and free-text reasons stay in the source ledger.
CREATE FUNCTION public.ttl_notifications_administration_append_elevated_permission_dec(
    p_audit_event_id integer
) RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
DECLARE
    v_workspace_id_text text;
    v_actor_id_text text;
    v_grant_id_text text;
    v_workspace_id integer;
    v_actor_id integer;
    v_grant_id bigint;
    v_requester_user_id integer;
    v_occurred_at timestamptz;
    v_new_state text;
    v_state jsonb;
    v_decision text;
    v_expected_status text;
    v_recipients jsonb;
BEGIN
    IF session_user NOT IN ('ttl_app_runtime','neondb_owner','ttl_notifications_source_projector','ttl_notifications_source_projector_worker') THEN
        RAISE EXCEPTION '02B_04D_APP_CALLER_NOT_ALLOWED' USING ERRCODE='42501';
    END IF;
    IF p_audit_event_id IS NULL OR p_audit_event_id<=0 THEN
        RAISE EXCEPTION '02B_04D_AUDIT_EVENT_ID_INVALID' USING ERRCODE='22023';
    END IF;

    SELECT a.workspace_id,a.actor_id,a.entity_id,a.created_at,a.new_state
      INTO v_workspace_id_text,v_actor_id_text,v_grant_id_text,v_occurred_at,v_new_state
      FROM public.audit_events a
     WHERE a.id=p_audit_event_id
       AND a.provenance_scope='WORKSPACE'
       AND a.event_type='workspace_elevated_permission_decision_recorded'
       AND a.entity_type='workspace_elevated_permission_grant'
     FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_ELEVATED_DECISION_AUDIT_NOT_FOUND' USING ERRCODE='P0002';
    END IF;
    IF v_workspace_id_text IS NULL OR v_workspace_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_workspace_id_text,'integer')
       OR v_actor_id_text IS NULL OR v_actor_id_text !~ '^[1-9][0-9]{0,9}$'
       OR NOT pg_catalog.pg_input_is_valid(v_actor_id_text,'integer')
       OR v_grant_id_text IS NULL OR v_grant_id_text !~ '^[1-9][0-9]{0,18}$'
       OR NOT pg_catalog.pg_input_is_valid(v_grant_id_text,'bigint')
       OR v_occurred_at IS NULL
       OR NOT pg_catalog.pg_input_is_valid(v_new_state,'jsonb') THEN
        RAISE EXCEPTION '02B_04D_ELEVATED_DECISION_AUDIT_INVALID' USING ERRCODE='23514';
    END IF;
    v_workspace_id := v_workspace_id_text::integer;
    v_actor_id := v_actor_id_text::integer;
    v_grant_id := v_grant_id_text::bigint;
    v_state := v_new_state::jsonb;
    v_decision := v_state->>'decision';
    v_expected_status := CASE v_decision
        WHEN 'APPROVED' THEN 'active'
        WHEN 'REJECTED' THEN 'rejected'
        WHEN 'REVOKED' THEN 'revoked'
        ELSE NULL
    END;
    IF v_expected_status IS NULL
       OR v_state->>'status' IS DISTINCT FROM v_expected_status
       OR NOT pg_catalog.pg_input_is_valid(v_state->>'decided_by_user_id','integer')
       OR (v_state->>'decided_by_user_id')::integer IS DISTINCT FROM v_actor_id
       OR NOT pg_catalog.pg_input_is_valid(v_state->>'decided_at','timestamp with time zone') THEN
        RAISE EXCEPTION '02B_04D_ELEVATED_DECISION_STATE_INVALID' USING ERRCODE='23514';
    END IF;

    SELECT g.requested_by_user_id
      INTO v_requester_user_id
      FROM public.workspace_elevated_permission_grants g
     WHERE g.id=v_grant_id
       AND g.workspace_id=v_workspace_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION '02B_04D_ELEVATED_PERMISSION_SOURCE_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    IF session_user='ttl_app_runtime' THEN
        IF NULLIF(current_setting('ttl.workspace_id',true),'') IS DISTINCT FROM v_workspace_id::text
           OR NULLIF(current_setting('ttl.user_id',true),'') IS DISTINCT FROM v_actor_id::text THEN
            RAISE EXCEPTION '02B_04D_ELEVATED_DECISION_RLS_CONTEXT_MISMATCH' USING ERRCODE='42501';
        END IF;
    END IF;

    SELECT pg_catalog.jsonb_build_array(
        pg_catalog.jsonb_build_object(
            'recipient_user_id',m.user_id,
            'membership_id',m.id,
            'membership_version',m.membership_version,
            'resolution_method','original_requester_membership'
        )
    ) INTO v_recipients
      FROM public.workspace_memberships m
     WHERE m.workspace_id=v_workspace_id
       AND m.user_id=v_requester_user_id;
    IF v_recipients IS NULL THEN
        RAISE EXCEPTION '02B_04D_ORIGINAL_REQUESTER_MEMBERSHIP_NOT_FOUND' USING ERRCODE='P0002';
    END IF;

    RETURN public.ttl_notifications_administration_append_event_internal_v2(
        v_workspace_id,
        'elevated-permission-decision-audit:'||p_audit_event_id::text,
        'elevated-permission-decision-audit:'||p_audit_event_id::text,
        'ELEVATED_PERMISSION_DECISION_RECORDED',
        'workspace_elevated_permission_grant',
        v_grant_id::text,
        v_occurred_at,
        v_actor_id,
        'INFO',
        'workspace:'||v_workspace_id::text||':elevated-grant:'||v_grant_id::text,
        'audit:'||p_audit_event_id::text,
        'original_requester',
        v_recipients
    );
END;
$function$;

-- Bounded and dormant until the dedicated source-projector application process
-- is implemented and separately activated. It is callable only by the existing
-- non-login projector role; this script does not launch or enable a worker.
CREATE FUNCTION public.ttl_notifications_administration_reconcile_v2(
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
    v_invite_id integer;
    v_event_id uuid;
BEGIN
    PERFORM public.ttl_notifications_source_projector_assert_caller_v2();
    IF p_batch_limit IS NULL OR p_batch_limit NOT BETWEEN 1 AND 100 THEN
        RAISE EXCEPTION '02B_04D_RECONCILIATION_LIMIT_INVALID' USING ERRCODE='22023';
    END IF;

    FOR v_row IN
        SELECT a.id,a.event_type,a.entity_id,a.created_at
          FROM public.audit_events a
         WHERE a.provenance_scope='WORKSPACE'
           AND (
               (a.event_type='workspace_invite_accepted' AND a.entity_type='workspace_invite')
               OR (a.event_type='workspace_membership_lifecycle_changed' AND a.entity_type='workspace_membership')
               OR (a.event_type='workspace_access_profile_assigned' AND a.entity_type='workspace_member_access_assignment')
               OR (a.event_type='workspace_elevated_permission_decision_recorded' AND a.entity_type='workspace_elevated_permission_grant')
           )
           AND (
               (a.event_type='workspace_invite_accepted'
                 AND pg_catalog.pg_input_is_valid(a.entity_id,'integer')
                 AND NOT EXISTS (
                     SELECT 1
                       FROM public.ttl_notification_source_event_outbox_v2 e
                      WHERE e.source_domain='administration'
                        AND e.source_event_id='workspace-invite-accepted:'||a.entity_id
                 ))
               OR
               (a.event_type='workspace_membership_lifecycle_changed'
                 AND NOT EXISTS (
                     SELECT 1
                       FROM public.ttl_notification_source_event_outbox_v2 e
                      WHERE e.source_domain='administration'
                        AND e.source_event_id='workspace-membership-lifecycle-audit:'||a.id::text
                 ))
               OR
               (a.event_type='workspace_access_profile_assigned'
                 AND NOT EXISTS (
                     SELECT 1
                       FROM public.ttl_notification_source_event_outbox_v2 e
                      WHERE e.source_domain='administration'
                        AND e.source_event_id='workspace-access-profile-audit:'||a.id::text
                 ))
               OR
               (a.event_type='workspace_elevated_permission_decision_recorded'
                 AND NOT EXISTS (
                     SELECT 1
                       FROM public.ttl_notification_source_event_outbox_v2 e
                      WHERE e.source_domain='administration'
                        AND e.source_event_id='elevated-permission-decision-audit:'||a.id::text
                 ))
           )
         ORDER BY a.created_at,a.id
         LIMIT p_batch_limit
         FOR UPDATE OF a SKIP LOCKED
    LOOP
        v_scanned := v_scanned+1;
        BEGIN
            IF v_row.event_type='workspace_invite_accepted' THEN
                v_invite_id := v_row.entity_id::integer;
                v_event_id := public.ttl_notifications_administration_append_invitation_accepted_v2(v_invite_id);
            ELSIF v_row.event_type='workspace_membership_lifecycle_changed' THEN
                v_event_id := public.ttl_notifications_administration_append_membership_lifecycle_v2(v_row.id);
            ELSIF v_row.event_type='workspace_access_profile_assigned' THEN
                v_event_id := public.ttl_notifications_administration_append_access_profile_assigned(v_row.id);
            ELSE
                v_event_id := public.ttl_notifications_administration_append_elevated_permission_dec(v_row.id);
            END IF;
            IF v_event_id IS NULL THEN
                RAISE EXCEPTION '02B_04D_RECONCILIATION_APPEND_RETURNED_NULL';
            END IF;
            v_appended := v_appended+1;
        EXCEPTION WHEN OTHERS THEN
            v_failed := v_failed+1;
        END;
    END LOOP;

    RETURN pg_catalog.jsonb_build_object(
        'batch_limit',p_batch_limit,
        'scanned',v_scanned,
        'appended_or_already_present',v_appended,
        'failed',v_failed,
        'source_domain','administration',
        'event_types',pg_catalog.jsonb_build_array(
            'WORKSPACE_INVITATION_ACCEPTED',
            'WORKSPACE_MEMBER_LIFECYCLE_CHANGED',
            'WORKSPACE_ACCESS_PROFILE_ASSIGNED',
            'ELEVATED_PERMISSION_DECISION_RECORDED'
        ),
        'worker_activation','NOT_PERFORMED'
    );
END;
$function$;

-- All callable functions are owned by the applying owner. Private resolver and
-- append engine remain owner-only. Runtime app receives only four typed EXECUTE
-- grants; reconciliation belongs to the existing projector group.
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_active_admin_recipients_v2(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_append_event_internal_v2(
    integer,character varying,character varying,character varying,character varying,
    character varying,timestamp with time zone,integer,character varying,character varying,
    character varying,character varying,jsonb
) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_append_invitation_accepted_v2(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_append_membership_lifecycle_v2(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_append_access_profile_assigned(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_append_elevated_permission_dec(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_notifications_administration_reconcile_v2(integer) FROM PUBLIC;

GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_append_invitation_accepted_v2(integer)
    TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_append_membership_lifecycle_v2(integer)
    TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_append_access_profile_assigned(integer)
    TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_append_elevated_permission_dec(integer)
    TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_notifications_administration_reconcile_v2(integer)
    TO ttl_notifications_source_projector;

COMMIT;
