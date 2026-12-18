-- TTL Event Intelligence V2 / Batch 1 postcheck
-- READ ONLY. Verifies the additive event schema, RLS, append-only triggers and least-privilege grants.

BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '20s';

DO $postcheck$
DECLARE
    v_tables integer;
    v_rls integer;
    v_policies integer;
    v_triggers integer;
    v_revision_triggers integer;
    v_revision_indexes integer;
    v_identity_indexes integer;
    v_revision_columns integer;
    v_runtime_select integer;
    v_runtime_insert integer;
    v_runtime_update integer;
    v_runtime_delete integer;
    v_public_table_acl integer;
    v_public_function_execute integer;
    v_runtime_revision_function_execute boolean;
    v_runtime_mutation_function_execute boolean;
    v_rows bigint;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_EVENT_INTELLIGENCE_WRONG_DDL_ROLE';
    END IF;

    SELECT count(*) INTO v_tables
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind='r'
      AND c.relname IN (
        'ttl_canonical_events_v2',
        'ttl_event_source_observations_v2',
        'ttl_event_relationships_v2',
        'ttl_event_identity_adjudications_v2'
      );

    SELECT count(*) INTO v_rls
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relrowsecurity
      AND c.relname IN (
        'ttl_canonical_events_v2',
        'ttl_event_source_observations_v2',
        'ttl_event_relationships_v2',
        'ttl_event_identity_adjudications_v2'
      );

    SELECT count(*) INTO v_policies
    FROM pg_policies
    WHERE schemaname='public'
      AND policyname IN (
        'ttl_canonical_events_workspace_scope_v2',
        'ttl_event_source_observations_workspace_scope_v2',
        'ttl_event_relationships_workspace_scope_v2',
        'ttl_event_identity_adjudications_workspace_scope_v2'
      );

    SELECT count(*) INTO v_triggers
    FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND NOT t.tgisinternal
      AND t.tgname IN (
        'trg_ttl_canonical_events_immutable_v2',
        'trg_ttl_event_source_observations_immutable_v2',
        'trg_ttl_event_relationships_immutable_v2',
        'trg_ttl_event_identity_adjudications_immutable_v2'
      );

    SELECT count(*) INTO v_revision_triggers
    FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND NOT t.tgisinternal
      AND t.tgname IN (
        'trg_ttl_event_relationships_validate_revision_v2',
        'trg_ttl_event_adjudications_validate_revision_v2'
      );

    SELECT count(*) INTO v_revision_indexes
    FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind='i'
      AND c.relname IN (
        'uq_ttl_event_relationships_one_successor',
        'uq_ttl_event_relationships_one_root',
        'uq_ttl_event_adjudications_one_successor',
        'uq_ttl_event_adjudications_one_root_pair'
      );

    SELECT count(*) INTO v_identity_indexes
    FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public' AND c.relkind='i'
      AND c.relname IN (
        'uq_ttl_canonical_events_workspace_fingerprint',
        'uq_ttl_canonical_events_workspace_source_native',
        'uq_ttl_event_source_observations_fingerprint',
        'uq_ttl_event_source_observations_source_key'
      );

    SELECT count(*) INTO v_revision_columns
    FROM information_schema.columns
    WHERE table_schema='public'
      AND (
        (table_name='ttl_event_relationships_v2' AND column_name='supersedes_relationship_id')
        OR
        (table_name='ttl_event_identity_adjudications_v2' AND column_name='supersedes_adjudication_id')
      );

    SELECT has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_event_intelligence_validate_revision_v2()',
        'EXECUTE'
    ) INTO v_runtime_revision_function_execute;

    SELECT has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_event_intelligence_reject_mutation_v2()',
        'EXECUTE'
    ) INTO v_runtime_mutation_function_execute;

    SELECT count(*) FILTER (WHERE has_table_privilege('ttl_app_runtime', c.oid, 'SELECT')),
           count(*) FILTER (WHERE has_table_privilege('ttl_app_runtime', c.oid, 'INSERT')),
           count(*) FILTER (WHERE has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE')),
           count(*) FILTER (WHERE has_table_privilege('ttl_app_runtime', c.oid, 'DELETE'))
      INTO v_runtime_select, v_runtime_insert, v_runtime_update, v_runtime_delete
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND c.relname IN (
        'ttl_canonical_events_v2',
        'ttl_event_source_observations_v2',
        'ttl_event_relationships_v2',
        'ttl_event_identity_adjudications_v2'
      );

    SELECT count(*) INTO v_public_table_acl
    FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) acl
    WHERE n.nspname='public'
      AND c.relname IN (
        'ttl_canonical_events_v2',
        'ttl_event_source_observations_v2',
        'ttl_event_relationships_v2',
        'ttl_event_identity_adjudications_v2'
      )
      AND acl.grantee=0
      AND acl.privilege_type IN ('SELECT','INSERT','UPDATE','DELETE','TRUNCATE','REFERENCES','TRIGGER');

    SELECT count(*) INTO v_public_function_execute
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
    WHERE n.nspname='public'
      AND p.proname IN (
        'ttl_event_intelligence_reject_mutation_v2',
        'ttl_event_intelligence_validate_revision_v2'
      )
      AND acl.grantee=0
      AND acl.privilege_type='EXECUTE';

    SELECT
        (SELECT count(*) FROM public.ttl_canonical_events_v2)
      + (SELECT count(*) FROM public.ttl_event_source_observations_v2)
      + (SELECT count(*) FROM public.ttl_event_relationships_v2)
      + (SELECT count(*) FROM public.ttl_event_identity_adjudications_v2)
      INTO v_rows;

    IF v_tables <> 4 OR v_rls <> 4 OR v_policies <> 4 OR v_triggers <> 4
       OR v_revision_triggers <> 2 OR v_revision_indexes <> 4 OR v_identity_indexes <> 4
       OR v_revision_columns <> 2
       OR v_runtime_select <> 4 OR v_runtime_insert <> 4
       OR v_runtime_update <> 0 OR v_runtime_delete <> 0
       OR v_public_table_acl <> 0 OR v_public_function_execute <> 0
       OR v_runtime_revision_function_execute OR v_runtime_mutation_function_execute THEN
        RAISE EXCEPTION USING ERRCODE='P0001',
            MESSAGE='TTL_EVENT_INTELLIGENCE_POSTCHECK_FAILED',
            DETAIL=format('tables=%s rls=%s policies=%s immutable_triggers=%s revision_triggers=%s revision_indexes=%s identity_indexes=%s revision_columns=%s select=%s insert=%s update=%s delete=%s public_table_acl=%s public_function_execute=%s runtime_revision_function_execute=%s runtime_mutation_function_execute=%s',
                v_tables,v_rls,v_policies,v_triggers,v_revision_triggers,v_revision_indexes,v_identity_indexes,v_revision_columns,
                v_runtime_select,v_runtime_insert,v_runtime_update,v_runtime_delete,v_public_table_acl,
                v_public_function_execute,v_runtime_revision_function_execute,v_runtime_mutation_function_execute);
    END IF;

    RAISE NOTICE 'TTL_EVENT_INTELLIGENCE_POSTCHECK=PASS';
    RAISE NOTICE 'TABLES=%', v_tables;
    RAISE NOTICE 'RLS_TABLES=%', v_rls;
    RAISE NOTICE 'WORKSPACE_POLICIES=%', v_policies;
    RAISE NOTICE 'APPEND_ONLY_TRIGGERS=%', v_triggers;
    RAISE NOTICE 'REVISION_TRIGGERS=%', v_revision_triggers;
    RAISE NOTICE 'REVISION_INDEXES=%', v_revision_indexes;
    RAISE NOTICE 'IDENTITY_INDEXES=%', v_identity_indexes;
    RAISE NOTICE 'REVISION_COLUMNS=%', v_revision_columns;
    RAISE NOTICE 'INITIAL_EVENT_ROWS=%', v_rows;
END;
$postcheck$;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
    'ttl_canonical_events_v2',
    'ttl_event_source_observations_v2',
    'ttl_event_relationships_v2',
    'ttl_event_identity_adjudications_v2'
  )
ORDER BY c.relname;

SELECT
    'ttl_canonical_events_v2' AS table_name,
    count(*) AS persisted_rows
FROM public.ttl_canonical_events_v2
UNION ALL
SELECT 'ttl_event_source_observations_v2', count(*) FROM public.ttl_event_source_observations_v2
UNION ALL
SELECT 'ttl_event_relationships_v2', count(*) FROM public.ttl_event_relationships_v2
UNION ALL
SELECT 'ttl_event_identity_adjudications_v2', count(*) FROM public.ttl_event_identity_adjudications_v2;

ROLLBACK;
