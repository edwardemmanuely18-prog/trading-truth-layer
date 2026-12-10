-- TTL B2B2 | Read-only data-integrity diagnostic
-- Target: ttl244_acceptance as neondb_owner
-- Purpose: identify workspace/account mapping anomalies and validate the
-- existing quota.workspaces grant/reservation prerequisites before B2B2 apply.
-- This script performs SELECT-only inspection inside a read-only transaction.

BEGIN TRANSACTION READ ONLY;
SET LOCAL search_path TO pg_catalog, public;
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
  IF current_database() <> 'ttl244_acceptance'
     OR current_user <> 'neondb_owner'
     OR current_setting('neon.branch_id', true) IS DISTINCT FROM 'br-silent-frog-al7t2dse'
     OR current_setting('transaction_read_only') <> 'on' THEN
    RAISE EXCEPTION
      'Diagnostic requires branch br-silent-frog-al7t2dse, database ttl244_acceptance, role neondb_owner, and a read-only transaction';
  END IF;
END
$guard$;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('neon.branch_id', true) AS branch_id,
       current_setting('transaction_read_only') AS transaction_read_only;

-- RESULT 1: Every workspace and its complete billing-account mapping history.
-- The effective mapping count must be exactly one for a workspace used as
-- the source workspace for shared-account provisioning.
SELECT
  w.id AS workspace_id,
  w.name AS workspace_name,
  w.is_internal_workspace,
  w.created_at AS workspace_created_at,
  COUNT(m.account_workspace_id) FILTER (
    WHERE m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
  ) AS effective_active_mapping_count,
  COALESCE(
    jsonb_agg(
      jsonb_build_object(
        'account_workspace_id', m.account_workspace_id,
        'billing_account_id', m.billing_account_id,
        'account_type', a.account_type,
        'account_status', a.account_status,
        'mapping_status', m.mapping_status,
        'effective_from', m.effective_from,
        'effective_until', m.effective_until,
        'currently_effective', (
          m.mapping_status = 'active'
          AND m.effective_from <= now()
          AND (m.effective_until IS NULL OR m.effective_until > now())
        )
      ) ORDER BY m.effective_from DESC
    ) FILTER (WHERE m.account_workspace_id IS NOT NULL),
    '[]'::jsonb
  ) AS mapping_history
FROM public.workspaces w
LEFT JOIN public.ttl_billing_account_workspaces_v2 m
  ON m.workspace_id = w.id
LEFT JOIN public.ttl_billing_accounts_v2 a
  ON a.billing_account_id = m.billing_account_id
GROUP BY w.id, w.name, w.is_internal_workspace, w.created_at
ORDER BY w.id;

-- RESULT 2: Billing accounts and the number of currently effective mappings.
SELECT
  a.billing_account_id,
  a.account_type,
  a.account_label,
  a.account_status,
  COUNT(m.account_workspace_id) FILTER (
    WHERE m.mapping_status = 'active'
      AND m.effective_from <= now()
      AND (m.effective_until IS NULL OR m.effective_until > now())
  ) AS effective_workspace_count,
  COUNT(m.account_workspace_id) AS total_mapping_history_rows
FROM public.ttl_billing_accounts_v2 a
LEFT JOIN public.ttl_billing_account_workspaces_v2 m
  ON m.billing_account_id = a.billing_account_id
GROUP BY a.billing_account_id, a.account_type, a.account_label, a.account_status
ORDER BY a.billing_account_id;

-- RESULT 3: Exact quota.workspaces grants and their definitions/mappings.
-- B2B2 expects one effective grant for the source workspace, a numeric value
-- of at least one, capacity window, active definition, and a validated
-- resource mapping. Billing account and source reference must match the
-- reservation used by the provisioning request.
SELECT
  g.workspace_id,
  g.billing_account_id,
  g.entitlement_key,
  g.grant_status,
  g.effective_from,
  g.effective_until,
  g.entitlement_value,
  g.source_reference,
  d.entitlement_type,
  d.value_type,
  d.enforcement_class,
  d.lifecycle_status,
  d.quota_window,
  (
    SELECT COUNT(*)
    FROM public.ttl_entitlement_resource_mappings_v2 rm
    WHERE rm.entitlement_id = d.entitlement_id
      AND rm.mapping_status = 'validated'
  ) AS validated_resource_mapping_count
