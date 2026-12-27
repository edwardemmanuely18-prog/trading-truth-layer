-- TTL: allow a verified, previously revoked workspace member to return via a fresh invitation.
-- Suspended members still require the existing administrator reactivation workflow.
-- This migration changes function definitions only; it does not mutate member or invite rows.
BEGIN;

DO $ttl_reinvite_preflight$
BEGIN
    IF to_regprocedure('public.ttl_prepare_workspace_invite_acceptance(text)') IS NULL
       OR md5(pg_get_functiondef('public.ttl_prepare_workspace_invite_acceptance(text)'::regprocedure)) <> 'd477b63184ce266835d31f0a2aceb3eb' THEN
        RAISE EXCEPTION 'Revoked-member reinvitation migration stopped: invitation preparation function changed; inspect before retrying';
    END IF;
    IF to_regprocedure('public.ttl_accept_workspace_invite(text,boolean)') IS NULL
       OR md5(pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure)) <> 'dbe3a50a142f3be0ec85b26966876635' THEN
        RAISE EXCEPTION 'Revoked-member reinvitation migration stopped: canonical acceptance function changed; inspect before retrying';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime','public.ttl_prepare_workspace_invite_acceptance(text)','EXECUTE')
       OR NOT has_function_privilege('ttl_app_runtime','public.ttl_accept_workspace_invite(text,boolean)','EXECUTE') THEN
        RAISE EXCEPTION 'Revoked-member reinvitation migration stopped: runtime execution grants are missing';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspace_memberships'
          AND column_name IN ('membership_status','membership_version','revoked_at','status_reason','updated_by_user_id')
        GROUP BY table_schema,table_name
        HAVING count(*)=5
    ) THEN
        RAISE EXCEPTION 'Revoked-member reinvitation migration stopped: workspace membership lifecycle columns are missing';
    END IF;
END
$ttl_reinvite_preflight$;

