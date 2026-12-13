-- TTL Windows Agent Stage 3 completion postcheck (READ ONLY)
BEGIN READ ONLY;

DO $postcheck$
DECLARE
    v_missing_functions integer;
    v_bad_table_grants integer;
    v_bad_public_grants integer;
    v_bad_function_owners integer;
    v_bad_function_acl integer;
BEGIN
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_WRONG_DDL_ROLE';
    END IF;

    IF to_regclass('public.ttl_windows_agent_device_authorizations_v2') IS NULL
       OR to_regclass('public.ttl_windows_agent_device_auth_attempts_v2') IS NULL
       OR to_regclass('public.ttl_windows_agent_device_start_attempts_v2') IS NULL
       OR to_regclass('public.ttl_windows_agent_inventory_v2') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_TABLE_MISSING';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public'
          AND c.relname IN (
              'ttl_windows_agent_device_authorizations_v2',
              'ttl_windows_agent_device_auth_attempts_v2',
              'ttl_windows_agent_device_start_attempts_v2',
              'ttl_windows_agent_inventory_v2'
          )
          AND NOT c.relrowsecurity
    ) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_RLS_MISSING';
    END IF;

    -- Authorization and throttle tables are security-definer-only.
    SELECT count(*) INTO v_bad_table_grants
    FROM (
        SELECT
            has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','SELECT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','INSERT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','UPDATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','DELETE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','TRUNCATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','REFERENCES')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_authorizations_v2','TRIGGER') AS has_grant
        UNION ALL
        SELECT
            has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','SELECT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','INSERT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','UPDATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','DELETE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','TRUNCATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','REFERENCES')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_auth_attempts_v2','TRIGGER')
        UNION ALL
        SELECT
            has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','SELECT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','INSERT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','UPDATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','DELETE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','TRUNCATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','REFERENCES')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_device_start_attempts_v2','TRIGGER')
        UNION ALL
        SELECT
            has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_inventory_v2','INSERT')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_inventory_v2','UPDATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_inventory_v2','DELETE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_inventory_v2','TRUNCATE')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_inventory_v2','REFERENCES')
            OR has_table_privilege('ttl_app_runtime','public.ttl_windows_agent_inventory_v2','TRIGGER')
    ) grants
    WHERE has_grant;
    IF v_bad_table_grants <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_RUNTIME_TABLE_GRANTS_UNSAFE';
    END IF;

    IF NOT has_table_privilege(
        'ttl_app_runtime',
        'public.ttl_windows_agent_inventory_v2',
        'SELECT'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_INVENTORY_SELECT_MISSING';
    END IF;

    -- PUBLIC has no direct table privilege on any new table.
    SELECT count(*) INTO v_bad_public_grants
    FROM pg_class c
    JOIN pg_namespace n ON n.oid=c.relnamespace
    CROSS JOIN LATERAL aclexplode(
        COALESCE(c.relacl, acldefault('r', c.relowner))
    ) acl
    WHERE n.nspname='public'
      AND c.relname IN (
          'ttl_windows_agent_device_authorizations_v2',
          'ttl_windows_agent_device_auth_attempts_v2',
          'ttl_windows_agent_device_start_attempts_v2',
          'ttl_windows_agent_inventory_v2'
      )
      AND acl.grantee=0;
    IF v_bad_public_grants <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_PUBLIC_TABLE_GRANT_UNSAFE';
    END IF;

    SELECT count(*) INTO v_missing_functions
    FROM unnest(ARRAY[
        'public.ttl_windows_agent_begin_device_authorization_v1(character,character,character,text,character,text,text,text,text,timestamp with time zone)',
        'public.ttl_windows_agent_lookup_device_authorization_v1(integer,integer,character)',
        'public.ttl_windows_agent_approve_device_authorization_v1(integer,integer,character)',
        'public.ttl_windows_agent_poll_device_authorization_v1(character)',
        'public.ttl_windows_agent_record_inventory_v1(character,uuid,uuid,bigint,timestamp with time zone,character,jsonb)'
    ]) AS signatures(signature)
    WHERE to_regprocedure(signatures.signature) IS NULL;
    IF v_missing_functions <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_FUNCTION_MISSING';
    END IF;

    SELECT count(*) INTO v_bad_function_owners
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public'
      AND p.proname IN (
          'ttl_windows_agent_begin_device_authorization_v1',
          'ttl_windows_agent_lookup_device_authorization_v1',
          'ttl_windows_agent_approve_device_authorization_v1',
          'ttl_windows_agent_poll_device_authorization_v1',
          'ttl_windows_agent_record_inventory_v1'
      )
      AND (
          NOT p.prosecdef
          OR pg_get_userbyid(p.proowner) <> 'neondb_owner'
          OR NOT EXISTS (
              SELECT 1 FROM unnest(COALESCE(p.proconfig, ARRAY[]::text[])) setting
              WHERE setting LIKE 'search_path=pg_catalog%'
          )
      );
    IF v_bad_function_owners <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_FUNCTION_SECURITY_INVALID';
    END IF;

    SELECT count(*) INTO v_bad_function_acl
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid=p.pronamespace
    CROSS JOIN LATERAL aclexplode(
        COALESCE(p.proacl, acldefault('f', p.proowner))
    ) acl
    WHERE n.nspname='public'
      AND p.proname IN (
          'ttl_windows_agent_begin_device_authorization_v1',
          'ttl_windows_agent_lookup_device_authorization_v1',
          'ttl_windows_agent_approve_device_authorization_v1',
          'ttl_windows_agent_poll_device_authorization_v1',
          'ttl_windows_agent_record_inventory_v1'
      )
      AND (
          (acl.grantee=0 AND acl.privilege_type='EXECUTE')
          OR (
              acl.grantee=(SELECT oid FROM pg_roles WHERE rolname='ttl_app_runtime')
              AND acl.privilege_type<>'EXECUTE'
          )
      );
    IF v_bad_function_acl <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_FUNCTION_GRANTS_UNSAFE';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public'
          AND p.proname='ttl_windows_agent_begin_device_authorization_v1'
          AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public'
          AND p.proname='ttl_windows_agent_lookup_device_authorization_v1'
          AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public'
          AND p.proname='ttl_windows_agent_approve_device_authorization_v1'
          AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public'
          AND p.proname='ttl_windows_agent_poll_device_authorization_v1'
          AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
    ) OR NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public'
          AND p.proname='ttl_windows_agent_record_inventory_v1'
          AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
    ) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='TTL_WINDOWS_AGENT_STAGE3_COMPLETION_RUNTIME_FUNCTION_EXECUTE_MISSING';
    END IF;
