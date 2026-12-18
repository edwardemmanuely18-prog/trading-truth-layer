-- TTL V2 Billing & Entitlements | Batch 3.1 | Workspace plan entitlement materialization
-- APPLY ONLY after 00_preflight_read_only.sql is reviewed and approved.
-- This migration adds a narrowly scoped SECURITY DEFINER function and one
-- idempotency index. It does not insert/update/revoke any entitlement rows,
-- does not change commercial catalogue values, and does not change runtime
-- table privileges or RLS policies.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
SET LOCAL search_path TO pg_catalog,public;

DO $ttl_b31_guard$
BEGIN
  IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN
    RAISE EXCEPTION 'TTL Batch 3.1 requires neondb / neondb_owner';
  END IF;
  IF to_regprocedure('public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer)') IS NOT NULL THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: materializer function already exists; reconcile before retrying';
  END IF;
  IF to_regclass('public.uq_ttl_contract_entitlement_grant_workspace_v2') IS NOT NULL THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: contract-grant unique index already exists; reconcile before retrying';
  END IF;
  IF has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','INSERT')
     OR has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','UPDATE')
     OR has_table_privilege('ttl_app_runtime','public.ttl_entitlement_grants_v2','DELETE') THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: API runtime must remain read-only on entitlement grants';
  END IF;
  IF NOT pg_has_role('ttl_billing_processor_worker','ttl_billing_processor','member') THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: billing processor worker is not a member of the dedicated processor capability role';
  END IF;
  IF (SELECT count(*) FROM (
       SELECT workspace_id,entitlement_key,source_reference
       FROM public.ttl_entitlement_grants_v2
       WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%'
       GROUP BY workspace_id,entitlement_key,source_reference
       HAVING count(*)>1
     ) duplicates)<>0 THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: duplicate contract grant idempotency keys already exist';
  END IF;
  IF NOT EXISTS (
    SELECT 1
    FROM public.ttl_plan_versions_v2 p
    JOIN public.ttl_products_v2 product ON product.product_key=p.product_key
    JOIN public.ttl_price_versions_v2 price ON price.plan_version_id=p.plan_version_id
    WHERE p.product_key='ttl_platform' AND p.plan_key='sandbox'
      AND p.lifecycle_status='published' AND product.lifecycle_status='published'
      AND price.lifecycle_status='published' AND price.amount_minor=0 AND price.currency='USD'
  ) THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: published zero-priced Sandbox plan is unavailable';
  END IF;
  IF to_regclass('public.ttl_billing_audit_events_v2') IS NULL
     OR to_regclass('public.ttl_billing_account_workspaces_v2') IS NULL
     OR to_regclass('public.ttl_billing_accounts_v2') IS NULL THEN
    RAISE EXCEPTION 'TTL Batch 3.1 stopped: required billing-account or audit tables are unavailable';
  END IF;
END
$ttl_b31_guard$;

CREATE UNIQUE INDEX uq_ttl_contract_entitlement_grant_workspace_v2
  ON public.ttl_entitlement_grants_v2
    (workspace_id,entitlement_key,grant_source,source_reference)
  WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%';

