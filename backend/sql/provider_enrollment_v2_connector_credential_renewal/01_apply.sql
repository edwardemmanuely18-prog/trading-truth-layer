-- TTL Provider Enrollment V2 connector credential renewal compatibility patch.
-- Additive function-definition replacement only.
-- Apply only after 00_preflight_read_only.sql passes, using the approved
-- Neon DDL procedure and neondb_owner. Do not apply directly to production here.
--
-- The verifier authenticates ownership of the exact hashed credential and
-- connector state. Credential expiry is deliberately classified by the Python
-- service so the Agent receives connector_credential_expired and can re-pair
-- the same Ed25519 key. Revoked/failed/pending connectors remain inaccessible.

BEGIN;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_PROVIDER_CONNECTOR_CREDENTIAL_RENEWAL_WRONG_DDL_ROLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime')
       OR to_regclass('public.provider_connectors') IS NULL
       OR to_regprocedure('public.ttl_provider_connector_authenticate_v1(character varying,character varying)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_PROVIDER_CONNECTOR_CREDENTIAL_RENEWAL_BASE_SCHEMA_MISSING';
    END IF;
END;
$guard$;

CREATE OR REPLACE FUNCTION public.ttl_provider_connector_authenticate_v1(
    p_connector_id VARCHAR(36),
    p_credential_token_hash VARCHAR(64)
)
RETURNS TABLE (
    workspace_id INTEGER,
    connector_id VARCHAR(36)
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501',
            MESSAGE='Provider connector credential verifier requires ttl_app_runtime';
    END IF;

    IF p_connector_id IS NULL
       OR p_credential_token_hash IS NULL
       OR p_credential_token_hash !~ '^[0-9a-f]{64}$' THEN
        RETURN;
    END IF;

    RETURN QUERY
    SELECT c.workspace_id, c.id
      FROM public.provider_connectors AS c
     WHERE c.id = p_connector_id
       AND c.credential_token_hash = p_credential_token_hash
       AND c.revoked_at IS NULL
       AND c.status IN (
           'paired', 'connected', 'degraded', 'disconnected', 'reauth_required'
       )
     LIMIT 1;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_provider_connector_authenticate_v1(VARCHAR, VARCHAR)
    FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_provider_connector_authenticate_v1(VARCHAR, VARCHAR)
    FROM ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_provider_connector_authenticate_v1(VARCHAR, VARCHAR)
    TO ttl_app_runtime;

COMMENT ON FUNCTION public.ttl_provider_connector_authenticate_v1(VARCHAR, VARCHAR) IS
    'Verifies exact connector bearer hash and operational/reauth_required identity only. Credential expiry is enforced by the Python service, which returns connector_credential_expired to the paired Agent for same-key renewal. Revoked, failed and pending identities are excluded.';

COMMIT;
