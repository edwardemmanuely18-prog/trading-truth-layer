-- TTL Notifications 02B-04C IEAN publisher rollback.
-- Removes only the four new functions introduced by 010 apply.
-- It intentionally stops if any IEAN notification source event has been appended.
-- No CASCADE is used and no existing table/constraint/trigger/policy/role is changed.

BEGIN;

DO $guard$
DECLARE
    v_function_count integer;
BEGIN
    IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_ROLLBACK_WRONG_DATABASE_OR_ROLE';
    END IF;
    SELECT count(*) INTO v_function_count
      FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
     WHERE n.nspname='public'
       AND p.proname IN (
           'ttl_notifications_iean_append_event_internal_v2',
           'ttl_notifications_iean_append_submission_v2',
           'ttl_notifications_iean_append_review_v2',
           'ttl_notifications_iean_reconcile_v2'
       )
       AND p.prosecdef
       AND pg_get_userbyid(p.proowner)='neondb_owner';
    IF v_function_count<>4 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_ROLLBACK_FUNCTION_SET_MISMATCH: %',v_function_count;
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.ttl_notification_source_event_outbox_v2 e
         WHERE e.source_domain='administration'
           AND e.source_event_type IN (
               'EVIDENCE_REQUEST_SUBMISSION_RECEIVED',
               'EVIDENCE_SUBMISSION_REVIEWED')
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_ROLLBACK_BLOCKED: IEAN source events already exist; preserve audit/outbox history';
    END IF;
END;
$guard$;

DROP FUNCTION public.ttl_notifications_iean_reconcile_v2(integer);
DROP FUNCTION public.ttl_notifications_iean_append_review_v2(integer);
DROP FUNCTION public.ttl_notifications_iean_append_submission_v2(character varying);
DROP FUNCTION public.ttl_notifications_iean_append_event_internal_v2(
    integer,character varying,character varying,character varying,character varying,
    timestamp with time zone,character varying,character varying,character varying,
    character varying,character varying,character varying,integer);

COMMIT;
