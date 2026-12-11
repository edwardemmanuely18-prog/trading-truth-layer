-- D08 recipient-scope preflight. READ ONLY. Run only on an isolated acceptance
-- database named ttl244_acceptance, as neondb_owner. No rows or constraints are changed.
DO $ptld08_preflight$
DECLARE
    v_missing text[];
    v_bad_rows bigint;
    v_fn oid;
    v_def text;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_WRONG_DATABASE: expected ttl244_acceptance, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_WRONG_ROLE';
    END IF;
    SELECT array_agg(t.table_name ORDER BY t.table_name) INTO v_missing
    FROM (VALUES
        ('ttl_ptl_publications_v2'),
        ('ttl_ptl_publication_disclosure_snapshots_v2'),
        ('ttl_ptl_recipient_grants_v2'),
        ('ttl_ptl_recipient_access_events_v2')
    ) AS t(table_name)
    WHERE to_regclass('public.' || t.table_name) IS NULL;
    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_REQUIRED_TABLES_MISSING: %', v_missing;
    END IF;
    SELECT array_agg(c.conname ORDER BY c.conname) INTO v_missing
    FROM (VALUES
        ('ttl_ptl_publication_disclosure_snapshots_v2','ck_ttl_ptl08_disclosure_audience_purpose_v2'),
        ('ttl_ptl_recipient_grants_v2','ck_ttl_ptl08_grant_audience_purpose_v2'),
        ('ttl_ptl_recipient_access_events_v2','ck_ttl_ptl09_access_audience_purpose_v2')
    ) AS e(table_name,constraint_name)
    LEFT JOIN pg_constraint c
      ON c.conrelid = to_regclass('public.' || e.table_name)
     AND c.conname = e.constraint_name
     AND c.contype = 'c'
    WHERE c.oid IS NULL;
    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_EXPECTED_CONSTRAINTS_MISSING: %', v_missing;
    END IF;
    -- Snapshot and grant constraints already use the approved named classes.
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE (c.conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass AND c.conname='ck_ttl_ptl08_disclosure_audience_purpose_v2')
           OR (c.conrelid='public.ttl_ptl_recipient_grants_v2'::regclass AND c.conname='ck_ttl_ptl08_grant_audience_purpose_v2')
        GROUP BY c.conrelid
        HAVING bool_or(pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%' OR pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%')
            OR NOT bool_and(pg_get_constraintdef(c.oid) ILIKE '%ALLOCATOR%'
                AND pg_get_constraintdef(c.oid) ILIKE '%REGULATOR%'
                AND pg_get_constraintdef(c.oid) ILIKE '%INDEPENDENT_AUDITOR%'
                AND pg_get_constraintdef(c.oid) ILIKE '%MANAGEMENT_REPRESENTATIVE%'
                AND pg_get_constraintdef(c.oid) ILIKE '%INTERNAL_USER%')
    ) THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_SNAPSHOT_OR_GRANT_CONSTRAINT_NOT_D08_RESTRICTED';
    END IF;
    -- The access-ledger constraint is the known SQL-005 exception and must
    -- still match that exact broad baseline before this forward-only repair.
    IF (
        SELECT count(*) FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
          AND c.conname='ck_ttl_ptl09_access_audience_purpose_v2'
          AND pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%'
          AND pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%'
    ) <> 1 THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_ACCESS_LEDGER_CONSTRAINT_NOT_EXPECTED_SQL005_BASELINE';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_ptl_publications_v2'::regclass
          AND conname='ck_ttl_ptl08_publication_audience_purpose_v2'
    ) THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_PUBLICATION_AUDIENCE_CONSTRAINT_ALREADY_PRESENT';
    END IF;
    SELECT count(*) INTO v_bad_rows FROM (
        SELECT audience_class FROM public.ttl_ptl_publications_v2
        WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL
        SELECT audience_class FROM public.ttl_ptl_publication_disclosure_snapshots_v2
        WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL
        SELECT audience_class FROM public.ttl_ptl_recipient_grants_v2
        WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL
        SELECT audience_class FROM public.ttl_ptl_recipient_access_events_v2
        WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
    ) q;
    IF v_bad_rows > 0 THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_UNSUPPORTED_AUDIENCE_ROWS_FOUND: %; no data will be deleted or rewritten', v_bad_rows;
    END IF;
    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_fn IS NOT NULL THEN
        SELECT pg_get_functiondef(v_fn) INTO v_def;
    END IF;
    IF v_fn IS NULL THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_RECIPIENT_RESOLVER_MISSING_OR_SIGNATURE_DRIFTED';
    END IF;
    IF v_def NOT ILIKE '%SECURITY DEFINER%'
       OR v_def NOT ILIKE '%search_path%pg_catalog, public%'
       OR v_def NOT ILIKE '%session_user <> ''ttl_app_runtime''%'
       OR v_def NOT ILIKE '%current_user <> ''neondb_owner''%'
       OR v_def NOT ILIKE '%p_token_sha256 !~ ''^[0-9a-f]{64}$''%'
       OR v_def NOT ILIKE '%g.expires_at > statement_timestamp()%'
       OR v_def NOT ILIKE '%p.lifecycle_state = ''PUBLISHED''%'
       OR v_def NOT ILIKE '%p.valid_from%'
       OR v_def NOT ILIKE '%p.valid_to%'
       OR v_def NOT ILIKE '%p.publication_version = g.publication_version%'
       OR v_def NOT ILIKE '%p.audience_class = g.audience_class%'
       OR v_def NOT ILIKE '%p.purpose_code = g.purpose_code%'
       OR v_def NOT ILIKE '%d.publication_version = g.publication_version%'
       OR v_def NOT ILIKE '%d.audience_class = g.audience_class%'
       OR v_def NOT ILIKE '%d.purpose_code = g.purpose_code%'
       OR v_def NOT ILIKE '%p.source_profile_version = s.version%'
       OR v_def NOT ILIKE '%s.profile_status = ''ACTIVE''%'
       OR v_def NOT ILIKE '%g.audience_class = ''PUBLIC'' OR%'
       OR v_def NOT ILIKE '%p_recipient_reference_sha256 IS NOT NULL%'
       OR v_def NOT ILIKE '%g.recipient_reference_sha256 = p_recipient_reference_sha256%'
       OR v_def NOT ILIKE '%event_type = ''REVOKED''%'
       OR v_def NOT ILIKE '%INSERT INTO public.ttl_ptl_recipient_access_events_v2%'
       OR v_def NOT ILIKE '%ttl.ptl08_definer_access%'
    THEN
        RAISE EXCEPTION 'EXPECTED_SQL005_RECIPIENT_RESOLVER_BASELINE_NOT_CONFIRMED';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime') THEN
        RAISE EXCEPTION 'PTLD08_PREFLIGHT_RUNTIME_ROLE_MISSING';
    END IF;
    RAISE NOTICE 'PTLD08 PREFLIGHT PASS — no unsupported audience records; expected constraints and resolver baseline present';
END;
$ptld08_preflight$;

SELECT current_database() AS database_name,
       current_user AS operator_role,
       'READ_ONLY_PREFLIGHT_PASS' AS result;
