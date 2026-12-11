-- TTL PTL Source Snapshot Composite Reference Repair 1.0.0
-- GUARDED ADDITIVE APPLY. Intended target: isolated acceptance branch br-round-dust-al1pfdjf / database neondb.
-- Run only after 001 preflight PASS and independent branch confirmation.
-- Adds exactly one unique index to the existing source-snapshot table. No rows are changed.

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';

DO $ptl_source_ref_apply_guard$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_owner_bypass boolean;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
    v_duplicate_groups bigint;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_WRONG_DATABASE';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_WRONG_ROLE';
    END IF;
    SELECT rolsuper, rolbypassrls INTO v_runtime_super, v_runtime_bypass
      FROM pg_catalog.pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_runtime_super IS TRUE OR v_runtime_bypass IS TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_RUNTIME_ROLE_SECURITY_ATTRIBUTES_INVALID';
    END IF;
    SELECT rolbypassrls INTO v_owner_bypass
      FROM pg_catalog.pg_roles WHERE rolname='neondb_owner';
    IF NOT FOUND OR v_owner_bypass IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_OWNER_BYPASSRLS_EXPECTATION_INVALID';
    END IF;
    IF pg_catalog.to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_SOURCE_TABLE_MISSING';
    END IF;
    SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
      INTO v_owner, v_rls, v_force_rls
      FROM pg_catalog.pg_class c
      JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_ptl_publication_snapshots_v2' AND c.relkind='r';
    IF NOT FOUND OR v_owner <> 'neondb_owner' OR v_rls IS NOT TRUE OR v_force_rls IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_SOURCE_TABLE_OWNER_OR_RLS_INVALID';
    END IF;
    IF pg_catalog.to_regclass('public.uq_ttl_ptl08_source_snapshot_ref_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_INDEX_NAME_ALREADY_EXISTS_REVIEW_BEFORE_REAPPLY';
    END IF;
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
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_SOURCE_KEY_COLUMN_CONTRACT_INVALID';
    END IF;
    SELECT count(*) INTO v_duplicate_groups
      FROM (
        SELECT 1 FROM public.ttl_ptl_publication_snapshots_v2
         GROUP BY workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256
        HAVING count(*) > 1
      ) duplicate_keys;
    IF v_duplicate_groups <> 0 THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_DUPLICATE_SOURCE_KEY_GROUPS_FOUND: %', v_duplicate_groups;
    END IF;
    RAISE NOTICE 'PTL_SOURCE_REF_APPLY_GUARD_PASS';
END;
$ptl_source_ref_apply_guard$;

CREATE UNIQUE INDEX uq_ttl_ptl08_source_snapshot_ref_v2
    ON public.ttl_ptl_publication_snapshots_v2
       (workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256);

COMMENT ON INDEX public.uq_ttl_ptl08_source_snapshot_ref_v2 IS
    'Workspace-qualified unique source snapshot identity and SHA-256 reference for PTL disclosure foreign keys; additive schema prerequisite.';

DO $ptl_source_ref_apply_postguard$
BEGIN
    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_index i
          JOIN pg_catalog.pg_class ix ON ix.oid=i.indexrelid
          JOIN pg_catalog.pg_class tbl ON tbl.oid=i.indrelid
          JOIN pg_catalog.pg_namespace n ON n.oid=tbl.relnamespace
         WHERE n.nspname='public'
           AND tbl.relname='ttl_ptl_publication_snapshots_v2'
           AND ix.relname='uq_ttl_ptl08_source_snapshot_ref_v2'
           AND i.indisunique IS TRUE
           AND i.indisvalid IS TRUE
           AND i.indisready IS TRUE
           AND pg_catalog.pg_get_indexdef(i.indexrelid) ILIKE
               '%(workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256)%'
    ) THEN
        RAISE EXCEPTION 'PTL_SOURCE_REF_APPLY_CREATED_INDEX_VALIDATION_FAILED';
    END IF;
END;
$ptl_source_ref_apply_postguard$;

COMMIT;
SELECT 'PTL_SOURCE_REF_ADDITIVE_INDEX_INSTALLED' AS installation_result;
