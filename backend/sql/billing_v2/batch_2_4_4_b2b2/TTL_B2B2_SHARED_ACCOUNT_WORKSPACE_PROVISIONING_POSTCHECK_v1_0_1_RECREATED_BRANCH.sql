-- TTL Batch 2.4.4 | B2B2A | Read-only postcheck
-- Version: 1.0.1 — recreated acceptance branch guard.
-- Target: branch br-silent-frog-al7t2dse / database ttl244_acceptance / role neondb_owner.
-- READ ONLY. Execute only after the B2B2A apply transaction commits.

BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '3s';

DO $b2b2a_postcheck_guard$
BEGIN
  IF current_database() <> 'ttl244_acceptance' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'B2B2A postcheck requires ttl244_acceptance as neondb_owner';
  END IF;
  IF current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-silent-frog-al7t2dse' THEN
    RAISE EXCEPTION 'B2B2A postcheck requires recreated acceptance branch br-silent-frog-al7t2dse; found %',
      current_setting('neon.branch_id', true);
  END IF;
  IF current_setting('transaction_read_only') <> 'on' THEN
    RAISE EXCEPTION 'B2B2A postcheck must run in a read-only transaction';
  END IF;
  IF to_regclass('public.ttl_workspace_billing_context_v2') IS NULL
     OR to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)') IS NULL THEN
    RAISE EXCEPTION 'B2B2A apply objects are missing';
  END IF;
END
$b2b2a_postcheck_guard$;

-- RESULT 1: Exact environment confirmation.
SELECT current_setting('neon.branch_id', true) AS branch_id,
       current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_setting('server_version') AS postgres_version;

-- RESULT 2: Private context table owner, RLS and runtime isolation.
SELECT c.relname AS table_name,
       r.rolname AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS runtime_select,
       has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS runtime_insert,
       has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS runtime_update,
       has_table_privilege('ttl_app_runtime', c.oid, 'DELETE') AS runtime_delete,
       (SELECT count(*) FROM public.ttl_workspace_billing_context_v2) AS context_rows
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_roles r ON r.oid = c.relowner
WHERE n.nspname = 'public'
  AND c.relname = 'ttl_workspace_billing_context_v2';

-- RESULT 3: SECURITY DEFINER function posture and grants.
SELECT p.oid::regprocedure AS function_signature,
       r.rolname AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       has_function_privilege('ttl_app_runtime', p.oid, 'EXECUTE') AS runtime_can_execute,
       EXISTS (
         SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
         WHERE acl.grantee = 0 AND acl.privilege_type = 'EXECUTE'
       ) AS public_can_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
JOIN pg_roles r ON r.oid = p.proowner
WHERE n.nspname = 'public'
  AND p.proname IN (
    'ttl_billing_v2_create_workspace_account',
    'ttl_create_workspace_with_owner_in_billing_account'
  )
ORDER BY p.proname;

-- RESULT 4: Workspace trigger points to the expected updated function.
SELECT t.tgname AS trigger_name,
       t.tgenabled AS trigger_enabled,
       p.oid::regprocedure AS trigger_function,
       pg_get_triggerdef(t.oid, true) AS trigger_definition
FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE n.nspname = 'public'
  AND c.relname = 'workspaces'
  AND t.tgname = 'trg_ttl_billing_v2_workspace_account'
  AND NOT t.tgisinternal;

-- RESULT 5: No acceptance data is seeded by the apply package.
SELECT (SELECT count(*) FROM public.workspaces) AS workspace_rows,
       (SELECT count(*) FROM public.ttl_billing_accounts_v2) AS billing_account_rows,
       (SELECT count(*) FROM public.ttl_billing_account_workspaces_v2) AS billing_mapping_rows,
       (SELECT count(*) FROM public.ttl_usage_reservations_v2) AS usage_reservation_rows,
       (SELECT count(*) FROM public.ttl_workspace_billing_context_v2) AS context_rows;

COMMIT;
-- B2B2A postcheck complete. No writes are performed.
