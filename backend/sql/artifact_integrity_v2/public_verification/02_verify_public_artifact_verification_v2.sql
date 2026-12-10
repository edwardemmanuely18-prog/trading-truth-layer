-- TTL Artifact Integrity B3.1 Public Verification -- READ-ONLY VERIFICATION
BEGIN READ ONLY;
SELECT current_database() AS database_name, current_user AS current_role,
       current_setting('transaction_read_only') AS transaction_read_only;
SELECT c.relname, c.relkind, c.relrowsecurity, c.relforcerowsecurity,
       pg_get_userbyid(c.relowner) AS owner
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname IN (
 'ttl_artifact_public_verification_grants_v2',
 'ttl_artifact_public_verification_events_v2',
 'ttl_artifact_integrity_records_v2'
) ORDER BY c.relname;
SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies WHERE schemaname='public'
 AND (tablename IN ('ttl_artifact_public_verification_grants_v2','ttl_artifact_public_verification_events_v2')
      OR policyname='ttl_artifact_integrity_records_public_ptl_verification_v2')
ORDER BY tablename, policyname;
SELECT c.relname AS table_name, a.privilege_type,
       has_table_privilege('ttl_app_runtime','public.'||c.relname,a.privilege_type) AS runtime_has_privilege
FROM (VALUES ('ttl_artifact_public_verification_grants_v2'),('ttl_artifact_public_verification_events_v2')) AS c(relname)
CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) AS a(privilege_type)
ORDER BY c.relname,a.privilege_type;
SELECT tgname, c.relname AS table_name, tgenabled, pg_get_triggerdef(t.oid) AS definition
FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND tgname IN (
 'trg_ttl_artifact_public_verification_grants_immutable_v2',
 'trg_ttl_artifact_public_verification_events_immutable_v2'
) AND NOT tgisinternal ORDER BY c.relname,tgname;
SELECT conrelid::regclass AS table_name, conname, contype, convalidated
FROM pg_constraint
WHERE conrelid IN (
 'public.ttl_artifact_public_verification_grants_v2'::regclass,
 'public.ttl_artifact_public_verification_events_v2'::regclass
) ORDER BY table_name,conname;
-- Row counts are intentionally omitted: FORCE RLS may filter owner-role SELECTs.
SELECT 'ROW_COUNTS_DEFERRED_TO_AUTHORIZED_RUNTIME_SCOPE' AS row_count_verification_note;
ROLLBACK;
