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
-- 2. The upstream topology schema does not declare RLS on these two tables.
--    Existing reads must continue through the authenticated topology service,
--    whose repository filters both account and binding reads by workspace_id.
--    This migration will not add or alter upstream RLS policies.
-- 3. Workspace-account IDs have no (workspace_id, workspace_account_id)
--    duplicates; workspace_account_id is also globally primary-key unique.
-- 4. Existing PTL subject types contain only INSTITUTION, FUND or STRATEGY.
-- 5. Controlled activation function is installed.
-- Stop if any prerequisite is absent or ambiguous; do not apply.
