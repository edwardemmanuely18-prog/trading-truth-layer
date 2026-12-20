-- TTL Trust Intelligence Workspace Projection v1
-- DESTRUCTIVE TO THE NEW PROJECTION ONLY. Do not run while the worker is active.
-- Set TTL_TI_WORKSPACE_PROJECTION_ENABLED=false on API and worker services first.
-- This removes only the objects introduced by 002_apply.sql. It does not delete
-- or update canonical UCS claims, immutable snapshot revisions, TI history
-- sidecars, Market Environment observations/releases/states, or claim context.

BEGIN;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, public;

DO $rollback_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_ROLLBACK_DATABASE_CONTEXT_INVALID';
    END IF;
END
$rollback_guard$;

DROP TRIGGER IF EXISTS trg_ttl_ti_workspace_projection_claims ON public.ucs_claims;
DROP TRIGGER IF EXISTS trg_ttl_ti_workspace_projection_snapshot_revisions ON public.ucs_claim_snapshot_revisions;
DROP TRIGGER IF EXISTS trg_ttl_ti_workspace_projection_legacy_snapshots ON public.ucs_claim_snapshots;
DROP TRIGGER IF EXISTS trg_ttl_ti_workspace_projection_history_sidecars ON public.ucs_ti_history_projections;
DROP TRIGGER IF EXISTS trg_ttl_ti_workspace_projection_market_context ON public.market_environment_claim_context_snapshots;

DROP POLICY IF EXISTS ttl_ti_workspace_projection_worker_source_read_v1 ON public.ucs_claims;
DROP POLICY IF EXISTS ttl_ti_workspace_projection_worker_source_read_v1 ON public.ucs_claim_snapshot_revisions;
DROP POLICY IF EXISTS ttl_ti_workspace_projection_worker_source_read_v1 ON public.ucs_claim_snapshots;
DROP POLICY IF EXISTS ttl_ti_workspace_projection_worker_source_read_v1 ON public.ucs_ti_history_projections;
DROP POLICY IF EXISTS ttl_ti_workspace_projection_worker_source_read_v1 ON public.market_environment_claim_context_snapshots;

DROP POLICY IF EXISTS ttl_ti_workspace_projection_api_read_v1 ON public.ucs_ti_workspace_intelligence_projections;
DROP POLICY IF EXISTS ttl_ti_workspace_projection_head_api_read_v1 ON public.ucs_ti_workspace_projection_heads;
DROP POLICY IF EXISTS ttl_ti_workspace_projection_queue_api_read_v1 ON public.ucs_ti_workspace_projection_refresh_queue;

REVOKE EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_enqueue_v1(integer)
FROM ttl_app_runtime, ttl_market_environment_worker;
REVOKE EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_claim_v1(varchar,integer)
FROM ttl_ti_workspace_projection;
REVOKE EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_renew_v1(integer,uuid,varchar,integer)
FROM ttl_ti_workspace_projection;
REVOKE EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer)
FROM ttl_ti_workspace_projection;
REVOKE EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,jsonb,varchar,integer,integer,integer)
FROM ttl_ti_workspace_projection;
REVOKE EXECUTE ON FUNCTION public.ttl_ti_workspace_projection_is_active_lease_v1(integer)
FROM ttl_ti_workspace_projection;

DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_trigger_enqueue_v1();
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_enqueue_v1(integer);
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_enqueue_internal_v1(integer);
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_claim_v1(varchar,integer);
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_renew_v1(integer,uuid,varchar,integer);
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_fail_v1(integer,uuid,varchar,varchar,integer);
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_publish_v1(integer,bigint,uuid,bytea,varchar,integer,jsonb,varchar,integer,integer,integer);
DROP FUNCTION IF EXISTS public.ttl_ti_workspace_projection_is_active_lease_v1(integer);

DROP TABLE IF EXISTS public.ucs_ti_workspace_projection_heads;
DROP TABLE IF EXISTS public.ucs_ti_workspace_projection_control;
DROP TABLE IF EXISTS public.ucs_ti_workspace_projection_refresh_queue;
DROP TABLE IF EXISTS public.ucs_ti_workspace_intelligence_projections;

REVOKE SELECT ON public.ucs_claims,
                 public.ucs_claim_snapshot_revisions,
                 public.ucs_claim_snapshots,
                 public.ucs_ti_history_projections,
                 public.market_environment_claim_context_snapshots
FROM ttl_ti_workspace_projection;
REVOKE USAGE ON SCHEMA public FROM ttl_ti_workspace_projection;

-- The managed worker login is deliberately not dropped by SQL. If one was
-- provisioned through Neon, revoke its membership here; remove the login
-- separately through Neon role management after the worker service is stopped.
DO $rollback_worker_membership$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ttl_ti_workspace_projection_worker_login') THEN
      REVOKE ttl_ti_workspace_projection FROM ttl_ti_workspace_projection_worker_login;
    END IF;
END
$rollback_worker_membership$;

DROP ROLE IF EXISTS ttl_ti_workspace_projection;

SELECT
    'TTL_TI_WORKSPACE_PROJECTION_ROLLBACK_COMPLETE' AS result,
    'Only new workspace projection tables, functions, triggers, policies and roles removed' AS scope;

COMMIT;
