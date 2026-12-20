-- TTL Trust Intelligence Workspace Projection v1
-- RUN AFTER 002_apply.sql and after creating the LOGIN with Neon role management.
-- The login must be branch-scoped to neondb and must not be an admin role.
-- The password is provisioned by Neon and is never embedded in this script.

BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';

DO $worker_role_guard$
DECLARE
    v_role pg_catalog.pg_roles%ROWTYPE;
BEGIN
    SELECT * INTO v_role
      FROM pg_catalog.pg_roles
     WHERE rolname='ttl_ti_workspace_projection_worker_login';
    IF NOT FOUND
       OR NOT v_role.rolcanlogin
       OR v_role.rolsuper
       OR v_role.rolcreatedb
       OR v_role.rolcreaterole
       OR v_role.rolreplication
       OR v_role.rolbypassrls THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_MANAGED_LOGIN_INVALID';
    END IF;

    IF NOT EXISTS (
      SELECT 1 FROM pg_catalog.pg_roles
       WHERE rolname='ttl_ti_workspace_projection'
         AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_CAPABILITY_ROLE_INVALID';
    END IF;
END
$worker_role_guard$;

GRANT ttl_ti_workspace_projection TO ttl_ti_workspace_projection_worker_login;

-- Remove the managed read_only role's direct grants. Effective access now
-- comes only from the narrow capability group membership below.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public
FROM ttl_ti_workspace_projection_worker_login;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public
FROM ttl_ti_workspace_projection_worker_login;
REVOKE ALL PRIVILEGES ON SCHEMA public
FROM ttl_ti_workspace_projection_worker_login;

GRANT USAGE ON SCHEMA public TO ttl_ti_workspace_projection;
GRANT SELECT ON public.ucs_claims,
                public.ucs_claim_snapshot_revisions,
                public.ucs_claim_snapshots,
                public.ucs_ti_history_projections,
                public.market_environment_claim_context_snapshots
TO ttl_ti_workspace_projection;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
TO ttl_ti_workspace_projection;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_renew_v1(integer,uuid,varchar,integer)
TO ttl_ti_workspace_projection;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
TO ttl_ti_workspace_projection;
GRANT EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,jsonb,varchar,integer,integer,integer)
TO ttl_ti_workspace_projection;

COMMIT;

-- Read-only verification after the GRANT transaction.
BEGIN READ ONLY;
SELECT
  r.rolcanlogin,
  r.rolsuper,
  r.rolbypassrls,
  pg_catalog.pg_has_role(r.rolname,'ttl_ti_workspace_projection','MEMBER') AS capability_member,
  pg_catalog.has_table_privilege(r.rolname,'public.ucs_claims','SELECT') AS may_read_claims,
  pg_catalog.has_table_privilege(r.rolname,'public.market_environment_claim_context_snapshots','SELECT') AS may_read_market_context,
  pg_catalog.has_table_privilege(r.rolname,'public.ucs_ti_workspace_projection_refresh_queue','SELECT') AS may_read_queue_directly,
  pg_catalog.has_table_privilege(r.rolname,'public.ucs_ti_workspace_projection_refresh_queue','UPDATE') AS may_update_queue_directly,
  pg_catalog.has_table_privilege(r.rolname,'public.ucs_ti_workspace_intelligence_projections','INSERT') AS may_insert_projection_directly
FROM pg_catalog.pg_roles r
WHERE r.rolname='ttl_ti_workspace_projection_worker_login';
COMMIT;
