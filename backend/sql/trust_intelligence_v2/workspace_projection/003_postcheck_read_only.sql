-- TTL Trust Intelligence Workspace Projection v1
-- READ-ONLY POSTCHECK. Run after 002_apply.sql and before activating the worker.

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
    ('ucs_ti_workspace_projection_refresh_queue')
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
  to_jsonb(roles) AS role_checks,
  to_jsonb(table_checks) AS table_checks,
  to_jsonb(source_policies) AS source_policy_checks,
  to_jsonb(api_policies) AS api_policy_checks,
  to_jsonb(triggers) AS trigger_checks,
  CASE
    WHEN current_database()<>'neondb' THEN 'FAIL_DATABASE_NAME'
    WHEN current_user<>'neondb_owner' OR session_user<>'neondb_owner' THEN 'FAIL_OPERATOR_ROLE'
    WHEN current_setting('transaction_read_only')<>'on' THEN 'FAIL_NOT_READ_ONLY'
    WHEN (SELECT table_count FROM table_checks)<>3 OR (SELECT rls_table_count FROM table_checks)<>3 THEN 'FAIL_PROJECTION_TABLES_OR_RLS'
    WHEN (SELECT capability_role_safe FROM roles)<>1 OR (SELECT login_role_safe FROM roles)<>1 THEN 'FAIL_WORKER_ROLES'
    WHEN (SELECT policy_count FROM source_policies)<>5 THEN 'FAIL_SOURCE_POLICIES'
    WHEN (SELECT policy_count FROM api_policies)<>3 THEN 'FAIL_API_POLICIES'
    WHEN (SELECT trigger_count FROM triggers)<>5 THEN 'FAIL_SOURCE_TRIGGERS'
    ELSE 'SCHEMA_POSTCHECK_PASS_REQUIRES_WORKER_SECRET_AND_RUNTIME_ACCEPTANCE'
  END AS postcheck_status;
