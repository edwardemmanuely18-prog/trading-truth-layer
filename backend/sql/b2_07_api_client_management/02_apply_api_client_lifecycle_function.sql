-- TTL B2-07 | API-client lifecycle transition | ADDITIVE INSTALL
-- Target: trading-truth-layer / ttl-244-isolated-acceptance / ttl244_acceptance
-- Execute the complete file as neondb_owner.
-- Adds one narrowly scoped transition function. No table/row backfill or destructive DDL.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
  IF current_database() <> 'ttl244_acceptance' THEN
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_WRONG_DATABASE';
  END IF;
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_WRONG_DDL_ROLE';
  END IF;
  IF to_regclass('public.ttl_api_clients_v2') IS NULL
     OR to_regclass('public.ttl_api_client_events_v2') IS NULL
     OR to_regclass('public.ttl_api_client_credentials_v2') IS NULL
     OR to_regclass('public.ttl_api_client_credential_events_v2') IS NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_API_CLIENT_FOUNDATION_MISSING';
  END IF;
  IF to_regprocedure('public.ttl_b207_transition_api_client_v2(integer,uuid,text,integer,text)') IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_TRANSITION_FUNCTION_ALREADY_EXISTS';
  END IF;
END;
$guard$;

CREATE FUNCTION public.ttl_b207_transition_api_client_v2(
    p_workspace_id integer,
    p_api_client_id uuid,
    p_target_status text,
    p_actor_user_id integer,
    p_reason text
)
RETURNS TABLE(
    api_client_id uuid,
    previous_status text,
    client_status text,
    changed boolean
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_client public.ttl_api_clients_v2%ROWTYPE;
    v_now timestamptz := clock_timestamp();
    v_event_type text;
    v_event_identity text;
    v_credential public.ttl_api_client_credentials_v2%ROWTYPE;
    v_workspace_context text;
    v_user_context text;
BEGIN
    -- This function is callable only through the API runtime role. Application
    -- authorization still requires an active human membership, Administration
    -- Operating access, identity.manage and the Settings subdomain entitlement.
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='API client lifecycle function requires ttl_app_runtime';
    END IF;

    v_workspace_context := NULLIF(current_setting('ttl.workspace_id', true), '');
    v_user_context := NULLIF(current_setting('ttl.user_id', true), '');
    IF p_workspace_id IS NULL OR v_workspace_context IS NULL
       OR v_workspace_context::integer <> p_workspace_id THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='API client lifecycle workspace context mismatch';
    END IF;
    IF p_actor_user_id IS NULL OR v_user_context IS NULL
       OR v_user_context::integer <> p_actor_user_id THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='API client lifecycle actor context mismatch';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM public.workspace_memberships wm
        WHERE wm.workspace_id = p_workspace_id
          AND wm.user_id = p_actor_user_id
          AND wm.membership_status = 'active'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='API client lifecycle requires an active workspace member';
    END IF;
    IF p_target_status IS NULL OR p_target_status NOT IN ('active','suspended','revoked') THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='Unsupported API client lifecycle target';
    END IF;
    IF p_reason IS NULL OR length(btrim(p_reason)) < 10 OR length(btrim(p_reason)) > 500 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='API client lifecycle reason must be 10 to 500 characters';
    END IF;

    SELECT c.* INTO v_client
    FROM public.ttl_api_clients_v2 c
    WHERE c.workspace_id = p_workspace_id
      AND c.api_client_id = p_api_client_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='P0002', MESSAGE='API client not found in workspace';
    END IF;

    IF v_client.client_status = p_target_status THEN
        RETURN QUERY SELECT v_client.api_client_id, v_client.client_status, v_client.client_status, false;
        RETURN;
    END IF;

    IF NOT (
        (v_client.client_status = 'pending' AND p_target_status IN ('active','revoked'))
        OR (v_client.client_status = 'active' AND p_target_status IN ('suspended','revoked'))
        OR (v_client.client_status = 'suspended' AND p_target_status IN ('active','revoked'))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',
            MESSAGE='Invalid API client lifecycle transition: ' || v_client.client_status || ' -> ' || p_target_status;
    END IF;

    previous_status := v_client.client_status;
    IF p_target_status = 'active' THEN
        v_event_type := CASE WHEN v_client.client_status = 'suspended' THEN 'reinstated' ELSE 'activated' END;
        UPDATE public.ttl_api_clients_v2
        SET client_status = 'active',
            activated_at = COALESCE(activated_at, v_now),
            suspended_at = NULL,
            updated_at = v_now
        WHERE workspace_id = p_workspace_id AND ttl_api_clients_v2.api_client_id = p_api_client_id;
    ELSIF p_target_status = 'suspended' THEN
        v_event_type := 'suspended';
        UPDATE public.ttl_api_clients_v2
        SET client_status = 'suspended', suspended_at = v_now, updated_at = v_now
        WHERE workspace_id = p_workspace_id AND ttl_api_clients_v2.api_client_id = p_api_client_id;
    ELSE
        v_event_type := 'revoked';
        UPDATE public.ttl_api_clients_v2
        SET client_status = 'revoked', revoked_at = v_now, updated_at = v_now
        WHERE workspace_id = p_workspace_id AND ttl_api_clients_v2.api_client_id = p_api_client_id;

        -- Revoking a client revokes every still-active credential in the same
        -- transaction. Historical credentials and their events are preserved.
        FOR v_credential IN
            SELECT cr.*
            FROM public.ttl_api_client_credentials_v2 cr
            WHERE cr.workspace_id = p_workspace_id
              AND cr.api_client_id = p_api_client_id
              AND cr.credential_status = 'active'
            FOR UPDATE
        LOOP
            UPDATE public.ttl_api_client_credentials_v2
            SET credential_status = 'revoked',
                revoked_at = v_now,
                revoked_by_user_id = p_actor_user_id,
                revocation_reason = 'API client revoked: ' || btrim(p_reason),
                updated_at = v_now
            WHERE workspace_id = p_workspace_id
              AND credential_id = v_credential.credential_id;

            INSERT INTO public.ttl_api_client_credential_events_v2 (
                workspace_id, credential_id, event_type, event_identity,
                actor_user_id, event_metadata, occurred_at
            ) VALUES (
                p_workspace_id, v_credential.credential_id, 'revoked',
                'client-revoked:' || p_api_client_id::text || ':' || v_credential.credential_id::text,
                p_actor_user_id,
                jsonb_build_object('reason', btrim(p_reason), 'revocation_source', 'api_client_lifecycle'),
                v_now
            );
        END LOOP;
    END IF;

    v_event_identity := 'lifecycle:' || p_api_client_id::text || ':' || gen_random_uuid()::text;
    INSERT INTO public.ttl_api_client_events_v2 (
        workspace_id, api_client_id, event_type, event_identity,
        actor_user_id, event_metadata, occurred_at
    ) VALUES (
        p_workspace_id, p_api_client_id, v_event_type, v_event_identity,
        p_actor_user_id,
        jsonb_build_object(
            'previous_status', v_client.client_status,
            'target_status', p_target_status,
            'reason', btrim(p_reason),
            'credential_revocations_cascaded', CASE WHEN p_target_status='revoked' THEN true ELSE false END
        ),
        v_now
    );

    RETURN QUERY SELECT p_api_client_id, previous_status, p_target_status, true;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_b207_transition_api_client_v2(integer,uuid,text,integer,text) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_b207_transition_api_client_v2(integer,uuid,text,integer,text) FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_b207_transition_api_client_v2(integer,uuid,text,integer,text) TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_b207_transition_api_client_v2(integer,uuid,text,integer,text) IS
'B2-07 controlled API-client lifecycle transition. Requires runtime session, matching verified user/workspace context and active workspace membership; application route additionally requires Administration Operating + identity.manage. Revocation cascades to active credential verifiers and appends immutable events.';

COMMIT;
