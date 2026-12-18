-- TTL PTL Ownership & Structure V1
-- READ-ONLY POSTCHECK. Run after the controlled APPLY transaction commits.

SELECT
    to_regclass('public.ttl_ptl_ownership_structure_versions_v2') IS NOT NULL AS table_exists,
    COALESCE(c.relrowsecurity, false) AS rls_enabled,
    COALESCE(c.relforcerowsecurity, false) AS rls_forced,
    COALESCE((SELECT count(*) FROM public.ttl_ptl_ownership_structure_versions_v2), -1) AS row_count,
    COALESCE(to_regprocedure('public.ttl_ptl_ownership_reject_mutation_v2()') IS NOT NULL, false)
        AS append_only_function_exists
FROM (SELECT to_regclass('public.ttl_ptl_ownership_structure_versions_v2') AS oid) t
LEFT JOIN pg_class c ON c.oid = t.oid;

SELECT conname, contype, convalidated, pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid = to_regclass('public.ttl_ptl_ownership_structure_versions_v2')
ORDER BY conname;

SELECT polname, polcmd, polpermissive, pg_get_expr(polqual, polrelid) AS using_expression,
       pg_get_expr(polwithcheck, polrelid) AS with_check_expression
FROM pg_policy
WHERE polrelid = to_regclass('public.ttl_ptl_ownership_structure_versions_v2')
ORDER BY polname;

SELECT tgname, tgenabled, pg_get_triggerdef(oid) AS definition
FROM pg_trigger
WHERE tgrelid = to_regclass('public.ttl_ptl_ownership_structure_versions_v2')
  AND NOT tgisinternal
ORDER BY tgname;

SELECT
    has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_ownership_structure_versions_v2', 'SELECT') AS runtime_can_select,
    has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_ownership_structure_versions_v2', 'INSERT') AS runtime_can_insert,
    has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_ownership_structure_versions_v2', 'UPDATE') AS runtime_can_update,
    has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_ownership_structure_versions_v2', 'DELETE') AS runtime_can_delete,
    has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_ownership_structure_versions_v2', 'TRUNCATE') AS runtime_can_truncate;

-- Expected: table_exists/RLS/force/function true; row_count=0;
-- SELECT+INSERT true, UPDATE+DELETE+TRUNCATE false; two policies; one append-only trigger.
