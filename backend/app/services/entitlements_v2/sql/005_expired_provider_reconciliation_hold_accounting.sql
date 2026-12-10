-- TTL Batch 2: retain unresolved unknown-after-send reservations in account capacity.
-- Narrow exception: the dispatch must have started before reservation expiry,
-- remain in reconciliation_hold, and retain an outbox in reconciliation_required.
-- Function owner, SECURITY DEFINER, fixed search_path and grants are preserved.

CREATE OR REPLACE FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(
  p_exclude_reservation_id uuid
) RETURNS numeric
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $ttl_sum_account_workspace_reservations$
DECLARE
  v_workspace_id integer;
  v_user_id integer;
  v_billing_account_id uuid;
  v_account_status text;
  v_mapping_count integer;
  v_reserved numeric;
BEGIN
  v_workspace_id := NULLIF(current_setting('ttl.workspace_id', true), '')::integer;
  v_user_id := NULLIF(current_setting('ttl.user_id', true), '')::integer;
  IF v_workspace_id IS NULL OR v_user_id IS NULL THEN
    RAISE EXCEPTION 'verified workspace context is required' USING ERRCODE='42501';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.workspace_memberships wm
    WHERE wm.workspace_id=v_workspace_id
      AND wm.user_id=v_user_id
      AND wm.membership_status='active'
  ) THEN
    RAISE EXCEPTION 'active workspace membership is required' USING ERRCODE='42501';
  END IF;
  SELECT count(*)::integer
  INTO v_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  WHERE m.workspace_id=v_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  IF v_mapping_count <> 1 THEN
    RAISE EXCEPTION 'exactly one active billing account mapping is required' USING ERRCODE='42501';
  END IF;
  SELECT m.billing_account_id, a.account_status
  INTO v_billing_account_id, v_account_status
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a ON a.billing_account_id=m.billing_account_id
  WHERE m.workspace_id=v_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=now()
    AND (m.effective_until IS NULL OR m.effective_until>now());
  IF v_billing_account_id IS NULL OR v_account_status <> 'active' THEN
    RAISE EXCEPTION 'active billing account mapping to an active account is required' USING ERRCODE='42501';
  END IF;

  -- A caller may exclude only the reservation it is finalizing in its own
  -- workspace. An expired row is eligible only while an exact, pre-expiry
  -- provider dispatch remains unresolved and held for reconciliation.
  IF p_exclude_reservation_id IS NOT NULL AND NOT EXISTS (
    SELECT 1
    FROM public.ttl_usage_reservations_v2 own_reservation
    WHERE own_reservation.usage_reservation_id=p_exclude_reservation_id
      AND own_reservation.workspace_id=v_workspace_id
      AND own_reservation.billing_account_id=v_billing_account_id
      AND own_reservation.quota_key='quota.workspaces'
      AND own_reservation.reservation_status='reserved'
      AND (
        own_reservation.expires_at>now()
        OR EXISTS (
          SELECT 1
          FROM public.ttl_external_dispatch_attempts_v2 a
          JOIN public.ttl_external_dispatch_outbox_v2 o
            ON o.workspace_id=a.workspace_id
           AND o.outbox_event_id=a.outbox_event_id
          WHERE a.workspace_id=own_reservation.workspace_id
            AND a.usage_reservation_id=own_reservation.usage_reservation_id
            AND a.attempt_status = 'unknown_after_send'
            AND a.metering_status = 'reconciliation_hold'
            AND a.dispatch_started_at IS NOT NULL
            AND a.dispatch_started_at <= own_reservation.expires_at
            AND o.dispatch_status = 'reconciliation_required'
        )
      )
      AND own_reservation.window_start=timestamptz '1970-01-01 00:00:00+00'
      AND own_reservation.window_end=timestamptz '9999-12-31 23:59:59+00'
  ) THEN
    RAISE EXCEPTION 'excluded reservation must be an active quota.workspaces reservation or a verified expired reconciliation hold in the caller workspace'
      USING ERRCODE='42501';
  END IF;

  -- Expired reservations continue to consume account capacity only while
  -- their linked external side effect is genuinely unresolved. Once
  -- reconciled_sent, reconciled_not_sent, released, committed or dead-lettered,
  -- the row no longer qualifies for this hold exception.
  SELECT COALESCE(SUM(r.requested_quantity),0)::numeric
  INTO v_reserved
  FROM public.ttl_usage_reservations_v2 r
  WHERE r.billing_account_id=v_billing_account_id
    AND r.quota_key='quota.workspaces'
    AND r.reservation_status='reserved'
    AND (
      r.expires_at>now()
      OR EXISTS (
        SELECT 1
        FROM public.ttl_external_dispatch_attempts_v2 a
        JOIN public.ttl_external_dispatch_outbox_v2 o
          ON o.workspace_id=a.workspace_id
         AND o.outbox_event_id=a.outbox_event_id
        WHERE a.workspace_id=r.workspace_id
          AND a.usage_reservation_id=r.usage_reservation_id
          AND a.attempt_status = 'unknown_after_send'
          AND a.metering_status = 'reconciliation_hold'
          AND a.dispatch_started_at IS NOT NULL
          AND a.dispatch_started_at <= r.expires_at
          AND o.dispatch_status = 'reconciliation_required'
      )
    )
    AND r.window_start=timestamptz '1970-01-01 00:00:00+00'
    AND r.window_end=timestamptz '9999-12-31 23:59:59+00'
    AND (p_exclude_reservation_id IS NULL OR r.usage_reservation_id<>p_exclude_reservation_id);
  RETURN v_reserved;
END
$ttl_sum_account_workspace_reservations$;

REVOKE ALL ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_entitlements_v22_sum_account_workspace_reservations(uuid) TO ttl_app_runtime;
