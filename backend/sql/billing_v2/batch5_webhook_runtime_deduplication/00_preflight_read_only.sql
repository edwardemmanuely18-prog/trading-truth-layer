-- Read-only preflight for the V2 Paddle webhook deduplication policy.
-- Run against the production database before applying 01_apply.sql.

SELECT current_database() AS database_name, current_user AS executor;

SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole,
       rolreplication, rolbypassrls, rolinherit
FROM pg_roles
WHERE rolname = 'ttl_app_runtime';

SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'ttl_paddle_webhook_events_v2';

SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'ttl_paddle_webhook_events_v2'
ORDER BY policyname;

SELECT
  has_table_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'INSERT') AS runtime_can_insert,
  has_table_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'SELECT') AS runtime_has_table_select,
  has_column_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'paddle_event_id', 'SELECT') AS runtime_can_select_event_id,
  has_column_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'payload_json', 'SELECT') AS runtime_can_select_payload;

SELECT p.oid::regprocedure::text AS signature,
       pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer,
       has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_can_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'ttl_billing_v2_webhook_duplicate_matches';
