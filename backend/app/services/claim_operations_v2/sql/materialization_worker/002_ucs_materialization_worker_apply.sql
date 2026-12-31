-- UCS Materialization Worker v1 — ADDITIVE QUEUE LOCATOR
-- Execute as neondb_owner only after 001 preflight passes.
-- Adds one bounded function; no claim/snapshot rows or existing schemas are changed.

BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';

DO $apply_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_APPLY_CONTEXT_INVALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
         WHERE rolname='ttl_app_runtime'
           AND rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_RUNTIME_ROLE_INVALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_roles r
         WHERE r.rolname='ttl_ucs_materialization_worker_login'
           AND r.rolcanlogin
           AND NOT r.rolsuper
           AND NOT r.rolcreatedb
           AND NOT r.rolcreaterole
           AND NOT r.rolreplication
           AND NOT r.rolbypassrls
           AND r.rolinherit
    ) THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_LOGIN_MISSING_OR_OVERPRIVILEGED';
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public'
           AND c.relname='ucs_claim_snapshot_requests'
           AND c.relkind IN ('r','p')
           AND c.relrowsecurity
    ) THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_REQUEST_TABLE_MISSING_OR_RLS_DISABLED';
    END IF;
END;
$apply_guard$;

DO $function_guard$
BEGIN
    IF pg_catalog.to_regprocedure(
        'public.ttl_ucs_materialization_next_request_v1()'
    ) IS NOT NULL THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_LOCATOR_ALREADY_EXISTS';
    END IF;
END;
$function_guard$;

CREATE FUNCTION public.ttl_ucs_materialization_next_request_v1()
RETURNS TABLE (
    request_id uuid,
    workspace_id integer,
    claim_id bigint,
    version_number integer,
    requested_by_user_id bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
SET statement_timeout = '5s'
AS $function$
BEGIN
    -- SECURITY DEFINER is limited to queue discovery. No canonical claim,
    -- evidence or snapshot payload is returned to the worker locator.
    IF session_user <> 'ttl_ucs_materialization_worker_login' THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_CALLER_NOT_AUTHORIZED';
    END IF;

    RETURN QUERY
    SELECT r.id::uuid,
           r.workspace_id,
           r.claim_id,
           r.version_number,
           r.requested_by_user_id
      FROM public.ucs_claim_snapshot_requests AS r
     WHERE r.operation_code = 'MATERIALIZE'
       AND r.requested_by_user_id IS NOT NULL
       AND EXISTS (
           SELECT 1
             FROM public.users AS u
            WHERE u.id = r.requested_by_user_id
              AND u.email_verified IS TRUE
       )
       AND EXISTS (
           SELECT 1
             FROM public.workspace_memberships AS m
            WHERE m.workspace_id = r.workspace_id
              AND m.user_id = r.requested_by_user_id
              AND m.membership_status = 'active'
       )
       AND (
           r.status = 'QUEUED'
           OR (
               r.status = 'RUNNING'
               AND (r.lease_expires_at IS NULL OR r.lease_expires_at <= pg_catalog.clock_timestamp())
           )
       )
     ORDER BY r.requested_at ASC, r.id ASC
     LIMIT 1
     FOR UPDATE OF r SKIP LOCKED;
END;
$function$;

ALTER FUNCTION public.ttl_ucs_materialization_next_request_v1() OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_ucs_materialization_next_request_v1() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_ucs_materialization_next_request_v1() FROM ttl_app_runtime;

-- Worker-specific LOGIN inherits the application's normal RLS-enforced
-- privileges, while queue discovery remains exclusive to that LOGIN.
GRANT ttl_app_runtime TO ttl_ucs_materialization_worker_login;
GRANT EXECUTE ON FUNCTION public.ttl_ucs_materialization_next_request_v1()
TO ttl_ucs_materialization_worker_login;
COMMENT ON FUNCTION public.ttl_ucs_materialization_next_request_v1()
IS 'Minimal locator for queued or expired UCS MATERIALIZE requests; workspace RLS and durable lease acquisition are required before processing.';

COMMIT;
