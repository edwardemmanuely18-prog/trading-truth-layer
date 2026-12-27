-- FC-P08 / 029 — READ-ONLY staff access governance preflight.
SELECT
  current_database() AS database_name,
  current_user AS migration_role,
  to_regclass('public.ttl_feedback_platform_access_grants_v1') AS grants_table,
  to_regclass('public.audit_events') AS audit_table,
  EXISTS (
    SELECT 1 FROM pg_class c
    WHERE c.oid=to_regclass('public.ttl_feedback_platform_access_grants_v1')
      AND c.relrowsecurity AND c.relforcerowsecurity
  ) AS grants_rls_forced,
  (SELECT count(*) FROM public.ttl_feedback_platform_access_grants_v1) AS grant_rows,
  EXISTS (
    SELECT 1 FROM pg_roles
    WHERE rolname='ttl_app_runtime' AND NOT rolsuper AND NOT rolbypassrls
  ) AS runtime_role_safe;

SELECT grant_status, capability_code, count(*) AS row_count
FROM public.ttl_feedback_platform_access_grants_v1
GROUP BY grant_status, capability_code
ORDER BY grant_status, capability_code;

SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public' AND tablename='ttl_feedback_platform_access_grants_v1'
ORDER BY policyname;
