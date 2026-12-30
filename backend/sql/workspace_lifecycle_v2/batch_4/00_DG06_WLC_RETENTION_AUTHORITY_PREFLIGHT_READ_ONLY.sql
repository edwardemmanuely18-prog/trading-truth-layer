-- TTL DG-06 / WLC-04 PREFLIGHT
-- Read-only inspection. No migration or data mutation is performed.
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT jsonb_pretty(jsonb_build_object(
  'report','TTL_DG06_WLC_RETENTION_AUTHORITY_PREFLIGHT',
  'database',current_database(),
  'execution_role',current_user,
  'transaction_read_only',current_setting('transaction_read_only'),
  'retention_version_status_constraint',(
    SELECT jsonb_build_object(
      'present',true,
      'validated',con.convalidated,
      'definition',pg_get_constraintdef(con.oid),
      'keeps_versions_draft_only',pg_get_expr(con.conbin,con.conrelid)='((status)::text = ''DRAFT''::text)'
    )
    FROM pg_constraint con
    WHERE con.conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
      AND con.conname='ck_ttl_dg_retention_status'
  ),
  'authority_relations',(
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',expected.table_name,
      'exists',c.oid IS NOT NULL,
      'rls_enabled',COALESCE(c.relrowsecurity,false),
      'rls_forced',COALESCE(c.relforcerowsecurity,false),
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
    ) AS expected(table_name)
    LEFT JOIN pg_class c ON c.oid=to_regclass('public.'||quote_ident(expected.table_name))
  ),
  'wlc_collector',(
    SELECT jsonb_build_object(
      'owner',pg_get_userbyid(p.proowner),
      'security_definer',p.prosecdef,
      'settings',p.proconfig,
      'runtime_execute',has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE'),
      'public_execute',EXISTS(
        SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl
        WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
      ),
      'legacy_version_status_check',position('v.status=' in p.prosrc)>0,
      'existing_current_projection_join',position('ttl_dg_retention_policy_current_v2' in p.prosrc)>0
    )
    FROM pg_proc p
    WHERE p.oid='public.ttl_wlc_collect_disposition_evidence_v2(integer)'::regprocedure
  ),
  'current_authority_counts',jsonb_build_object(
    'workspace_policy_projections',(SELECT count(*) FROM public.ttl_dg_retention_policy_current_v2),
    'activation_events',(SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2),
    'decisions',(SELECT count(*) FROM public.ttl_dg_retention_policy_decisions_v2),
    'submissions',(SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2)
  )
)) AS dg06_preflight;

ROLLBACK;
