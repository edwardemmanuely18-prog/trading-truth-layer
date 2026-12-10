-- TTL Notifications 02B-05D — Administration Recipient Authorization Binding Correction.
-- Acceptance database only. Replaces exactly two private SECURITY DEFINER functions.
-- No table, constraint, trigger, RLS policy, role, grant, source row or inbox row is changed.
-- Run the matching read-only preflight first, as neondb_owner, on ttl-02b04-notifications-acceptance.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

DO $preflight$
DECLARE
    v_oid oid;
    v_def text;
    v_owner text;
    v_prosecdef boolean;
    v_proconfig text[];
    v_required_count integer;
BEGIN
    IF current_database()<>'neondb'
       OR current_user<>'neondb_owner'
       OR session_user<>'neondb_owner' THEN
        RAISE EXCEPTION '02B_05D_WRONG_DATABASE_OR_ROLE';
    END IF;

    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_administration_active_admin_recipients_v2(integer)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_ADMIN_RESOLVER_MISSING'; END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_prosecdef,v_proconfig,v_def FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner<>'neondb_owner' OR v_prosecdef IS DISTINCT FROM true
       OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_proconfig,ARRAY[]::text[])))
       OR NOT ('statement_timeout=10s'=ANY(COALESCE(v_proconfig,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_def,'active_workspace_admin_assignment')=0
       OR pg_catalog.strpos(v_def,'workspace_founder_bootstraps_v2')=0
       OR pg_catalog.strpos(v_def,'access_assignment_id')>0 THEN
        RAISE EXCEPTION '02B_05D_ADMIN_RESOLVER_BASELINE_MISMATCH';
    END IF;

    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_APPEND_ENGINE_MISSING'; END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_prosecdef,v_proconfig,v_def FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner<>'neondb_owner' OR v_prosecdef IS DISTINCT FROM true
       OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_proconfig,ARRAY[]::text[])))
       OR NOT ('statement_timeout=10s'=ANY(COALESCE(v_proconfig,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_def,'administration_membership_roles_v1')=0
       OR pg_catalog.strpos(v_def,'02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID')=0
       OR pg_catalog.strpos(v_def,'access_assignment_id')>0 THEN
        RAISE EXCEPTION '02B_05D_APPEND_ENGINE_BASELINE_MISMATCH';
    END IF;

    SELECT pg_catalog.count(*) INTO v_required_count
      FROM (VALUES
        ('ttl_notification_source_event_recipients_v2','access_assignment_id','bigint'),
        ('ttl_notification_source_event_recipients_v2','access_scope_assignment_id','bigint'),
        ('ttl_notification_source_event_recipients_v2','domain_access_grant_id','bigint'),
        ('ttl_notification_source_event_recipients_v2','elevated_permission_grant_id','bigint'),
        ('workspace_member_access_assignments','id','integer_or_bigint'),
        ('workspace_access_scope_assignments','id','integer_or_bigint'),
        ('workspace_access_scope_assignments','resource_kind',NULL),
        ('workspace_access_scope_assignments','resource_id',NULL),
        ('workspace_domain_access_grants','id','integer_or_bigint'),
        ('workspace_elevated_permission_grants','id','integer_or_bigint')
      ) AS req(table_name,column_name,expected_type)
      JOIN information_schema.columns c
        ON c.table_schema='public' AND c.table_name=req.table_name AND c.column_name=req.column_name
       AND (req.expected_type IS NULL OR c.data_type=req.expected_type
            OR (req.expected_type='integer_or_bigint' AND c.data_type IN ('integer','bigint')));
    IF v_required_count<>10 THEN
        RAISE EXCEPTION '02B_05D_REQUIRED_AUTHORIZATION_SCHEMA_COLUMNS_MISSING_OR_WRONG_TYPE: %',v_required_count;
    END IF;

    IF EXISTS (
        SELECT 1
          FROM pg_catalog.pg_proc p
          CROSS JOIN LATERAL pg_catalog.aclexplode(
              COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))
          ) a
         WHERE p.oid IN (
             pg_catalog.to_regprocedure('public.ttl_notifications_administration_active_admin_recipients_v2(integer)'),
             pg_catalog.to_regprocedure('public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)')
         )
           AND a.grantee=0 AND a.privilege_type='EXECUTE'
    ) OR pg_catalog.has_function_privilege('ttl_app_runtime',
           'public.ttl_notifications_administration_active_admin_recipients_v2(integer)','EXECUTE')
       OR pg_catalog.has_function_privilege('ttl_app_runtime',
           'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION '02B_05D_PRIVATE_FUNCTION_PRIVILEGE_MISMATCH';
    END IF;
END;
$preflight$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_administration_active_admin_recipients_v2(
    p_workspace_id integer
) RETURNS jsonb
LANGUAGE sql
SECURITY DEFINER
SET search_path TO 'pg_catalog'
SET statement_timeout TO '10s'
AS $function$
    WITH eligible AS (
        SELECT DISTINCT ON (m.user_id)
               m.user_id,
               m.id AS membership_id,
               m.membership_version,
               a.id::bigint AS access_assignment_id,
               s.id::bigint AS access_scope_assignment_id,
               d.id::bigint AS domain_access_grant_id,
               e.id::bigint AS elevated_permission_grant_id
          FROM public.workspace_memberships m
          JOIN public.workspace_member_access_assignments a
            ON a.membership_id=m.id
           AND a.workspace_id=m.workspace_id
          JOIN public.workspace_access_scope_assignments s
            ON s.assignment_id=a.id
           AND s.workspace_id=m.workspace_id
           AND s.scope_kind='workspace'
           AND (s.domain_key IS NULL OR s.domain_key='' OR s.domain_key='administration')
           AND s.resource_kind IS NULL
           AND s.resource_id IS NULL
           AND (s.effective_at IS NULL OR s.effective_at<=pg_catalog.now())
           AND (s.expires_at IS NULL OR s.expires_at>pg_catalog.now())
          JOIN public.workspace_domain_access_grants d
            ON d.assignment_id=a.id
           AND d.workspace_id=m.workspace_id
           AND d.scope_assignment_id=s.id
           AND d.domain_key='administration'
           AND d.status='active'
           AND d.access_level IN ('read_only','operating')
           AND (d.expires_at IS NULL OR d.expires_at>pg_catalog.now())
          JOIN public.workspace_elevated_permission_grants e
            ON e.assignment_id=a.id
           AND e.workspace_id=m.workspace_id
           AND e.scope_assignment_id=s.id
           AND e.domain_key='administration'
           AND e.action_key='administer'
           AND e.status='active'
           AND (e.effective_at IS NULL OR e.effective_at<=pg_catalog.now())
           AND (e.expires_at IS NULL OR e.expires_at>pg_catalog.now())
          LEFT JOIN public.workspace_founder_bootstraps_v2 fb
            ON fb.id=e.founder_bootstrap_id
         WHERE m.workspace_id=p_workspace_id
           AND m.membership_status='active'
           AND a.status='active'
           AND (a.starts_at IS NULL OR a.starts_at<=pg_catalog.now())
           AND (a.expires_at IS NULL OR a.expires_at>pg_catalog.now())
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
         ORDER BY m.user_id,a.id,s.id,d.id,e.id
    )
    SELECT COALESCE(
        pg_catalog.jsonb_agg(
            pg_catalog.jsonb_build_object(
                'recipient_user_id',e.user_id,
                'membership_id',e.membership_id,
                'membership_version',e.membership_version,
                'resolution_method','active_workspace_admin_assignment',
                'access_assignment_id',e.access_assignment_id,
                'access_scope_assignment_id',e.access_scope_assignment_id,
                'domain_access_grant_id',e.domain_access_grant_id,
                'elevated_permission_grant_id',e.elevated_permission_grant_id
            )
            ORDER BY e.user_id
        ),
        '[]'::jsonb
    )
    FROM eligible e;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_notifications_administration_append_event_internal_v2(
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
    v_resolver_version varchar(64) := 'administration_membership_roles_v2';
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
           OR v_existing.resolver_version IS NULL
           OR v_existing.resolver_version NOT IN (v_resolver_version,'administration_membership_roles_v1')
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
        SELECT x.recipient_user_id,x.membership_id,x.membership_version,x.resolution_method,
               x.access_assignment_id,x.access_scope_assignment_id,
               x.domain_access_grant_id,x.elevated_permission_grant_id
          FROM pg_catalog.jsonb_to_recordset(p_recipients) AS x(
              recipient_user_id integer,
              membership_id integer,
              membership_version integer,
              resolution_method text,
              access_assignment_id bigint,
              access_scope_assignment_id bigint,
              domain_access_grant_id bigint,
              elevated_permission_grant_id bigint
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
        IF v_resolver_policy_key='designated_active_member_admin' THEN
            IF v_rec.access_assignment_id IS NULL OR v_rec.access_assignment_id<=0
               OR v_rec.access_scope_assignment_id IS NULL OR v_rec.access_scope_assignment_id<=0
               OR v_rec.domain_access_grant_id IS NULL OR v_rec.domain_access_grant_id<=0
               OR v_rec.elevated_permission_grant_id IS NULL OR v_rec.elevated_permission_grant_id<=0 THEN
                RAISE EXCEPTION '02B_05D_ADMIN_AUTHORIZATION_BINDING_INVALID' USING ERRCODE='23514';
            END IF;
        ELSIF v_rec.access_assignment_id IS NOT NULL
           OR v_rec.access_scope_assignment_id IS NOT NULL
           OR v_rec.domain_access_grant_id IS NOT NULL
           OR v_rec.elevated_permission_grant_id IS NOT NULL THEN
            RAISE EXCEPTION '02B_05D_UNEXPECTED_AUTHORIZATION_BINDING' USING ERRCODE='23514';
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
            'access_assignment_id',v_rec.access_assignment_id,
            'access_scope_assignment_id',v_rec.access_scope_assignment_id,
            'domain_access_grant_id',v_rec.domain_access_grant_id,
            'elevated_permission_grant_id',v_rec.elevated_permission_grant_id,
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
                'access_assignment_id',v_rec.access_assignment_id,
                'access_scope_assignment_id',v_rec.access_scope_assignment_id,
                'domain_access_grant_id',v_rec.domain_access_grant_id,
                'elevated_permission_grant_id',v_rec.elevated_permission_grant_id,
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
        access_assignment_id,access_scope_assignment_id,domain_access_grant_id,elevated_permission_grant_id,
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
        r.access_assignment_id,
        r.access_scope_assignment_id,
        r.domain_access_grant_id,
        r.elevated_permission_grant_id,
        v_resolved_at,
        r.snapshot_sha256
      FROM pg_catalog.jsonb_to_recordset(v_recipient_rows) AS r(
          recipient_user_id integer,
          membership_id integer,
          membership_version integer,
          resolver_policy_key character varying,
          resolver_version character varying,
          resolution_method character varying,
          access_assignment_id bigint,
          access_scope_assignment_id bigint,
          domain_access_grant_id bigint,
          elevated_permission_grant_id bigint,
          snapshot_sha256 character varying
      );

    PERFORM public.ttl_notifications_source_event_seal_recipient_snapshot_v2(v_outbox_event_id);
    RETURN v_outbox_event_id;
END;
$function$;

COMMIT;
