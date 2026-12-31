-- DG-07 read-only preflight. Run against the production-derived acceptance branch before apply.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT jsonb_pretty(jsonb_build_object(
  'report','TTL_DG07_RETENTION_EVALUATION_PREFLIGHT',
  'database',current_database(),
  'execution_role',current_user,
  'transaction_read_only',current_setting('transaction_read_only'),
  'runtime_role_exists',EXISTS(SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime'),
  'runtime_public_create',has_schema_privilege('ttl_app_runtime','public','CREATE'),
  'target_tables_absent',to_regclass('public.ttl_dg_retention_evaluations_v2') IS NULL
                         AND to_regclass('public.ttl_dg_retention_current_v2') IS NULL,
  'authority_foundation',(
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',expected.table_name,'exists',c.oid IS NOT NULL,
      'rls_enabled',COALESCE(c.relrowsecurity,false),
      'runtime_select',CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'SELECT') END
    ) ORDER BY expected.table_name),'[]'::jsonb)
    FROM (VALUES
      ('ttl_dg_record_catalogue_v2'),
      ('ttl_dg_retention_policies_v2'),
      ('ttl_dg_retention_policy_versions_v2'),
      ('ttl_dg_retention_policy_submissions_v2'),
      ('ttl_dg_retention_policy_decisions_v2'),
      ('ttl_dg_retention_policy_activation_events_v2'),
      ('ttl_dg_retention_policy_current_v2')
    ) expected(table_name)
    LEFT JOIN pg_class c ON c.oid=to_regclass('public.'||quote_ident(expected.table_name))
  ),
  'draft_only_constraint',EXISTS(
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
      AND conname='ck_ttl_dg_retention_status'
      AND pg_get_expr(conbin,conrelid)='((status)::text = ''DRAFT''::text)'
      AND convalidated
  ),
  'active_policy_projection_rows',(SELECT count(*) FROM public.ttl_dg_retention_policy_current_v2),
  'source_root_reader_tables',(
    SELECT jsonb_agg(jsonb_build_object(
      'table',expected.table_name,
      'exists',to_regclass('public.'||quote_ident(expected.table_name)) IS NOT NULL
    ) ORDER BY expected.table_name)
    FROM (VALUES
      ('broker_connections'),('ucs_claims'),('ucs_claim_snapshot_revisions'),('ucs_claim_snapshots'),
      ('workspace_institutional_profiles_v2'),('ttl_investigation_cases_v2'),
      ('ttl_iis_preservation_records_v2'),('market_environment_analytics_batches'),
      ('market_environment_acquisition_runs'),('ttl_notification_event_receipts_v2'),
      ('provider_connections'),('ttl_artifact_integrity_records_v2'),('ttl_ptl_subjects_v2'),
      ('ttl_ptl_publications_v2'),('v2_evidence_registry'),('trades'),('audit_events'),
      ('workspaces'),('workspace_memberships'),('workspace_preferences')
    ) expected(table_name)
  ),
  'evaluation_history_rows',(SELECT 0),
  'current_projection_rows',(SELECT 0)
)) AS dg07_preflight;

COMMIT;
