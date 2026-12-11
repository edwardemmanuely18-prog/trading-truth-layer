-- PTL D08 postcheck. READ ONLY. Run only after the guarded apply commits.
DO $ptld08_postcheck$
DECLARE v_bad_rows bigint; v_def text; v_fn oid;
BEGIN
    IF current_database() <> 'ttl244_acceptance' THEN
        RAISE EXCEPTION 'PTLD08_POSTCHECK_WRONG_DATABASE';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'PTLD08_POSTCHECK_WRONG_ROLE';
    END IF;
    SELECT count(*) INTO v_bad_rows FROM (
        SELECT audience_class FROM public.ttl_ptl_publications_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL SELECT audience_class FROM public.ttl_ptl_publication_disclosure_snapshots_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL SELECT audience_class FROM public.ttl_ptl_recipient_grants_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
        UNION ALL SELECT audience_class FROM public.ttl_ptl_recipient_access_events_v2 WHERE audience_class IN ('PUBLIC','AUTHORIZED_EXTERNAL')
    ) q;
    IF v_bad_rows > 0 THEN RAISE EXCEPTION 'PTLD08_POSTCHECK_FORBIDDEN_AUDIENCE_ROWS: %', v_bad_rows; END IF;
    IF (SELECT count(*) FROM pg_constraint c WHERE c.convalidated AND (
        (c.conrelid='public.ttl_ptl_publications_v2'::regclass AND c.conname='ck_ttl_ptl08_publication_audience_purpose_v2') OR
        (c.conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass AND c.conname='ck_ttl_ptl08_disclosure_audience_purpose_v2') OR
        (c.conrelid='public.ttl_ptl_recipient_grants_v2'::regclass AND c.conname='ck_ttl_ptl08_grant_audience_purpose_v2') OR
        (c.conrelid='public.ttl_ptl_recipient_access_events_v2'::regclass AND c.conname='ck_ttl_ptl09_access_audience_purpose_v2'))) <> 4 THEN
        RAISE EXCEPTION 'PTLD08_POSTCHECK_AUDIENCE_CONSTRAINTS_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE (
            (c.conrelid='public.ttl_ptl_publications_v2'::regclass AND c.conname='ck_ttl_ptl08_publication_audience_purpose_v2') OR
            (c.conrelid='public.ttl_ptl_publication_disclosure_snapshots_v2'::regclass AND c.conname='ck_ttl_ptl08_disclosure_audience_purpose_v2') OR
            (c.conrelid='public.ttl_ptl_recipient_grants_v2'::regclass AND c.conname='ck_ttl_ptl08_grant_audience_purpose_v2') OR
            (c.conrelid='public.ttl_ptl_recipient_access_events_v2'::regclass AND c.conname='ck_ttl_ptl09_access_audience_purpose_v2')
        ) AND (
            pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%'
            OR pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%'
            OR pg_get_constraintdef(c.oid) NOT ILIKE '%ALLOCATOR%'
            OR pg_get_constraintdef(c.oid) NOT ILIKE '%REGULATOR%'
            OR pg_get_constraintdef(c.oid) NOT ILIKE '%INDEPENDENT_AUDITOR%'
            OR pg_get_constraintdef(c.oid) NOT ILIKE '%MANAGEMENT_REPRESENTATIVE%'
            OR pg_get_constraintdef(c.oid) NOT ILIKE '%INTERNAL_USER%'
        )
    ) THEN
        RAISE EXCEPTION 'PTLD08_POSTCHECK_CONSTRAINT_SCOPE_INVALID';
    END IF;
    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_fn IS NOT NULL THEN
        SELECT pg_get_functiondef(v_fn) INTO v_def;
    END IF;
    IF v_fn IS NULL OR v_def NOT ILIKE '%SECURITY DEFINER%'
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
       OR v_def NOT ILIKE '%p.source_profile_version = s.version%'
       OR v_def NOT ILIKE '%s.profile_status = ''ACTIVE''%'
       OR v_def ILIKE '%g.audience_class = ''PUBLIC'' OR%'
       OR v_def NOT ILIKE '%p_recipient_reference_sha256 IS NOT NULL%'
       OR v_def NOT ILIKE '%g.recipient_reference_sha256 = p_recipient_reference_sha256%'
       OR v_def NOT ILIKE '%event_type = ''REVOKED''%'
       OR v_def NOT ILIKE '%INSERT INTO public.ttl_ptl_recipient_access_events_v2%'
       OR v_def NOT ILIKE '%ttl.ptl08_definer_access%' THEN
        RAISE EXCEPTION 'PTLD08_POSTCHECK_RECIPIENT_RESOLVER_INVALID';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime',v_fn,'EXECUTE') THEN
        RAISE EXCEPTION 'PTLD08_POSTCHECK_RUNTIME_EXECUTE_MISSING';
    END IF;
    RAISE NOTICE 'PTLD08 POSTCHECK PASS — named recipient classes only; recipient reference match required';
END;
$ptld08_postcheck$;

SELECT current_database() AS database_name,
       current_user AS operator_role,
       'PTLD08_POSTCHECK_PASS' AS result;
