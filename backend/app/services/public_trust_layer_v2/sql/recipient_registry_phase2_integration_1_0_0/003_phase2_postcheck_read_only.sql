-- TTL PTL Recipient Registry Phase 2 — read-only postcheck.
DO $postcheck$
DECLARE
    v_name text;
    v_fn text;
    v_def text;
    v_guard_def text;
BEGIN
    IF current_database() <> 'neondb'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_WRONG_TARGET';
    END IF;

    FOREACH v_name IN ARRAY ARRAY[
        'ttl_ptl_recipient_entities_v2',
        'ttl_ptl_workspace_recipient_registrations_v2',
        'ttl_ptl_workspace_recipient_events_v2',
        'ttl_ptl_recipient_grants_v2',
        'ttl_ptl_recipient_grant_events_v2',
        'ttl_ptl_recipient_access_events_v2'
    ] LOOP
        IF NOT EXISTS (
            SELECT 1 FROM pg_class c
            WHERE c.oid = to_regclass('public.' || v_name)
              AND c.relrowsecurity AND c.relforcerowsecurity
        ) THEN
            RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_RLS_FAILURE: %', v_name;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_recipient_grants_v2'
          AND column_name='recipient_registration_id' AND data_type='uuid' AND is_nullable='YES'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_recipient_access_events_v2'
          AND column_name='recipient_registration_id' AND data_type='uuid' AND is_nullable='YES'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_REGISTRATION_LINK_COLUMNS_FAILURE';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_workspace_recipient_registrations_v2'
          AND column_name='evidence_version' AND data_type='integer'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_ptl_workspace_recipient_events_v2'
          AND column_name='evidence_version' AND data_type='integer'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_EVIDENCE_VERSION_COLUMNS_FAILURE';
    END IF;

    IF (
        SELECT count(*) FROM pg_constraint
        WHERE conname IN (
            'fk_ttl_ptl_grant_registration_workspace_v2',
            'fk_ttl_ptl_access_registration_workspace_v2',
            'ck_ttl_ptl_recipient_registration_evidence_version_v2',
            'ck_ttl_ptl_recipient_registration_verified_evidence_version_v2',
            'ck_ttl_ptl_recipient_event_evidence_version_v2'
        ) AND convalidated
    ) <> 5 THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_CONSTRAINT_FAILURE';
    END IF;

    IF (
        SELECT count(*) FROM pg_trigger
        WHERE tgname IN (
            'trg_ttl_ptl_require_verified_registration_v2',
            'trg_ttl_ptl_access_event_registration_guard_v2'
        ) AND tgenabled='O' AND NOT tgisinternal
    ) <> 2 THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_TRIGGER_FAILURE';
    END IF;

    v_fn := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)')::text;
    IF v_fn IS NULL THEN RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_RESOLVER_MISSING'; END IF;
    SELECT pg_get_functiondef(to_regprocedure(v_fn)) INTO v_def;
    IF v_def NOT ILIKE '%neon.branch_id%'
       OR v_def NOT ILIKE '%neon.project_id%'
       OR v_def NOT ILIKE '%registration.lifecycle_state = ''VERIFIED''%'
       OR v_def NOT ILIKE '%event_payload%recipient_registration_id%'
       OR v_def NOT ILIKE '%event_payload%registration_version%'
       OR v_def NOT ILIKE '%RECIPIENT_GRANT_ISSUED%'
       OR v_def NOT ILIKE '%recipient_grant_id = grant_row.grant_id%'
       OR v_def NOT ILIKE '%registration.version_number%'
       OR v_def NOT ILIKE '%TTL-INTERNAL-USER:%' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_RESOLVER_CONTRACT_FAILURE';
    END IF;

    SELECT pg_get_functiondef(to_regprocedure('public.ttl_ptl_recipient_access_event_registration_guard_v2()'))
      INTO v_guard_def;
    IF v_guard_def IS NULL
       OR v_guard_def NOT ILIKE '%event_payload%recipient_registration_id%'
       OR v_guard_def NOT ILIKE '%event_payload%registration_version%'
       OR v_guard_def NOT ILIKE '%FOR SHARE OF registration%' THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_ACCESS_TRIGGER_VERSION_GUARD_FAILURE';
    END IF;

    IF NOT has_function_privilege('ttl_app_runtime',
           'public.ttl_ptl_resolve_recipient_access_v2(text,text)', 'EXECUTE')
       OR NOT has_function_privilege('ttl_app_runtime',
           'public.ttl_ptl_lookup_recipient_entity_by_reference_v2(integer,text)', 'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_RUNTIME_FUNCTION_GRANT_FAILURE';
    END IF;

    IF EXISTS (
        SELECT 1 FROM aclexplode(coalesce(
            (SELECT proacl FROM pg_proc WHERE oid=to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)')),
            acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)')))
        )) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
    ) OR EXISTS (
        SELECT 1 FROM aclexplode(coalesce(
            (SELECT proacl FROM pg_proc WHERE oid=to_regprocedure('public.ttl_ptl_lookup_recipient_entity_by_reference_v2(integer,text)')),
            acldefault('f',(SELECT proowner FROM pg_proc WHERE oid=to_regprocedure('public.ttl_ptl_lookup_recipient_entity_by_reference_v2(integer,text)')))
        )) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_PUBLIC_EXECUTE_FAILURE';
    END IF;

    -- No table-level INSERT: only the existing exact ORM column allowlist plus
    -- the one new recipient_registration_id column is permitted.
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT')
       OR NOT has_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','recipient_registration_id','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','TRUNCATE') THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_RUNTIME_ACL_FAILURE';
    END IF;

    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('ttl_ptl_recipient_grants_v2','grant_id'),('ttl_ptl_recipient_grants_v2','workspace_id'),
            ('ttl_ptl_recipient_grants_v2','publication_id'),('ttl_ptl_recipient_grants_v2','publication_version'),
            ('ttl_ptl_recipient_grants_v2','disclosure_snapshot_id'),('ttl_ptl_recipient_grants_v2','disclosure_sha256'),
            ('ttl_ptl_recipient_grants_v2','audience_class'),('ttl_ptl_recipient_grants_v2','purpose_code'),
            ('ttl_ptl_recipient_grants_v2','recipient_reference_sha256'),('ttl_ptl_recipient_grants_v2','token_sha256'),
            ('ttl_ptl_recipient_grants_v2','issued_by_user_id'),('ttl_ptl_recipient_grants_v2','expires_at'),
            ('ttl_ptl_recipient_grants_v2','recipient_registration_id'),
            ('ttl_ptl_recipient_grant_events_v2','event_id'),('ttl_ptl_recipient_grant_events_v2','workspace_id'),
            ('ttl_ptl_recipient_grant_events_v2','grant_id'),('ttl_ptl_recipient_grant_events_v2','event_type'),
            ('ttl_ptl_recipient_grant_events_v2','reason'),('ttl_ptl_recipient_grant_events_v2','actor_user_id')
        ) AS required(table_name,column_name)
        WHERE NOT has_column_privilege('ttl_app_runtime','public.' || required.table_name,required.column_name,'INSERT')
    ) THEN
        RAISE EXCEPTION 'PTL_RECIPIENT_PHASE2_POSTCHECK_COLUMN_INSERT_PRIVILEGE_FAILURE';
    END IF;

    RAISE NOTICE 'PTL RECIPIENT REGISTRY PHASE 2 POSTCHECK PASS';
END;
$postcheck$;

SELECT
    current_database() AS database_name,
    current_setting('server_version') AS postgres_version,
    current_setting('neon.branch_id', true) AS branch_id,
    current_setting('neon.project_id', true) AS project_id,
    current_user AS verification_role,
    has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT') AS runtime_grant_table_insert,
    has_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','recipient_registration_id','INSERT') AS runtime_registration_link_column_insert,
    has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') AS runtime_grant_event_table_insert,
    has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_access_events_v2','INSERT') AS runtime_access_event_table_insert,
    (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS historical_grants,
    (SELECT count(*) FROM public.ttl_ptl_recipient_access_events_v2) AS historical_access_events,
    (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2) AS registrations,
    (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2) AS registration_events;
