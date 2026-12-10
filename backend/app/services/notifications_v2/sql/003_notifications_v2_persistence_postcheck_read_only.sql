-- NOTIFICATIONS-01B postcheck. READ ONLY. Every passed value must be true.

SELECT 'workspace_policy_rls_enabled_and_forced' AS check_name,
       COALESCE(c.relrowsecurity AND c.relforcerowsecurity, false) AS passed,
       COALESCE(c.relrowsecurity::text || '/' || c.relforcerowsecurity::text, 'MISSING') AS observed
FROM (SELECT to_regclass('public.ttl_workspace_notification_policies_v2') AS oid) x
LEFT JOIN pg_class c ON c.oid=x.oid
UNION ALL
SELECT 'user_preferences_rls_enabled_and_forced',
       COALESCE(c.relrowsecurity AND c.relforcerowsecurity, false),
       COALESCE(c.relrowsecurity::text || '/' || c.relforcerowsecurity::text, 'MISSING')
FROM (SELECT to_regclass('public.ttl_user_notification_preferences_v2') AS oid) x
LEFT JOIN pg_class c ON c.oid=x.oid
UNION ALL
SELECT 'event_receipts_rls_enabled_and_forced',
       COALESCE(c.relrowsecurity AND c.relforcerowsecurity, false),
       COALESCE(c.relrowsecurity::text || '/' || c.relforcerowsecurity::text, 'MISSING')
FROM (SELECT to_regclass('public.ttl_notification_event_receipts_v2') AS oid) x
LEFT JOIN pg_class c ON c.oid=x.oid
UNION ALL
SELECT 'workspace_policy_runtime_select_insert_update_only',
       has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','SELECT')
       AND has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','INSERT')
       AND has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','UPDATE')
       AND NOT has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','DELETE'),
       'SELECT/INSERT/UPDATE granted; DELETE denied'
UNION ALL
SELECT 'user_preferences_runtime_select_insert_update_only',
       has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','SELECT')
       AND has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','INSERT')
       AND has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','UPDATE')
       AND NOT has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','DELETE'),
       'SELECT/INSERT/UPDATE granted; DELETE denied'
UNION ALL
SELECT 'event_receipts_runtime_select_insert_only',
       has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','SELECT')
       AND has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','INSERT')
       AND NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','UPDATE')
       AND NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','DELETE'),
       'SELECT/INSERT granted; UPDATE/DELETE denied'
UNION ALL
SELECT 'workspace_policy_scope_policy_present',
       EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_workspace_notification_policies_v2' AND policyname='ttl_workspace_notification_policy_workspace_scope_v2' AND roles @> ARRAY['ttl_app_runtime']::name[]),
       COALESCE((SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename='ttl_workspace_notification_policies_v2' AND policyname='ttl_workspace_notification_policy_workspace_scope_v2'),'MISSING')
UNION ALL
SELECT 'user_preferences_self_scope_policy_present',
       EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_user_notification_preferences_v2' AND policyname='ttl_user_notification_preferences_self_scope_v2' AND roles @> ARRAY['ttl_app_runtime']::name[]),
       COALESCE((SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename='ttl_user_notification_preferences_v2' AND policyname='ttl_user_notification_preferences_self_scope_v2'),'MISSING')
UNION ALL
SELECT 'event_receipt_select_policy_present',
       EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2' AND policyname='ttl_notification_event_receipts_workspace_select_v2' AND cmd='SELECT'),
       COALESCE((SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2' AND policyname='ttl_notification_event_receipts_workspace_select_v2'),'MISSING')
UNION ALL
SELECT 'event_receipt_insert_policy_present',
       EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2' AND policyname='ttl_notification_event_receipts_workspace_insert_v2' AND cmd='INSERT'),
       COALESCE((SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2' AND policyname='ttl_notification_event_receipts_workspace_insert_v2'),'MISSING')
UNION ALL
SELECT 'membership_composite_foreign_key_present',
       EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_user_notification_preferences_v2'::regclass AND conname='fk_ttl_user_notification_preference_membership_v2' AND contype='f'),
       COALESCE((SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='public.ttl_user_notification_preferences_v2'::regclass AND conname='fk_ttl_user_notification_preference_membership_v2'),'MISSING')
ORDER BY check_name;

SELECT bool_and(passed) AS postcheck_passed,
       count(*) FILTER (WHERE NOT passed) AS failed_checks
FROM (
    SELECT COALESCE(c.relrowsecurity AND c.relforcerowsecurity, false) AS passed
    FROM (VALUES (to_regclass('public.ttl_workspace_notification_policies_v2')),
                 (to_regclass('public.ttl_user_notification_preferences_v2')),
                 (to_regclass('public.ttl_notification_event_receipts_v2'))) v(oid)
    LEFT JOIN pg_class c ON c.oid=v.oid
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','SELECT')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','INSERT')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','UPDATE')
    UNION ALL SELECT NOT has_table_privilege('ttl_app_runtime','public.ttl_workspace_notification_policies_v2','DELETE')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','SELECT')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','INSERT')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','UPDATE')
    UNION ALL SELECT NOT has_table_privilege('ttl_app_runtime','public.ttl_user_notification_preferences_v2','DELETE')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','SELECT')
    UNION ALL SELECT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','INSERT')
    UNION ALL SELECT NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','UPDATE')
    UNION ALL SELECT NOT has_table_privilege('ttl_app_runtime','public.ttl_notification_event_receipts_v2','DELETE')
    UNION ALL SELECT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_workspace_notification_policies_v2' AND policyname='ttl_workspace_notification_policy_workspace_scope_v2')
    UNION ALL SELECT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_user_notification_preferences_v2' AND policyname='ttl_user_notification_preferences_self_scope_v2')
    UNION ALL SELECT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2' AND policyname='ttl_notification_event_receipts_workspace_select_v2')
    UNION ALL SELECT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notification_event_receipts_v2' AND policyname='ttl_notification_event_receipts_workspace_insert_v2')
    UNION ALL SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_user_notification_preferences_v2'::regclass AND conname='fk_ttl_user_notification_preference_membership_v2' AND contype='f')
) checks;