CREATE OR REPLACE FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(
  p_workspace_id integer,
  p_actor_user_id integer
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog','public'
SET statement_timeout TO '10s'
AS $function$
DECLARE
  v_session_user text := session_user::text;
  v_context_user_id integer;
  v_context_workspace_id integer;
  v_membership_count integer := 0;
  v_owner_assignment_count integer := 0;
  v_internal_workspace integer := 0;
  v_billing_account_id uuid;
  v_mapping_count integer := 0;
  v_active_subscription_count integer := 0;
  v_future_subscription_count integer := 0;
  v_use_future_subscription boolean := false;
  v_plan_version_id uuid;
  v_sandbox_plan_version_id uuid;
  v_subscription_id uuid;
  v_paddle_subscription_id text;
  v_subscription_status text;
  v_effective_from timestamptz;
  v_effective_until timestamptz;
  v_grant_source text;
  v_source_reference text;
  v_inserted_count integer := 0;
  v_sandbox_fallback_inserted_count integer := 0;
  v_revoked_count integer := 0;
  v_transition_count integer := 0;
  v_value_count integer := 0;
  v_now timestamptz := clock_timestamp();
  v_event_source text;
BEGIN
  IF p_workspace_id IS NULL OR p_workspace_id<1 THEN
    RAISE EXCEPTION 'workspace_id must be a positive integer' USING ERRCODE='22023';
  END IF;

  -- API calls are actor-bound to an active owner membership and a canonical
  -- owner/pre-subscription system access assignment. Billing processor calls
  -- are authenticated by the dedicated worker database login and carry no
  -- actor identity. Neither path can impersonate the other.
  IF v_session_user='ttl_app_runtime' THEN
    v_context_user_id := NULLIF(current_setting('ttl.user_id',true),'')::integer;
    v_context_workspace_id := NULLIF(current_setting('ttl.workspace_id',true),'')::integer;
    IF p_actor_user_id IS NULL
       OR v_context_user_id IS DISTINCT FROM p_actor_user_id
       OR v_context_workspace_id IS DISTINCT FROM p_workspace_id THEN
      RAISE EXCEPTION 'verified workspace owner context is required' USING ERRCODE='42501';
    END IF;
    SELECT count(*)::integer INTO v_membership_count
    FROM public.workspace_memberships wm
    WHERE wm.workspace_id=p_workspace_id
      AND wm.user_id=p_actor_user_id
      AND wm.role='owner'
      AND wm.membership_status='active';
    IF v_membership_count<>1 THEN
      RAISE EXCEPTION 'one active workspace owner membership is required' USING ERRCODE='42501';
    END IF;
    SELECT count(*)::integer INTO v_owner_assignment_count
    FROM public.workspace_member_access_assignments assignment
    JOIN public.workspace_memberships wm
      ON wm.id=assignment.membership_id
     AND wm.workspace_id=assignment.workspace_id
    WHERE assignment.workspace_id=p_workspace_id
      AND wm.user_id=p_actor_user_id
      AND assignment.status='active'
      AND (assignment.starts_at IS NULL OR assignment.starts_at<=v_now)
      AND (assignment.expires_at IS NULL OR assignment.expires_at>v_now)
      AND assignment.baseline_code IN (
        'workspace_owner_v1',
        'workspace_owner_v2',
        'customer_pre_subscription_v2'
      );
    IF v_owner_assignment_count<>1 THEN
      RAISE EXCEPTION 'one active canonical workspace owner baseline is required' USING ERRCODE='42501';
    END IF;
    v_event_source := 'system';
  ELSIF v_session_user='ttl_billing_processor_worker'
     AND pg_has_role(v_session_user,'ttl_billing_processor','member')
     AND p_actor_user_id IS NULL THEN
    v_event_source := 'system';
  ELSIF v_session_user='neondb_owner'
     AND p_actor_user_id IS NULL THEN
    v_event_source := 'system';
  ELSE
    RAISE EXCEPTION 'workspace entitlement materialization caller is not authorized' USING ERRCODE='42501';
  END IF;

  -- Preserve the platform's internal compensation baseline. Internal workspace
  -- access is explicitly managed outside customer Sandbox/paid-plan grants.
  SELECT COALESCE(w.is_internal_workspace,0)
    INTO v_internal_workspace
  FROM public.workspaces w
  WHERE w.id=p_workspace_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'workspace_not_found' USING ERRCODE='P0002';
  END IF;
  IF v_internal_workspace<>0 THEN
    RETURN jsonb_build_object(
      'workspace_id',p_workspace_id,
      'grant_source','internal_workspace',
      'plan_version_id',NULL,
      'subscription_id',NULL,
      'materialized_grants',0,
      'fallback_grants_adjusted',0,
      'skipped_internal_workspace',true
    );
  END IF;

  -- Serialize all entitlement-source transitions for this workspace.
  PERFORM pg_advisory_xact_lock(
    hashtextextended('ttl-workspace-plan-entitlements:'||p_workspace_id::text,0)
  );

  SELECT count(*)::integer
    INTO v_mapping_count
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a
    ON a.billing_account_id=m.billing_account_id
   AND a.account_status='active'
  WHERE m.workspace_id=p_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=v_now
    AND (m.effective_until IS NULL OR m.effective_until>v_now);

  IF v_mapping_count<>1 THEN
    RAISE EXCEPTION 'exactly one active workspace billing-account mapping is required' USING ERRCODE='23514';
  END IF;

  SELECT m.billing_account_id
    INTO v_billing_account_id
  FROM public.ttl_billing_account_workspaces_v2 m
  JOIN public.ttl_billing_accounts_v2 a
    ON a.billing_account_id=m.billing_account_id
   AND a.account_status='active'
  WHERE m.workspace_id=p_workspace_id
    AND m.mapping_status='active'
    AND m.effective_from<=v_now
    AND (m.effective_until IS NULL OR m.effective_until>v_now)
  FOR UPDATE OF m,a;

  -- A current paid/trial subscription (or a paid subscription within its
  -- persisted payment-recovery grace window) takes precedence over Sandbox.
  SELECT count(*)::integer
    INTO v_active_subscription_count
  FROM public.ttl_subscriptions_v2 s
  JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=s.plan_version_id
  WHERE s.billing_account_id=v_billing_account_id
    AND p.product_key='ttl_platform'
    AND (
      (
        s.subscription_status IN ('active','trialing')
        AND COALESCE(s.current_period_start,s.created_at)<=v_now
        AND (s.current_period_end IS NULL OR s.current_period_end>v_now)
      )
      OR
      (
        s.subscription_status='past_due'
        AND s.grace_period_ends_at IS NOT NULL
        AND s.grace_period_ends_at>v_now
        AND (s.current_period_start IS NULL OR s.current_period_start<=v_now)
      )
    );

  IF v_active_subscription_count>1 THEN
    RAISE EXCEPTION 'multiple_current_ttl_platform_subscriptions_require_reconciliation'
      USING ERRCODE='23514';
  END IF;

  -- If no subscription is effective now, select exactly one future-dated paid
  -- subscription. Its grants are stored with future effective_from values and
  -- the Sandbox fallback is bounded to that paid start time.
  IF v_active_subscription_count=0 THEN
    SELECT count(*)::integer
      INTO v_future_subscription_count
    FROM public.ttl_subscriptions_v2 s
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=s.plan_version_id
    WHERE s.billing_account_id=v_billing_account_id
      AND p.product_key='ttl_platform'
      AND s.subscription_status IN ('active','trialing')
      AND COALESCE(s.current_period_start,s.created_at)>v_now
      AND (s.current_period_end IS NULL OR s.current_period_end>COALESCE(s.current_period_start,s.created_at));

    IF v_future_subscription_count>1 THEN
      RAISE EXCEPTION 'multiple_future_ttl_platform_subscriptions_require_reconciliation'
        USING ERRCODE='23514';
    END IF;
    v_use_future_subscription := (v_future_subscription_count=1);
  END IF;

  IF v_active_subscription_count=1 OR v_use_future_subscription THEN
    SELECT s.plan_version_id,s.subscription_id,s.paddle_subscription_id,
           s.subscription_status,
           COALESCE(s.current_period_start,s.created_at),
           CASE WHEN s.subscription_status='past_due'
             THEN s.grace_period_ends_at
             ELSE s.current_period_end
           END
      INTO v_plan_version_id,v_subscription_id,v_paddle_subscription_id,
           v_subscription_status,v_effective_from,v_effective_until
    FROM public.ttl_subscriptions_v2 s
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=s.plan_version_id
    WHERE s.billing_account_id=v_billing_account_id
      AND p.product_key='ttl_platform'
      AND (
        (
          NOT v_use_future_subscription
          AND s.subscription_status IN ('active','trialing')
          AND COALESCE(s.current_period_start,s.created_at)<=v_now
          AND (s.current_period_end IS NULL OR s.current_period_end>v_now)
        )
        OR
        (
          NOT v_use_future_subscription
          AND s.subscription_status='past_due'
          AND s.grace_period_ends_at IS NOT NULL
          AND s.grace_period_ends_at>v_now
          AND (s.current_period_start IS NULL OR s.current_period_start<=v_now)
        )
        OR
        (
          v_use_future_subscription
          AND s.subscription_status IN ('active','trialing')
          AND COALESCE(s.current_period_start,s.created_at)>v_now
          AND (s.current_period_end IS NULL OR s.current_period_end>COALESCE(s.current_period_start,s.created_at))
        )
      )
    ORDER BY s.updated_at DESC,s.subscription_id DESC
    LIMIT 1;

    IF v_paddle_subscription_id IS NULL OR length(btrim(v_paddle_subscription_id))=0 THEN
      RAISE EXCEPTION 'effective_ttl_platform_subscription_missing_provider_reference'
        USING ERRCODE='23514';
    END IF;

    v_grant_source := 'plan_subscription';
    v_source_reference := v_paddle_subscription_id;

    -- Identify the published Sandbox version once. When the paid period is
    -- future-dated, keep only this version effective until the paid start and
    -- end any stale Sandbox-version grants now to avoid duplicate entitlements.
    IF v_use_future_subscription THEN
      SELECT p.plan_version_id
        INTO v_sandbox_plan_version_id
      FROM public.ttl_plan_versions_v2 p
      JOIN public.ttl_products_v2 product
        ON product.product_key=p.product_key
       AND product.lifecycle_status='published'
      WHERE p.product_key='ttl_platform'
        AND p.plan_key='sandbox'
        AND p.lifecycle_status='published'
        AND (p.effective_from IS NULL OR p.effective_from<=v_now)
        AND (p.effective_until IS NULL OR p.effective_until>v_now)
        AND EXISTS (
          SELECT 1
          FROM public.ttl_price_versions_v2 price
          WHERE price.plan_version_id=p.plan_version_id
            AND price.lifecycle_status='published'
            AND price.amount_minor=0
            AND price.currency='USD'
        )
      ORDER BY p.version_number DESC,p.created_at DESC
      LIMIT 1;

      IF v_sandbox_plan_version_id IS NULL THEN
        RAISE EXCEPTION 'published_zero_price_sandbox_plan_not_found'
          USING ERRCODE='23514';
      END IF;

      UPDATE public.ttl_entitlement_grants_v2
         SET grant_status='revoked',
             effective_until=CASE
               WHEN effective_from<v_now THEN v_now
               ELSE effective_from+interval '1 microsecond'
             END
       WHERE workspace_id=p_workspace_id
         AND billing_account_id=v_billing_account_id
         AND grant_source='contract'
         AND source_reference LIKE 'ttl-sandbox-v2:%'
         AND source_reference<>'ttl-sandbox-v2:'||v_sandbox_plan_version_id::text
         AND grant_status IN ('active','scheduled')
         AND (grant_status,effective_until) IS DISTINCT FROM
             ('revoked'::text,CASE
               WHEN effective_from<v_now THEN v_now
               ELSE effective_from+interval '1 microsecond'
             END);

      GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

      UPDATE public.ttl_entitlement_grants_v2
         SET grant_status='active',
             effective_until=v_effective_from
       WHERE workspace_id=p_workspace_id
         AND billing_account_id=v_billing_account_id
         AND grant_source='contract'
         AND source_reference='ttl-sandbox-v2:'||v_sandbox_plan_version_id::text
         AND grant_status IN ('active','scheduled')
         AND (grant_status,effective_until) IS DISTINCT FROM
             ('active'::text,v_effective_from);

      GET DIAGNOSTICS v_transition_count = ROW_COUNT;
      v_revoked_count := v_revoked_count + v_transition_count;
    ELSE
      UPDATE public.ttl_entitlement_grants_v2
         SET grant_status='active',
             effective_until=v_now
       WHERE workspace_id=p_workspace_id
         AND billing_account_id=v_billing_account_id
         AND grant_source='contract'
         AND source_reference LIKE 'ttl-sandbox-v2:%'
         AND grant_status IN ('active','scheduled')
         AND (grant_status,effective_until) IS DISTINCT FROM
             ('active'::text,v_now);

      GET DIAGNOSTICS v_revoked_count = ROW_COUNT;
    END IF;

    -- Only the current TTL Platform subscription may remain active. Stale
    -- subscriptions for this product are revoked; unrelated billing products
    -- and manual compensation grants are untouched.
    UPDATE public.ttl_entitlement_grants_v2 g
       SET grant_status='revoked',
           effective_until=CASE
             WHEN g.effective_from<v_now THEN v_now
             ELSE g.effective_from+interval '1 microsecond'
           END
     WHERE g.workspace_id=p_workspace_id
       AND g.billing_account_id=v_billing_account_id
       AND g.grant_source='plan_subscription'
       AND g.grant_status IN ('active','scheduled')
       AND g.source_reference<>v_source_reference
       AND EXISTS (
         SELECT 1
         FROM public.ttl_subscriptions_v2 old_s
         JOIN public.ttl_plan_versions_v2 old_p ON old_p.plan_version_id=old_s.plan_version_id
         WHERE old_s.paddle_subscription_id=g.source_reference
           AND old_s.billing_account_id=v_billing_account_id
           AND old_p.product_key='ttl_platform'
       );

    SELECT count(*)::integer INTO v_value_count
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
    WHERE pev.plan_version_id=v_plan_version_id
      AND pev.proposal_status='approved'
      AND d.lifecycle_status='active'
      AND (
        d.enforcement_class NOT IN ('page_access','operation','quota')
        OR EXISTS (
          SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
          WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
        )
      )
      AND CASE d.value_type
        WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
        WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
          AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
        WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
        WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
        WHEN 'json' THEN true
        ELSE false
      END;

    -- Remove stale values from this exact source when a newer approved plan
    -- version no longer contains the key or no longer validates its mapping.
    UPDATE public.ttl_entitlement_grants_v2 g
       SET grant_status='revoked',
           effective_until=CASE
             WHEN g.effective_from<v_now THEN v_now
             ELSE g.effective_from+interval '1 microsecond'
           END
     WHERE g.workspace_id=p_workspace_id
       AND g.billing_account_id=v_billing_account_id
       AND g.grant_source='plan_subscription'
       AND g.source_reference=v_source_reference
       AND g.grant_status IN ('active','scheduled')
       AND NOT EXISTS (
         SELECT 1
         FROM public.ttl_plan_entitlement_values_v2 pev
         JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
         WHERE pev.plan_version_id=v_plan_version_id
           AND pev.entitlement_id=d.entitlement_id
           AND d.entitlement_key=g.entitlement_key
           AND pev.proposal_status='approved'
           AND d.lifecycle_status='active'
           AND (
             d.enforcement_class NOT IN ('page_access','operation','quota')
             OR EXISTS (
               SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
               WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
             )
           )
           AND CASE d.value_type
             WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
             WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
               AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
             WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
             WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
             WHEN 'json' THEN true
             ELSE false
           END
       );

    INSERT INTO public.ttl_entitlement_grants_v2 (
      workspace_id,billing_account_id,entitlement_key,entitlement_value,
      grant_source,source_reference,grant_status,effective_from,effective_until,created_by
    )
    SELECT p_workspace_id,v_billing_account_id,d.entitlement_key,pev.entitlement_value,
           'plan_subscription',v_source_reference,
           'active',
           v_effective_from,v_effective_until,'ttl_workspace_entitlements_v2'
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
    WHERE pev.plan_version_id=v_plan_version_id
      AND pev.proposal_status='approved'
      AND d.lifecycle_status='active'
      AND (
        d.enforcement_class NOT IN ('page_access','operation','quota')
        OR EXISTS (
          SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
          WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
        )
      )
      AND CASE d.value_type
        WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
        WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
          AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
        WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
        WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
        WHEN 'json' THEN true
        ELSE false
      END
    ON CONFLICT (workspace_id,entitlement_key,grant_source,source_reference)
      WHERE grant_source='plan_subscription' AND source_reference IS NOT NULL
    DO UPDATE SET
      billing_account_id=EXCLUDED.billing_account_id,
      entitlement_value=EXCLUDED.entitlement_value,
      grant_status='active',
      effective_from=EXCLUDED.effective_from,
      effective_until=EXCLUDED.effective_until
    WHERE ROW(
      ttl_entitlement_grants_v2.billing_account_id,
      ttl_entitlement_grants_v2.entitlement_value,
      ttl_entitlement_grants_v2.grant_status,
      ttl_entitlement_grants_v2.effective_from,
      ttl_entitlement_grants_v2.effective_until
    ) IS DISTINCT FROM ROW(
      EXCLUDED.billing_account_id,
      EXCLUDED.entitlement_value,
      EXCLUDED.grant_status,
      EXCLUDED.effective_from,
      EXCLUDED.effective_until
    );

    GET DIAGNOSTICS v_inserted_count = ROW_COUNT;

    -- A future-dated paid subscription must not remove free access today.
    -- If this workspace has not yet received Sandbox grants, provision the
    -- approved Sandbox values now and end them exactly at the paid start.
    IF v_use_future_subscription THEN
      IF v_sandbox_plan_version_id IS NULL THEN
        RAISE EXCEPTION 'published_zero_price_sandbox_plan_not_found'
          USING ERRCODE='23514';
      END IF;

      v_revoked_count := 0;
      INSERT INTO public.ttl_entitlement_grants_v2 (
        workspace_id,billing_account_id,entitlement_key,entitlement_value,
        grant_source,source_reference,grant_status,effective_from,effective_until,created_by
      )
      SELECT p_workspace_id,v_billing_account_id,d.entitlement_key,pev.entitlement_value,
             'contract','ttl-sandbox-v2:'||v_sandbox_plan_version_id::text,
             'active',v_now,v_effective_from,'ttl_workspace_entitlements_v2'
      FROM public.ttl_plan_entitlement_values_v2 pev
      JOIN public.ttl_entitlement_definitions_v2 d
        ON d.entitlement_id=pev.entitlement_id
      WHERE pev.plan_version_id=v_sandbox_plan_version_id
        AND pev.proposal_status='approved'
        AND d.lifecycle_status='active'
        AND (
          d.enforcement_class NOT IN ('page_access','operation','quota')
          OR EXISTS (
            SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
            WHERE rm.entitlement_id=d.entitlement_id
              AND rm.mapping_status='validated'
          )
        )
        AND CASE d.value_type
          WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
          WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
            AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)
    -- subscription grants before restoring the published free Sandbox offer.
    UPDATE public.ttl_entitlement_grants_v2 g
       SET grant_status='revoked',
           effective_until=CASE
             WHEN g.effective_from<v_now THEN v_now
             ELSE g.effective_from+interval '1 microsecond'
           END
     WHERE g.workspace_id=p_workspace_id
       AND g.billing_account_id=v_billing_account_id
       AND g.grant_source='plan_subscription'
       AND g.grant_status IN ('active','scheduled')
       AND EXISTS (
         SELECT 1
         FROM public.ttl_subscriptions_v2 old_s
         JOIN public.ttl_plan_versions_v2 old_p ON old_p.plan_version_id=old_s.plan_version_id
         WHERE old_s.paddle_subscription_id=g.source_reference
           AND old_s.billing_account_id=v_billing_account_id
           AND old_p.product_key='ttl_platform'
       );

    SELECT p.plan_version_id
      INTO v_plan_version_id
    FROM public.ttl_plan_versions_v2 p
    JOIN public.ttl_products_v2 product
      ON product.product_key=p.product_key AND product.lifecycle_status='published'
    WHERE p.product_key='ttl_platform'
      AND p.plan_key='sandbox'
      AND p.lifecycle_status='published'
      AND (p.effective_from IS NULL OR p.effective_from<=v_now)
      AND (p.effective_until IS NULL OR p.effective_until>v_now)
      AND EXISTS (
        SELECT 1 FROM public.ttl_price_versions_v2 price
        WHERE price.plan_version_id=p.plan_version_id
          AND price.lifecycle_status='published'
          AND price.amount_minor=0
          AND price.currency='USD'
      )
    ORDER BY p.version_number DESC,p.created_at DESC
    LIMIT 1;

    IF v_plan_version_id IS NULL THEN
      RAISE EXCEPTION 'published_zero_price_sandbox_plan_not_found' USING ERRCODE='23514';
    END IF;

    v_grant_source := 'contract';
    v_source_reference := 'ttl-sandbox-v2:'||v_plan_version_id::text;
    v_effective_from := v_now;
    v_effective_until := NULL;
    v_subscription_id := NULL;

    UPDATE public.ttl_entitlement_grants_v2
       SET grant_status='revoked',
           effective_until=CASE
             WHEN effective_from<v_now THEN v_now
             ELSE effective_from+interval '1 microsecond'
           END
     WHERE workspace_id=p_workspace_id
       AND billing_account_id=v_billing_account_id
       AND grant_source='contract'
       AND source_reference LIKE 'ttl-sandbox-v2:%'
       AND source_reference<>v_source_reference
       AND grant_status IN ('active','scheduled');

    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    SELECT count(*)::integer INTO v_value_count
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
    WHERE pev.plan_version_id=v_plan_version_id
      AND pev.proposal_status='approved'
      AND d.lifecycle_status='active'
      AND (
        d.enforcement_class NOT IN ('page_access','operation','quota')
        OR EXISTS (
          SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
          WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
        )
      )
      AND CASE d.value_type
        WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
        WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
          AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
        WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
        WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
        WHEN 'json' THEN true
        ELSE false
      END;

    INSERT INTO public.ttl_entitlement_grants_v2 (
      workspace_id,billing_account_id,entitlement_key,entitlement_value,
      grant_source,source_reference,grant_status,effective_from,effective_until,created_by
    )
    SELECT p_workspace_id,v_billing_account_id,d.entitlement_key,pev.entitlement_value,
           'contract',v_source_reference,'active',v_now,NULL,'ttl_workspace_entitlements_v2'
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
    WHERE pev.plan_version_id=v_plan_version_id
      AND pev.proposal_status='approved'
      AND d.lifecycle_status='active'
      AND (
        d.enforcement_class NOT IN ('page_access','operation','quota')
        OR EXISTS (
          SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
          WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
        )
      )
      AND CASE d.value_type
        WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
        WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
          AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
        WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
        WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
        WHEN 'json' THEN true
        ELSE false
      END
    ON CONFLICT (workspace_id,entitlement_key,grant_source,source_reference)
      WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%'
      AND NOT EXISTS (
        SELECT 1
        FROM public.ttl_entitlement_grants_v2 existing
        WHERE existing.workspace_id=p_workspace_id
          AND existing.entitlement_key=d.entitlement_key
          AND existing.grant_status='active'
          AND existing.effective_from<=v_now
          AND (existing.effective_until IS NULL OR existing.effective_until>v_now)
          AND NOT (
            existing.grant_source='contract'
            AND existing.source_reference=v_source_reference
          )
      )
    ON CONFLICT (workspace_id,entitlement_key,grant_source,source_reference)
      WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%'
    DO UPDATE SET
      billing_account_id=EXCLUDED.billing_account_id,
      entitlement_value=EXCLUDED.entitlement_value,
      grant_status='active',
      effective_from=EXCLUDED.effective_from,
      effective_until=NULL
    WHERE ROW(
      ttl_entitlement_grants_v2.billing_account_id,
      ttl_entitlement_grants_v2.entitlement_value,
      ttl_entitlement_grants_v2.grant_status,
      ttl_entitlement_grants_v2.effective_from,
      ttl_entitlement_grants_v2.effective_until
    ) IS DISTINCT FROM ROW(
      EXCLUDED.billing_account_id,
      EXCLUDED.entitlement_value,
      EXCLUDED.grant_status,
      EXCLUDED.effective_from,
      EXCLUDED.effective_until
    );

    GET DIAGNOSTICS v_inserted_count = ROW_COUNT;
  END IF;

  IF v_inserted_count>0 OR v_revoked_count>0 THEN
    INSERT INTO public.ttl_billing_audit_events_v2 (
      billing_account_id,workspace_id,actor_user_id,event_key,event_source,event_details,occurred_at
    ) VALUES (
      v_billing_account_id,p_workspace_id,
      CASE WHEN v_session_user='ttl_app_runtime' THEN p_actor_user_id ELSE NULL END,
      'workspace_entitlements_materialized',
      'system',
      jsonb_build_object(
        'invocation_context',CASE
          WHEN v_session_user='ttl_app_runtime' THEN 'workspace_provisioning'
          WHEN v_session_user='ttl_billing_processor_worker' THEN 'billing_processor'
          ELSE 'database_owner_reconciliation'
        END,
        'grant_source',v_grant_source,
        'source_reference',v_source_reference,
        'plan_version_id',v_plan_version_id,
        'subscription_id',v_subscription_id,
        'materialized_grants',v_inserted_count,
        'fallback_grants_adjusted',v_revoked_count
      ),
      v_now
    );
  END IF;

  RETURN jsonb_build_object(
    'workspace_id',p_workspace_id,
    'billing_account_id',v_billing_account_id,
    'grant_source',v_grant_source,
    'source_reference',v_source_reference,
    'plan_version_id',v_plan_version_id,
    'subscription_id',v_subscription_id,
    'materialized_grants',v_inserted_count,
    'fallback_grants_adjusted',v_revoked_count,
    'eligible_plan_values',v_value_count,
    'skipped_internal_workspace',false
  );
