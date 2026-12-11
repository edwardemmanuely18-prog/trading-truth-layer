-- DESTRUCTIVE rollback for NOTIFICATIONS-01C only.
-- This permanently deletes inbox items, queued deliveries and attempt history.
-- Replace the confirmation token only after explicit operator approval and recovery-point creation.
BEGIN;
DO $ttl_notifications_01c_rollback_guard$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'Rollback must be executed as neondb_owner';
    END IF;
    IF current_setting('ttl.notifications_01c_rollback_confirmation', true) <> 'CONFIRM_DROP_NOTIFICATIONS_01C_DATA' THEN
        RAISE EXCEPTION 'Rollback blocked: set the explicit confirmation token in this transaction';
    END IF;
END;
$ttl_notifications_01c_rollback_guard$;
REVOKE ALL ON FUNCTION public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text) FROM PUBLIC, ttl_app_runtime;
REVOKE ALL ON FUNCTION public.ttl_notifications_claim_next_email_delivery_v2(text,integer) FROM PUBLIC, ttl_notifications_dispatcher;
REVOKE ALL ON FUNCTION public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text) FROM PUBLIC, ttl_notifications_dispatcher;
DROP FUNCTION public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text);
DROP FUNCTION public.ttl_notifications_claim_next_email_delivery_v2(text,integer);
DROP FUNCTION public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text);
DROP TABLE public.ttl_notification_delivery_attempts_v2;
DROP TABLE public.ttl_notification_delivery_outbox_v2;
DROP TABLE public.ttl_notifications_inbox_v2;
REVOKE ttl_notifications_dispatcher FROM ttl_notifications_dispatcher_worker;
DROP ROLE ttl_notifications_dispatcher_worker;
DROP ROLE ttl_notifications_dispatcher;
COMMIT;
