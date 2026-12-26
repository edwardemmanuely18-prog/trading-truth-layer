-- TTL Windows Agent -> Provider Connector authentication bridge.
-- Additive SECURITY DEFINER function only. No table, column, policy, or data changes.
-- Apply only after 00_preflight_read_only.sql passes, using neondb_owner
-- through the approved Neon DDL procedure. Do not apply to production here.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_WINDOWS_AGENT_PROVIDER_CONNECTOR_BRIDGE_WRONG_DDL_ROLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime')
       OR to_regclass('public.ttl_windows_agents_v2') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_WINDOWS_AGENT_PROVIDER_CONNECTOR_BRIDGE_BASE_SCHEMA_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_windows_agent_authenticate_provider_enrollment_v1(uuid,character)') IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_WINDOWS_AGENT_PROVIDER_CONNECTOR_BRIDGE_FUNCTION_EXISTS_REVIEW_BEFORE_APPLY';
    END IF;
END;
$guard$;

CREATE FUNCTION public.ttl_windows_agent_authenticate_provider_enrollment_v1(
    p_agent_id uuid,
    p_token_hash character(64)
)
RETURNS TABLE (
    workspace_id integer,
    created_by_user_id integer,
    agent_label text,
    agent_version text
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501',
            MESSAGE='TTL Windows Agent authentication function requires ttl_app_runtime';
    END IF;

    -- Invalid or absent inputs deliberately return no identity instead of
    -- distinguishing malformed credentials from unknown/revoked credentials.
    IF p_agent_id IS NULL
       OR p_token_hash IS NULL
       OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
        RETURN;
    END IF;

    RETURN QUERY
    SELECT
        a.workspace_id,
        a.created_by_user_id,
        a.agent_label,
        a.agent_version
    FROM public.ttl_windows_agents_v2 AS a
    WHERE a.agent_id = p_agent_id
      AND a.token_hash = p_token_hash
      AND a.agent_status = 'active'
      AND a.revoked_at IS NULL
      AND EXISTS (
          SELECT 1
          FROM public.workspace_memberships AS wm
          WHERE wm.workspace_id = a.workspace_id
            AND wm.user_id = a.created_by_user_id
            AND wm.membership_status = 'active'
      )
    LIMIT 1;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_windows_agent_authenticate_provider_enrollment_v1(uuid,character)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_windows_agent_authenticate_provider_enrollment_v1(uuid,character)
    FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_windows_agent_authenticate_provider_enrollment_v1(uuid,character)
    TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_windows_agent_authenticate_provider_enrollment_v1(uuid,character) IS
    'Read-only bridge verifier. Resolves an active TTL Windows Agent bearer hash to its recorded creator and workspace only while that creator retains active workspace membership. Does not issue or return any credential.';

COMMIT;
