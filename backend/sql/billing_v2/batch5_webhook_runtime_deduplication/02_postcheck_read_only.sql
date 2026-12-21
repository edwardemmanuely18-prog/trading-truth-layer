-- Read-only postcheck for the V2 webhook inbox.
SELECT
  has_table_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'INSERT') AS runtime_can_insert,
  has_table_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'SELECT') AS runtime_has_table_select,
  has_column_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'paddle_event_id', 'SELECT') AS runtime_can_select_event_id,
  has_column_privilege('ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2', 'payload_json', 'SELECT') AS runtime_can_select_payload,
  pg_has_role('ttl_app_runtime', 'ttl_billing_processor', 'MEMBER') AS runtime_is_processor_member;

SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'ttl_paddle_webhook_events_v2'
  AND policyname IN (
    'ttl_app_runtime_webhook_insert_v2',
    'ttl_app_runtime_webhook_dedup_select_v2'
  )
ORDER BY policyname;
