-- TTL Trust Intelligence Workspace Projection v1
-- READ-ONLY STATUS. Run after backfill enqueue and during acceptance.
BEGIN READ ONLY;
SELECT
    q.workspace_id,
    q.requested_generation,
    q.completed_generation,
    q.status,
    q.attempt_count,
    q.last_error_code,
    q.requested_at,
    q.started_at,
    q.completed_at,
    q.next_attempt_at,
    h.generation AS published_generation,
    h.built_at AS projection_built_at,
    h.source_claim_inventory_count,
    h.source_projection_count,
    h.payload_sha256,
    CASE
      WHEN h.workspace_id IS NULL THEN 'NOT_BUILT'
      WHEN q.requested_generation > q.completed_generation OR q.status IN ('PENDING','RUNNING','FAILED') THEN 'STALE'
      ELSE 'CURRENT'
    END AS freshness
FROM public.ucs_ti_workspace_projection_refresh_queue q
LEFT JOIN public.ucs_ti_workspace_projection_heads h
  ON h.workspace_id=q.workspace_id
ORDER BY q.workspace_id;
COMMIT;