FROM public.ttl_entitlement_grants_v2 g
JOIN public.ttl_entitlement_definitions_v2 d
  ON d.entitlement_key = g.entitlement_key
WHERE g.entitlement_key = 'quota.workspaces'
ORDER BY g.workspace_id, g.effective_from DESC;

-- RESULT 4: Reservation lifecycle evidence without dumping arbitrary metadata.
SELECT
  r.usage_reservation_id,
  r.workspace_id,
  r.billing_account_id,
  r.quota_key,
  r.operation_key,
  r.operation_reference,
  r.requested_quantity,
  r.committed_quantity,
  r.reservation_status,
  r.created_at,
  r.expires_at,
  r.window_start,
  r.window_end,
  r.reservation_metadata->>'actor_user_id' AS metadata_actor_user_id,
  r.reservation_metadata->>'grant_source_reference' AS grant_source_reference,
  r.reservation_metadata->>'reservation_version' AS reservation_version,
  r.reservation_metadata->>'created_workspace_id' AS created_workspace_id,
  r.reservation_metadata->>'source_workspace_id' AS source_workspace_id,
  r.reservation_metadata->>'shared_account_association' AS shared_account_association
FROM public.ttl_usage_reservations_v2 r
WHERE r.quota_key = 'quota.workspaces'
ORDER BY r.created_at DESC;

-- RESULT 5: Compact anomaly summary, including workspaces with zero or
-- multiple effective mappings and active accounts with no effective workspace.
WITH workspace_mapping_counts AS (
  SELECT
    w.id AS workspace_id,
    COUNT(m.account_workspace_id) FILTER (
      WHERE m.mapping_status = 'active'
        AND m.effective_from <= now()
        AND (m.effective_until IS NULL OR m.effective_until > now())
    ) AS effective_mapping_count
  FROM public.workspaces w
  LEFT JOIN public.ttl_billing_account_workspaces_v2 m
    ON m.workspace_id = w.id
  GROUP BY w.id
), account_mapping_counts AS (
  SELECT
    a.billing_account_id,
    a.account_status,
    COUNT(m.account_workspace_id) FILTER (
      WHERE m.mapping_status = 'active'
        AND m.effective_from <= now()
        AND (m.effective_until IS NULL OR m.effective_until > now())
    ) AS effective_mapping_count
  FROM public.ttl_billing_accounts_v2 a
  LEFT JOIN public.ttl_billing_account_workspaces_v2 m
    ON m.billing_account_id = a.billing_account_id
  GROUP BY a.billing_account_id, a.account_status
)
SELECT
  (SELECT COUNT(*) FROM public.workspaces) AS workspace_count,
  (SELECT COUNT(*) FROM public.ttl_billing_accounts_v2) AS billing_account_count,
  (SELECT COUNT(*) FROM workspace_mapping_counts
    WHERE effective_mapping_count = 1) AS workspaces_with_exactly_one_effective_mapping,
  (SELECT COUNT(*) FROM workspace_mapping_counts
    WHERE effective_mapping_count = 0) AS workspaces_with_no_effective_mapping,
  (SELECT COUNT(*) FROM workspace_mapping_counts
    WHERE effective_mapping_count > 1) AS workspaces_with_multiple_effective_mappings,
  (SELECT COUNT(*) FROM account_mapping_counts
    WHERE account_status = 'active' AND effective_mapping_count = 0)
      AS active_accounts_without_effective_workspace;


-- RESULT 6: B2B2 object state. Expected before apply: both objects absent.
SELECT
  to_regclass('public.ttl_workspace_billing_context_v2') AS billing_context_table,
  to_regprocedure('public.ttl_create_workspace_with_owner_in_billing_account(text,integer,uuid)')
    AS shared_account_workspace_helper;

ROLLBACK;
-- End read-only diagnostic. No database state was changed.
