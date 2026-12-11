-- TTL Notifications 02B-04D — per-recipient resolver-policy hotfix.
-- Run only on ttl-02b04-notifications-acceptance as neondb_owner.
-- Replaces one existing private SECURITY DEFINER function. No tables, constraints,
-- triggers, policies, roles, grants, or source rows are changed.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

DO $preflight$
DECLARE
    v_oid oid;
    v_definition text;
    v_owner text;
    v_constraint text;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION '02B_04D_POLICY_HOTFIX_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_oid := pg_catalog.to_regprocedure(
        'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)'
    );
    IF v_oid IS NULL THEN
        RAISE EXCEPTION '02B_04D_POLICY_HOTFIX_INTERNAL_FUNCTION_MISSING';
    END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_definition
      FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner <> 'neondb_owner'
       OR position('SECURITY DEFINER' IN v_definition)=0
       OR position('v_recipient_material' IN v_definition)=0
       OR position('p_recipient_policy_key' IN v_definition)=0
       OR position('resolver_policy_key' IN v_definition)=0 THEN
        RAISE EXCEPTION '02B_04D_POLICY_HOTFIX_UNEXPECTED_INTERNAL_FUNCTION_DEFINITION';
    END IF;
    SELECT pg_catalog.pg_get_constraintdef(c.oid)
      INTO v_constraint
      FROM pg_catalog.pg_constraint c
     WHERE c.conrelid='public.ttl_notification_source_event_recipients_v2'::regclass
       AND c.conname='ck_ttl_notification_source_recipient_policy_v2';
    IF v_constraint IS NULL
       OR position('original_inviter' IN v_constraint)=0
       OR position('designated_active_member_admin' IN v_constraint)=0
       OR position('affected_member' IN v_constraint)=0
       OR position('original_requester' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_POLICY_HOTFIX_RECIPIENT_POLICY_CONSTRAINT_MISMATCH';
    END IF;
END;
$preflight$;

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

DO $postcheck$
DECLARE
    v_oid oid;
    v_definition text;
    v_normalized text;
    v_proc record;
BEGIN
    v_oid := pg_catalog.to_regprocedure(
        'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)'
    );
    SELECT p.proowner,p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid) AS definition
      INTO v_proc
      FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    v_definition := v_proc.definition;
    v_normalized := pg_catalog.regexp_replace(v_definition,'\s+','','g');
    IF pg_catalog.pg_get_userbyid(v_proc.proowner)<>'neondb_owner'
       OR v_proc.prosecdef IS DISTINCT FROM true
       OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_proc.proconfig,ARRAY[]::text[])))
       OR NOT ('statement_timeout=10s'=ANY(COALESCE(v_proc.proconfig,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_definition,'v_resolver_policy_key')=0
       OR pg_catalog.strpos(v_definition,'02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID')=0
       OR pg_catalog.strpos(v_definition,'active_original_inviter_membership')=0
       OR pg_catalog.strpos(v_definition,'active_workspace_admin_assignment')=0
       OR pg_catalog.strpos(v_definition,'affected_member_membership')=0
       OR pg_catalog.strpos(v_definition,'original_requester_membership')=0
       OR v_normalized ~ $$'resolver_policy_key',p_recipient_policy_key$$
       OR pg_catalog.has_function_privilege('ttl_app_runtime',v_oid,'EXECUTE')
       OR pg_catalog.has_function_privilege('ttl_notifications_source_projector',v_oid,'EXECUTE') THEN
        RAISE EXCEPTION '02B_04D_POLICY_HOTFIX_POSTCHECK_FAILED';
    END IF;
END;
$postcheck$;

COMMIT;

SELECT '02B-04D RECIPIENT POLICY HOTFIX: PASS' AS result;
