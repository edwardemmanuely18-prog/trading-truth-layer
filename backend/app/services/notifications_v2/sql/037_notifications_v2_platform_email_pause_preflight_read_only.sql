-- Notifications V2 platform-wide workspace email pause: read-only preflight.
SELECT
  current_user AS executing_role,
  current_setting('server_version') AS postgres_version,
  to_regclass('public.ttl_workspace_notification_policies_v2') IS NOT NULL AS workspace_policy_table_exists,
  to_regclass('public.ttl_user_notification_preferences_v2') IS NOT NULL AS recipient_preferences_table_exists,
  to_regclass('public.ttl_notification_delivery_outbox_v2') IS NOT NULL AS email_outbox_table_exists,
  to_regprocedure('public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)') IS NOT NULL AS enqueue_function_exists,
  to_regprocedure('public.ttl_notifications_claim_next_email_delivery_v2(text,integer)') IS NOT NULL AS claim_function_exists,
  to_regclass('public.ttl_notifications_platform_delivery_policy_v2') IS NULL AS platform_policy_table_not_yet_present,
  to_regprocedure('public.ttl_notifications_workspace_email_available_v2()') IS NULL AS platform_guard_function_not_yet_present;
SELECT
  count(*) AS workspace_policy_rows,
  count(*) FILTER (WHERE email_enabled) AS workspace_email_permitted_rows,
  count(*) FILTER (WHERE in_app_enabled AND notifications_enabled) AS active_in_app_policy_rows
FROM public.ttl_workspace_notification_policies_v2;
SELECT
  count(*) AS email_outbox_rows,
  count(*) FILTER (WHERE delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')) AS active_email_outbox_rows
FROM public.ttl_notification_delivery_outbox_v2;
SELECT
  count(*) AS recipient_preference_rows,
  count(*) FILTER (WHERE email_enabled) AS opted_in_recipient_rows
FROM public.ttl_user_notification_preferences_v2;
