-- NOTIFICATIONS-033 read-only migration postcheck.
-- Execute as neondb_owner after 034_notifications_v2_resend_webhook_apply.sql commits.
-- No data or schema changes are performed.
WITH checks AS (
    SELECT 'operator_is_neondb_owner'::text AS check_name,
           current_user='neondb_owner' AS passed,
           current_user::text AS observed
    UNION ALL SELECT 'resend_event_table_present',
           to_regclass('public.ttl_notification_resend_events_v2') IS NOT NULL,
           COALESCE(to_regclass('public.ttl_notification_resend_events_v2')::text,'ABSENT')
    UNION ALL SELECT 'suppression_table_present',
           to_regclass('public.ttl_notification_email_suppressions_v2') IS NOT NULL,
           COALESCE(to_regclass('public.ttl_notification_email_suppressions_v2')::text,'ABSENT')
    UNION ALL SELECT 'new_tables_rls_enabled_and_forced',
           (SELECT count(*)=2 AND bool_and(c.relrowsecurity AND c.relforcerowsecurity)
              FROM pg_class c
             WHERE c.oid IN (
               to_regclass('public.ttl_notification_resend_events_v2'),
               to_regclass('public.ttl_notification_email_suppressions_v2')
             )),
           'both event and suppression tables'
    UNION ALL SELECT 'outbox_provider_delivery_columns_present',
           (SELECT count(*)=2 FROM information_schema.columns
             WHERE table_schema='public' AND table_name='ttl_notification_delivery_outbox_v2'
               AND column_name IN ('provider_delivery_status','provider_delivery_event_at')),
           'provider_delivery_status/provider_delivery_event_at'
    UNION ALL SELECT 'outbox_provider_status_constraint_present',
           EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notification_delivery_outbox_v2') AND conname='ck_ttl_notification_provider_delivery_status_v2'),
           'provider status constraint'
    UNION ALL SELECT 'recipient_email_suppression_state_allowed',
           EXISTS (
             SELECT 1 FROM pg_constraint
              WHERE conrelid=to_regclass('public.ttl_notification_delivery_outbox_v2')
                AND conname='ck_ttl_notification_delivery_suppression_v2'
                AND pg_get_constraintdef(oid) ILIKE '%RECIPIENT_EMAIL_SUPPRESSED%'
           ),
           'outbox suppression state allowlist'
    UNION ALL SELECT 'event_type_constraint_includes_all_supported_events',
           EXISTS (
             SELECT 1 FROM pg_constraint
              WHERE conrelid=to_regclass('public.ttl_notification_resend_events_v2')
                AND conname='ck_ttl_notification_resend_event_type_v2'
                AND pg_get_constraintdef(oid) ILIKE '%email.delivered%'
                AND pg_get_constraintdef(oid) ILIKE '%email.delivery_delayed%'
                AND pg_get_constraintdef(oid) ILIKE '%email.bounced%'
                AND pg_get_constraintdef(oid) ILIKE '%email.complained%'
                AND pg_get_constraintdef(oid) ILIKE '%email.suppressed%'
           ),
           'delivered/delayed/bounced/complained/suppressed'
    UNION ALL SELECT 'suppression_reason_allowlist_complete',
           EXISTS (
             SELECT 1 FROM pg_constraint
              WHERE conrelid=to_regclass('public.ttl_notification_email_suppressions_v2')
                AND conname='ck_ttl_notification_email_suppression_reason_v2'
                AND pg_get_constraintdef(oid) ILIKE '%HARD_BOUNCE%'
                AND pg_get_constraintdef(oid) ILIKE '%COMPLAINT%'
                AND pg_get_constraintdef(oid) ILIKE '%PROVIDER_SUPPRESSED%'
           ),
           'HARD_BOUNCE/COMPLAINT/PROVIDER_SUPPRESSED'
    UNION ALL SELECT 'event_tables_store_hashes_not_recipient_addresses',
           NOT EXISTS (
             SELECT 1 FROM information_schema.columns
              WHERE table_schema='public'
                AND table_name IN ('ttl_notification_resend_events_v2','ttl_notification_email_suppressions_v2')
                AND column_name IN ('email','recipient_email','to_address')
           ),
           'recipient SHA-256 only'
    UNION ALL SELECT 'apply_function_fixed_path_secdef',
           EXISTS (
             SELECT 1 FROM pg_proc p
              WHERE p.oid=to_regprocedure('public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text)')
                AND p.prosecdef
                AND pg_get_userbyid(p.proowner)='neondb_owner'
                AND COALESCE(array_to_string(p.proconfig,','),'') LIKE '%search_path=pg_catalog, public%'
           ),
           'SECURITY DEFINER owned by neondb_owner with fixed search_path'
    UNION ALL SELECT 'api_runtime_narrow_function_execute_only',
           has_function_privilege('ttl_app_runtime','public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamp with time zone,text)','EXECUTE')
           AND NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','SELECT')
           AND NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_resend_events_v2','INSERT')
           AND NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','SELECT')
           AND NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_email_suppressions_v2','INSERT'),
           'no direct audit or suppression table grants'
    UNION ALL SELECT 'trigger_function_fixed_path_secdef',
           EXISTS (
             SELECT 1 FROM pg_proc p
              WHERE p.oid=to_regprocedure('public.ttl_notifications_suppress_new_email_v2()')
                AND p.prosecdef
                AND pg_get_userbyid(p.proowner)='neondb_owner'
                AND COALESCE(array_to_string(p.proconfig,','),'') LIKE '%search_path=pg_catalog, public%'
           ),
           'SECURITY DEFINER owned by neondb_owner with fixed search_path'
    UNION ALL SELECT 'suppression_trigger_before_row_insert_and_update',
           EXISTS (
             SELECT 1 FROM pg_trigger t
              WHERE t.tgrelid=to_regclass('public.ttl_notification_delivery_outbox_v2')
                AND t.tgname='trg_ttl_notifications_suppress_new_email_v2'
                AND NOT t.tgisinternal
                AND (t.tgtype & 1)=1
                AND (t.tgtype & 2)=2
                AND (t.tgtype & 4)=4
                AND (t.tgtype & 16)=16
           ),
           'BEFORE ROW INSERT OR UPDATE OF delivery_status'
    UNION ALL SELECT 'apply_function_not_public_executable',
           NOT EXISTS (
             SELECT 1
               FROM pg_proc p
               CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) a
              WHERE p.oid=to_regprocedure('public.ttl_notifications_apply_resend_event_v2(text,uuid,text,text,text,text,timestamptz,text)')
                AND a.grantee=0 AND a.privilege_type='EXECUTE'
           ),
           'PUBLIC execute revoked'
),
summary AS (
    SELECT COALESCE(bool_and(passed),false) AS postcheck_passed,
           count(*) FILTER (WHERE NOT passed) AS failed_checks
      FROM checks
)
SELECT check_name, passed, observed, NULL::boolean AS postcheck_passed, NULL::bigint AS failed_checks
  FROM checks
UNION ALL
SELECT '__SUMMARY__', postcheck_passed, 'failed_checks='||failed_checks::text, postcheck_passed, failed_checks
  FROM summary
ORDER BY check_name;
