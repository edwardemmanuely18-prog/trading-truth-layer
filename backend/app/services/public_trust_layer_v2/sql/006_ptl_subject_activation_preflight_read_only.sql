-- PTL Subject Activation 1.0.2 — read-only preflight.
-- Run against the exact database branch selected for the approved API runtime.
-- This file makes no changes.

SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS login_role,
       to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL AS subject_table_exists,
       to_regclass('public.workspace_memberships') IS NOT NULL AS membership_table_exists,
       to_regclass('public.audit_events') IS NOT NULL AS audit_table_exists,
       to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)') IS NULL AS activation_function_not_yet_installed;

SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolbypassrls, r.rolinherit
FROM pg_roles r
WHERE r.rolname IN ('neondb_owner','ttl_app_runtime')
ORDER BY r.rolname;

SELECT c.relname AS table_name,
       pg_get_userbyid(c.relowner) AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_table_update,
       has_column_privilege('ttl_app_runtime', c.oid, 'profile_status', 'UPDATE') AS runtime_status_update
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname='ttl_ptl_subjects_v2';

SELECT policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname='public' AND tablename='ttl_ptl_subjects_v2'
ORDER BY policyname;

SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name='workspace_memberships'
  AND column_name IN ('workspace_id','user_id','membership_status')
ORDER BY column_name;

-- Expected: owner neondb_owner with BYPASSRLS; runtime ttl_app_runtime without
-- SUPERUSER/BYPASSRLS; subject table owned by neondb_owner, RLS enabled+forced;
-- runtime SELECT true, direct UPDATE(profile_status) false; existing workspace
-- policy retained; activation function absent before apply.
