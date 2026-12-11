-- TTL PTL Publication Transition Function 1.0.0
-- READ-ONLY PREFLIGHT. Run only on Neon branch:
-- ttl-02b04a-notifications-acceptance, database neondb.
-- Expected API target endpoint from the approved Database Target Router:
-- ep-misty-base-al1g71ux.c-3.eu-central-1.aws.neon.tech
-- The branch name is verified visually in Neon Console; PostgreSQL does not expose
-- a portable Neon branch-name SQL variable to this script.

DO $ptl_transition_preflight$
DECLARE
    v_role_super boolean;
    v_role_bypass boolean;
    v_owner text;
    v_rls boolean;
    v_force_rls boolean;
    v_function_count integer;
    v_missing_event_columns text[];
    v_table text;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_WRONG_DATABASE: %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_WRONG_OPERATOR_OR_SESSION_ROLE';
    END IF;
    IF NOT pg_catalog.has_schema_privilege(current_user, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_PUBLIC_SCHEMA_CREATE_REQUIRED';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_ROLE_MISSING';
    END IF;
    SELECT rolsuper, rolbypassrls
      INTO v_role_super, v_role_bypass
      FROM pg_catalog.pg_roles
     WHERE rolname = 'ttl_app_runtime';
    IF v_role_super OR v_role_bypass THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_ROLE_MUST_NOT_BYPASS_RLS';
    END IF;

    FOREACH v_table IN ARRAY ARRAY[
        'ttl_ptl_publications_v2',
        'ttl_ptl_subjects_v2',
        'ttl_ptl_publication_snapshots_v2',
        'ttl_ptl_publication_disclosure_snapshots_v2',
        'ttl_ptl_publication_approvals_v2',
        'ttl_ptl_publication_governance_events_v2'
    ] LOOP
        IF pg_catalog.to_regclass('public.' || v_table) IS NULL THEN
            RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_REQUIRED_TABLE_MISSING: %', v_table;
        END IF;
        SELECT pg_catalog.pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
          INTO v_owner, v_rls, v_force_rls
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_table;
        IF v_owner <> 'neondb_owner' OR NOT v_rls OR NOT v_force_rls THEN
            RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_TABLE_OWNER_OR_FORCED_RLS_MISMATCH: %', v_table;
        END IF;
    END LOOP;

    SELECT count(*) INTO v_function_count
      FROM pg_catalog.pg_proc p
      JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public'
       AND p.proname = 'ttl_ptl_apply_publication_transition_v2';
    IF v_function_count <> 0 THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_FUNCTION_NAME_ALREADY_EXISTS: inspect before proceeding';
    END IF;

    IF pg_catalog.has_table_privilege(
        'ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_HAS_TABLE_LEVEL_PUBLICATION_UPDATE';
    END IF;
    IF pg_catalog.has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'lifecycle_state', 'UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'audience_class', 'UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'purpose_code', 'UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'valid_from', 'UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'valid_to', 'UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'published_at', 'UPDATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_HAS_DIRECT_LIFECYCLE_COLUMN_UPDATE';
    END IF;

    IF NOT pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publications_v2', 'SELECT')
       OR NOT pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_subjects_v2', 'SELECT')
       OR NOT pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_disclosure_snapshots_v2', 'SELECT')
       OR NOT pg_catalog.has_table_privilege('ttl_app_runtime', 'public.ttl_ptl_publication_approvals_v2', 'SELECT') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_READ_GRANT_MISSING';
    END IF;

    SELECT pg_catalog.array_agg(required.column_name ORDER BY required.column_name)
      INTO v_missing_event_columns
      FROM (VALUES
        ('event_id'), ('workspace_id'), ('publication_id'), ('event_sequence'),
        ('event_type'), ('actor_user_id'), ('disclosure_snapshot_id'),
        ('recipient_grant_id'), ('event_payload'), ('previous_event_sha256'),
        ('event_sha256'), ('created_at')
      ) AS required(column_name)
     WHERE NOT pg_catalog.has_column_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_publication_governance_events_v2',
        required.column_name,
        'INSERT'
     );
    IF v_missing_event_columns IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_GOVERNANCE_EVENT_INSERT_COLUMNS_MISSING: %', v_missing_event_columns;
    END IF;
    IF pg_catalog.has_table_privilege(
        'ttl_app_runtime', 'public.ttl_ptl_publication_governance_events_v2', 'INSERT'
    ) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_HAS_UNEXPECTED_EVENT_TABLE_INSERT';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_policies
         WHERE schemaname='public'
           AND tablename='ttl_ptl_publication_governance_events_v2'
           AND policyname='ttl_ptl08_event_workspace_scope_v2'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_policies
         WHERE schemaname='public'
           AND tablename='ttl_ptl_publication_governance_events_v2'
           AND policyname='ttl_ptl08_event_actor_insert_v2'
    ) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_GOVERNANCE_EVENT_RLS_POLICIES_MISSING';
    END IF;

    RAISE NOTICE 'PTL_PUBLICATION_TRANSITION_PREFLIGHT_PASS_READ_ONLY';
END
$ptl_transition_preflight$;

SELECT
    current_database() AS database_name,
    current_user AS operator_role,
    session_user AS session_role,
    pg_catalog.to_regclass('public.ttl_ptl_publications_v2') IS NOT NULL AS publications_present,
    pg_catalog.to_regclass('public.ttl_ptl_publication_disclosure_snapshots_v2') IS NOT NULL AS disclosures_present,
    pg_catalog.to_regclass('public.ttl_ptl_publication_approvals_v2') IS NOT NULL AS approvals_present,
    pg_catalog.to_regclass('public.ttl_ptl_publication_governance_events_v2') IS NOT NULL AS governance_events_present,
    pg_catalog.to_regprocedure('public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)') IS NULL AS target_function_absent,
    pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE') AS runtime_direct_lifecycle_update,
    pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publication_governance_events_v2','created_at','INSERT') AS runtime_event_created_at_insert;
