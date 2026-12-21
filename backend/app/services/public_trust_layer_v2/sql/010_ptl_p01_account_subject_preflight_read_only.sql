-- PTL-P01 account subject foundation preflight.
-- READ ONLY. Run against the exact approved Neon branch before apply.
-- No DDL, DML, role, grant or RLS changes are performed here.

SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS login_role,
       current_user <> 'ttl_app_runtime' AS operator_is_not_runtime,
       to_regclass('public.workspace_accounts') IS NOT NULL AS workspace_accounts_present,
       to_regclass('public.workspace_account_source_bindings') IS NOT NULL AS account_bindings_present,
       to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL AS ptl_subjects_present,
       to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)') IS NOT NULL AS controlled_activation_function_present;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced,
       pg_get_userbyid(c.relowner) AS table_owner,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('workspace_accounts','workspace_account_source_bindings','ttl_ptl_subjects_v2')
ORDER BY c.relname;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('workspace_accounts','workspace_account_source_bindings','ttl_ptl_subjects_v2')
ORDER BY tablename, policyname;

-- The upstream account tables are expected to have RLS enabled. Confirm that
-- each has a runtime SELECT policy bound to ttl.workspace_id.
SELECT expected.table_name,
       COALESCE(c.relrowsecurity, false) AS rls_enabled,
       EXISTS (
           SELECT 1
           FROM pg_policies p
           WHERE p.schemaname='public'
             AND p.tablename=expected.table_name
             AND p.cmd='SELECT'
             AND 'ttl_app_runtime' = ANY(p.roles)
             AND COALESCE(p.qual, '') LIKE '%ttl.workspace_id%'
       ) AS runtime_select_policy_is_workspace_scoped
FROM (VALUES
    ('workspace_accounts'),
    ('workspace_account_source_bindings')
) AS expected(table_name)
LEFT JOIN pg_class c
  ON c.oid=to_regclass('public.' || expected.table_name)
ORDER BY expected.table_name;

SELECT workspace_id, workspace_account_id, count(*) AS duplicate_count
FROM public.workspace_accounts
GROUP BY workspace_id, workspace_account_id
HAVING count(*) > 1
ORDER BY workspace_id, workspace_account_id;

SELECT conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid = to_regclass('public.workspace_accounts')
ORDER BY conname;

SELECT column_name, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name='ttl_ptl_subjects_v2'
  AND column_name IN ('workspace_id','subject_type','workspace_account_id','iec_institutional_profile_id')
ORDER BY column_name;

SELECT conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid='public.ttl_ptl_subjects_v2'::regclass
  AND conname='ck_ttl_ptl_subject_iec_link_institution_only_v2';

SELECT conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid=to_regclass('public.ttl_ptl_subjects_v2')
  AND conname IN (
      'ck_ttl_ptl_subject_type_v2',
      'ck_ttl_ptl_subject_account_identity_v2',
      'fk_ttl_ptl_subject_workspace_account_v2'
  )
ORDER BY conname;

-- Required before apply:
-- 1. Both upstream account tables and the PTL subject table exist.
-- 2. Both upstream account tables have RLS enabled and an authenticated runtime
--    SELECT policy scoped to ttl.workspace_id. Review the policy output above.
--    P01 reads these records only through Institutional Source Topology while
--    verified_workspace_rls_scope is active. The SQLAlchemy after_begin hook
--    propagates that verified user/workspace context into the repository's
--    independent SessionLocal sessions. Do not disable or relax upstream RLS.
--    This migration will not add or alter upstream RLS policies.
-- 3. The duplicate-reference query above returns no rows. The existing
--    workspace_account_id primary key is globally unique; the apply script
--    adds the composite (workspace_id, workspace_account_id) key for the FK.
-- 4. Existing PTL subject types contain only INSTITUTION, FUND or STRATEGY.
-- 5. The controlled activation function is installed.
-- Stop if any prerequisite is absent or ambiguous; do not apply.
