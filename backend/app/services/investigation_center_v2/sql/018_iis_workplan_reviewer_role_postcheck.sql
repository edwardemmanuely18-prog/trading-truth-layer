-- IIS Batch 1: verify dedicated workplan reviewer role and existing security posture.

SELECT
    conname,
    pg_get_constraintdef(oid) AS definition,
    convalidated AS validated
FROM pg_constraint
WHERE conrelid = 'public.ttl_iis_case_access_v2'::regclass
  AND conname = 'ck_iis_case_access_role';

SELECT
    EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_iis_case_access_v2'::regclass
          AND conname='ck_iis_case_access_role'
          AND pg_get_constraintdef(oid) ILIKE '%WORKPLAN_REVIEWER%'
          AND convalidated
    ) AS workplan_reviewer_role_constraint_validated;

SELECT
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    has_table_privilege(current_user, 'public.authorization_v2_grants', 'SELECT') AS can_select,
    has_table_privilege(current_user, 'public.authorization_v2_grants', 'INSERT') AS can_insert,
    has_table_privilege(current_user, 'public.authorization_v2_grants', 'UPDATE') AS can_update
FROM pg_class c
WHERE c.oid = 'public.authorization_v2_grants'::regclass;

SELECT policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'authorization_v2_grants'
ORDER BY policyname;
