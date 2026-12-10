-- PTL-09 postcheck (READ ONLY). Run only after 005 apply commits successfully.
-- Required Neon branch: ttl-244-isolated-acceptance; database: ttl244_acceptance.
DO $ptl09_postcheck$
DECLARE
    v_missing text[];
    v_unforced text[];
    v_function_def text;
    v_bad_actor_policies text[];
    v_runtime_insert boolean;
    v_runtime_update boolean;
    v_runtime_delete boolean;
    v_runtime_truncate boolean;
    v_runtime_select boolean;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_WRONG_ROLE: current_user=%, session_user=%', current_user, session_user;
    END IF;
    IF to_regclass('public.ttl_ptl_recipient_access_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_ACCESS_LEDGER_MISSING';
    END IF;
    SELECT array_agg(expected.table_name ORDER BY expected.table_name)
      INTO v_missing
    FROM (VALUES
        ('ttl_ptl_subjects_v2'),
        ('ttl_ptl_subject_relationships_v2'),
        ('ttl_ptl_profile_configurations_v2'),
        ('ttl_ptl_publications_v2'),
        ('ttl_ptl_publication_snapshots_v2'),
        ('ttl_ptl_publication_disclosure_snapshots_v2'),
        ('ttl_ptl_publication_approvals_v2'),
        ('ttl_ptl_publication_revision_links_v2'),
        ('ttl_ptl_recipient_grants_v2'),
        ('ttl_ptl_recipient_grant_events_v2'),
        ('ttl_ptl_publication_governance_events_v2'),
        ('ttl_ptl_recipient_access_events_v2')
    ) AS expected(table_name)
    WHERE to_regclass('public.' || expected.table_name) IS NULL;
    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_REQUIRED_PTL_TABLES_MISSING: %', v_missing;
    END IF;

    SELECT array_agg(expected.policy_name ORDER BY expected.policy_name)
      INTO v_missing
    FROM (VALUES
        ('ttl_ptl_subjects_workspace_scope_v2'),
        ('ttl_ptl_relationships_workspace_scope_v2'),
        ('ttl_ptl_profile_configurations_workspace_scope_v2'),
        ('ttl_ptl_publications_workspace_scope_v2'),
        ('ttl_ptl_snapshots_workspace_select_v2'),
        ('ttl_ptl_snapshots_workspace_insert_v2')
    ) AS expected(policy_name)
    WHERE NOT EXISTS (
        SELECT 1 FROM pg_policies p
        WHERE p.schemaname='public' AND p.policyname=expected.policy_name
          AND p.permissive='PERMISSIVE'
          AND 'ttl_app_runtime' = ANY(p.roles)
          AND COALESCE(p.qual,'') || ' ' || COALESCE(p.with_check,'') ILIKE '%ttl.workspace_id%'
    );
    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_PTL01_WORKSPACE_POLICIES_MISSING_OR_INVALID: %', v_missing;
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_subject_relationships_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_profile_configurations_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_subject_relationships_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_profile_configurations_v2','DELETE')
       OR NOT has_column_privilege('ttl_app_runtime','public.ttl_ptl_subject_relationships_v2','source_subject_id','INSERT')
       OR NOT has_column_privilege('ttl_app_runtime','public.ttl_ptl_subject_relationships_v2','ended_by_user_id','UPDATE')
       OR NOT has_column_privilege('ttl_app_runtime','public.ttl_ptl_profile_configurations_v2','included_sections_json','UPDATE') THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_RECONCILED_PTL01_RUNTIME_GRANTS_INVALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relname = 'ttl_ptl_recipient_access_events_v2'
          AND c.relrowsecurity AND c.relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_ACCESS_LEDGER_RLS_NOT_FORCED';
    END IF;

    SELECT array_agg(expected.name ORDER BY expected.name)
      INTO v_missing
    FROM (VALUES
        ('ttl_ptl09_access_runtime_select_v2'),
        ('ttl_ptl09_access_definer_insert_v2'),
        ('ttl_ptl09_subject_insert_actor_v2'),
        ('ttl_ptl09_subject_update_actor_v2'),
        ('ttl_ptl09_relationship_insert_actor_v2'),
        ('ttl_ptl09_relationship_update_actor_v2'),
        ('ttl_ptl09_profile_config_insert_actor_v2'),
        ('ttl_ptl09_profile_config_update_actor_v2'),
        ('ttl_ptl09_publication_insert_actor_v2'),
        ('ttl_ptl09_publication_update_actor_v2'),
        ('ttl_ptl09_snapshot_insert_actor_v2')
    ) AS expected(name)
    WHERE NOT EXISTS (SELECT 1 FROM pg_policies p WHERE p.schemaname='public' AND p.policyname=expected.name);
    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_POLICIES_MISSING: %', v_missing;
    END IF;

    SELECT array_agg(p.policyname ORDER BY p.policyname)
      INTO v_bad_actor_policies
    FROM pg_policies p
    WHERE p.schemaname='public'
      AND p.policyname LIKE 'ttl_ptl09_%_actor_v2'
      AND (p.permissive <> 'RESTRICTIVE' OR
           COALESCE(p.qual, '') || ' ' || COALESCE(p.with_check, '') NOT ILIKE '%ttl.user_id%');
    IF v_bad_actor_policies IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_ACTOR_POLICIES_INVALID: %', v_bad_actor_policies;
    END IF;

    SELECT
        has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','SELECT'),
        has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT'),
        has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','UPDATE'),
        has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','DELETE'),
        has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','TRUNCATE')
    INTO v_runtime_select, v_runtime_insert, v_runtime_update, v_runtime_delete, v_runtime_truncate;
    IF NOT v_runtime_select OR v_runtime_insert OR v_runtime_update OR v_runtime_delete OR v_runtime_truncate THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_RUNTIME_PRIVILEGES_INVALID: select=%, insert=%, update=%, delete=%, truncate=%',
            v_runtime_select, v_runtime_insert, v_runtime_update, v_runtime_delete, v_runtime_truncate;
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='ttl_ptl_recipient_access_events_v2'
          AND t.tgname='trg_ttl_ptl09_access_events_immutable_v2' AND NOT t.tgisinternal
    ) THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_ACCESS_IMMUTABILITY_TRIGGER_MISSING';
    END IF;

    SELECT pg_get_functiondef(to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)'))
      INTO v_function_def;
    IF v_function_def NOT ILIKE '%ttl_ptl_recipient_access_events_v2%' OR
       v_function_def NOT ILIKE '%session_user%' OR
       v_function_def NOT ILIKE '%ttl_app_runtime%' OR
       v_function_def NOT ILIKE '%recipient_reference_sha256%' THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_RECIPIENT_RESOLVER_NOT_EXTENDED';
    END IF;

    SELECT array_agg(c.relname::text ORDER BY c.relname)
      INTO v_unforced
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND c.relname IN (
        'ttl_ptl_subjects_v2','ttl_ptl_subject_relationships_v2',
        'ttl_ptl_profile_configurations_v2','ttl_ptl_publications_v2',
        'ttl_ptl_publication_snapshots_v2','ttl_ptl_publication_disclosure_snapshots_v2',
        'ttl_ptl_publication_approvals_v2','ttl_ptl_publication_revision_links_v2',
        'ttl_ptl_recipient_grants_v2','ttl_ptl_recipient_grant_events_v2',
        'ttl_ptl_publication_governance_events_v2','ttl_ptl_recipient_access_events_v2'
      ) AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity);
    IF v_unforced IS NOT NULL THEN
        RAISE EXCEPTION 'PTL09_POSTCHECK_PTL_TABLES_NOT_FORCED_RLS: %', v_unforced;
    END IF;
END;
$ptl09_postcheck$;

SELECT
    'PTL09 POSTCHECK PASS' AS result,
    (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND policyname LIKE 'ttl_ptl09_%') AS ptl09_policy_count,
    (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='public' AND c.relname='ttl_ptl_recipient_access_events_v2'
        AND t.tgname='trg_ttl_ptl09_access_events_immutable_v2' AND NOT t.tgisinternal) AS immutable_trigger_count;
