-- TTL MT4 connection-scoped Expert Advisor authentication verifier.
-- Additive SECURITY DEFINER function only; no table, column, policy, or data changes.
-- Apply after 00_preflight_read_only.sql passes, using neondb_owner.
CREATE OR REPLACE FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(
    p_workspace_id INTEGER,
    p_connection_id VARCHAR,
    p_token_hash VARCHAR(64)
)
RETURNS TABLE (
    workspace_id INTEGER,
    connection_id VARCHAR
)
LANGUAGE sql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
    SELECT pc.workspace_id, pc.id::VARCHAR
      FROM public.provider_connections AS pc
     WHERE session_user = 'ttl_app_runtime'
       AND p_workspace_id IS NOT NULL
       AND p_workspace_id > 0
       AND p_connection_id IS NOT NULL
       AND length(p_connection_id) > 0
       AND p_token_hash IS NOT NULL
       AND p_token_hash ~ '^[0-9a-f]{64}$'
       AND pc.workspace_id = p_workspace_id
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
     LIMIT 1
$function$;

REVOKE ALL ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR)
    FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR)
    TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_mt4_connection_bridge_authenticate_v1(INTEGER, VARCHAR, VARCHAR) IS
    'Authenticates one MT4 Provider Connection pairing token digest before workspace RLS scope is established. Returns only the verified workspace and connection identity; supports encrypted-token digest and legacy raw-token records.';
