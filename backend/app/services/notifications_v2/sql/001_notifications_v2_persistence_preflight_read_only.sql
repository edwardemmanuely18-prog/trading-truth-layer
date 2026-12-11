-- NOTIFICATIONS-01B persistence preflight. READ ONLY. Run before the apply script.
-- Expected: PostgreSQL 13+, parent tables, composite membership key, runtime role,
-- schema CREATE privilege for the operator, and all three target tables absent.

SELECT 'postgresql_13_or_newer' AS check_name,
       current_setting('server_version_num')::integer >= 130000 AS passed,
       current_setting('server_version') AS observed
UNION ALL
SELECT 'workspaces_table_exists', to_regclass('public.workspaces') IS NOT NULL,
       COALESCE(to_regclass('public.workspaces')::text, 'MISSING')
UNION ALL
SELECT 'users_table_exists', to_regclass('public.users') IS NOT NULL,
       COALESCE(to_regclass('public.users')::text, 'MISSING')
UNION ALL
SELECT 'workspace_memberships_table_exists', to_regclass('public.workspace_memberships') IS NOT NULL,
       COALESCE(to_regclass('public.workspace_memberships')::text, 'MISSING')
UNION ALL
SELECT 'membership_workspace_user_unique_key',
       EXISTS (
           SELECT 1 FROM pg_constraint c
           WHERE c.conrelid = to_regclass('public.workspace_memberships')
             AND c.contype = 'u'
             AND c.conname = 'uq_workspace_membership_workspace_user'
             AND pg_get_constraintdef(c.oid) ILIKE '%UNIQUE (workspace_id, user_id)%'
       ),
       COALESCE((SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c
                 WHERE c.conrelid = to_regclass('public.workspace_memberships')
                   AND c.conname = 'uq_workspace_membership_workspace_user'), 'MISSING')
UNION ALL
SELECT 'ttl_app_runtime_role_exists', EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime'),
       CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN 'PRESENT' ELSE 'MISSING' END
UNION ALL
SELECT 'operator_can_create_in_public', has_schema_privilege(current_user, 'public', 'CREATE'), current_user
UNION ALL
SELECT 'gen_random_uuid_available', to_regprocedure('gen_random_uuid()') IS NOT NULL,
       COALESCE(to_regprocedure('gen_random_uuid()')::text, 'MISSING')
UNION ALL
SELECT 'event_receipts_target_absent', to_regclass('public.ttl_notification_event_receipts_v2') IS NULL,
       COALESCE(to_regclass('public.ttl_notification_event_receipts_v2')::text, 'ABSENT')
UNION ALL
SELECT 'workspace_policy_target_absent', to_regclass('public.ttl_workspace_notification_policies_v2') IS NULL,
       COALESCE(to_regclass('public.ttl_workspace_notification_policies_v2')::text, 'ABSENT')
UNION ALL
SELECT 'user_preferences_target_absent', to_regclass('public.ttl_user_notification_preferences_v2') IS NULL,
       COALESCE(to_regclass('public.ttl_user_notification_preferences_v2')::text, 'ABSENT')
ORDER BY check_name;

-- Operator acceptance: every row above must have passed = true.
SELECT bool_and(passed) AS ready_to_apply,
       count(*) FILTER (WHERE NOT passed) AS failed_checks
FROM (
    SELECT current_setting('server_version_num')::integer >= 130000 AS passed
    UNION ALL SELECT to_regclass('public.workspaces') IS NOT NULL
    UNION ALL SELECT to_regclass('public.users') IS NOT NULL
    UNION ALL SELECT to_regclass('public.workspace_memberships') IS NOT NULL
    UNION ALL SELECT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = to_regclass('public.workspace_memberships')
          AND c.contype = 'u'
          AND c.conname = 'uq_workspace_membership_workspace_user'
          AND pg_get_constraintdef(c.oid) ILIKE '%UNIQUE (workspace_id, user_id)%'
    )
    UNION ALL SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime')
    UNION ALL SELECT has_schema_privilege(current_user, 'public', 'CREATE')
    UNION ALL SELECT to_regprocedure('gen_random_uuid()') IS NOT NULL
    UNION ALL SELECT to_regclass('public.ttl_notification_event_receipts_v2') IS NULL
    UNION ALL SELECT to_regclass('public.ttl_workspace_notification_policies_v2') IS NULL
    UNION ALL SELECT to_regclass('public.ttl_user_notification_preferences_v2') IS NULL
) checks;
