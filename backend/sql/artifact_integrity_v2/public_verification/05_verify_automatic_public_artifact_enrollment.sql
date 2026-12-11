-- TTL AIV2 Product-Wide Automatic Artifact Proof Enrollment 1.0.4
-- READ-ONLY POSTCHECK on notifications_acceptance.
BEGIN READ ONLY;

SELECT current_database() AS database_name,
       current_user AS database_role,
       current_setting('transaction_read_only') AS transaction_read_only;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
    'ttl_artifact_public_verification_grants_v2',
    'ttl_artifact_public_verification_events_v2',
    'ttl_artifact_integrity_records_v2',
    'ttl_artifact_integrity_signing_keys_v2',
    'ttl_artifact_integrity_signing_key_events_v2'
  )
ORDER BY c.relname;

SELECT table_name, column_name, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN (
    'ttl_artifact_public_verification_grants_v2',
    'ttl_artifact_public_verification_events_v2'
  )
  AND column_name = 'certificate_id'
ORDER BY table_name;

SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'ttl_artifact_public_verification_grants_v2'
  AND indexname = 'uq_ttl_artifact_public_verification_reference_v2';

SELECT tablename, policyname, cmd, roles, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND policyname IN (
    'ttl_app_runtime_ptl_pv_grant_reference_sel_v2',
    'ttl_app_runtime_ptl_pv_evt_reference_sel_v2',
    'ttl_artifact_integrity_records_public_ptl_reference_v2'
  )
ORDER BY tablename, policyname;

SELECT conrelid::regclass AS table_name, conname, contype, convalidated,
       pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid = 'public.ttl_artifact_public_verification_events_v2'::regclass
  AND conname = 'fk_ttl_artifact_public_verification_event_grant_workspace_v2';

SELECT has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'SELECT') AS grant_select,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_grants_v2', 'INSERT') AS grant_insert,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'SELECT') AS event_select,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_public_verification_events_v2', 'INSERT') AS event_insert,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_records_v2', 'SELECT') AS record_select,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_keys_v2', 'SELECT') AS signing_keys_select,
       has_table_privilege('ttl_app_runtime', 'public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT') AS signing_key_events_select;

SELECT 'AUTOMATIC_ENROLLMENT_POSTCHECK_READ_ONLY' AS execution_notice;
ROLLBACK;
