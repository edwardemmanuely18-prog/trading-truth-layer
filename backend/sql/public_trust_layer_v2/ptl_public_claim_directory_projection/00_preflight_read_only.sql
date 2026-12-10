-- ACCEPTANCE TARGET: Neon project trading-truth-layer, branch ttl-02b04a-notifications-acceptance, database neondb, role neondb_owner.
-- Verify the Neon branch selector visually before running. PostgreSQL cannot
-- independently identify the Neon branch from current_database()/current_user.
-- TTL PTL Public Claims Directory Projection V2 — read-only preflight.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '30s';

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    current_setting('transaction_read_only') AS transaction_read_only,
    pg_get_userbyid(c.relowner) AS table_owner,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS force_rls,
    has_table_privilege('ttl_app_runtime', 'public.ucs_claim_snapshots', 'SELECT') AS runtime_table_select,
    CASE WHEN EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ucs_claim_snapshots'
          AND column_name='public_claim_directory_projection_json'
    ) THEN has_column_privilege(
        'ttl_app_runtime','public.ucs_claim_snapshots',
        'public_claim_directory_projection_json','SELECT'
    ) ELSE FALSE END AS runtime_projection_select,
    EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ucs_claim_snapshots'
          AND column_name='public_claim_directory_projection_json'
          AND data_type='jsonb' AND is_nullable='YES'
    ) AS projection_column_matches_contract
FROM pg_class c
WHERE c.oid='public.ucs_claim_snapshots'::regclass;

SELECT
    COUNT(*) AS total_snapshot_rows,
    COUNT(DISTINCT workspace_id) AS workspace_count,
    MIN(workspace_id) AS minimum_workspace_id,
    MAX(workspace_id) AS maximum_workspace_id,
    COUNT(*) FILTER (
        WHERE public_claim_directory_projection_json->>'projection_version'='1'
    ) AS projection_v1_rows,
    COUNT(*) FILTER (
        WHERE public_claim_directory_projection_json->>'projection_version'='2'
          AND public_claim_directory_projection_json->>'projection_contract'='PTL_PUBLIC_CLAIM_DIRECTORY_V2'
    ) AS valid_projection_v2_rows,
    COUNT(*) FILTER (
        WHERE public_claim_directory_projection_json IS NULL
    ) AS missing_projection_rows,
    COUNT(*) FILTER (
        WHERE public_claim_directory_projection_json IS NOT NULL
          AND (
            public_claim_directory_projection_json->>'projection_version' IS DISTINCT FROM '2'
            OR public_claim_directory_projection_json->>'projection_contract' IS DISTINCT FROM 'PTL_PUBLIC_CLAIM_DIRECTORY_V2'
          )
    ) AS rows_requiring_v2_rebuild
FROM public.ucs_claim_snapshots;

SELECT policyname, roles, cmd
FROM pg_policies
WHERE schemaname='public' AND tablename='ucs_claim_snapshots'
ORDER BY policyname;

ROLLBACK;
