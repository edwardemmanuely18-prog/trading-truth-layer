-- TTL PTL Publication Transition Function 1.0.0
-- READ-ONLY POSTCHECK. Run in the same Neon branch after the apply transaction.

SELECT
    p.oid::regprocedure::text AS function_signature,
    pg_catalog.pg_get_userbyid(p.proowner) AS function_owner,
    p.prosecdef AS security_definer,
    p.proconfig AS function_settings,
    pg_catalog.has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_can_execute,
    EXISTS (
        SELECT 1
          FROM pg_catalog.aclexplode(COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) AS acl
         WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
    ) AS public_can_execute,
    pg_catalog.pg_get_functiondef(p.oid) AS function_definition
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.oid = pg_catalog.to_regprocedure(
      'public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)'
  );

SELECT
    current_database() AS database_name,
    current_user AS operator_role,
    session_user AS session_role,
    pg_catalog.to_regprocedure(
      'public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)'
    ) IS NOT NULL AS function_present,
    pg_catalog.has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)',
        'EXECUTE'
    ) AS runtime_execute_allowed,
    pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','UPDATE') AS runtime_table_update_allowed,
    pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE') AS runtime_lifecycle_update_allowed,
    pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','valid_from','UPDATE') AS runtime_valid_from_update_allowed,
    pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','valid_to','UPDATE') AS runtime_valid_to_update_allowed,
    pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','published_at','UPDATE') AS runtime_published_at_update_allowed;

DO $ptl_transition_postcheck$
DECLARE
    v_fn oid;
    v_owner text;
    v_definer boolean;
    v_config text[];
BEGIN
    v_fn := pg_catalog.to_regprocedure(
        'public.ttl_ptl_apply_publication_transition_v2(integer,uuid,integer,text,uuid,timestamptz,timestamptz,text)'
    );
    IF v_fn IS NULL THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_FUNCTION_MISSING';
    END IF;
    SELECT pg_catalog.pg_get_userbyid(proowner), prosecdef, proconfig
      INTO v_owner, v_definer, v_config
      FROM pg_catalog.pg_proc WHERE oid = v_fn;
    IF v_owner <> 'neondb_owner' OR NOT v_definer
       OR NOT ('search_path=pg_catalog' = ANY(COALESCE(v_config, ARRAY[]::text[])))
       OR NOT ('statement_timeout=5s' = ANY(COALESCE(v_config, ARRAY[]::text[]))) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_OWNER_SECURITY_OR_SETTINGS_MISMATCH';
    END IF;
    IF NOT pg_catalog.has_function_privilege('ttl_app_runtime', v_fn, 'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_RUNTIME_EXECUTE_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_catalog.aclexplode(COALESCE((SELECT proacl FROM pg_catalog.pg_proc WHERE oid=v_fn), pg_catalog.acldefault('f', (SELECT proowner FROM pg_catalog.pg_proc WHERE oid=v_fn)))) AS acl
         WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_PUBLIC_EXECUTE_MUST_BE_REVOKED';
    END IF;
    IF pg_catalog.has_table_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','audience_class','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','purpose_code','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','valid_from','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','valid_to','UPDATE')
       OR pg_catalog.has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','published_at','UPDATE') THEN
        RAISE EXCEPTION 'PTL_TRANSITION_POSTCHECK_DIRECT_RUNTIME_LIFECYCLE_UPDATE_FOUND';
    END IF;
    RAISE NOTICE 'PTL_PUBLICATION_TRANSITION_POSTCHECK_PASS_READ_ONLY';
END
$ptl_transition_postcheck$;
