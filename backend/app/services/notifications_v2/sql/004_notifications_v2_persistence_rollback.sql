-- DESTRUCTIVE ROLLBACK: drops all three NOTIFICATIONS-01B tables and their data.
-- Before execution, replace the value below with the exact confirmation token.
-- Do not execute unless rollback is explicitly approved and a recovery point exists.

BEGIN;
DO $ttl_notifications_01b_rollback_guard$
DECLARE
    v_confirmation text := 'REPLACE_WITH_DROP_NOTIFICATIONS_01B_PERSISTENCE_V2';
BEGIN
    IF v_confirmation <> 'DROP_NOTIFICATIONS_01B_PERSISTENCE_V2' THEN
        RAISE EXCEPTION 'Rollback blocked. Explicitly replace the confirmation token after approval.';
    END IF;
END;
$ttl_notifications_01b_rollback_guard$;

DROP TABLE public.ttl_notification_event_receipts_v2;
DROP TABLE public.ttl_user_notification_preferences_v2;
DROP TABLE public.ttl_workspace_notification_policies_v2;
COMMIT;
