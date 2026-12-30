-- Batch 2.4.4-D5 / additive retained-storage gauge expansion.
-- This function exposes only a byte aggregate for the authenticated workspace.
-- It does not expose attachment metadata, weaken RLS, or change table grants.
BEGIN;

CREATE OR REPLACE FUNCTION public.ttl_entitlements_v22_feedback_retained_storage_bytes(
  p_workspace_id integer
)
RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '5s'
AS $function$
DECLARE
  v_context_workspace_id integer;
  v_context_user_id integer;
  v_membership_count integer;
  v_retained_bytes bigint;
BEGIN
  IF p_workspace_id IS NULL OR p_workspace_id < 1 THEN
    RAISE EXCEPTION 'workspace_id must be a positive integer'
      USING ERRCODE='22023';
  END IF;

  v_context_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  v_context_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  IF v_context_workspace_id IS DISTINCT FROM p_workspace_id OR v_context_user_id IS NULL THEN
    RAISE EXCEPTION 'verified workspace context is required'
      USING ERRCODE='42501';
  END IF;

  SELECT count(*)::integer
  INTO v_membership_count
  FROM public.workspace_memberships wm
  WHERE wm.workspace_id = p_workspace_id
    AND wm.user_id = v_context_user_id
    AND wm.membership_status = 'active';
  IF v_membership_count <> 1 THEN
    RAISE EXCEPTION 'one active workspace membership is required'
      USING ERRCODE='42501';
  END IF;

  -- Quarantined bytes still consume physical capacity while scanning.
  -- Rejected/expired/purged rows are excluded only after their object cleanup
  -- has completed. Clean files remain charged while under retention or legal hold.
  SELECT COALESCE(sum(a.byte_length), 0)::bigint
  INTO v_retained_bytes
  FROM public.ttl_feedback_attachments_v1 a
  WHERE a.workspace_id = p_workspace_id
    AND (
      a.scan_status = 'QUARANTINED'
      -- A process may stop after the private object write but before the
      -- QUARANTINED state flush. Expired PENDING intents remain charged until
      -- the governed cleanup worker confirms deletion and marks them EXPIRED.
      OR (
        a.scan_status = 'PENDING'
        AND a.upload_expires_at <= clock_timestamp()
      )
      OR (
        a.scan_status = 'CLEAN'
        AND a.retention_state IN ('ACTIVE','LEGAL_HOLD','PURGE_PENDING')
      )
    );

  RETURN v_retained_bytes;
END
$function$;

REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)
  FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_feedback_retained_storage_bytes(integer)
  TO ttl_app_runtime;

COMMIT;
