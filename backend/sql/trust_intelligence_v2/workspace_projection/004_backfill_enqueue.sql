-- TTL Trust Intelligence Workspace Projection v1
-- Explicit historical backfill enqueue. This does not modify canonical claims,
-- snapshots, TI sidecars, Market Environment observations, or claim context.
-- Run only after 002_apply.sql and 003_postcheck_read_only.sql have passed,
-- the dedicated worker connection is provisioned, and acceptance is approved.

BEGIN;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, public;

DO $backfill_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_BACKFILL_DATABASE_CONTEXT_INVALID';
    END IF;
    IF to_regclass('public.ucs_ti_workspace_projection_refresh_queue') IS NULL
       OR to_regclass('public.ucs_ti_workspace_projection_control') IS NULL
       OR to_regprocedure('public.ttl_ti_workspace_projection_enqueue_v1(integer)') IS NULL THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_SCHEMA_NOT_INSTALLED';
    END IF;
    IF EXISTS (SELECT 1 FROM public.ucs_ti_workspace_projection_refresh_queue) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_BACKFILL_ALREADY_STARTED';
    END IF;
    IF EXISTS (
      SELECT 1 FROM public.ucs_ti_workspace_projection_control
       WHERE control_id=1 AND enabled IS TRUE
    ) THEN
      RAISE EXCEPTION 'TTL_TI_WORKSPACE_PROJECTION_CONTROL_ALREADY_ENABLED';
    END IF;
END
$backfill_guard$;

-- The exclusive advisory lock waits for source transactions that already
-- passed the trigger barrier and blocks new writes at their trigger until this
-- transaction commits. Therefore the initial population scan cannot miss a
-- write that was committed under the previous disabled state.
SELECT pg_advisory_xact_lock(731942, 21017);

-- Explicit operator-controlled activation. Until this transaction, all source
-- triggers and worker claims are no-ops even though the trigger objects exist.
UPDATE public.ucs_ti_workspace_projection_control
   SET enabled=true, updated_at=now()
 WHERE control_id=1 AND enabled=false;

DO $enqueue_existing_workspaces$
DECLARE
    v_workspace_id integer;
    v_enqueued integer := 0;
BEGIN
    FOR v_workspace_id IN
        SELECT DISTINCT workspace_id
          FROM public.ucs_claims
         WHERE workspace_id > 0
         ORDER BY workspace_id
    LOOP
        PERFORM public.ttl_ti_workspace_projection_enqueue_v1(v_workspace_id);
        v_enqueued := v_enqueued + 1;
    END LOOP;
    RAISE NOTICE 'TTL_TI_WORKSPACE_PROJECTION_BACKFILL_ENQUEUED_WORKSPACES=%', v_enqueued;
END
$enqueue_existing_workspaces$;

SELECT
    count(*) FILTER (WHERE status='PENDING') AS pending_workspaces,
    count(*) FILTER (WHERE status='RUNNING') AS running_workspaces,
    count(*) FILTER (WHERE status='READY') AS ready_workspaces,
    count(*) FILTER (WHERE status='FAILED') AS failed_workspaces,
    count(*) AS queued_workspaces
FROM public.ucs_ti_workspace_projection_refresh_queue;

COMMIT;
