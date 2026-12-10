BEGIN READ ONLY;

-- TTL PTL Governance Schema & Immutability Repair 1.0.0
-- READ-ONLY PREFLIGHT. Intended target: isolated acceptance branch br-round-dust-al1pfdjf / database neondb.
-- Run as neondb_owner only after independently confirming the selected Neon branch.
-- This script does not create or alter database objects or data.

DO $ptl_gov_preflight$
DECLARE
    v_runtime_super boolean;
    v_runtime_bypass boolean;
    v_owner_bypass boolean;
    v_missing text[];
    v_present text[];
    v_name text;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_WRONG_DATABASE: expected neondb, got %', current_database();
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_WRONG_ROLE: both current_user and session_user must be neondb_owner';
    END IF;

    SELECT rolsuper, rolbypassrls
      INTO v_runtime_super, v_runtime_bypass
      FROM pg_catalog.pg_roles
     WHERE rolname = 'ttl_app_runtime';
    IF NOT FOUND OR v_runtime_super IS TRUE OR v_runtime_bypass IS TRUE THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_RUNTIME_ROLE_SECURITY_ATTRIBUTES_INVALID';
    END IF;

    SELECT rolbypassrls INTO v_owner_bypass
      FROM pg_catalog.pg_roles
     WHERE rolname = 'neondb_owner';
    IF NOT FOUND OR v_owner_bypass IS NOT TRUE THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_OWNER_MUST_HAVE_BYPASSRLS_FOR_CONTROLLED_DEFINER_BOUNDARY';
    END IF;

    IF NOT pg_catalog.has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_OWNER_SCHEMA_CREATE_MISSING';
    END IF;
    IF pg_catalog.to_regclass('public.workspaces') IS NULL
       OR pg_catalog.to_regclass('public.users') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_subjects_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publications_v2') IS NULL
       OR pg_catalog.to_regclass('public.ttl_ptl_publication_snapshots_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_REQUIRED_PARENT_TABLE_MISSING';
    END IF;
    IF pg_catalog.to_regprocedure('pg_catalog.gen_random_uuid()') IS NULL THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_GEN_RANDOM_UUID_UNAVAILABLE';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'public.workspaces'::regclass AND c.contype = 'p'
          AND c.conkey = ARRAY[(SELECT a.attnum FROM pg_catalog.pg_attribute a
                                WHERE a.attrelid='public.workspaces'::regclass AND a.attname='id'
                                  AND a.attnum > 0 AND NOT a.attisdropped)]::smallint[]
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'public.users'::regclass AND c.contype = 'p'
          AND c.conkey = ARRAY[(SELECT a.attnum FROM pg_catalog.pg_attribute a
                                WHERE a.attrelid='public.users'::regclass AND a.attname='id'
                                  AND a.attnum > 0 AND NOT a.attisdropped)]::smallint[]
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_WORKSPACE_OR_USER_PRIMARY_KEY_MISSING';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='public.ttl_ptl_publication_snapshots_v2'::regclass
          AND a.attname='snapshot_payload' AND a.attnum > 0 AND NOT a.attisdropped
          AND pg_catalog.format_type(a.atttypid, a.atttypmod) = 'jsonb'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_SOURCE_SNAPSHOT_JSON_TYPE_NOT_JSONB';
    END IF;

    -- Parent PTL relations must retain their existing owner and forced workspace RLS.
    FOR v_name IN
        SELECT x.table_name
        FROM (VALUES
            ('ttl_ptl_subjects_v2'),
            ('ttl_ptl_publications_v2'),
            ('ttl_ptl_publication_snapshots_v2')
        ) AS x(table_name)
    LOOP
        SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
          INTO v_owner, v_rls, v_force_rls
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_name AND c.relkind = 'r';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_PARENT_NOT_A_BASE_TABLE: %', v_name;
        END IF;
        IF v_owner <> 'neondb_owner' OR v_rls IS NOT TRUE OR v_force_rls IS NOT TRUE THEN
            RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_PARENT_OWNER_OR_RLS_CONTRACT_INVALID: % owner=% rls=% force_rls=%',
                v_name, v_owner, v_rls, v_force_rls;
        END IF;
    END LOOP;

    -- Verify referenced composite keys exactly as declared by the ORM contract.
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_subjects_v2'::regclass
          AND c.conname = 'uq_ttl_ptl_subject_workspace_id_v2'
          AND c.contype = 'u'
          AND pg_catalog.pg_get_constraintdef(c.oid) ILIKE 'UNIQUE (workspace_id, subject_id)'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_SUBJECT_COMPOSITE_KEY_MISSING_OR_DRIFTED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_publications_v2'::regclass
          AND c.conname = 'uq_ttl_ptl_publication_workspace_id_v2'
          AND c.contype = 'u'
          AND pg_catalog.pg_get_constraintdef(c.oid) ILIKE 'UNIQUE (workspace_id, publication_id)'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_PUBLICATION_COMPOSITE_KEY_MISSING_OR_DRIFTED';
    END IF;
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_index i
        JOIN pg_catalog.pg_class ix ON ix.oid = i.indexrelid
        JOIN pg_catalog.pg_class tbl ON tbl.oid = i.indrelid
        JOIN pg_catalog.pg_namespace n ON n.oid = tbl.relnamespace
        WHERE n.nspname = 'public'
          AND tbl.relname = 'ttl_ptl_publication_snapshots_v2'
          AND ix.relname = 'uq_ttl_ptl08_source_snapshot_ref_v2'
          AND i.indisunique IS TRUE
          AND i.indisvalid IS TRUE
          AND pg_catalog.pg_get_indexdef(i.indexrelid) ILIKE
              '%(workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256)%'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_SOURCE_SNAPSHOT_COMPOSITE_REFERENCE_MISSING_OR_DRIFTED';
    END IF;

    -- Require the existing publication/snapshot workspace policies to remain in place.
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_policies p
        WHERE p.schemaname = 'public'
          AND p.tablename = 'ttl_ptl_publications_v2'
          AND p.policyname = 'ttl_ptl_publications_workspace_scope_v2'
          AND p.qual ILIKE '%ttl.workspace_id%'
          AND p.with_check ILIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_PUBLICATION_WORKSPACE_POLICY_MISSING_OR_DRIFTED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_policies p
        WHERE p.schemaname = 'public'
          AND p.tablename = 'ttl_ptl_publication_snapshots_v2'
          AND p.policyname = 'ttl_ptl_snapshots_workspace_select_v2'
          AND p.qual ILIKE '%ttl.workspace_id%'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_policies p
        WHERE p.schemaname = 'public'
          AND p.tablename = 'ttl_ptl_publication_snapshots_v2'
          AND p.policyname = 'ttl_ptl_snapshots_workspace_insert_v2'
          AND p.with_check ILIKE '%ttl.workspace_id%'
    ) THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_SOURCE_SNAPSHOT_WORKSPACE_POLICIES_MISSING_OR_DRIFTED';
    END IF;

    -- The seven governance relations must all be absent. A partial deployment is a hard stop.
    SELECT array_agg(x.table_name ORDER BY x.table_name)
      INTO v_present
      FROM (VALUES
        ('ttl_ptl_publication_disclosure_snapshots_v2'),
        ('ttl_ptl_publication_approvals_v2'),
        ('ttl_ptl_publication_revision_links_v2'),
        ('ttl_ptl_recipient_grants_v2'),
        ('ttl_ptl_recipient_grant_events_v2'),
        ('ttl_ptl_publication_governance_events_v2'),
        ('ttl_ptl_recipient_access_events_v2')
      ) AS x(table_name)
     WHERE pg_catalog.to_regclass('public.' || x.table_name) IS NOT NULL;
    IF v_present IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_PARTIAL_OR_EXISTING_SCHEMA_FOUND: %; stop for explicit reconciliation; do not rerun this package', v_present;
    END IF;

    IF pg_catalog.to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_GOV_PREFLIGHT_IMMUTABILITY_FUNCTION_ALREADY_EXISTS_REVIEW_BEFORE_APPLY';
    END IF;

    RAISE NOTICE 'PTL_GOV_PREFLIGHT_PASS: target database, operator, runtime role, parent keys, parent RLS and empty seven-table schema confirmed';
END;
$ptl_gov_preflight$;

SELECT current_database() AS database_name,
       current_user AS operator_role,
       session_user AS session_role,
       'PTL_GOVERNANCE_SCHEMA_PREFLIGHT_PASS_READ_ONLY' AS result;

-- Informational only: the recipient resolver is a separate existing dependency.
SELECT to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NOT NULL
       AS recipient_resolver_present,
       'Resolver implementation is not created or replaced by this schema package.' AS resolver_scope;

COMMIT;
