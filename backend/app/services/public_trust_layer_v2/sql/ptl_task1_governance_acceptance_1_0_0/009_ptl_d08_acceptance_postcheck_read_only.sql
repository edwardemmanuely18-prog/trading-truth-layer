BEGIN READ ONLY;

-- PTL D08 acceptance postcheck. READ ONLY.
DO $ptl_d08_acceptance_postcheck$
DECLARE v_fn oid; v_def text; v_owner text; v_bad integer;
BEGIN
    IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'PTL_D08_POSTCHECK_WRONG_DATABASE'; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN RAISE EXCEPTION 'PTL_D08_POSTCHECK_WRONG_ROLE'; END IF;
    IF (SELECT count(*) FROM pg_constraint c WHERE c.conrelid='public.ttl_ptl_publications_v2'::regclass
        AND c.conname='ck_ttl_ptl08_publication_audience_purpose_v2' AND c.convalidated) <> 1 THEN
        RAISE EXCEPTION 'PTL_D08_POSTCHECK_PUBLICATION_AUDIENCE_CONSTRAINT_INVALID';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_publications_v2'::regclass
          AND c.conname='ck_ttl_ptl08_publication_audience_purpose_v2'
          AND (pg_get_constraintdef(c.oid) ILIKE '%PUBLIC%' OR pg_get_constraintdef(c.oid) ILIKE '%AUTHORIZED_EXTERNAL%')) THEN
        RAISE EXCEPTION 'PTL_D08_POSTCHECK_UNSUPPORTED_AUDIENCE_STILL_ALLOWED';
    END IF;
    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_fn IS NOT NULL THEN
        SELECT pg_get_userbyid(p.proowner), pg_get_functiondef(p.oid)
          INTO v_owner, v_def
          FROM pg_proc p WHERE p.oid=v_fn;
    END IF;
    IF v_fn IS NULL OR v_owner <> 'neondb_owner' OR NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_fn) THEN
        RAISE EXCEPTION 'PTL_D08_POSTCHECK_RESOLVER_OWNER_OR_SECURITY_DEFINER_INVALID';
    END IF;
    IF v_def NOT ILIKE '%session_user <> ''ttl_app_runtime''%'
       OR v_def NOT ILIKE '%current_user <> ''neondb_owner''%'
       OR v_def NOT ILIKE '%g.expires_at > statement_timestamp()%'
       OR v_def NOT ILIKE '%p.lifecycle_state=''PUBLISHED''%'
       OR v_def NOT ILIKE '%p.valid_from%'
       OR v_def NOT ILIKE '%p.valid_to%'
       OR v_def NOT ILIKE '%p.source_profile_version=s.version%'
       OR v_def NOT ILIKE '%s.profile_status=''ACTIVE''%'
       OR v_def NOT ILIKE '%g.recipient_reference_sha256=p_recipient_reference_sha256%'
       OR v_def NOT ILIKE '%event_type=''REVOKED''%'
       OR v_def NOT ILIKE '%INSERT INTO public.ttl_ptl_recipient_access_events_v2%'
       OR v_def ILIKE '%PUBLIC''%' OR v_def ILIKE '%AUTHORIZED_EXTERNAL%'
    THEN RAISE EXCEPTION 'PTL_D08_POSTCHECK_RESOLVER_CONTRACT_INVALID'; END IF;
    IF NOT has_function_privilege('ttl_app_runtime',v_fn,'EXECUTE') THEN RAISE EXCEPTION 'PTL_D08_POSTCHECK_RUNTIME_EXECUTE_MISSING'; END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc p
        CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
        WHERE p.oid=v_fn AND a.grantee=0 AND a.privilege_type='EXECUTE'
    ) THEN RAISE EXCEPTION 'PTL_D08_POSTCHECK_PUBLIC_EXECUTE_MUST_BE_FALSE'; END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT') THEN
        RAISE EXCEPTION 'PTL_D08_POSTCHECK_RUNTIME_DIRECT_ACCESS_INSERT_MUST_REMAIN_DENIED';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_class c WHERE c.oid='public.ttl_ptl_recipient_access_events_v2'::regclass
       AND c.relrowsecurity AND c.relforcerowsecurity) THEN
        RAISE EXCEPTION 'PTL_D08_POSTCHECK_ACCESS_LEDGER_RLS_INVALID';
    END IF;
END;
$ptl_d08_acceptance_postcheck$;
SELECT current_database() AS database_name, current_setting('neon.branch_id',true) AS branch_id,
       'PTL_D08_ACCEPTANCE_POSTCHECK_PASS_READ_ONLY' AS result;

COMMIT;
