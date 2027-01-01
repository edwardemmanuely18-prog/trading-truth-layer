-- NOTIFICATIONS-033 read-only migration preflight.
-- Run as neondb_owner before applying 034_notifications_v2_resend_webhook_apply.sql.
-- This query performs no DDL or data changes.
WITH checks AS (
    SELECT 'operator_is_neondb_owner'::text AS check_name,
           current_user='neondb_owner' AS passed,
           current_user::text AS observed
    UNION ALL SELECT 'postgresql_17_or_newer',
           current_setting('server_version_num')::integer >= 170000,
           current_setting('server_version')
    UNION ALL SELECT 'builtin_sha256_available',
           to_regprocedure('pg_catalog.sha256(bytea)') IS NOT NULL,
           COALESCE(to_regprocedure('pg_catalog.sha256(bytea)')::text,'ABSENT')
    UNION ALL SELECT 'owner_is_forced_rls_bypass_operator',
           EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)),
           COALESCE((SELECT 'superuser='||rolsuper||',bypassrls='||rolbypassrls FROM pg_roles WHERE rolname='neondb_owner'),'ABSENT')
    UNION ALL SELECT 'required_01c_tables_present',
           to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL
           AND to_regclass('public.ttl_notification_delivery_outbox_v2') IS NOT NULL
           AND to_regclass('public.ttl_notification_delivery_attempts_v2') IS NOT NULL,
           concat_ws('/',
             COALESCE(to_regclass('public.ttl_notifications_inbox_v2')::text,'ABSENT'),
             COALESCE(to_regclass('public.ttl_notification_delivery_outbox_v2')::text,'ABSENT'),
             COALESCE(to_regclass('public.ttl_notification_delivery_attempts_v2')::text,'ABSENT'))
    UNION ALL SELECT '01c_delivery_tables_rls_forced',
           (SELECT count(*)=3 AND bool_and(c.relrowsecurity AND c.relforcerowsecurity)
              FROM pg_class c
             WHERE c.oid IN (
               to_regclass('public.ttl_notifications_inbox_v2'),
               to_regclass('public.ttl_notification_delivery_outbox_v2'),
               to_regclass('public.ttl_notification_delivery_attempts_v2')
             )),
           'inbox/outbox/attempts RLS enabled and forced'
    UNION ALL SELECT 'owner_required_table_privileges_present',
           has_schema_privilege('neondb_owner','public','USAGE')
           AND has_schema_privilege('neondb_owner','public','CREATE')
           AND has_table_privilege('neondb_owner','public.ttl_notification_delivery_outbox_v2','SELECT,INSERT,UPDATE')
           AND has_table_privilege('neondb_owner','public.ttl_notifications_inbox_v2','SELECT')
           AND has_table_privilege('neondb_owner','public.users','SELECT'),
           'outbox SELECT/INSERT/UPDATE; inbox and users SELECT; public CREATE'
    UNION ALL SELECT 'api_runtime_is_non_elevated',
           EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls),
           COALESCE((SELECT 'superuser='||rolsuper||',bypassrls='||rolbypassrls FROM pg_roles WHERE rolname='ttl_app_runtime'),'ABSENT')
    UNION ALL SELECT 'existing_suppression_constraint_present',
           EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notification_delivery_outbox_v2') AND conname='ck_ttl_notification_delivery_suppression_v2'),
           COALESCE((SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notification_delivery_outbox_v2') AND conname='ck_ttl_notification_delivery_suppression_v2'),'ABSENT')
    UNION ALL SELECT 'new_event_and_suppression_tables_absent',
           to_regclass('public.ttl_notification_resend_events_v2') IS NULL
           AND to_regclass('public.ttl_notification_email_suppressions_v2') IS NULL,
           concat_ws('/',
             COALESCE(to_regclass('public.ttl_notification_resend_events_v2')::text,'ABSENT'),
             COALESCE(to_regclass('public.ttl_notification_email_suppressions_v2')::text,'ABSENT'))
    UNION ALL SELECT 'new_outbox_columns_absent',
           NOT EXISTS (
             SELECT 1 FROM information_schema.columns
              WHERE table_schema='public' AND table_name='ttl_notification_delivery_outbox_v2'
                AND column_name IN ('provider_delivery_status','provider_delivery_event_at')
           ),
           'provider_delivery_status/provider_delivery_event_at absent'
    UNION ALL SELECT 'new_function_absent',
           to_regprocedure('public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text)') IS NULL,
           COALESCE(to_regprocedure('public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text)')::text,'ABSENT')
    UNION ALL SELECT 'new_suppression_trigger_absent',
           NOT EXISTS (
             SELECT 1 FROM pg_trigger
              WHERE tgrelid=to_regclass('public.ttl_notification_delivery_outbox_v2')
                AND tgname='trg_ttl_notifications_suppress_new_email_v2'
                AND NOT tgisinternal
           ),
           'trg_ttl_notifications_suppress_new_email_v2 absent'
),
summary AS (
    SELECT COALESCE(bool_and(passed),false) AS preflight_passed,
           count(*) FILTER (WHERE NOT passed) AS failed_checks
      FROM checks
)
SELECT check_name, passed, observed, NULL::boolean AS preflight_passed, NULL::bigint AS failed_checks
  FROM checks
UNION ALL
SELECT '__SUMMARY__', preflight_passed, 'failed_checks='||failed_checks::text, preflight_passed, failed_checks
  FROM summary
ORDER BY check_name;
