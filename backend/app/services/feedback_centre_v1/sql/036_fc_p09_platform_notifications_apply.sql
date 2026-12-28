-- FC-P09 compatibility no-op.
-- Feedback Centre notifications are installed by the shared Notifications V2
-- platform-audience migration (027 preflight, 028 apply). This compatibility
-- script is safe for older deployment inventories: it never creates or drops
-- notification tables, rows, triggers, policies or functions.
DO $fc_p09_shared_notification_guard$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P09_SHARED_COMPAT_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
     OR to_regclass('public.ttl_notifications_inbox_v2') IS NULL
     OR NOT EXISTS (
       SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_notification_event_receipts_v2'
          AND column_name='scope_kind'
     )
     OR NOT EXISTS (
       SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_notifications_inbox_v2'
          AND column_name='scope_kind'
     ) THEN
    RAISE EXCEPTION 'FC_P09_SHARED_NOTIFICATIONS_V2_PLATFORM_AUDIENCE_REQUIRED';
  END IF;
  RAISE NOTICE 'FC_P09_SHARED_NOTIFICATIONS_V2_028_OWNS_PLATFORM_INBOX';
END
$fc_p09_shared_notification_guard$;
