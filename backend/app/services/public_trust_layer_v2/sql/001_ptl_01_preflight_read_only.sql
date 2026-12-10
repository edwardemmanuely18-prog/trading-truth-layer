-- PTL-01 schema preflight. Read-only: no DDL, DML, role or grant changes.
-- Run under the designated Neon schema-owner/operator principal before 002.

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    current_user <> 'ttl_app_runtime' AS operator_is_not_runtime_role,
    to_regclass('public.workspaces') IS NOT NULL AS workspaces_present,
    to_regclass('public.users') IS NOT NULL AS users_present,
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS runtime_role_present,
    (SELECT rolsuper FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS runtime_role_is_superuser,
    (SELECT rolbypassrls FROM pg_roles WHERE rolname = 'ttl_app_runtime') AS runtime_role_bypasses_rls,
    has_schema_privilege('ttl_app_runtime', 'public', 'USAGE') AS runtime_role_has_public_schema_usage,
    to_regprocedure('gen_random_uuid()') IS NOT NULL AS gen_random_uuid_available,
    has_schema_privilege(current_user, 'public', 'CREATE') AS operator_can_create_public_objects;

SELECT target_name, to_regclass('public.' || target_name) IS NOT NULL AS already_exists
FROM (VALUES
    ('ttl_ptl_subjects_v2'),
    ('ttl_ptl_subject_relationships_v2'),
    ('ttl_ptl_profile_configurations_v2'),
    ('ttl_ptl_publications_v2'),
    ('ttl_ptl_publication_snapshots_v2')
) AS targets(target_name)
ORDER BY target_name;

SELECT
    c.conname,
    pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
WHERE c.conrelid = to_regclass('public.workspace_institutional_profiles_v2')
ORDER BY c.conname;

-- Expected before apply:
--  * workspaces_present, users_present, runtime_role_present,
--    gen_random_uuid_available, runtime_role_has_public_schema_usage and
--    operator_can_create_public_objects are true.
--  * all five target tables already_exists = false.
-- If any expectation fails, stop and inspect; do not execute 002.
