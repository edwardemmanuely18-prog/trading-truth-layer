-- TTL DG-06 / WLC-04 POSTCHECK
-- Read-only verification of the replacement collector and preserved controls.
BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT jsonb_pretty(jsonb_build_object(
  'report','TTL_DG06_WLC_RETENTION_AUTHORITY_POSTCHECK',
  'database',current_database(),
  'execution_role',current_user,
  'transaction_read_only',current_setting('transaction_read_only'),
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
      'uses_current_policy_projection',position('ttl_dg_retention_policy_current_v2' in p.prosrc)>0,
      'uses_activation_event',position('ttl_dg_retention_policy_activation_events_v2' in p.prosrc)>0,
      'uses_immutable_submission',position('ttl_dg_retention_policy_submissions_v2' in p.prosrc)>0,
      'uses_independent_decision',position('ttl_dg_retention_policy_decisions_v2' in p.prosrc)>0,
      'requires_approved_decision',position('decision_code = ''APPROVED''' in p.prosrc)>0,
      'requires_current_activation_timestamp',position('current_policy.activated_at' in p.prosrc)>0,
      'legacy_status_approved_check_absent',position('v.status=' in p.prosrc)=0,
      'preserves_workspace_scope',position('current_policy.workspace_id = p_workspace_id' in p.prosrc)>0,
      'retains_draft_status_explanation',position('policy versions remain immutable in DRAFT' in p.prosrc)>0
    )
    FROM pg_proc p
    WHERE p.oid='public.ttl_wlc_collect_disposition_evidence_v2(integer)'::regprocedure
  ),
  'draft_status_constraint',(
    SELECT jsonb_build_object(
      'present',true,'validated',con.convalidated,
      'definition',pg_get_constraintdef(con.oid),
      'expression',pg_get_expr(con.conbin,con.conrelid)
    )
    FROM pg_constraint con
    WHERE con.conrelid='public.ttl_dg_retention_policy_versions_v2'::regclass
      AND con.conname='ck_ttl_dg_retention_status'
  ),
  'authority_relation_rls',(
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
      'table',c.relname,'rls_enabled',c.relrowsecurity,'rls_forced',c.relforcerowsecurity
    ) ORDER BY c.relname),'[]'::jsonb)
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relname IN (
      'ttl_dg_record_catalogue_v2','ttl_dg_retention_policies_v2',
      'ttl_dg_retention_policy_versions_v2','ttl_dg_retention_policy_submissions_v2',
      'ttl_dg_retention_policy_decisions_v2','ttl_dg_retention_policy_activation_events_v2',
      'ttl_dg_retention_policy_current_v2'
    )
  ),
  'row_counts',jsonb_build_object(
    'workspace_policy_projections',(SELECT count(*) FROM public.ttl_dg_retention_policy_current_v2),
    'activation_events',(SELECT count(*) FROM public.ttl_dg_retention_policy_activation_events_v2),
    'decisions',(SELECT count(*) FROM public.ttl_dg_retention_policy_decisions_v2),
    'submissions',(SELECT count(*) FROM public.ttl_dg_retention_policy_submissions_v2)
  )
)) AS dg06_postcheck;

ROLLBACK;
