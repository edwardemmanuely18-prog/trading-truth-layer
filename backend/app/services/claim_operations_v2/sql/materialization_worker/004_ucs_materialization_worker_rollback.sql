-- UCS Materialization Worker v1 — CONTROLLED ROLLBACK
-- Disable the API feature flag and stop the worker process before running.
-- Removes only the queue locator. Durable requests, leases, audit events,
-- snapshots, evidence and canonical claim records are never modified.

BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL statement_timeout = '15s';
SET LOCAL lock_timeout = '5s';

DO $rollback_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_ROLLBACK_CONTEXT_INVALID';
    END IF;
END;
$rollback_guard$;

REVOKE ALL ON FUNCTION public.ttl_ucs_materialization_next_request_v1() FROM ttl_app_runtime;
DROP FUNCTION IF EXISTS public.ttl_ucs_materialization_next_request_v1();

COMMIT;
