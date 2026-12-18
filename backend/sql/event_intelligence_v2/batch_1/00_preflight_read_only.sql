-- TTL Event Intelligence V2 / Batch 1 preflight
-- READ ONLY. Run only against the approved non-production Neon acceptance branch.
-- This script never creates, alters, grants, or writes database objects or rows.

BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

SELECT
    current_database() AS database_name,
    current_user AS ddl_role,
    session_user AS session_role,
    current_setting('server_version') AS server_version,
    current_setting('transaction_read_only') AS transaction_read_only,
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner') AS ddl_role_exists,
    EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') AS runtime_role_exists,
    to_regclass('public.workspaces') IS NOT NULL AS workspaces_exists,
    to_regclass('public.workspace_memberships') IS NOT NULL AS memberships_exists;

DO $preflight$
DECLARE
    v_runtime oid;
    v_existing text[];
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DDL_ROLE';
    END IF;
    IF to_regclass('public.workspaces') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_BASE_SCHEMA_MISSING';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspace_memberships'
          AND column_name='workspace_id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspace_memberships'
          AND column_name='user_id' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='workspace_memberships'
          AND column_name='membership_status'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_MEMBERSHIP_SCHEMA_INCOMPATIBLE';
    END IF;

    SELECT oid INTO v_runtime FROM pg_roles
    WHERE rolname='ttl_app_runtime'
      AND rolcanlogin
      AND NOT rolsuper
      AND NOT rolbypassrls
      AND NOT rolcreatedb
      AND NOT rolcreaterole
      AND NOT rolinherit;
    IF v_runtime IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_RUNTIME_ROLE_STATE_INVALID';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime','public.workspace_memberships','SELECT') THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_MEMBERSHIP_SELECT_MISSING';
    END IF;

    SELECT array_agg(name ORDER BY name) INTO v_existing
    FROM (VALUES
        ('ttl_canonical_events_v2'),
        ('ttl_event_source_observations_v2'),
        ('ttl_event_relationships_v2'),
        ('ttl_event_identity_adjudications_v2')
    ) AS expected(name)
    WHERE to_regclass('public.' || name) IS NOT NULL;

    IF coalesce(cardinality(v_existing), 0) > 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_EVENT_INTELLIGENCE_OBJECTS_ALREADY_EXIST',
            DETAIL=array_to_string(v_existing, ', ');
    END IF;

    IF to_regprocedure('public.ttl_event_intelligence_reject_mutation_v2()') IS NOT NULL
       OR to_regprocedure('public.ttl_event_intelligence_validate_revision_v2()') IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_TRIGGER_FUNCTION_ALREADY_EXISTS';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM (VALUES
            ('ix_ttl_canonical_events_workspace_occurred'),
            ('ix_ttl_canonical_events_workspace_type'),
            ('ix_ttl_canonical_events_workspace_identity_state'),
            ('uq_ttl_canonical_events_workspace_fingerprint'),
            ('uq_ttl_canonical_events_workspace_source_native'),
            ('ix_ttl_event_source_observations_event'),
            ('ix_ttl_event_source_observations_source'),
            ('ix_ttl_event_source_observations_identity'),
            ('uq_ttl_event_source_observations_fingerprint'),
            ('uq_ttl_event_source_observations_source_key'),
            ('ix_ttl_event_relationships_event'),
            ('ix_ttl_event_relationships_target'),
            ('ix_ttl_event_relationships_related_event'),
            ('uq_ttl_event_relationships_one_successor'),
            ('uq_ttl_event_relationships_one_root'),
            ('ix_ttl_event_adjudications_left'),
            ('ix_ttl_event_adjudications_right'),
            ('ix_ttl_event_adjudications_canonical'),
            ('uq_ttl_event_adjudications_one_successor'),
            ('uq_ttl_event_adjudications_one_root_pair')
        ) AS expected(name)
        WHERE to_regclass('public.' || expected.name) IS NOT NULL
    )THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_UNIQUE_INDEX_ALREADY_EXISTS';
    END IF;
END;
$preflight$;

ROLLBACK;
