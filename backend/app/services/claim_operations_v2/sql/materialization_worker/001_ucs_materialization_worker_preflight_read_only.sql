-- UCS Materialization Worker v1 — READ-ONLY PREFLIGHT
-- Execute as neondb_owner on the intended production branch/database.
-- No DDL, DML, grants, role changes, row locks or worker startup occur.

BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '30s';

SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       current_setting('transaction_read_only') AS transaction_read_only;

DO $preflight$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_PREFLIGHT_CONTEXT_INVALID';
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
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public'
           AND c.relname='ucs_claim_snapshot_requests'
           AND c.relkind IN ('r','p')
           AND c.relrowsecurity
    ) THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_REQUEST_TABLE_MISSING_OR_RLS_DISABLED';
    END IF;
    -- Provision this LOGIN separately in Neon. Its password is supplied only
    -- through the dedicated worker service's secret environment.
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
          FROM information_schema.columns
         WHERE table_schema='public'
           AND table_name='users'
           AND column_name='email_verified'
    ) OR NOT EXISTS (
        SELECT 1
          FROM information_schema.columns
         WHERE table_schema='public'
           AND table_name='workspace_memberships'
           AND column_name='membership_status'
    ) THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_AUTHORIZATION_COLUMNS_MISSING';
    END IF;
END;
$preflight$;

SELECT rolname,rolcanlogin,rolsuper,rolcreatedb,rolcreaterole,
       rolreplication,rolbypassrls,rolinherit,rolconnlimit
  FROM pg_catalog.pg_roles
 WHERE rolname IN ('ttl_app_runtime','ttl_ucs_materialization_worker_login')
 ORDER BY rolname;

SELECT pg_catalog.pg_has_role(
    'ttl_ucs_materialization_worker_login',
    'ttl_app_runtime',
    'MEMBER'
) AS worker_inherits_app_runtime_before_apply;

SELECT column_name, data_type, is_nullable
  FROM information_schema.columns
 WHERE table_schema='public'
   AND table_name='ucs_claim_snapshot_requests'
 ORDER BY ordinal_position;

SELECT p.oid::regprocedure AS function_signature,
       pg_catalog.pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration
  FROM pg_catalog.pg_proc p
 WHERE p.oid=pg_catalog.to_regprocedure(
   'public.ttl_ucs_materialization_next_request_v1()'
 );

SELECT 'UCS MATERIALIZATION WORKER PREFLIGHT COMPLETE — REVIEW INVENTORY' AS result;
COMMIT;
