BEGIN READ ONLY;

-- PTL controlled publication lifecycle function postcheck. READ ONLY.
DO $ptl_transition_postcheck$
DECLARE v_fn oid; v_def text; v_owner text;
BEGIN
    IF current_database() <> 'neondb' THEN RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_WRONG_DATABASE'; END IF;
    IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_TASK1_WRONG_NEON_BRANCH_OR_PROJECT: expected branch br-round-dust-al1pfdjf project delicate-cake-62865462';
    END IF;
    IF current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_WRONG_ROLE'; END IF;
    SELECT p.oid, pg_get_userbyid(p.proowner), pg_get_functiondef(p.oid)
      INTO v_fn, v_owner, v_def
      FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
     WHERE n.nspname='public' AND p.oid=to_regprocedure(
       'public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)');
    IF v_fn IS NULL OR v_owner <> 'neondb_owner' OR NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_fn) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_FUNCTION_OWNER_OR_SECURITY_DEFINER_INVALID';
    END IF;
    IF v_def NOT ILIKE '%session_user <> ''ttl_app_runtime''%'
       OR v_def NOT ILIKE '%current_user <> ''neondb_owner''%'
       OR v_def NOT ILIKE '%ttl.workspace_id%'
       OR v_def NOT ILIKE '%ttl.user_id%'
       OR v_def NOT ILIKE '%membership_status=''active''%'
       OR v_def NOT ILIKE '%email_verified IS TRUE%'
       OR v_def NOT ILIKE '%INSTITUTIONAL_ATTESTATION%'
       OR v_def NOT ILIKE '%TTL_PUBLICATION_APPROVAL%'
       OR v_def NOT ILIKE '%REVALIDATION_PASS%'
       OR v_def NOT ILIKE '%REVALIDATION_FAIL%'
       OR v_def NOT ILIKE '%SUPERSEDED%'
       OR v_def NOT ILIKE '%valid_to%'
       OR v_def NOT ILIKE '%source_profile_version%' THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_FUNCTION_CONTRACT_INVALID';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime',v_fn,'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_RUNTIME_EXECUTE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc p
        CROSS JOIN LATERAL aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
        WHERE p.oid=v_fn AND a.grantee=0 AND a.privilege_type='EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_PUBLIC_EXECUTE_MUST_BE_FALSE';
    END IF;
    IF has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','audience_class','UPDATE')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','purpose_code','UPDATE')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','published_at','UPDATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_RUNTIME_DIRECT_LIFECYCLE_UPDATE_MUST_REMAIN_DENIED';
    END IF;
END;
$ptl_transition_postcheck$;
SELECT current_database() AS database_name, current_setting('neon.branch_id',true) AS branch_id,
       'PTL_PUBLICATION_TRANSITION_POSTCHECK_PASS_READ_ONLY' AS result;

COMMIT;
