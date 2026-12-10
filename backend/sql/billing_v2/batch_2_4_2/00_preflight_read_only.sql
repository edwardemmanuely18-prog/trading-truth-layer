-- TTL Batch 2.4.2 | Webhook ownership result-code preflight
-- Read-only. Execute on production/neondb as neondb_owner before 01.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;

SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version,
       CASE WHEN current_database() = 'neondb' AND current_user = 'neondb_owner'
            THEN 'PASS' ELSE 'STOP' END AS expected_execution_context;

SELECT EXISTS (
         SELECT 1 FROM pg_attribute
         WHERE attrelid = 'public.ttl_paddle_webhook_events_v2'::regclass
           AND attname = 'processing_result_code'
           AND NOT attisdropped
       ) AS result_code_column_exists,
       (
         SELECT format_type(a.atttypid, a.atttypmod)
         FROM pg_attribute a
         WHERE a.attrelid = 'public.ttl_paddle_webhook_events_v2'::regclass
           AND a.attname = 'processing_result_code'
           AND NOT a.attisdropped
       ) AS result_code_column_type;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
WHERE c.oid = 'public.ttl_paddle_webhook_events_v2'::regclass;

SELECT r.rolname,
       r.rolcanlogin,
       r.rolsuper,
       r.rolbypassrls,
       pg_has_role('ttl_billing_processor_worker', 'ttl_billing_processor', 'MEMBER') AS worker_is_processor_member,
       has_table_privilege('ttl_billing_processor_worker', 'public.ttl_paddle_webhook_events_v2', 'UPDATE') AS worker_can_update_webhook_events,
       has_table_privilege('ttl_app_runtime', 'public.ttl_paddle_webhook_events_v2', 'UPDATE') AS runtime_can_update_webhook_events
FROM pg_roles r
WHERE r.rolname IN ('ttl_app_runtime','ttl_billing_processor','ttl_billing_processor_worker')
ORDER BY r.rolname;

SELECT processing_status, count(*) AS event_count
FROM public.ttl_paddle_webhook_events_v2
GROUP BY processing_status
ORDER BY processing_status;

SELECT count(*) AS pending_or_processing_events,
       count(*) FILTER (WHERE signature_verified IS TRUE) AS signature_verified_events
FROM public.ttl_paddle_webhook_events_v2
WHERE processing_status IN ('received','retry','processing');

ROLLBACK;
