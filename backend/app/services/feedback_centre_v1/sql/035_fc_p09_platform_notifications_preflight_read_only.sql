-- FC-P09 compatibility shim.
-- Feedback Centre alerts now use Notifications V2's shared receipt/inbox tables.
-- This read-only script intentionally does not preflight or install a parallel table.
DO $fc_p09_superseded$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P09_SUPERSEDED_CHECK_WRONG_DATABASE_OR_ROLE';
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
    RAISE EXCEPTION 'FC_P09_SUPERSEDED_NOTIFICATIONS_V2_PLATFORM_AUDIENCE_REQUIRED';
  END IF;
  RAISE NOTICE 'FC_P09_SUPERSEDED_USE_NOTIFICATIONS_V2_027_028';
END
$fc_p09_superseded$;

SELECT
  to_regclass('public.ttl_notification_event_receipts_v2') IS NOT NULL AS shared_receipts_present,
  to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL AS shared_inbox_present,
  to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL AS legacy_projection_retained;
