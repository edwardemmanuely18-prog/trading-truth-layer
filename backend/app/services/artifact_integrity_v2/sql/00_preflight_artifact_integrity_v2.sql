-- TTL Shared Artifact Integrity B1.1 — READ-ONLY PREFLIGHT
-- Run on Primary / neondb / neondb_owner. This script makes no changes.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

SELECT member_role.rolname AS member_role,
       granted_role.rolname AS granted_role,
       am.admin_option
FROM pg_auth_members am
JOIN pg_roles member_role ON member_role.oid = am.member
JOIN pg_roles granted_role ON granted_role.oid = am.roleid
WHERE member_role.rolname = 'ttl_app_runtime'
ORDER BY granted_role.rolname;

SELECT to_regclass('public.workspaces') AS workspaces_table,
       (SELECT data_type FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'workspaces' AND column_name = 'id') AS workspace_id_data_type,
       to_regclass('public.ttl_artifact_integrity_records_v2') AS records_collision,
       to_regclass('public.ttl_artifact_integrity_components_v2') AS components_collision,
       to_regclass('public.ttl_artifact_integrity_events_v2') AS events_collision,
       to_regclass('public.ttl_artifact_integrity_signing_keys_v2') AS signing_keys_collision,
       to_regclass('public.ttl_artifact_integrity_signing_key_events_v2') AS signing_key_events_collision,
       to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') AS trigger_function_collision;

SELECT conname AS constraint_name,
       conrelid::regclass AS table_name,
       confrelid::regclass AS references_table
FROM pg_constraint
WHERE conname = 'fk_ttl_artifact_integrity_record_signing_key_v2';

SELECT table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN (
      'ttl_artifact_integrity_records_v2',
      'ttl_artifact_integrity_components_v2',
      'ttl_artifact_integrity_events_v2',
      'ttl_artifact_integrity_signing_keys_v2',
      'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY table_name, ordinal_position;

ROLLBACK;
