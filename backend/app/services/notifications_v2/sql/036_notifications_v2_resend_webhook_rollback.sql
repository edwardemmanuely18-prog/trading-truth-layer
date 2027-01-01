-- DESTRUCTIVE rollback for Notifications V2 Resend delivery-event auditing.
-- Drops provider event history and email suppression records.
-- Do not run unless the operator has reviewed/exported those records and approved rollback.
BEGIN;
DO $notifications_033_rollback_guard$
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'NOTIFICATIONS-033 rollback must be executed as neondb_owner';
    END IF;
    IF current_setting('ttl.notifications_033_rollback_confirmation',true)
       <> 'CONFIRM_DROP_NOTIFICATIONS_033_EVENT_AND_SUPPRESSION_DATA' THEN
        RAISE EXCEPTION 'Rollback blocked: explicit Notifications 033 confirmation token required';
    END IF;
    IF to_regclass('public.ttl_notification_resend_events_v2') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.ttl_notification_resend_events_v2) THEN
        RAISE EXCEPTION 'Rollback blocked: export provider event audit rows before dropping the table';
    END IF;
    IF to_regclass('public.ttl_notification_email_suppressions_v2') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.ttl_notification_email_suppressions_v2) THEN
        RAISE EXCEPTION 'Rollback blocked: export suppression records before dropping the table';
    END IF;
END;
$notifications_033_rollback_guard$;

DROP TRIGGER IF EXISTS trg_ttl_notifications_suppress_new_email_v2 ON public.ttl_notification_delivery_outbox_v2;
REVOKE ALL ON FUNCTION public.ttl_notifications_suppress_new_email_v2() FROM PUBLIC;
DROP FUNCTION IF EXISTS public.ttl_notifications_suppress_new_email_v2();
REVOKE ALL ON FUNCTION public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text) FROM PUBLIC, ttl_app_runtime;
DROP FUNCTION IF EXISTS public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text);

DROP TABLE IF EXISTS public.ttl_notification_email_suppressions_v2;
DROP TABLE IF EXISTS public.ttl_notification_resend_events_v2;

ALTER TABLE public.ttl_notification_delivery_outbox_v2
    DROP CONSTRAINT IF EXISTS ck_ttl_notification_provider_delivery_status_v2;
ALTER TABLE public.ttl_notification_delivery_outbox_v2
    DROP CONSTRAINT IF EXISTS ck_ttl_notification_delivery_suppression_v2;
ALTER TABLE public.ttl_notification_delivery_outbox_v2
    ADD CONSTRAINT ck_ttl_notification_delivery_suppression_v2
    CHECK (suppression_reason IS NULL OR suppression_reason IN (
        'WORKSPACE_NOTIFICATIONS_DISABLED',
        'WORKSPACE_EMAIL_DISABLED',
        'RECIPIENT_EMAIL_DISABLED',
        'RECIPIENT_EMAIL_UNVERIFIED',
        'RECIPIENT_MEMBERSHIP_INACTIVE'
    ));
ALTER TABLE public.ttl_notification_delivery_outbox_v2
    DROP COLUMN IF EXISTS provider_delivery_event_at;
ALTER TABLE public.ttl_notification_delivery_outbox_v2
    DROP COLUMN IF EXISTS provider_delivery_status;

COMMIT;
