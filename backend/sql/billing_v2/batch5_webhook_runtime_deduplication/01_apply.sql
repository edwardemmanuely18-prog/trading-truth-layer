-- Narrow V2 Paddle webhook inbox deduplication access.
-- The API role can inspect only the Paddle event ID of already signature-verified
-- rows while the request transaction carries ttl.paddle_webhook_verified=true.
-- Webhook payloads remain unreadable to ttl_app_runtime.
--
-- Apply as neondb_owner on neondb after reviewing 00_preflight_read_only.sql.

DO $ttl_webhook_dedup_migration$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'Expected neondb_owner on neondb';
  END IF;

  IF NOT EXISTS (
    SELECT 1
    FROM pg_roles
    WHERE rolname = 'ttl_app_runtime'
      AND rolcanlogin IS TRUE
      AND rolsuper IS FALSE
      AND rolcreatedb IS FALSE
      AND rolcreaterole IS FALSE
      AND rolreplication IS FALSE
      AND rolbypassrls IS FALSE
      AND rolinherit IS FALSE
  ) THEN
    RAISE EXCEPTION 'ttl_app_runtime role differs from the approved application-role baseline';
  END IF;

  IF NOT has_table_privilege(
    'ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2',
    'INSERT'
  ) THEN
    RAISE EXCEPTION 'Expected webhook inbox INSERT privilege is missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1
    FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'ttl_paddle_webhook_events_v2'
      AND policyname = 'ttl_app_runtime_webhook_insert_v2'
      AND cmd = 'INSERT'
      AND roles @> ARRAY['ttl_app_runtime']::name[]
      AND with_check LIKE '%ttl.paddle_webhook_verified%'
  ) THEN
    RAISE EXCEPTION 'Expected signature-verified webhook INSERT policy is missing';
  END IF;

  IF NOT EXISTS (
    SELECT 1
    FROM pg_policies
    WHERE schemaname = 'public'
      AND tablename = 'ttl_paddle_webhook_events_v2'
      AND policyname = 'ttl_app_runtime_webhook_dedup_select_v2'
      AND cmd = 'SELECT'
      AND roles @> ARRAY['ttl_app_runtime']::name[]
  ) THEN
    EXECUTE $policy$
      CREATE POLICY ttl_app_runtime_webhook_dedup_select_v2
      ON public.ttl_paddle_webhook_events_v2
      FOR SELECT TO ttl_app_runtime
      USING (
        current_setting('ttl.paddle_webhook_verified', true) = 'true'
        AND signature_verified IS TRUE
      )
    $policy$;
  END IF;

  EXECUTE
    'GRANT SELECT (paddle_event_id) ON TABLE public.ttl_paddle_webhook_events_v2 TO ttl_app_runtime';

  IF NOT has_column_privilege(
    'ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2',
    'paddle_event_id',
    'SELECT'
  ) THEN
    RAISE EXCEPTION 'Column-level event ID SELECT grant did not apply';
  END IF;

  IF has_table_privilege(
    'ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2',
    'SELECT'
  ) THEN
    RAISE EXCEPTION 'Unexpected table-wide webhook SELECT privilege';
  END IF;

  IF has_column_privilege(
    'ttl_app_runtime',
    'public.ttl_paddle_webhook_events_v2',
    'payload_json',
    'SELECT'
  ) THEN
    RAISE EXCEPTION 'Unexpected webhook payload SELECT privilege';
  END IF;

  IF pg_has_role('ttl_app_runtime', 'ttl_billing_processor', 'MEMBER') THEN
    RAISE EXCEPTION 'API runtime must not inherit billing processor authority';
  END IF;
END
$ttl_webhook_dedup_migration$;
