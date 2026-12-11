-- TTL B2-07 | API-client lifecycle control function | READ ONLY PREFLIGHT
-- Target: trading-truth-layer / ttl-244-isolated-acceptance / ttl244_acceptance
-- Execute as neondb_owner. No records or schema objects are changed.
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT current_database() AS database_name,
       current_user AS execution_role,
       session_user AS session_role,
       current_setting('server_version') AS server_version,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_database() = 'ttl244_acceptance' AS expected_database,
       current_user = 'neondb_owner' AS expected_ddl_owner;

DO $preflight$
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
    RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='B2_07_TRANSITION_FUNCTION_ALREADY_EXISTS_REVIEW_BEFORE_APPLY';
  END IF;
END;
$preflight$;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_table_update
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('ttl_api_clients_v2','ttl_api_client_events_v2',
                    'ttl_api_client_credentials_v2','ttl_api_client_credential_events_v2')
ORDER BY c.relname;

ROLLBACK;
