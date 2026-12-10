BEGIN READ ONLY;

-- PTL D08 acceptance preflight. READ ONLY. No rows or objects are changed.
-- Exact target: branch br-round-dust-al1pfdjf; project delicate-cake-62865462; database neondb.
DO $ptl_d08_acceptance_preflight$
DECLARE v_missing text[]; v_bad_rows bigint; v_fn oid; v_def text;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_WRONG_DATABASE';
    END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_WRONG_ROLE';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolsuper IS FALSE AND rolbypassrls IS FALSE) THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_RUNTIME_ROLE_SECURITY_INVALID';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND rolbypassrls IS TRUE) THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_OWNER_BYPASSRLS_EXPECTATION_INVALID';
    END IF;
    SELECT array_agg(x.table_name ORDER BY x.table_name) INTO v_missing
    FROM (VALUES
      ('ttl_ptl_publications_v2'),
      ('ttl_ptl_subjects_v2'),
      ('ttl_ptl_publication_disclosure_snapshots_v2'),
      ('ttl_ptl_publication_approvals_v2'),
      ('ttl_ptl_publication_revision_links_v2'),
      ('ttl_ptl_recipient_grants_v2'),
      ('ttl_ptl_recipient_grant_events_v2'),
      ('ttl_ptl_publication_governance_events_v2'),
      ('ttl_ptl_recipient_access_events_v2')
    ) x(table_name)
    WHERE to_regclass('public.' || x.table_name) IS NULL;
    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_REQUIRED_TABLES_MISSING: %', v_missing;
    END IF;
    IF to_regprocedure('public.ttl_ptl08_reject_mutation_v2()') IS NULL THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_IMMUTABILITY_GUARD_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass
        AND conname='ck_ttl_ptl08_disclosure_audience_purpose_v2' AND contype='c')
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_recipient_grants_v2'::regclass
        AND conname='ck_ttl_ptl08_grant_audience_purpose_v2' AND contype='c')
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
        AND conname='ck_ttl_ptl09_access_audience_purpose_v2' AND contype='c') THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_D08_GOVERNANCE_CONSTRAINTS_MISSING';
    END IF;
    IF EXISTS (
      SELECT 1 FROM pg_constraint c
      WHERE c.conrelid IN ('public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass,
                           'public.ttl_ptl_recipient_grants_v2'::regclass,
                           'public.ttl_ptl_recipient_access_events_v2'::regclass)
        AND c.conname IN ('ck_ttl_ptl08_disclosure_audience_purpose_v2',
                          'ck_ttl_ptl08_grant_audience_purpose_v2',
                          'ck_ttl_ptl09_access_audience_purpose_v2')
        AND (pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%' OR pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%')
    ) THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_EXISTING_GOVERNANCE_CONSTRAINT_IS_NOT_RESTRICTIVE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_publications_v2'::regclass
               AND conname='ck_ttl_ptl08_publication_audience_purpose_v2') THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_PUBLICATION_CONSTRAINT_ALREADY_EXISTS_RECONCILE';
    END IF;
    SELECT count(*) INTO v_bad_rows FROM public.ttl_ptl_publications_v2
      WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
         OR (audience_class IS NULL) <> (purpose_code IS NULL);
    IF v_bad_rows <> 0 THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_UNSUPPORTED_EXISTING_PUBLICATION_AUDIENCE_ROWS: %', v_bad_rows;
    END IF;
    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_fn IS NOT NULL THEN
        RAISE EXCEPTION 'PTL_D08_PREFLIGHT_RECIPIENT_RESOLVER_ALREADY_EXISTS_REVIEW_BEFORE_APPLY';
    END IF;
    RAISE NOTICE 'PTL_D08_ACCEPTANCE_PREFLIGHT_PASS';
END;
$ptl_d08_acceptance_preflight$;
SELECT current_database() AS database_name, current_setting('neon.branch_id',true) AS branch_id,
       current_user AS operator_role, 'PTL_D08_ACCEPTANCE_PREFLIGHT_PASS_READ_ONLY' AS result;

COMMIT;
