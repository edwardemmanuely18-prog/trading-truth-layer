-- FC-P08 / 032 — READ-ONLY preflight for staff-access audit INSERT RETURNING.
-- This verifies the narrowly scoped INSERT policy and reports whether the
-- companion SELECT policy required by INSERT ... RETURNING is already present.
SELECT
  current_database() AS database_name,
  current_user AS migration_role,
  to_regclass('public.audit_events') AS audit_events_table,
  EXISTS (
    SELECT 1
    FROM pg_class c
    WHERE c.oid=to_regclass('public.audit_events')
      AND c.relrowsecurity
  ) AS audit_events_rls_enabled,
  EXISTS (
    SELECT 1
    FROM pg_roles
    WHERE rolname='ttl_app_runtime'
      AND NOT rolsuper
      AND NOT rolbypassrls
  ) AS runtime_role_safe,
  has_table_privilege('ttl_app_runtime','public.audit_events','INSERT') AS runtime_has_insert,
  has_table_privilege('ttl_app_runtime','public.audit_events','SELECT') AS runtime_has_select;

SELECT policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname='public'
  AND tablename='audit_events'
  AND policyname IN (
    'ttl_feedback_staff_access_audit_insert_v1',
    'ttl_feedback_staff_access_audit_select_v1'
  )
ORDER BY policyname;
