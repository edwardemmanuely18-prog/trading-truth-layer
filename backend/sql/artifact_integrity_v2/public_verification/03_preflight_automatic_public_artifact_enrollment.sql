-- TTL AIV2 Product-Wide Automatic Artifact Proof Enrollment 1.0.4
-- READ-ONLY PREFLIGHT. Run only against the approved notifications_acceptance
-- Database Target Router target. Never run against production.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS database_role,
       current_setting('server_version') AS postgresql_version,
       current_setting('transaction_read_only') AS transaction_read_only,
       (current_database() = 'neondb') AS expected_database,
       (current_user = 'neondb_owner') AS expected_owner_role;

SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime')
ORDER BY rolname;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'ttl_artifact_public_verification_grants_v2',
    'ttl_artifact_public_verification_events_v2',
    'ttl_artifact_integrity_records_v2',
    'ttl_artifact_integrity_signing_keys_v2',
    'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY c.relname;

SELECT conrelid::regclass AS table_name,
       conname,
       contype,
       convalidated,
       pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid IN (
  'public.ttl_artifact_public_verification_grants_v2'::regclass,
  'public.ttl_artifact_public_verification_events_v2'::regclass
)
ORDER BY table_name, conname;

SELECT table_name, column_name, is_nullable, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN (
    'ttl_artifact_public_verification_grants_v2',
    'ttl_artifact_public_verification_events_v2'
  )
  AND column_name = 'certificate_id'
ORDER BY table_name;

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN (
    'ttl_artifact_public_verification_grants_v2',
    'ttl_artifact_public_verification_events_v2',
    'ttl_artifact_integrity_records_v2',
    'ttl_artifact_integrity_signing_keys_v2',
    'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY tablename, policyname;

SELECT c.relname AS table_name,
       p.privilege_type,
       has_table_privilege('ttl_app_runtime', 'public.' || c.relname, p.privilege_type) AS runtime_has_privilege
FROM (VALUES
  ('ttl_artifact_public_verification_grants_v2'),
  ('ttl_artifact_public_verification_events_v2'),
  ('ttl_artifact_integrity_records_v2')
) AS c(relname)
CROSS JOIN (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')) AS p(privilege_type)
ORDER BY c.relname, p.privilege_type;

SELECT tg.tgname, cls.relname AS table_name, tg.tgenabled,
       pg_get_triggerdef(tg.oid) AS definition
FROM pg_trigger tg
JOIN pg_class cls ON cls.oid = tg.tgrelid
JOIN pg_namespace ns ON ns.oid = cls.relnamespace
WHERE ns.nspname = 'public'
  AND tg.tgname IN (
    'trg_ttl_artifact_public_verification_grants_immutable_v2',
    'trg_ttl_artifact_public_verification_events_immutable_v2'
  )
  AND NOT tg.tgisinternal
ORDER BY cls.relname, tg.tgname;

SELECT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_keys_v2', 'SELECT') AS runtime_can_read_public_signing_keys,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT') AS runtime_can_read_signing_key_events;

SELECT 'AUTOMATIC_ENROLLMENT_PREFLIGHT_ONLY_NO_ROW_OR_STORAGE_MUTATION' AS execution_notice;
ROLLBACK;
