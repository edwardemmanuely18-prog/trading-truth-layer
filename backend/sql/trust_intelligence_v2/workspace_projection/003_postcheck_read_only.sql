-- TTL Trust Intelligence Workspace Projection v1
-- READ-ONLY POSTCHECK. Run after 002_apply.sql and before activating the worker.
BEGIN READ ONLY;

WITH roles AS (
  SELECT
    max(CASE WHEN rolname='ttl_ti_workspace_projection' THEN 1 ELSE 0 END) AS capability_role_exists,
    max(CASE WHEN rolname='ttl_ti_workspace_projection' AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls THEN 1 ELSE 0 END) AS capability_role_safe,
    max(CASE WHEN rolname='ttl_ti_workspace_projection_worker_login' THEN 1 ELSE 0 END) AS login_role_exists,
    max(CASE WHEN rolname='ttl_ti_workspace_projection_worker_login' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls THEN 1 ELSE 0 END) AS login_role_safe
  FROM pg_catalog.pg_roles
),
table_checks AS (
  SELECT
    count(*) FILTER (WHERE c.oid IS NOT NULL) AS table_count,
    count(*) FILTER (WHERE c.oid IS NOT NULL AND c.relrowsecurity) AS rls_table_count
  FROM (VALUES
    ('ucs_ti_workspace_intelligence_projections'),
    ('ucs_ti_workspace_projection_heads'),
    ('ucs_ti_workspace_projection_refresh_queue'),
    ('ucs_ti_workspace_projection_control')
  ) AS x(table_name)
  LEFT JOIN pg_catalog.pg_class c ON c.relname=x.table_name
  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
  WHERE c.oid IS NULL OR n.oid IS NOT NULL
),
source_policies AS (
  SELECT count(*) AS policy_count
    FROM pg_catalog.pg_policy p
    JOIN pg_catalog.pg_class c ON c.oid=p.polrelid
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public'
     AND c.relname IN (
       'ucs_claims','ucs_claim_snapshot_revisions','ucs_claim_snapshots',
       'ucs_ti_history_projections','market_environment_claim_context_snapshots'
     )
     AND p.polname='ttl_ti_workspace_projection_worker_source_read_v1'
),
api_policies AS (
  SELECT count(*) AS policy_count
    FROM pg_catalog.pg_policy p
    JOIN pg_catalog.pg_class c ON c.oid=p.polrelid
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public'
     AND c.relname IN (
       'ucs_ti_workspace_intelligence_projections',
       'ucs_ti_workspace_projection_heads',
       'ucs_ti_workspace_projection_refresh_queue'
     )
     AND p.polname LIKE 'ttl_ti_workspace_projection%api_read_v1'
),
control_check AS (
  SELECT
    to_regclass('public.ucs_ti_workspace_projection_control') IS NOT NULL AS control_table_exists,
    COALESCE(
      (SELECT enabled FROM public.ucs_ti_workspace_projection_control WHERE control_id=1),
      true
    ) AS control_enabled,
    CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_app_runtime')
      THEN NOT pg_catalog.has_table_privilege('ttl_app_runtime','public.ucs_ti_workspace_projection_control','SELECT')
      ELSE false END AS api_select_denied,
    CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_ti_workspace_projection_worker_login')
      THEN NOT pg_catalog.has_table_privilege('ttl_ti_workspace_projection_worker_login','public.ucs_ti_workspace_projection_control','SELECT')
      ELSE false END AS worker_select_denied
),
worker_functions AS (
  SELECT
    to_regprocedure('public.ttl_ti_workspace_projection_renew_v1(integer,uuid,character varying,integer)') IS NOT NULL AS lease_renew_function_exists,
    CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_ti_workspace_projection_worker_login')
      THEN pg_catalog.has_function_privilege(
        'ttl_ti_workspace_projection_worker_login',
        'public.ttl_ti_workspace_projection_renew_v1(integer,uuid,character varying,integer)',
        'EXECUTE'
      )
      ELSE false END AS worker_can_renew_lease,
    CASE WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_ti_workspace_projection_worker_login')
      THEN pg_catalog.pg_has_role(
        'ttl_ti_workspace_projection_worker_login',
        'ttl_ti_workspace_projection',
        'MEMBER'
      )
      ELSE false END AS worker_inherits_source_capability
),
triggers AS (
  SELECT count(*) AS trigger_count
    FROM pg_catalog.pg_trigger t
    JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
    JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='public' AND NOT t.tgisinternal
     AND t.tgname IN (
       'trg_ttl_ti_workspace_projection_claims',
       'trg_ttl_ti_workspace_projection_snapshot_revisions',
       'trg_ttl_ti_workspace_projection_legacy_snapshots',
       'trg_ttl_ti_workspace_projection_history_sidecars',
       'trg_ttl_ti_workspace_projection_market_context'
     )
)
SELECT
  current_database() AS database_name,
  current_user AS current_role,
  session_user AS session_role,
  (current_user='neondb_owner' AND session_user='neondb_owner' AND current_setting('transaction_read_only')='on') AS read_only_owner_context,
  (SELECT to_jsonb(x) FROM roles x) AS role_checks,
  (SELECT to_jsonb(x) FROM table_checks x) AS table_checks,
  (SELECT to_jsonb(x) FROM source_policies x) AS source_policy_checks,
  (SELECT to_jsonb(x) FROM api_policies x) AS api_policy_checks,
  (SELECT to_jsonb(x) FROM control_check x) AS rollout_control_checks,
  (SELECT to_jsonb(x) FROM worker_functions x) AS worker_function_checks,
  (SELECT to_jsonb(x) FROM triggers x) AS trigger_checks,
  CASE
    WHEN current_database()<>'neondb' THEN 'FAIL_DATABASE_NAME'
    WHEN current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN 'FAIL_OPERATOR_ROLE'
    WHEN current_setting('transaction_read_only')<>'on' THEN 'FAIL_NOT_READ_ONLY'
    WHEN (SELECT table_count FROM table_checks)<>4 OR (SELECT rls_table_count FROM table_checks)<>4 THEN 'FAIL_PROJECTION_TABLES_OR_RLS'
    WHEN (SELECT capability_role_safe FROM roles)<>1 OR (SELECT login_role_safe FROM roles)<>1 THEN 'FAIL_WORKER_ROLES'
    WHEN (SELECT policy_count FROM source_policies)<>5 THEN 'FAIL_SOURCE_POLICIES'
    WHEN (SELECT policy_count FROM api_policies)<>3 THEN 'FAIL_API_POLICIES'
    WHEN (SELECT control_table_exists FROM control_check) IS NOT TRUE THEN 'FAIL_CONTROL_TABLE_MISSING'
    WHEN (SELECT control_enabled FROM control_check) IS NOT FALSE THEN 'FAIL_CONTROL_NOT_CLOSED'
    WHEN (SELECT api_select_denied FROM control_check) IS NOT TRUE
      OR (SELECT worker_select_denied FROM control_check) IS NOT TRUE THEN 'FAIL_CONTROL_TABLE_PRIVILEGE'
    WHEN (SELECT lease_renew_function_exists FROM worker_functions) IS NOT TRUE
      OR (SELECT worker_can_renew_lease FROM worker_functions) IS NOT TRUE
      OR (SELECT worker_inherits_source_capability FROM worker_functions) IS NOT TRUE THEN 'FAIL_WORKER_FUNCTIONS_OR_ROLE'
    WHEN (SELECT trigger_count FROM triggers)<>5 THEN 'FAIL_SOURCE_TRIGGERS'
    ELSE 'SCHEMA_POSTCHECK_PASS_CONTROL_CLOSED_AWAITING_BACKFILL_AND_RUNTIME_ACCEPTANCE'
  END AS postcheck_status;
COMMIT;
