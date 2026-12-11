BEGIN READ ONLY;

-- TTL PTL Source Snapshot Composite Reference Repair 1.0.0
-- READ-ONLY PREFLIGHT. Intended target: isolated acceptance branch br-round-dust-al1pfdjf / database neondb.
-- Run as neondb_owner. This script performs catalog/data reads only.

DO $ptl_source_ref_preflight$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_owner_bypass boolean;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
    v_duplicate_groups bigint;
    v_null_groups bigint;
    v_expected_name_oid oid;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_WRONG_DATABASE: expected neondb, got %', current_database();
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_WRONG_ROLE';
    END IF;

    SELECT rolsuper, rolbypassrls INTO v_runtime_super, v_runtime_bypass
      FROM pg_catalog.pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_runtime_super IS TRUE OR v_runtime_bypass IS TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_RUNTIME_ROLE_SECURITY_ATTRIBUTES_INVALID';
    END IF;
    SELECT rolbypassrls INTO v_owner_bypass
      FROM pg_catalog.pg_roles WHERE rolname='neondb_owner';
    IF NOT FOUND OR v_owner_bypass IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_OWNER_BYPASSRLS_EXPECTATION_INVALID';
    END IF;
    IF pg_catalog.to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_SOURCE_TABLE_MISSING';
    END IF;

    SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
      INTO v_owner, v_rls, v_force_rls
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_ptl_publication_snapshots_v2' AND c.relkind='r';
    IF NOT FOUND OR v_owner <> 'neondb_owner' OR v_rls IS NOT TRUE OR v_force_rls IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_SOURCE_TABLE_OWNER_OR_RLS_INVALID: owner=% rls=% force_rls=%',
            v_owner, v_rls, v_force_rls;
    END IF;

    -- Exact source-key column types and NOT NULL contract.
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='public.ttl_ptl_publication_snapshots_v2'::regclass
          AND a.attname='workspace_id' AND a.attnum>0 AND NOT a.attisdropped
          AND a.atttypid='integer'::regtype AND a.attnotnull)
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='public.ttl_ptl_publication_snapshots_v2'::regclass
          AND a.attname='publication_id' AND a.attnum>0 AND NOT a.attisdropped
          AND a.atttypid='uuid'::regtype AND a.attnotnull)
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='public.ttl_ptl_publication_snapshots_v2'::regclass
          AND a.attname='publication_version' AND a.attnum>0 AND NOT a.attisdropped
          AND a.atttypid='integer'::regtype AND a.attnotnull)
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='public.ttl_ptl_publication_snapshots_v2'::regclass
          AND a.attname='snapshot_id' AND a.attnum>0 AND NOT a.attisdropped
          AND a.atttypid='uuid'::regtype AND a.attnotnull)
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='public.ttl_ptl_publication_snapshots_v2'::regclass
          AND a.attname='snapshot_sha256' AND a.attnum>0 AND NOT a.attisdropped
          AND a.atttypid='character varying'::regtype AND a.atttypmod=68 AND a.attnotnull) THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_SOURCE_KEY_COLUMN_CONTRACT_INVALID';
    END IF;

    v_expected_name_oid := pg_catalog.to_regclass('public.uq_ttl_ptl08_source_snapshot_ref_v2');
    IF v_expected_name_oid IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_INDEX_NAME_ALREADY_EXISTS_REVIEW_BEFORE_APPLY';
    END IF;

    SELECT count(*) INTO v_null_groups
      FROM public.ttl_ptl_publication_snapshots_v2
     WHERE workspace_id IS NULL OR publication_id IS NULL OR publication_version IS NULL
        OR snapshot_id IS NULL OR snapshot_sha256 IS NULL;
    IF v_null_groups <> 0 THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_NULL_SOURCE_KEY_VALUES_FOUND: %', v_null_groups;
    END IF;

    SELECT count(*) INTO v_duplicate_groups
      FROM (
        SELECT 1
          FROM public.ttl_ptl_publication_snapshots_v2
         GROUP BY workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256
        HAVING count(*) > 1
      ) duplicate_keys;
    IF v_duplicate_groups <> 0 THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_PREFLIGHT_DUPLICATE_SOURCE_KEY_GROUPS_FOUND: %', v_duplicate_groups;
    END IF;

    RAISE NOTICE 'PTL_SOURCE_REF_PREFLIGHT_PASS: source key columns are compatible; no null or duplicate keys; target index name is free';
END;
$ptl_source_ref_preflight$;

SELECT current_database() AS database_name,
       current_user AS operator_role,
       session_user AS session_role,
       (SELECT count(*) FROM public.ttl_ptl_publication_snapshots_v2) AS existing_source_snapshot_rows,
       'PTL_SOURCE_REF_PREFLIGHT_PASS_READ_ONLY' AS result;

COMMIT;
