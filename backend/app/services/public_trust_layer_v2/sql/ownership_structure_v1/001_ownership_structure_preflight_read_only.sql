-- TTL PTL Ownership & Structure V1
-- READ-ONLY PREFLIGHT. This script performs catalog/privilege checks only.
-- Expected execution role: controlled migration operator, never ttl_app_runtime.

WITH checks AS (
    SELECT 'operator_is_not_runtime_role' AS check_name,
           current_user <> 'ttl_app_runtime' AS passed,
           current_user::text AS observed
    UNION ALL
    SELECT 'operator_can_create_in_public',
           has_schema_privilege(current_user, 'public', 'CREATE'),
           has_schema_privilege(current_user, 'public', 'CREATE')::text
    UNION ALL
    SELECT 'required_parent_tables_exist',
           to_regclass('public.workspaces') IS NOT NULL
           AND to_regclass('public.users') IS NOT NULL
           AND to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL
           AND to_regclass('public.v2_evidence_registry') IS NOT NULL,
           concat_ws(', ',
             'workspaces=' || (to_regclass('public.workspaces') IS NOT NULL)::text,
             'users=' || (to_regclass('public.users') IS NOT NULL)::text,
             'ttl_ptl_subjects_v2=' || (to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL)::text,
             'v2_evidence_registry=' || (to_regclass('public.v2_evidence_registry') IS NOT NULL)::text)
    UNION ALL
    SELECT 'subject_workspace_unique_key_exists',
           EXISTS (
             SELECT 1 FROM pg_constraint c
             WHERE c.conrelid = to_regclass('public.ttl_ptl_subjects_v2')
               AND c.contype IN ('u', 'p')
               AND (SELECT array_agg(a.attname ORDER BY k.ordinality)
                    FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
                    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum)
                   = ARRAY['workspace_id', 'subject_id']::name[]
           ),
           'Requires a unique (workspace_id, subject_id) key on ttl_ptl_subjects_v2'
    UNION ALL
    SELECT 'runtime_role_exists_and_is_not_privileged',
           EXISTS (
             SELECT 1 FROM pg_roles r
             WHERE r.rolname = 'ttl_app_runtime'
               AND NOT r.rolsuper
               AND NOT r.rolbypassrls
           ),
           COALESCE((SELECT concat('superuser=',rolsuper,', bypassrls=',rolbypassrls)
                     FROM pg_roles WHERE rolname='ttl_app_runtime'), 'role_missing')
    UNION ALL
    SELECT 'runtime_role_has_public_schema_usage',
           CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
                THEN has_schema_privilege('ttl_app_runtime', 'public', 'USAGE')
                ELSE false END,
           CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime')
                THEN has_schema_privilege('ttl_app_runtime', 'public', 'USAGE')::text
                ELSE 'role_missing' END
    UNION ALL
    SELECT 'evidence_registry_reference_columns_exist',
           (SELECT count(*) = 4
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name='v2_evidence_registry'
              AND column_name IN ('workspace_id','canonical_evidence_id','evidence_version','evidence_hash')),
           'Requires workspace_id, canonical_evidence_id, evidence_version, evidence_hash'
    UNION ALL
    SELECT 'gen_random_uuid_available',
           to_regprocedure('gen_random_uuid()') IS NOT NULL,
           COALESCE(to_regprocedure('gen_random_uuid()')::text, 'missing')
    UNION ALL
    SELECT 'target_table_absent',
           to_regclass('public.ttl_ptl_ownership_structure_versions_v2') IS NULL,
           COALESCE(to_regclass('public.ttl_ptl_ownership_structure_versions_v2')::text, 'absent')
    UNION ALL
    SELECT 'append_only_trigger_function_absent',
           to_regprocedure('public.ttl_ptl_ownership_reject_mutation_v2()') IS NULL,
           COALESCE(to_regprocedure('public.ttl_ptl_ownership_reject_mutation_v2()')::text, 'absent')
)
SELECT check_name,
       CASE WHEN passed THEN 'PASS' ELSE 'FAIL' END AS result,
       observed
FROM checks
ORDER BY check_name;

-- Proceed only when every row reports PASS.
