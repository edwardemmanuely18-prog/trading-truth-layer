-- Notifications V2 platform-wide workspace email pause: read-only postcheck.
SELECT
  (SELECT workspace_email_enabled FROM public.ttl_notifications_platform_delivery_policy_v2 WHERE singleton_id IS TRUE) AS platform_workspace_email_enabled,
  public.ttl_notifications_workspace_email_available_v2() AS helper_reports_email_available,
  (SELECT count(*) FROM public.ttl_workspace_notification_policies_v2 WHERE email_enabled IS TRUE) AS workspaces_still_permitting_email,
  (SELECT count(*) FROM public.ttl_workspace_notification_policies_v2 WHERE notifications_enabled AND in_app_enabled) AS workspaces_with_in_app_permitted,
  (SELECT count(*) FROM public.ttl_notification_delivery_outbox_v2 WHERE delivery_status IN ('PENDING','RETRY_SCHEDULED','PROCESSING')) AS active_email_deliveries,
  (SELECT count(*) FROM public.ttl_notification_delivery_outbox_v2 WHERE delivery_status='SUPPRESSED' AND suppression_reason='PLATFORM_EMAIL_PAUSED') AS suppressed_by_platform_pause,
  (SELECT count(*) FROM public.ttl_user_notification_preferences_v2) AS recipient_preference_rows_preserved;
SELECT
  position('ttl_notifications_workspace_email_available_v2' IN pg_get_functiondef('public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)'::regprocedure)) > 0 AS enqueue_function_checks_platform_email,
  position('ttl_notifications_workspace_email_available_v2' IN pg_get_functiondef('public.ttl_notifications_claim_next_email_delivery_v2(text,integer)'::regprocedure)) > 0 AS claim_function_checks_platform_email;
