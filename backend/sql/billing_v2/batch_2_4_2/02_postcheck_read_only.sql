-- TTL Batch 2.4.2 | Read-only postcheck
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;

SELECT a.attname AS column_name,
       format_type(a.atttypid, a.atttypmod) AS data_type,
       a.attnotnull AS is_not_null
FROM pg_attribute a
WHERE a.attrelid='public.ttl_paddle_webhook_events_v2'::regclass
  AND a.attname='processing_result_code'
  AND NOT a.attisdropped;

SELECT conname AS constraint_name,
       pg_get_constraintdef(oid, true) AS constraint_definition,
       convalidated AS is_validated
FROM pg_constraint
WHERE conrelid='public.ttl_paddle_webhook_events_v2'::regclass
  AND conname='ck_ttl_paddle_webhook_result_code_v242';

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
WHERE c.oid='public.ttl_paddle_webhook_events_v2'::regclass;

SELECT has_table_privilege('ttl_billing_processor_worker','public.ttl_paddle_webhook_events_v2','UPDATE') AS worker_can_update_webhook_events,
       has_table_privilege('ttl_app_runtime','public.ttl_paddle_webhook_events_v2','UPDATE') AS runtime_can_update_webhook_events,
       pg_has_role('ttl_billing_processor_worker','ttl_billing_processor','MEMBER') AS worker_is_processor_member;

SELECT processing_status, processing_result_code, count(*) AS event_count
FROM public.ttl_paddle_webhook_events_v2
GROUP BY processing_status, processing_result_code
ORDER BY processing_status, processing_result_code;

ROLLBACK;
