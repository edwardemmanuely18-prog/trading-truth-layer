-- PTL-09 security / integration preflight (READ ONLY).
-- Operator gate: select Neon branch `ttl-244-isolated-acceptance` AND database
-- `ttl244_acceptance`. PostgreSQL SQL identifies the database, not Neon branch.
-- Execute as neondb_owner. Do not run against Production.

DO $ptl09_preflight$
DECLARE
    v_missing_core text[];
    v_missing_ptl08 text[];
    v_unforced text[];
    v_missing_base_policies text[];
    v_expected_ptl08 text[] := ARRAY[
        'ttl_ptl_publication_disclosure_snapshots_v2',
        'ttl_ptl_publication_approvals_v2',
        'ttl_ptl_publication_revision_links_v2',
        'ttl_ptl_recipient_grants_v2',
        'ttl_ptl_recipient_grant_events_v2',
        'ttl_ptl_publication_governance_events_v2'
    ];
    v_existing_ptl01 text[] := ARRAY[
        'ttl_ptl_subjects_v2',
        'ttl_ptl_publications_v2',
        'ttl_ptl_publication_snapshots_v2'
    ];
    v_expected_workspace_policies text[] := ARRAY[
        'ttl_ptl_subjects_workspace_scope_v2',
        'ttl_ptl_publications_workspace_scope_v2',
        'ttl_ptl_snapshots_workspace_select_v2',
        'ttl_ptl_snapshots_workspace_insert_v2'
    ];
BEGIN
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_WRONG_ROLE: current_user=%, session_user=%', current_user, session_user;
    END IF;
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_RUNTIME_ROLE_MISSING';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ttl_app_runtime' AND (rolsuper OR rolbypassrls)) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_RUNTIME_ROLE_BYPASSES_RLS';
    END IF;
    IF to_regclass('public.workspaces') IS NULL OR to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_REQUIRED_PARENT_TABLES_MISSING';
    END IF;

    -- Nine tables are expected to exist already: three PTL-01 tables and all six
    -- PTL-08 governance tables. Two missing PTL-01 objects are restored narrowly
    -- by SQL 005, using the exact definitions from the original PTL-01 source.
    SELECT array_agg(t.table_name ORDER BY t.table_name)
      INTO v_missing_core
    FROM unnest(v_existing_ptl01) AS t(table_name)
    WHERE to_regclass('public.' || t.table_name) IS NULL;
    IF v_missing_core IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_REQUIRED_EXISTING_PTL01_TABLES_MISSING: %', v_missing_core;
    END IF;

    SELECT array_agg(t.table_name ORDER BY t.table_name)
      INTO v_missing_ptl08
    FROM unnest(v_expected_ptl08) AS t(table_name)
    WHERE to_regclass('public.' || t.table_name) IS NULL;
    IF v_missing_ptl08 IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_REQUIRED_PTL08_TABLES_MISSING: %', v_missing_ptl08;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r','p')
          AND c.relname IN ('ttl_ptl_subject_relationships_v2','ttl_ptl_profile_configurations_v2')
    ) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_REPAIR_TARGET_EXISTS_OUTSIDE_EXPECTED_STATE: inspect all schemas; do not apply';
    END IF;

    -- The relationship/profile tables reference the PTL-01 subject composite key.
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid = 'public.ttl_ptl_subjects_v2'::regclass
          AND c.conname = 'uq_ttl_ptl_subject_workspace_id_v2'
          AND c.contype = 'u'
          AND pg_get_constraintdef(c.oid) = 'UNIQUE (workspace_id, subject_id)'
    ) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_SUBJECT_WORKSPACE_UNIQUE_KEY_MISMATCH';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspaces' AND column_name='id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='users' AND column_name='id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2' AND column_name='workspace_id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_subjects_v2' AND column_name='subject_id' AND data_type='uuid'
    ) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_PARENT_COLUMN_TYPE_MISMATCH';
    END IF;

    IF to_regprocedure('gen_random_uuid()') IS NULL
       OR NOT has_schema_privilege('ttl_app_runtime','public','USAGE')
       OR NOT has_schema_privilege(current_user,'public','CREATE') THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_UUID_OR_SCHEMA_PRIVILEGE_REQUIREMENT_FAILED';
    END IF;

    -- Confirm composite keys used by PTL-09 foreign keys.
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_publications_v2'::regclass
          AND c.conname='uq_ttl_ptl_publication_workspace_id_v2'
          AND c.contype='u'
          AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, publication_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_recipient_grants_v2'::regclass
          AND c.conname='uq_ttl_ptl08_grant_workspace_id_v2'
          AND c.contype='u'
          AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, grant_id)'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass
          AND c.conname='uq_ttl_ptl08_disclosure_workspace_id_v2'
          AND c.contype='u'
          AND pg_get_constraintdef(c.oid)='UNIQUE (workspace_id, snapshot_id)'
    ) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_REQUIRED_COMPOSITE_FOREIGN_KEY_TARGETS_MISSING';
    END IF;

    SELECT array_agg(c.relname::text ORDER BY c.relname)
      INTO v_unforced
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relname::text = ANY(v_existing_ptl01 || v_expected_ptl08)
      AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity);
    IF v_unforced IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_EXISTING_PTL_TABLES_NOT_FORCED_RLS: %', v_unforced;
    END IF;

    SELECT array_agg(e.policy_name ORDER BY e.policy_name)
      INTO v_missing_base_policies
    FROM unnest(v_expected_workspace_policies) AS e(policy_name)
    WHERE NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public'
          AND p.policyname=e.policy_name
          AND p.permissive='PERMISSIVE'
          AND 'ttl_app_runtime' = ANY(p.roles)
          AND COALESCE(p.qual,'') || ' ' || COALESCE(p.with_check,'') ILIKE '%ttl.workspace_id%'
    );
    IF v_missing_base_policies IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_EXISTING_PTL01_WORKSPACE_POLICIES_INVALID: %', v_missing_base_policies;
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_policies
        WHERE schemaname='public'
          AND policyname IN (
              'ttl_ptl_relationships_workspace_scope_v2',
              'ttl_ptl_profile_configurations_workspace_scope_v2'
          )
    ) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_ORPHANED_MISSING_TABLE_POLICIES_EXIST';
    END IF;

    IF to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_PTL08_RECIPIENT_RESOLVER_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_PTL08_IMMUTABILITY_TRIGGER_FUNCTION_MISSING';
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_ACCESS_LEDGER_ALREADY_EXISTS: do not reapply this migration';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policy
        WHERE polname IN (
            'ttl_ptl09_subject_insert_actor_v2', 'ttl_ptl09_subject_update_actor_v2',
            'ttl_ptl09_relationship_insert_actor_v2', 'ttl_ptl09_relationship_update_actor_v2',
            'ttl_ptl09_profile_config_insert_actor_v2', 'ttl_ptl09_profile_config_update_actor_v2',
            'ttl_ptl09_publication_insert_actor_v2', 'ttl_ptl09_publication_update_actor_v2',
            'ttl_ptl09_snapshot_insert_actor_v2'
        )
    ) THEN
        RAISE EXCEPTION 'PTL09_PREFLIGHT_ACTOR_POLICIES_ALREADY_EXIST: inspect existing state; do not reapply';
    END IF;
END;
$ptl09_preflight$;

SELECT
    current_database() AS database_name,
    current_user AS current_role,
    session_user AS session_role,
    'PTL09 PREFLIGHT PASS — confirm Neon branch ttl-244-isolated-acceptance; database ttl244_acceptance.' AS result;
