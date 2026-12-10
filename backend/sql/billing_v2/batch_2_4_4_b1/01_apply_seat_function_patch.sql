-- TTL V2 Billing & Entitlements | Batch 2.4.4-B1 | Apply function patch
-- Execute only after 00_preflight_read_only.sql is reviewed and all guards pass.
-- No table/schema/catalogue/grant/subscription/usage rows are changed.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='120s';
SET LOCAL search_path TO public;

DO $ttl_b244b1_guard$
DECLARE
    v_md5 text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 requires neondb / neondb_owner';
    END IF;
    SELECT md5(pg_get_functiondef('public.ttl_accept_workspace_invite(text,boolean)'::regprocedure))
      INTO v_md5;
    IF v_md5 <> '4fb5c560bf9a28d523eb449ddc6705f0' THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: invite function definition fingerprint changed; expected 4fb5c560bf9a28d523eb449ddc6705f0, found %', v_md5;
    END IF;
    IF to_regprocedure('public.ttl_prepare_workspace_invite_acceptance(text)') IS NOT NULL THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: preparation helper already exists; inspect before retrying';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime','public.ttl_accept_workspace_invite(text,boolean)','EXECUTE') THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: runtime cannot execute canonical invitation function';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM information_schema.columns WHERE table_schema='public'
        AND table_name='workspace_memberships' AND column_name='membership_status'
    ) OR NOT EXISTS (
      SELECT 1 FROM information_schema.columns WHERE table_schema='public'
        AND table_name='ttl_usage_reservations_v2' AND column_name='operation_key'
    ) OR NOT EXISTS (
      SELECT 1 FROM information_schema.columns WHERE table_schema='public'
        AND table_name='ttl_usage_reservations_v2' AND column_name='operation_reference'
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: required seat lifecycle / reservation columns are missing';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_class c
      WHERE c.oid='public.ttl_usage_reservations_v2'::regclass
        AND c.relrowsecurity AND c.relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: usage reservation RLS / FORCE RLS is not enabled';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_class c
      WHERE c.oid='public.workspace_memberships'::regclass
        AND c.relrowsecurity
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: workspace membership RLS is not enabled';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname='public' AND tablename='workspace_memberships'
        AND policyname='ttl_app_runtime_workspace_memberships_select'
        AND cmd='SELECT' AND 'ttl_app_runtime'=ANY(roles)
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: runtime active-membership capacity read policy is missing';
    END IF;
    IF NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname='public' AND tablename='ttl_usage_reservations_v2'
        AND policyname='ttl_app_runtime_usage_reservations_select_v2'
        AND 'ttl_app_runtime'=ANY(roles)
    ) OR NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname='public' AND tablename='ttl_usage_reservations_v2'
        AND policyname='ttl_app_runtime_usage_reservations_insert_v2'
        AND 'ttl_app_runtime'=ANY(roles)
    ) OR NOT EXISTS (
      SELECT 1 FROM pg_policies
      WHERE schemaname='public' AND tablename='ttl_usage_reservations_v2'
        AND policyname='ttl_app_runtime_usage_reservations_update_v2'
        AND 'ttl_app_runtime'=ANY(roles)
    ) THEN
        RAISE EXCEPTION 'TTL Batch 2.4.4-B1 stopped: required workspace-scoped runtime reservation policies are missing';
    END IF;
END
$ttl_b244b1_guard$;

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
      AND wm.user_id=v_user_id;
    v_membership_exists := FOUND;

    IF v_membership_exists AND COALESCE(v_membership_status,'active') <> 'active' THEN
        RETURN jsonb_build_object('result_code','membership_inactive_requires_reactivation');
    END IF;

    RETURN jsonb_build_object(
        'result_code','ready',
        'workspace_id',v_invite.workspace_id,
        'invite_id',v_invite.id,
        'seat_required',NOT v_membership_exists
    );
END;
$function$;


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
            'membership',jsonb_build_object('workspace_id',v_invite.workspace_id,'user_id',v_user_id,'role',v_membership_role)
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

    SELECT wm.id,wm.role,wm.membership_status
      INTO v_membership_id,v_membership_role,v_membership_status
    FROM public.workspace_memberships wm
    WHERE wm.workspace_id=v_invite.workspace_id AND wm.user_id=v_user_id;

    IF FOUND THEN
        IF COALESCE(v_membership_status,'active') <> 'active' THEN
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
                jsonb_build_object('source','invites.accept_invite_by_token','membership_already_present',true)::text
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
$function$;

COMMIT;
