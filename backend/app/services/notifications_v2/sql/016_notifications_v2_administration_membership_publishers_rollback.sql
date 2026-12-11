-- TTL Notifications 02B-04D — narrowly scoped function rollback.
-- Run only on the dedicated acceptance branch as neondb_owner.
-- Drops only the seven functions created by 01_apply_publishers.sql.

BEGIN;

DO $rollback_preconditions$
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION '02B_04D_ROLLBACK_EXPECTED_NEONDB_AS_NEONDB_OWNER';
    END IF;
END;
$rollback_preconditions$;

DROP FUNCTION IF EXISTS public.ttl_notifications_administration_reconcile_v2(integer);
DROP FUNCTION IF EXISTS public.ttl_notifications_administration_append_elevated_permission_dec(integer);
DROP FUNCTION IF EXISTS public.ttl_notifications_administration_append_access_profile_assigned(integer);
DROP FUNCTION IF EXISTS public.ttl_notifications_administration_append_membership_lifecycle_v2(integer);
DROP FUNCTION IF EXISTS public.ttl_notifications_administration_append_invitation_accepted_v2(integer);
DROP FUNCTION IF EXISTS public.ttl_notifications_administration_append_event_internal_v2(
    integer,character varying,character varying,character varying,character varying,
    character varying,timestamp with time zone,integer,character varying,character varying,
    character varying,character varying,jsonb
);
DROP FUNCTION IF EXISTS public.ttl_notifications_administration_active_admin_recipients_v2(integer);

COMMIT;
