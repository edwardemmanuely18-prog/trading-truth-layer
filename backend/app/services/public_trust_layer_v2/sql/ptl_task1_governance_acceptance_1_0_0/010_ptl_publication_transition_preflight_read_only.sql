BEGIN READ ONLY;

-- PTL publication lifecycle transition preflight. READ ONLY.
DO $ptl_transition_preflight$
DECLARE v_missing text[]; v_definer_bypass boolean;
BEGIN
    IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_WRONG_DATABASE'; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_WRONG_ROLE'; END IF;
    SELECT rolbypassrls INTO v_definer_bypass FROM pg_roles WHERE rolname='neondb_owner';
    IF NOT FOUND OR v_definer_bypass IS NOT TRUE THEN RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_OWNER_BYPASSRLS_REQUIRED'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_ROLE_SECURITY_INVALID';
    END IF;
    SELECT array_agg(x.table_name ORDER BY x.table_name) INTO v_missing
    FROM (VALUES ('ttl_ptl_publications_v2'),('ttl_ptl_subjects_v2'),('ttl_ptl_publication_snapshots_v2'),
       ('ttl_ptl_publication_disclosure_snapshots_v2'),('ttl_ptl_publication_approvals_v2'),
       ('ttl_ptl_publication_revision_links_v2'),('ttl_ptl_publication_governance_events_v2')) x(table_name)
    WHERE to_regclass('public.'||x.table_name) IS NULL;
    IF v_missing IS NOT NULL THEN RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_TABLES_MISSING: %',v_missing; END IF;
    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL
       OR to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)') IS NULL THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_D08_OR_IMMUTABILITY_PREREQUISITE_MISSING';
    END IF;
    IF to_regprocedure('public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)') IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_FUNCTION_ALREADY_EXISTS_RECONCILE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publications_v2'::regclass
       AND conname='ck_ttl_ptl08_publication_audience_purpose_v2' AND convalidated) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_D08_PUBLICATION_CONSTRAINT_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_ptl_publications_v2'
       AND policyname='ttl_ptl_publications_workspace_scope_v2'
       AND qual ILIKE '%ttl.workspace_id%' AND with_check ILIKE '%ttl.workspace_id%') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_PUBLICATION_WORKSPACE_RLS_MISSING';
    END IF;
    IF NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','SELECT')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','audience_class','UPDATE')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','published_at','UPDATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_PREFLIGHT_RUNTIME_DIRECT_LIFECYCLE_PRIVILEGE_INVALID';
    END IF;
END;
$ptl_transition_preflight$;
SELECT current_database() AS database_name, current_setting('neon.branch_id',true) AS branch_id,
       current_user AS operator_role, 'PTL_PUBLICATION_TRANSITION_PREFLIGHT_PASS_READ_ONLY' AS result;

COMMIT;
