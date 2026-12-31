-- DG-07 read-only postcheck. Run after the additive schema apply and runtime acceptance.
BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT jsonb_pretty(jsonb_build_object(
  'report','TTL_DG07_RETENTION_EVALUATION_POSTCHECK',
  'database',current_database(),
  'execution_role',current_user,
  'transaction_read_only',current_setting('transaction_read_only'),
  'tables',(
    SELECT jsonb_agg(jsonb_build_object(
      'table',expected.table_name,
      'exists',c.oid IS NOT NULL,
      'rls_enabled',COALESCE(c.relrowsecurity,false),
      'rls_forced',COALESCE(c.relforcerowsecurity,false),
      'runtime_select',CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'SELECT') END,
      'runtime_insert',CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'INSERT') END,
      'runtime_update',CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') END,
      'runtime_delete',CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'DELETE') END,
      'runtime_truncate',CASE WHEN c.oid IS NULL THEN false ELSE has_table_privilege('ttl_app_runtime',c.oid,'TRUNCATE') END,
      'policies',(
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
          'name',p.policyname,'command',p.cmd,'using',p.qual,'with_check',p.with_check
        ) ORDER BY p.policyname),'[]'::jsonb)
        FROM pg_policies p
        WHERE p.schemaname='public' AND p.tablename=expected.table_name
      )
    ) ORDER BY expected.table_name)
    FROM (VALUES ('ttl_dg_retention_evaluations_v2'),('ttl_dg_retention_current_v2')) expected(table_name)
    LEFT JOIN pg_class c ON c.oid=to_regclass('public.'||quote_ident(expected.table_name))
  ),
  'history_immutable_triggers',(
    SELECT count(*)=2 FROM pg_trigger
    WHERE tgrelid='public.ttl_dg_retention_evaluations_v2'::regclass
      AND NOT tgisinternal
      AND tgname IN ('trg_ttl_dg_retention_evaluation_immutable_v2','trg_ttl_dg_retention_evaluation_no_truncate_v2')
  ),
  'current_projection_guard',(
    SELECT count(*)=1 FROM pg_trigger
    WHERE tgrelid='public.ttl_dg_retention_current_v2'::regclass
      AND NOT tgisinternal AND tgname='trg_ttl_dg_retention_current_guard_v2'
  ),
  'row_counts',jsonb_build_object(
    'immutable_evaluations',(SELECT count(*) FROM public.ttl_dg_retention_evaluations_v2),
    'current_projections',(SELECT count(*) FROM public.ttl_dg_retention_current_v2),
    'awaiting_start_event',(SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE record_status='AWAITING_START_EVENT'),
    'invalid_source_event',(SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE record_status='INVALID_SOURCE_EVENT'),
    'retention_active',(SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE record_status='RETENTION_ACTIVE'),
    'expiry_reached',(SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE record_status='EXPIRY_REACHED'),
    'retained_indefinite',(SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE record_status='RETAINED_INDEFINITE'),
    'review_required',(SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE record_status='REVIEW_REQUIRED')
  ),
  'no_disposition_privileges',
    NOT has_table_privilege('ttl_app_runtime','public.ttl_dg_retention_evaluations_v2','DELETE')
    AND NOT has_table_privilege('ttl_app_runtime','public.ttl_dg_retention_evaluations_v2','TRUNCATE')
    AND NOT has_table_privilege('ttl_app_runtime','public.ttl_dg_retention_current_v2','DELETE')
    AND NOT has_table_privilege('ttl_app_runtime','public.ttl_dg_retention_current_v2','TRUNCATE')
)) AS dg07_postcheck;

COMMIT;