END;
$function$;

ALTER FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) TO ttl_billing_processor;

COMMIT;
)
          WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
          WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
          WHEN 'json' THEN true
          ELSE false
        END
        AND NOT EXISTS (
          SELECT 1
          FROM public.ttl_entitlement_grants_v2 existing
          WHERE existing.workspace_id=p_workspace_id
            AND existing.entitlement_key=d.entitlement_key
            AND existing.grant_status='active'
            AND existing.effective_from<=v_now
            AND (existing.effective_until IS NULL OR existing.effective_until>v_now)
            AND NOT (
              existing.grant_source='contract'
              AND existing.source_reference LIKE 'ttl-sandbox-v2:%'
            )
        )
      ON CONFLICT (workspace_id,entitlement_key,grant_source,source_reference)
        WHERE grant_source='contract'
          AND source_reference LIKE 'ttl-sandbox-v2:%'
      DO UPDATE SET
        billing_account_id=EXCLUDED.billing_account_id,
        entitlement_value=EXCLUDED.entitlement_value,
        grant_status='active',
        effective_from=EXCLUDED.effective_from,
        effective_until=EXCLUDED.effective_until
      WHERE ROW(
        ttl_entitlement_grants_v2.billing_account_id,
        ttl_entitlement_grants_v2.entitlement_value,
        ttl_entitlement_grants_v2.grant_status,
        ttl_entitlement_grants_v2.effective_from,
        ttl_entitlement_grants_v2.effective_until
      ) IS DISTINCT FROM ROW(
        EXCLUDED.billing_account_id,
        EXCLUDED.entitlement_value,
        EXCLUDED.grant_status,
        EXCLUDED.effective_from,
        EXCLUDED.effective_until
      );

      GET DIAGNOSTICS v_sandbox_fallback_inserted_count = ROW_COUNT;
      v_inserted_count := v_inserted_count + v_sandbox_fallback_inserted_count;
    END IF;
  ELSE
    -- No effective paid subscription. Revoke any stale TTL Platform paid
    -- subscription grants before restoring the published free Sandbox offer.
    UPDATE public.ttl_entitlement_grants_v2 g
       SET grant_status='revoked',
           effective_until=CASE
             WHEN g.effective_from<v_now THEN v_now
             ELSE g.effective_from+interval '1 microsecond'
           END
     WHERE g.workspace_id=p_workspace_id
       AND g.billing_account_id=v_billing_account_id
       AND g.grant_source='plan_subscription'
       AND g.grant_status IN ('active','scheduled')
       AND EXISTS (
         SELECT 1
         FROM public.ttl_subscriptions_v2 old_s
         JOIN public.ttl_plan_versions_v2 old_p ON old_p.plan_version_id=old_s.plan_version_id
         WHERE old_s.paddle_subscription_id=g.source_reference
           AND old_s.billing_account_id=v_billing_account_id
           AND old_p.product_key='ttl_platform'
       );

    SELECT p.plan_version_id
      INTO v_plan_version_id
    FROM public.ttl_plan_versions_v2 p
    JOIN public.ttl_products_v2 product
      ON product.product_key=p.product_key AND product.lifecycle_status='published'
    WHERE p.product_key='ttl_platform'
      AND p.plan_key='sandbox'
      AND p.lifecycle_status='published'
      AND (p.effective_from IS NULL OR p.effective_from<=v_now)
      AND (p.effective_until IS NULL OR p.effective_until>v_now)
      AND EXISTS (
        SELECT 1 FROM public.ttl_price_versions_v2 price
        WHERE price.plan_version_id=p.plan_version_id
          AND price.lifecycle_status='published'
          AND price.amount_minor=0
          AND price.currency='USD'
      )
    ORDER BY p.version_number DESC,p.created_at DESC
    LIMIT 1;

    IF v_plan_version_id IS NULL THEN
      RAISE EXCEPTION 'published_zero_price_sandbox_plan_not_found' USING ERRCODE='23514';
    END IF;

    v_grant_source := 'contract';
    v_source_reference := 'ttl-sandbox-v2:'||v_plan_version_id::text;
    v_effective_from := v_now;
    v_effective_until := NULL;
    v_subscription_id := NULL;

    UPDATE public.ttl_entitlement_grants_v2
       SET grant_status='revoked',
           effective_until=CASE
             WHEN effective_from<v_now THEN v_now
             ELSE effective_from+interval '1 microsecond'
           END
     WHERE workspace_id=p_workspace_id
       AND billing_account_id=v_billing_account_id
       AND grant_source='contract'
       AND source_reference LIKE 'ttl-sandbox-v2:%'
       AND source_reference<>v_source_reference
       AND grant_status IN ('active','scheduled');

    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    SELECT count(*)::integer INTO v_value_count
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
    WHERE pev.plan_version_id=v_plan_version_id
      AND pev.proposal_status='approved'
      AND d.lifecycle_status='active'
      AND (
        d.enforcement_class NOT IN ('page_access','operation','quota')
        OR EXISTS (
          SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
          WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
        )
      )
      AND CASE d.value_type
        WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
        WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
          AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
        WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
        WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
        WHEN 'json' THEN true
        ELSE false
      END;

    INSERT INTO public.ttl_entitlement_grants_v2 (
      workspace_id,billing_account_id,entitlement_key,entitlement_value,
      grant_source,source_reference,grant_status,effective_from,effective_until,created_by
    )
    SELECT p_workspace_id,v_billing_account_id,d.entitlement_key,pev.entitlement_value,
           'contract',v_source_reference,'active',v_now,NULL,'ttl_workspace_entitlements_v2'
    FROM public.ttl_plan_entitlement_values_v2 pev
    JOIN public.ttl_entitlement_definitions_v2 d ON d.entitlement_id=pev.entitlement_id
    WHERE pev.plan_version_id=v_plan_version_id
      AND pev.proposal_status='approved'
      AND d.lifecycle_status='active'
      AND (
        d.enforcement_class NOT IN ('page_access','operation','quota')
        OR EXISTS (
          SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 rm
          WHERE rm.entitlement_id=d.entitlement_id AND rm.mapping_status='validated'
        )
      )
      AND CASE d.value_type
        WHEN 'boolean' THEN jsonb_typeof(pev.entitlement_value)='boolean'
        WHEN 'integer' THEN jsonb_typeof(pev.entitlement_value)='number'
          AND (pev.entitlement_value::text ~ '^-?(0|[1-9][0-9]*)$')
        WHEN 'numeric' THEN jsonb_typeof(pev.entitlement_value)='number'
        WHEN 'text' THEN jsonb_typeof(pev.entitlement_value)='string'
        WHEN 'json' THEN true
        ELSE false
      END
    ON CONFLICT (workspace_id,entitlement_key,grant_source,source_reference)
      WHERE grant_source='contract' AND source_reference LIKE 'ttl-sandbox-v2:%'
    DO UPDATE SET
      billing_account_id=EXCLUDED.billing_account_id,
      entitlement_value=EXCLUDED.entitlement_value,
      grant_status='active',
      effective_from=EXCLUDED.effective_from,
      effective_until=NULL;

    GET DIAGNOSTICS v_inserted_count = ROW_COUNT;
  END IF;

  IF v_inserted_count>0 OR v_revoked_count>0 THEN
    INSERT INTO public.ttl_billing_audit_events_v2 (
      billing_account_id,workspace_id,actor_user_id,event_key,event_source,event_details,occurred_at
    ) VALUES (
      v_billing_account_id,p_workspace_id,
      CASE WHEN v_session_user='ttl_app_runtime' THEN p_actor_user_id ELSE NULL END,
      'workspace_entitlements_materialized',
      'system',
      jsonb_build_object(
        'invocation_context',CASE
          WHEN v_session_user='ttl_app_runtime' THEN 'workspace_provisioning'
          WHEN v_session_user='ttl_billing_processor_worker' THEN 'billing_processor'
          ELSE 'database_owner_reconciliation'
        END,
        'grant_source',v_grant_source,
        'source_reference',v_source_reference,
        'plan_version_id',v_plan_version_id,
        'subscription_id',v_subscription_id,
        'materialized_grants',v_inserted_count,
        'fallback_grants_adjusted',v_revoked_count
      ),
      v_now
    );
  END IF;

  RETURN jsonb_build_object(
    'workspace_id',p_workspace_id,
    'billing_account_id',v_billing_account_id,
    'grant_source',v_grant_source,
    'source_reference',v_source_reference,
    'plan_version_id',v_plan_version_id,
    'subscription_id',v_subscription_id,
    'materialized_grants',v_inserted_count,
    'fallback_grants_adjusted',v_revoked_count,
    'eligible_plan_values',v_value_count,
    'skipped_internal_workspace',false
  );
END;
$function$;

ALTER FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer)
  OWNER TO neondb_owner;
REVOKE ALL ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_materialize_workspace_plan_entitlements_v2(integer,integer) TO ttl_billing_processor;

COMMIT;