CREATE OR REPLACE FUNCTION public.ttl_prepare_workspace_invite_acceptance(p_token_hash text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_user_id_text text;
    v_user_id integer;
    v_user_email text;
    v_user_email_verified boolean;
    v_invite public.workspace_invites%ROWTYPE;
    v_workspace public.workspaces%ROWTYPE;
    v_membership_status text;
    v_membership_exists boolean := false;
    v_now timestamp without time zone := timezone('UTC', clock_timestamp());
BEGIN
    v_user_id_text := NULLIF(current_setting('ttl.user_id', true), '');
    IF v_user_id_text IS NULL OR v_user_id_text !~ '^[1-9][0-9]*$' THEN
        RETURN jsonb_build_object('result_code','auth_context_missing');
    END IF;
    v_user_id := v_user_id_text::integer;

    SELECT u.email,u.email_verified
      INTO v_user_email,v_user_email_verified
    FROM public.users u
    WHERE u.id=v_user_id;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('result_code','user_not_found');
    END IF;
    IF v_user_email_verified IS DISTINCT FROM true THEN
        RETURN jsonb_build_object('result_code','email_unverified');
    END IF;

    IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
        RETURN jsonb_build_object('result_code','not_found');
    END IF;

    -- Preserve the canonical lock order: invitation row, then workspace row.
    SELECT * INTO v_invite
    FROM public.workspace_invites i
    WHERE i.token_hash=p_token_hash
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('result_code','not_found');
    END IF;

    IF lower(btrim(v_invite.email))<>lower(btrim(v_user_email)) THEN
        RETURN jsonb_build_object('result_code','email_mismatch');
    END IF;

    v_now := timezone('UTC', clock_timestamp());
    IF v_invite.status='accepted' THEN
        RETURN jsonb_build_object('result_code','already_accepted');
    END IF;
    IF v_invite.status<>'pending' THEN
        RETURN jsonb_build_object('result_code','not_pending','invite_status',v_invite.status);
    END IF;
    IF v_invite.expires_at IS NULL OR v_invite.expires_at<=v_now THEN
        RETURN jsonb_build_object('result_code','expired');
    END IF;

    SELECT * INTO v_workspace
    FROM public.workspaces w
    WHERE w.id=v_invite.workspace_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('result_code','workspace_not_found');
    END IF;

    SELECT wm.membership_status
      INTO v_membership_status
    FROM public.workspace_memberships wm
    WHERE wm.workspace_id=v_invite.workspace_id
      AND wm.user_id=v_user_id
    FOR UPDATE;
    v_membership_exists := FOUND;

    IF v_membership_exists AND COALESCE(v_membership_status,'active') = 'suspended' THEN
        RETURN jsonb_build_object('result_code','membership_inactive_requires_reactivation');
    END IF;

    RETURN jsonb_build_object(
        'result_code','ready',
        'workspace_id',v_invite.workspace_id,
        'invite_id',v_invite.id,
        'seat_required',(NOT v_membership_exists OR v_membership_status='revoked')
    );
END;
$function$
;

REVOKE ALL ON FUNCTION public.ttl_prepare_workspace_invite_acceptance(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_prepare_workspace_invite_acceptance(text) TO ttl_app_runtime;

CREATE OR REPLACE FUNCTION public.ttl_accept_workspace_invite(p_token_hash text, p_dry_run boolean DEFAULT false)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
 SET statement_timeout TO '5s'
AS $function$
DECLARE
    v_user_id_text text;
    v_user_id integer;
    v_user_email text;
    v_user_name text;
    v_user_role text;
    v_user_email_verified boolean;
    v_invite public.workspace_invites%ROWTYPE;
    v_workspace public.workspaces%ROWTYPE;
    v_membership_id integer;
    v_membership_role text;
    v_membership_status text;
    v_membership_version integer;
    v_old_membership_version integer;
    v_membership_revoked_at timestamp with time zone;
    v_membership_reactivated boolean := false;
    v_membership_count bigint;
    v_has_seat_reservation boolean := false;
    v_now timestamp without time zone := timezone('UTC', clock_timestamp());
    v_old_status text;
    v_response jsonb;
BEGIN
    -- The user principal must have been established by the authenticated
    -- request dependency. Never accept a caller-supplied user ID or email.
    v_user_id_text := NULLIF(current_setting('ttl.user_id', true), '');
    IF v_user_id_text IS NULL OR v_user_id_text !~ '^[1-9][0-9]*$' THEN
        RETURN jsonb_build_object('result_code','auth_context_missing');
    END IF;
    v_user_id := v_user_id_text::integer;

    SELECT u.email,u.name,u.role,u.email_verified
      INTO v_user_email,v_user_name,v_user_role,v_user_email_verified
    FROM public.users u
    WHERE u.id=v_user_id;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('result_code','user_not_found');
    END IF;
    IF v_user_email_verified IS DISTINCT FROM true THEN
        RETURN jsonb_build_object('result_code','email_unverified');
    END IF;

    -- Only a SHA-256 token digest is accepted. Raw invitation tokens are
    -- never passed into or stored by this function.
    IF p_token_hash IS NULL OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
        RETURN jsonb_build_object('result_code','not_found');
    END IF;

    IF COALESCE(p_dry_run,false) THEN
        SELECT * INTO v_invite
        FROM public.workspace_invites i
        WHERE i.token_hash=p_token_hash;
    ELSE
        SELECT * INTO v_invite
        FROM public.workspace_invites i
        WHERE i.token_hash=p_token_hash
        FOR UPDATE;
    END IF;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('result_code','not_found');
    END IF;

    -- Email binding is checked inside the definer boundary before any
    -- invitation or workspace information is returned.
    IF lower(btrim(v_invite.email))<>lower(btrim(v_user_email)) THEN
        RETURN jsonb_build_object('result_code','email_mismatch');
    END IF;

    -- Re-evaluate the clock after any row-lock wait.
    v_now := timezone('UTC', clock_timestamp());

    IF v_invite.status='accepted' THEN
        SELECT wm.id,wm.role,wm.membership_status
          INTO v_membership_id,v_membership_role,v_membership_status
        FROM public.workspace_memberships wm
        WHERE wm.workspace_id=v_invite.workspace_id AND wm.user_id=v_user_id;
        IF NOT FOUND OR v_invite.accepted_by_user_id IS DISTINCT FROM v_user_id THEN
            RETURN jsonb_build_object('result_code','already_used');
        END IF;
        IF COALESCE(v_membership_status,'active') <> 'active' THEN
            RETURN jsonb_build_object('result_code','membership_inactive_requires_reactivation');
        END IF;
        v_response := jsonb_build_object(
            'message','Invite already accepted',
            'invite',jsonb_build_object(
                'id',v_invite.id,'workspace_id',v_invite.workspace_id,'email',v_invite.email,
                'role',v_invite.role,'status',v_invite.status,
                'invited_by_user_id',v_invite.invited_by_user_id,
                'accepted_by_user_id',v_invite.accepted_by_user_id,
                'created_at',v_invite.created_at,'expires_at',v_invite.expires_at,
                'accepted_at',v_invite.accepted_at
            ),
            'user',jsonb_build_object('id',v_user_id,'email',v_user_email,'name',v_user_name,'role',v_user_role),
            'membership',jsonb_build_object(
                'membership_id',v_membership_id,
                'workspace_id',v_invite.workspace_id,
                'user_id',v_user_id,
                'role',v_membership_role,
                'membership_status',CASE WHEN v_membership_reactivated THEN 'active' ELSE v_membership_status END,
                'membership_version',CASE WHEN v_membership_reactivated THEN v_membership_version ELSE v_old_membership_version END
            )
        );
        RETURN jsonb_build_object('result_code','already_accepted','response',v_response);
    END IF;

    IF v_invite.status<>'pending' THEN
        RETURN jsonb_build_object('result_code','not_pending','invite_status',v_invite.status);
    END IF;

    IF v_invite.expires_at IS NULL OR v_invite.expires_at<=v_now THEN
        IF NOT COALESCE(p_dry_run,false) THEN
            v_old_status := v_invite.status;
            UPDATE public.workspace_invites
               SET status='expired'
             WHERE id=v_invite.id
             RETURNING * INTO v_invite;
            INSERT INTO public.audit_events(
                event_type,entity_type,entity_id,actor_id,workspace_id,
                old_state,new_state,metadata_json
            ) VALUES (
                'workspace_invite_expired','workspace_invite',v_invite.id::text,v_user_id::text,
                v_invite.workspace_id::text,
                jsonb_build_object('status',v_old_status)::text,
                jsonb_build_object('status','expired')::text,
                jsonb_build_object('source','invites.accept_invite_by_token')::text
            );
        END IF;
        RETURN jsonb_build_object('result_code','expired');
    END IF;

    IF COALESCE(p_dry_run,false) THEN
        SELECT * INTO v_workspace
        FROM public.workspaces w
        WHERE w.id=v_invite.workspace_id;
    ELSE
        -- Serialize real acceptances for this workspace before checking the
        -- capacity and inserting a membership.
        SELECT * INTO v_workspace
        FROM public.workspaces w
        WHERE w.id=v_invite.workspace_id
        FOR UPDATE;
    END IF;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('result_code','workspace_not_found');
    END IF;

    IF COALESCE(p_dry_run,false) THEN
        SELECT wm.id,wm.role,wm.membership_status,wm.membership_version,wm.revoked_at
          INTO v_membership_id,v_membership_role,v_membership_status,v_old_membership_version,v_membership_revoked_at
        FROM public.workspace_memberships wm
        WHERE wm.workspace_id=v_invite.workspace_id AND wm.user_id=v_user_id;
    ELSE
        SELECT wm.id,wm.role,wm.membership_status,wm.membership_version,wm.revoked_at
          INTO v_membership_id,v_membership_role,v_membership_status,v_old_membership_version,v_membership_revoked_at
        FROM public.workspace_memberships wm
        WHERE wm.workspace_id=v_invite.workspace_id AND wm.user_id=v_user_id
        FOR UPDATE;
    END IF;

    IF FOUND THEN
        IF COALESCE(v_membership_status,'active') = 'suspended' THEN
            RETURN jsonb_build_object('result_code','membership_inactive_requires_reactivation');
        END IF;
        IF v_membership_status = 'revoked' THEN
            v_membership_role := CASE
                WHEN lower(btrim(COALESCE(v_invite.role,''))) IN ('member','operator','auditor')
                    THEN lower(btrim(v_invite.role))
                ELSE 'member'
            END;

            SELECT count(*) INTO v_membership_count
            FROM public.workspace_memberships wm
            WHERE wm.workspace_id=v_invite.workspace_id;

            SELECT EXISTS (
                SELECT 1
                FROM public.ttl_usage_reservations_v2 r
                WHERE r.workspace_id=v_invite.workspace_id
                  AND r.quota_key='quota.seats'
                  AND r.operation_key='workspace_invite.accept'
                  AND r.operation_reference=v_invite.id::text
                  AND r.requested_quantity=1
                  AND r.reservation_status='reserved'
                  AND r.expires_at>clock_timestamp()
            ) INTO v_has_seat_reservation;

            IF NOT v_has_seat_reservation
               AND COALESCE(v_workspace.member_limit,0)>0
               AND v_membership_count>=v_workspace.member_limit THEN
                RETURN jsonb_build_object('result_code','member_limit_reached');
            END IF;

            v_membership_version := GREATEST(1, COALESCE(v_old_membership_version,1)) + 1;
            IF NOT COALESCE(p_dry_run,false) THEN
                UPDATE public.workspace_memberships
                   SET membership_status='active',
                       role=v_membership_role,
                       activated_at=v_now,
                       suspended_at=NULL,
                       status_reason='Membership restored through acceptance of invitation #' || v_invite.id::text || '.',
                       membership_version=GREATEST(1, COALESCE(membership_version,1)) + 1,
                       updated_by_user_id=v_user_id,
                       updated_at=clock_timestamp()
                 WHERE id=v_membership_id
                 RETURNING membership_version INTO v_membership_version;

                INSERT INTO public.audit_events(
                    event_type,entity_type,entity_id,actor_id,workspace_id,
                    old_state,new_state,metadata_json
                ) VALUES (
                    'workspace_membership_reactivated_from_invite','workspace_membership',v_membership_id::text,v_user_id::text,
                    v_invite.workspace_id::text,
                    jsonb_build_object(
                        'membership_status','revoked',
                        'membership_version',v_old_membership_version,
                        'revoked_at',v_membership_revoked_at
                    )::text,
                    jsonb_build_object(
                        'membership_status','active',
                        'membership_version',v_membership_version,
                        'revoked_at',v_membership_revoked_at
                    )::text,
                    jsonb_build_object(
                        'source','invites.accept_invite_by_token',
                        'invite_id',v_invite.id,
                        'reactivation_method','verified_email_bound_invitation'
                    )::text
                );
            END IF;
            v_membership_reactivated := true;
        ELSIF COALESCE(v_membership_status,'active') <> 'active' THEN
            RETURN jsonb_build_object('result_code','membership_inactive_requires_reactivation');
        END IF;
        IF NOT COALESCE(p_dry_run,false) THEN
            v_old_status := v_invite.status;
            UPDATE public.workspace_invites
               SET status='accepted',accepted_by_user_id=v_user_id,accepted_at=v_now
             WHERE id=v_invite.id
             RETURNING * INTO v_invite;
            INSERT INTO public.audit_events(
                event_type,entity_type,entity_id,actor_id,workspace_id,
                old_state,new_state,metadata_json
            ) VALUES (
                'workspace_invite_accepted','workspace_invite',v_invite.id::text,v_user_id::text,
                v_invite.workspace_id::text,
                jsonb_build_object('status',v_old_status)::text,
                jsonb_build_object('status',v_invite.status,'accepted_by_user_id',v_user_id,
                                   'accepted_at',v_invite.accepted_at)::text,
                jsonb_build_object(
                    'source','invites.accept_invite_by_token',
                    'membership_already_present',true,
                    'membership_reactivated_from_revoked',v_membership_reactivated,
                    'membership_id',v_membership_id
                )::text
            );
        END IF;
        v_response := jsonb_build_object(
            'message',CASE WHEN COALESCE(p_dry_run,false) THEN 'Invite can be accepted' ELSE 'Invite accepted' END,
            'invite',jsonb_build_object(
                'id',v_invite.id,'workspace_id',v_invite.workspace_id,'email',v_invite.email,
                'role',v_invite.role,'status',CASE WHEN COALESCE(p_dry_run,false) THEN v_invite.status ELSE 'accepted' END,
                'invited_by_user_id',v_invite.invited_by_user_id,
                'accepted_by_user_id',CASE WHEN COALESCE(p_dry_run,false) THEN v_invite.accepted_by_user_id ELSE v_user_id END,
                'created_at',v_invite.created_at,'expires_at',v_invite.expires_at,
                'accepted_at',CASE WHEN COALESCE(p_dry_run,false) THEN v_invite.accepted_at ELSE v_now END
            ),
            'user',jsonb_build_object('id',v_user_id,'email',v_user_email,'name',v_user_name,'role',v_user_role),
            'membership',jsonb_build_object('workspace_id',v_invite.workspace_id,'user_id',v_user_id,'role',v_membership_role)
        );
        RETURN jsonb_build_object(
            'result_code',CASE WHEN COALESCE(p_dry_run,false) THEN 'ready' ELSE 'accepted' END,
            'response',v_response
        );
    END IF;

    -- Preserve legacy retained-row semantics when V2 has not supplied a
    -- reservation. The canonical V2 quota adapter counts active rows only.
    SELECT count(*) INTO v_membership_count
    FROM public.workspace_memberships wm
    WHERE wm.workspace_id=v_invite.workspace_id;

    -- When Entitlements V2 has reserved this exact invitation's seat in the
    -- same transaction, the V2 quota limit is authoritative and the legacy
    -- workspace.member_limit must not impose a second, potentially lower cap.
    SELECT EXISTS (
        SELECT 1
        FROM public.ttl_usage_reservations_v2 r
        WHERE r.workspace_id=v_invite.workspace_id
          AND r.quota_key='quota.seats'
          AND r.operation_key='workspace_invite.accept'
          AND r.operation_reference=v_invite.id::text
          AND r.requested_quantity=1
          AND r.reservation_status='reserved'
          AND r.expires_at>clock_timestamp()
    ) INTO v_has_seat_reservation;

    IF NOT v_has_seat_reservation
       AND COALESCE(v_workspace.member_limit,0)>0
       AND v_membership_count>=v_workspace.member_limit THEN
        RETURN jsonb_build_object('result_code','member_limit_reached');
    END IF;

    v_membership_role := CASE
        WHEN lower(btrim(COALESCE(v_invite.role,''))) IN ('member','operator','auditor')
            THEN lower(btrim(v_invite.role))
        ELSE 'member'
    END;

    IF COALESCE(p_dry_run,false) THEN
        v_response := jsonb_build_object(
            'message','Invite can be accepted',
            'invite',jsonb_build_object(
                'id',v_invite.id,'workspace_id',v_invite.workspace_id,'email',v_invite.email,
                'role',v_invite.role,'status',v_invite.status,
                'invited_by_user_id',v_invite.invited_by_user_id,
                'accepted_by_user_id',v_invite.accepted_by_user_id,
                'created_at',v_invite.created_at,'expires_at',v_invite.expires_at,
                'accepted_at',v_invite.accepted_at
            ),
            'user',jsonb_build_object('id',v_user_id,'email',v_user_email,'name',v_user_name,'role',v_user_role),
            'membership',jsonb_build_object('workspace_id',v_invite.workspace_id,'user_id',v_user_id,'role',v_membership_role)
        );
        RETURN jsonb_build_object('result_code','ready','response',v_response);
    END IF;

    INSERT INTO public.workspace_memberships(workspace_id,user_id,role)
    VALUES (v_invite.workspace_id,v_user_id,v_membership_role)
    ON CONFLICT (workspace_id,user_id) DO NOTHING
    RETURNING id,role INTO v_membership_id,v_membership_role;

    IF v_membership_id IS NULL THEN
        -- Another authorized membership path won the unique-key race.
        SELECT wm.id,wm.role,wm.membership_status
          INTO v_membership_id,v_membership_role,v_membership_status
        FROM public.workspace_memberships wm
        WHERE wm.workspace_id=v_invite.workspace_id AND wm.user_id=v_user_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'C2.3C membership insert race could not be reconciled';
        END IF;
        IF COALESCE(v_membership_status,'active') <> 'active' THEN
            RETURN jsonb_build_object('result_code','membership_inactive_requires_reactivation');
        END IF;
        v_old_status := v_invite.status;
        UPDATE public.workspace_invites
           SET status='accepted',accepted_by_user_id=v_user_id,accepted_at=v_now
         WHERE id=v_invite.id
         RETURNING * INTO v_invite;
        INSERT INTO public.audit_events(
            event_type,entity_type,entity_id,actor_id,workspace_id,
            old_state,new_state,metadata_json
        ) VALUES (
            'workspace_invite_accepted','workspace_invite',v_invite.id::text,v_user_id::text,
            v_invite.workspace_id::text,
            jsonb_build_object('status',v_old_status)::text,
            jsonb_build_object('status',v_invite.status,'accepted_by_user_id',v_user_id,
                               'accepted_at',v_invite.accepted_at)::text,
            jsonb_build_object('source','invites.accept_invite_by_token','membership_race_reconciled',true)::text
        );
        v_response := jsonb_build_object(
            'message','Invite accepted',
            'invite',jsonb_build_object(
                'id',v_invite.id,'workspace_id',v_invite.workspace_id,'email',v_invite.email,
                'role',v_invite.role,'status',v_invite.status,
                'invited_by_user_id',v_invite.invited_by_user_id,
                'accepted_by_user_id',v_invite.accepted_by_user_id,
                'created_at',v_invite.created_at,'expires_at',v_invite.expires_at,
                'accepted_at',v_invite.accepted_at
            ),
            'user',jsonb_build_object('id',v_user_id,'email',v_user_email,'name',v_user_name,'role',v_user_role),
            'membership',jsonb_build_object('workspace_id',v_invite.workspace_id,'user_id',v_user_id,'role',v_membership_role)
        );
        RETURN jsonb_build_object('result_code','accepted','response',v_response);
    END IF;

    v_old_status := v_invite.status;
    UPDATE public.workspace_invites
       SET status='accepted',accepted_by_user_id=v_user_id,accepted_at=v_now
     WHERE id=v_invite.id
     RETURNING * INTO v_invite;

    INSERT INTO public.audit_events(
        event_type,entity_type,entity_id,actor_id,workspace_id,
        old_state,new_state,metadata_json
    ) VALUES (
        'workspace_invite_accepted','workspace_invite',v_invite.id::text,v_user_id::text,
        v_invite.workspace_id::text,
        jsonb_build_object('status',v_old_status)::text,
        jsonb_build_object(
            'status',v_invite.status,
            'accepted_by_user_id',v_invite.accepted_by_user_id,
            'accepted_at',v_invite.accepted_at
        )::text,
        jsonb_build_object('source','invites.accept_workspace_invite','role',v_invite.role)::text
    );
    INSERT INTO public.audit_events(
        event_type,entity_type,entity_id,actor_id,workspace_id,
        old_state,new_state,metadata_json
    ) VALUES (
        'workspace_membership_created_from_invite','workspace_membership',v_membership_id::text,v_user_id::text,
        v_invite.workspace_id::text,
        NULL,
        jsonb_build_object('workspace_id',v_invite.workspace_id,'user_id',v_user_id,'role',v_membership_role)::text,
        jsonb_build_object('source','invites.accept_invite_by_token','invite_id',v_invite.id)::text
    );

    v_response := jsonb_build_object(
        'message','Invite accepted',
        'invite',jsonb_build_object(
            'id',v_invite.id,'workspace_id',v_invite.workspace_id,'email',v_invite.email,
            'role',v_invite.role,'status',v_invite.status,
            'invited_by_user_id',v_invite.invited_by_user_id,
            'accepted_by_user_id',v_invite.accepted_by_user_id,
            'created_at',v_invite.created_at,'expires_at',v_invite.expires_at,
            'accepted_at',v_invite.accepted_at
        ),
        'user',jsonb_build_object('id',v_user_id,'email',v_user_email,'name',v_user_name,'role',v_user_role),
        'membership',jsonb_build_object('workspace_id',v_invite.workspace_id,'user_id',v_user_id,'role',v_membership_role)
    );
    RETURN jsonb_build_object('result_code','accepted','response',v_response);
END;
$function$
;

REVOKE ALL ON FUNCTION public.ttl_accept_workspace_invite(text,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_accept_workspace_invite(text,boolean) TO ttl_app_runtime;

DO $ttl_reinvite_postflight$
DECLARE
    v_prepare text := pg_get_functiondef('public.ttl_prepare_workspace_invite_acceptance(text)'::regprocedure);
    v_accept text := pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure);
    v_prepare_compact text;
    v_accept_compact text;
BEGIN
    -- Remove whitespace and case differences from pg_get_functiondef output
    -- while checking the actual status and seat predicates.
    v_prepare_compact := regexp_replace(lower(v_prepare), '[[:space:]]+', '', 'g');
    v_accept_compact := regexp_replace(lower(v_accept), '[[:space:]]+', '', 'g');
    IF position('coalesce(v_membership_status,''active'')=''suspended''' in v_prepare_compact) = 0
       OR position('v_membership_status=''revoked''' in v_prepare_compact) = 0
       OR position('''seat_required'',(notv_membership_existsorv_membership_status=''revoked'')' in v_prepare_compact) = 0 THEN
        RAISE EXCEPTION 'Revoked-member reinvitation migration failed postflight: preparation status rules are incomplete';
    END IF;
    IF position('workspace_membership_reactivated_from_invite' in v_accept_compact) = 0
       OR position('setmembership_status=''active''' in v_accept_compact) = 0
       OR position('membership_reactivated_from_revoked' in v_accept_compact) = 0 THEN
        RAISE EXCEPTION 'Revoked-member reinvitation migration failed postflight: acceptance reactivation/audit path is incomplete';
    END IF;
END
$ttl_reinvite_postflight$;

COMMIT;
