-- TTL B2-07 | API-client lifecycle transition | READ ONLY POSTCHECK
-- Target: trading-truth-layer / ttl-244-isolated-acceptance / ttl244_acceptance
-- Execute as neondb_owner. No records or schema objects are changed.
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       session_user AS session_role,
       current_setting('server_version') AS server_version,
       current_setting('transaction_read_only') AS transaction_read_only;

DO $postcheck$
DECLARE
    v_owner text;
    v_security_definer boolean;
    v_settings text[];
    v_runtime_execute boolean;
    v_public_execute boolean;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_WRONG_DDL_ROLE';
    END IF;
    SELECT pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig,
           has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE'),
           EXISTS (
               SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
               WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
           )
      INTO v_owner, v_security_definer, v_settings, v_runtime_execute, v_public_execute
    FROM pg_proc p
    WHERE p.oid=to_regprocedure('public.ttl_b207_transition_api_client_v2(integer,uuid,text,integer,text)');
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_TRANSITION_FUNCTION_MISSING';
    END IF;
    IF v_owner <> 'neondb_owner'
       OR v_security_definer IS DISTINCT FROM true
       OR NOT COALESCE(v_settings @> ARRAY['search_path=pg_catalog, public'], false)
       OR v_runtime_execute IS DISTINCT FROM true
       OR v_public_execute IS DISTINCT FROM false THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_TRANSITION_FUNCTION_SECURITY_POSTCHECK_FAILED';
    END IF;
END;
$postcheck$;

SELECT p.oid::regprocedure AS function_signature,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       pg_get_userbyid(p.proowner) AS function_owner,
       has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_execute,
       EXISTS (
          SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
          WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
       ) AS public_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname='ttl_b207_transition_api_client_v2';

SELECT 'ttl_api_clients_v2' AS table_name, count(*) AS persisted_rows FROM public.ttl_api_clients_v2
UNION ALL SELECT 'ttl_api_client_events_v2', count(*) FROM public.ttl_api_client_events_v2
UNION ALL SELECT 'ttl_api_client_credentials_v2', count(*) FROM public.ttl_api_client_credentials_v2
UNION ALL SELECT 'ttl_api_client_credential_events_v2', count(*) FROM public.ttl_api_client_credential_events_v2;

ROLLBACK;