END;
$postcheck$;

SELECT 'ttl_windows_agent_device_authorizations_v2' AS object_name,
       count(*) AS row_count,
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_windows_agent_device_authorizations_v2'::regclass) AS rls_enabled
FROM public.ttl_windows_agent_device_authorizations_v2
UNION ALL
SELECT 'ttl_windows_agent_device_auth_attempts_v2',
       count(*),
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_windows_agent_device_auth_attempts_v2'::regclass)
FROM public.ttl_windows_agent_device_auth_attempts_v2
UNION ALL
SELECT 'ttl_windows_agent_device_start_attempts_v2',
       count(*),
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_windows_agent_device_start_attempts_v2'::regclass)
FROM public.ttl_windows_agent_device_start_attempts_v2
UNION ALL
SELECT 'ttl_windows_agent_inventory_v2',
       count(*),
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.ttl_windows_agent_inventory_v2'::regclass)
FROM public.ttl_windows_agent_inventory_v2;

SELECT p.oid::regprocedure AS function_signature,
       pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname IN (
      'ttl_windows_agent_begin_device_authorization_v1',
      'ttl_windows_agent_lookup_device_authorization_v1',
      'ttl_windows_agent_approve_device_authorization_v1',
      'ttl_windows_agent_poll_device_authorization_v1',
      'ttl_windows_agent_record_inventory_v1'
  )
ORDER BY p.proname;

COMMIT;
