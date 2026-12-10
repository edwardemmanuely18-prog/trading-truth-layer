-- TTL Artifact Integrity B3.1 Public Verification -- PREFLIGHT ONLY
-- Run manually as neondb_owner on the intended Neon acceptance database.
BEGIN READ ONLY;
SELECT current_database() AS database_name,
       current_user AS current_role,
       session_user AS session_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       (current_user = 'neondb_owner') AS expected_owner_role,
       (current_database() = 'neondb') AS expected_database;
SELECT rolname, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner','ttl_app_runtime')
ORDER BY rolname;
SELECT to_regclass('public.ttl_ptl_artifacts_v2') AS ptl_artifact_table,
       to_regclass('public.ttl_artifact_integrity_records_v2') AS integrity_records,
       to_regclass('public.ttl_artifact_integrity_signing_keys_v2') AS signing_keys,
       to_regclass('public.ttl_artifact_integrity_signing_key_events_v2') AS signing_key_events,
       to_regprocedure('public.ttl_resolve_public_ucs_certificate(text)') AS public_certificate_resolver,
       to_regprocedure('public.ttl_reject_artifact_integrity_mutation_v2()') AS append_only_trigger_function;
SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('ttl_ptl_artifacts_v2','ttl_artifact_integrity_records_v2')
ORDER BY c.relname;
SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema='public'
  AND (
    (table_name='ttl_ptl_artifacts_v2' AND column_name IN (
      'workspace_id','artifact_id','artifact_version','artifact_type','artifact_status',
      'classification','publication_authorized','external_access_enabled','source_lineage_json',
      'integrity_artifact_id','integrity_artifact_version','integrity_manifest_sha256',
      'integrity_signing_key_id','content_sha256','byte_length','media_type'
    ))
    OR (table_name='ttl_artifact_integrity_records_v2' AND column_name IN (
      'workspace_id','artifact_id','artifact_version','manifest_json','manifest_sha256',
      'signature_algorithm','signing_key_id','manifest_signature_base64','content_sha256',
      'byte_length','media_type','classification','created_at','storage_immutable',
      'producer_domain','producer_kind','producer_artifact_ref','producer_version','artifact_role'
    ))
  )
ORDER BY table_name, column_name;
SELECT has_table_privilege('ttl_app_runtime','public.ttl_artifact_integrity_records_v2','SELECT') AS runtime_can_select_integrity,
       has_table_privilege('ttl_app_runtime','public.ttl_artifact_integrity_signing_keys_v2','SELECT') AS runtime_can_select_public_keys,
       has_table_privilege('ttl_app_runtime','public.ttl_artifact_integrity_records_v2','UPDATE') AS runtime_can_update_integrity;
SELECT policyname, tablename, cmd, roles
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_artifact_integrity_records_v2','ucs_claims','ucs_claim_snapshots')
ORDER BY tablename, policyname;
SELECT name, to_regclass('public.' || name) AS existing_relation
FROM (VALUES
 ('ttl_artifact_public_verification_grants_v2'),
 ('ttl_artifact_public_verification_events_v2'),
 ('ix_ttl_artifact_public_verification_certificate_v2'),
 ('uq_ttl_artifact_public_verification_revoked_v2')
) AS expected(name);
SELECT policyname
FROM pg_policies
WHERE schemaname='public'
  AND policyname IN (
    'ttl_artifact_integrity_records_public_ptl_verification_v2',
    'ttl_app_runtime_ptl_pv_grant_ws_sel_v2',
    'ttl_app_runtime_ptl_pv_grant_ws_ins_v2',
    'ttl_app_runtime_ptl_pv_grant_pub_sel_v2',
    'ttl_app_runtime_ptl_pv_evt_ws_sel_v2',
    'ttl_app_runtime_ptl_pv_evt_ws_ins_v2',
    'ttl_app_runtime_ptl_pv_evt_pub_sel_v2'
  );
ROLLBACK;
