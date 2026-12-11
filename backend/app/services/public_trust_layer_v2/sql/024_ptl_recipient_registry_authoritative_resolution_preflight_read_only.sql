-- PTL D09 recipient registry enforcement preflight — read-only.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
DECLARE
    v_runtime record;
    v_resolver_oid oid;
    v_resolver_def text;
    v_registry_tables integer;
    v_rls_tables integer;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_TARGET_OR_READONLY_MISMATCH';
    END IF;

    SELECT rolsuper, rolbypassrls INTO v_runtime
      FROM pg_roles WHERE rolname='ttl_app_runtime';
    IF NOT FOUND OR v_runtime.rolsuper OR v_runtime.rolbypassrls THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_RUNTIME_ROLE_NOT_LEAST_PRIVILEGE';
    END IF;

    SELECT count(*) INTO v_registry_tables
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relkind='r'
       AND c.relname IN ('ttl_ptl_recipient_entities_v2',
                         'ttl_ptl_workspace_recipient_registrations_v2',
                         'ttl_ptl_workspace_recipient_events_v2');
    SELECT count(*) INTO v_rls_tables
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relkind='r'
       AND c.relrowsecurity AND c.relforcerowsecurity
       AND c.relname IN ('ttl_ptl_recipient_entities_v2',
                         'ttl_ptl_workspace_recipient_registrations_v2',
                         'ttl_ptl_workspace_recipient_events_v2');
    IF v_registry_tables <> 3 OR v_rls_tables <> 3 THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_SCHEMA_OR_RLS_NOT_READY';
    END IF;

    v_resolver_oid := to_regprocedure('public.ttl_ptl_resolve_recipient_access_v2(text,text)');
    IF v_resolver_oid IS NULL THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_EXISTING_RECIPIENT_RESOLVER_MISSING';
    END IF;
    SELECT pg_get_functiondef(v_resolver_oid) INTO v_resolver_def;
    IF position('ttl_ptl_workspace_recipient_registrations_v2' in v_resolver_def) > 0 THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_RESOLVER_ALREADY_REGISTRY_BOUND';
    END IF;
    IF NOT (SELECT prosecdef FROM pg_proc WHERE oid=v_resolver_oid)
       OR pg_get_userbyid((SELECT proowner FROM pg_proc WHERE oid=v_resolver_oid)) <> 'neondb_owner'
       OR NOT has_function_privilege('ttl_app_runtime', v_resolver_oid, 'EXECUTE') THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_RESOLVER_SECURITY_CONTRACT_MISMATCH';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='public' AND table_name='ttl_ptl_workspace_recipient_registrations_v2'
           AND column_name='evidence_sha256'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
         WHERE c.oid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
           AND t.tgname='trg_ttl_ptl_recipient_registration_guard_v2'
           AND NOT t.tgisinternal
    ) THEN
        RAISE EXCEPTION 'PTL_D09_REGISTRY_PREFLIGHT_REGISTRATION_GOVERNANCE_CONTRACT_MISSING';
    END IF;

    RAISE NOTICE 'PTL_D09_REGISTRY_PREFLIGHT_PASS database=neondb branch=br-round-dust-al1pfdjf registry_tables=3 rls_force=3 runtime=least_privilege resolver=guarded rls-scoped-entity-lookup';
END;
$preflight$;
ROLLBACK;
