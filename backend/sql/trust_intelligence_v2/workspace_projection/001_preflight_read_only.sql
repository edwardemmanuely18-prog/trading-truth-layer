-- TTL Trust Intelligence Workspace Projection v1
-- READ-ONLY PREFLIGHT. Run first against the intended non-production Neon branch.
-- Expected operator identity: neondb_owner. No objects or settings are changed.
BEGIN READ ONLY;

WITH expected_tables(table_name) AS (
    VALUES
      ('ucs_claims'),
      ('ucs_claim_snapshot_revisions'),
      ('ucs_claim_snapshots'),
      ('ucs_ti_history_projections'),
      ('market_environment_claim_context_snapshots')
),
table_state AS (
    SELECT e.table_name,
           c.oid IS NOT NULL AS relation_exists,
           COALESCE(c.relrowsecurity, false) AS rls_enabled,
           COALESCE(c.relforcerowsecurity, false) AS force_rls
      FROM expected_tables e
      LEFT JOIN pg_catalog.pg_class c
        ON c.relname = e.table_name
      LEFT JOIN pg_catalog.pg_namespace n
        ON n.oid = c.relnamespace AND n.nspname = 'public'
     WHERE c.oid IS NULL OR n.oid IS NOT NULL
),
role_state AS (
    SELECT
      bool_or(rolname = 'neondb_owner' AND rolsuper = false AND rolcreaterole) AS owner_role_can_provision,
      bool_or(rolname = 'ttl_app_runtime' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls) AS api_role_exists,
      bool_or(rolname = 'ttl_market_environment_worker' AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls) AS market_worker_exists,
      bool_or(rolname = 'ttl_ti_workspace_projection') AS capability_role_exists,
      bool_or(rolname = 'ttl_ti_workspace_projection_worker_login') AS worker_login_exists
    FROM pg_catalog.pg_roles
)
SELECT
    current_database() AS database_name,
    current_user AS current_role,
    session_user AS session_role,
    current_setting('transaction_read_only') AS transaction_read_only,
    (current_user = 'neondb_owner' AND session_user = 'neondb_owner') AS operator_identity_ok,
    current_setting('server_version') AS postgres_version,
    (SELECT jsonb_agg(to_jsonb(t) ORDER BY t.table_name) FROM table_state t) AS source_table_state,
    (SELECT bool_and(relation_exists AND rls_enabled) FROM table_state) AS all_source_tables_rls_enabled,
    (to_regclass('public.workspaces') IS NOT NULL) AS workspace_fk_parent_exists,
    (SELECT to_jsonb(r) FROM role_state r) AS role_state,
    (
      SELECT count(*)
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public'
       AND c.relname IN (
         'ucs_ti_workspace_intelligence_projections',
         'ucs_ti_workspace_projection_heads',
         'ucs_ti_workspace_projection_refresh_queue',
         'ucs_ti_workspace_projection_control'
       )
    ) AS projection_objects_already_present,
    CASE
      WHEN current_database() <> 'neondb' THEN 'FAIL_DATABASE_NAME'
      WHEN current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN 'FAIL_OPERATOR_ROLE'
      WHEN current_setting('transaction_read_only') <> 'on' THEN 'READ_ONLY_SESSION_NOT_SET'
      WHEN to_regclass('public.workspaces') IS NULL THEN 'FAIL_WORKSPACE_FK_PARENT_MISSING'
      WHEN NOT (SELECT bool_and(relation_exists AND rls_enabled) FROM table_state) THEN 'FAIL_SOURCE_TABLE_OR_RLS'
      WHEN (SELECT owner_role_can_provision FROM role_state) IS NOT TRUE THEN 'FAIL_OWNER_ROLE_CANNOT_PROVISION'
      WHEN (SELECT api_role_exists FROM role_state) IS NOT TRUE THEN 'FAIL_API_RUNTIME_ROLE'
      WHEN (SELECT market_worker_exists FROM role_state) IS NOT TRUE THEN 'FAIL_MARKET_WORKER_ROLE'
      WHEN (SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
             WHERE n.nspname='public' AND c.relname IN (
               'ucs_ti_workspace_intelligence_projections',
               'ucs_ti_workspace_projection_heads',
               'ucs_ti_workspace_projection_refresh_queue',
               'ucs_ti_workspace_projection_control'
             )) <> 0 THEN 'FAIL_PROJECTION_OBJECT_COLLISION'
      WHEN EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname IN (
        'ttl_ti_workspace_projection','ttl_ti_workspace_projection_worker_login'
      )) THEN 'FAIL_PROJECTION_ROLE_COLLISION'
      ELSE 'PREFLIGHT_PASS'
    END AS preflight_status;
COMMIT;
