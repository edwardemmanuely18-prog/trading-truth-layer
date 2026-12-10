-- PTL Subject Activation 1.0.2 — read-only postcheck.

SELECT p.oid::regprocedure::text AS function_signature,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_can_execute,
       EXISTS (
           SELECT 1
           FROM pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) AS acl
           WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_can_execute,
       p.proacl AS function_acl
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.oid=to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)');

SELECT has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','SELECT') AS runtime_subject_select,
       has_table_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','UPDATE') AS runtime_subject_table_update,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','profile_status','UPDATE') AS runtime_status_update,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','version','UPDATE') AS runtime_version_update,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','updated_by_user_id','UPDATE') AS runtime_actor_update,
       has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','updated_at','UPDATE') AS runtime_timestamp_update,
       has_table_privilege('ttl_app_runtime','public.audit_events','INSERT') AS runtime_audit_insert;

SELECT c.relname AS table_name,c.relrowsecurity AS rls_enabled,c.relforcerowsecurity AS rls_forced,
       pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname='ttl_ptl_subjects_v2';

SELECT policyname,cmd,roles,qual,with_check
FROM pg_policies
WHERE schemaname='public' AND tablename='ttl_ptl_subjects_v2'
ORDER BY policyname;

-- Expected: function owner neondb_owner, SECURITY DEFINER, search_path=pg_catalog,
-- ttl_app_runtime EXECUTE true, PUBLIC EXECUTE false. Runtime direct status UPDATE
-- remains false; RLS enabled+forced and original workspace policy unchanged.
