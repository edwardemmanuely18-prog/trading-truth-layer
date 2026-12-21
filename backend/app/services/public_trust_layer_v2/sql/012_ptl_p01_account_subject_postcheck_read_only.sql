-- PTL-P01 account subject postcheck. READ ONLY.

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_user <> 'ttl_app_runtime' AS postcheck_is_not_runtime;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('workspace_accounts','workspace_account_source_bindings','ttl_ptl_subjects_v2')
ORDER BY c.relname;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('workspace_accounts','workspace_account_source_bindings','ttl_ptl_subjects_v2')
ORDER BY tablename, policyname;

SELECT conrelid::regclass AS table_name, conname, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE (conrelid='public.workspace_accounts'::regclass AND conname='uq_workspace_account_workspace_id')
   OR (conrelid='public.ttl_ptl_subjects_v2'::regclass AND conname IN (
       'fk_ttl_ptl_subject_workspace_account_v2',
       'ck_ttl_ptl_subject_type_v2',
       'ck_ttl_ptl_subject_account_identity_v2'
   ))
ORDER BY conrelid::regclass::text, conname;

SELECT column_name, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2'
  AND column_name='workspace_account_id';

SELECT has_table_privilege('ttl_app_runtime','public.workspace_accounts','SELECT') AS runtime_can_read_workspace_accounts,
       has_table_privilege('ttl_app_runtime','public.workspace_account_source_bindings','SELECT') AS runtime_can_read_account_bindings,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','workspace_account_id','INSERT') AS runtime_can_insert_account_reference,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','workspace_account_id','UPDATE') AS runtime_can_change_account_reference,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','profile_status','UPDATE') AS runtime_can_directly_update_profile_status;

-- Review the output against the actual topology service contract:
-- upstream account tables are workspace-filtered by the authenticated
-- Institutional Source Topology service; this migration must not create or
-- modify their RLS policies. PTL should have the composite FK/check/index.
-- The new reference must be insertable but not directly updatable by runtime.
-- profile_status must remain non-updatable directly and use the controlled
-- SECURITY DEFINER transition function.
