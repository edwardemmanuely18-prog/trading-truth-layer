-- FC-P09 compatibility postcheck.
-- Verifies the shared Notifications V2 platform audience; legacy table remains optional.
DO $fc_p09_shared_postcheck$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'FC_P09_SHARED_POSTCHECK_WRONG_DATABASE_OR_ROLE';
  END IF;
  IF to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
     OR to_regclass('public.ttl_notifications_inbox_v2') IS NULL THEN
    RAISE EXCEPTION 'FC_P09_SHARED_NOTIFICATIONS_V2_MISSING';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema='public' AND table_name='ttl_notification_event_receipts_v2'
       AND column_name='scope_kind'
  ) OR NOT EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema='public' AND table_name='ttl_notifications_inbox_v2'
       AND column_name='scope_kind'
  ) THEN
    RAISE EXCEPTION 'FC_P09_SHARED_PLATFORM_SCOPE_NOT_INSTALLED';
  END IF;
  RAISE NOTICE 'FC_P09_SHARED_NOTIFICATIONS_V2_POSTCHECK=PASS';
END
$fc_p09_shared_postcheck$;

SELECT
  to_regclass('public.ttl_notification_event_receipts_v2') IS NOT NULL AS shared_receipts_present,
  to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL AS shared_inbox_present,
  to_regclass('public.ttl_platform_notifications_v2') IS NOT NULL AS legacy_projection_retained;
