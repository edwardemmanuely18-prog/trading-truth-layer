-- TTL MT4 connection-scoped Expert Advisor authentication verifier.
-- Additive SECURITY DEFINER function only; no table, column, policy, or data changes.
-- Apply after 00_preflight_read_only.sql passes, using the approved Neon DDL
-- procedure and neondb_owner. Do not execute from an application request.
BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_MT4_BRIDGE_AUTH_WRONG_DDL_ROLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime')
       OR to_regclass('public.provider_connections') IS NULL
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_MT4_BRIDGE_AUTH_BASE_SCHEMA_MISSING';
    END IF;
END;
$guard$;

CREATE OR REPLACE FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(
    p_workspace_id INTEGER,
    p_connection_id VARCHAR,
    p_token_hash VARCHAR(64)
)
RETURNS TABLE (
    workspace_id INTEGER,
    connection_id VARCHAR
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501',
            MESSAGE='MT4 bridge verifier requires ttl_app_runtime';
    END IF;

    IF p_workspace_id IS NULL
       OR p_workspace_id <= 0
       OR p_connection_id IS NULL
       OR length(p_connection_id) = 0
       OR p_token_hash IS NULL
       OR p_token_hash !~ '^[0-9a-f]{64}$' THEN
        RETURN;
    END IF;

    RETURN QUERY
    SELECT pc.workspace_id, pc.id::VARCHAR
      FROM public.provider_connections AS pc
     WHERE pc.workspace_id = p_workspace_id
       AND pc.id = p_connection_id
       AND lower(regexp_replace(btrim(pc.provider), '\s+', ' ', 'g'))
            IN ('metatrader 4', 'metatrader4', 'mt4')
       AND COALESCE(pc.configuration #>> '{bridge,pairing_state}', 'pending')
            NOT IN ('expired', 'revoked', 'not_applicable')
       AND (
            pc.configuration #>> '{bridge,pairing_token_sha256}' = p_token_hash
            OR encode(
                sha256(convert_to(COALESCE(pc.configuration #>> '{bridge,pairing_token}', ''), 'UTF8')),
                'hex'
            ) = p_token_hash
       )
     LIMIT 1;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR)
    FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR)
    TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR) IS
    'Authenticates one MT4 Provider Connection pairing token digest before workspace RLS scope is established. Returns only the verified workspace and connection identity; supports encrypted-token digest and legacy raw-token records.';

COMMIT;
