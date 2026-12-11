-- TTL Batch 3 / Sandbox no-checkout publication exception.
-- Target only: project delicate-cake-62865462, branch br-tiny-night-aln5l5c9,
-- database neondb, role neondb_owner.
-- Additive publication-rule correction. No rows, plans, prices, Paddle IDs,
-- grants, subscriptions or feature flags are seeded or activated by this script.

BEGIN;

DO $preflight$
DECLARE
  v_plan_versions integer;
  v_price_versions integer;
  v_published_plans integer;
  v_published_prices integer;
  v_sandbox_valid integer;
  v_paid_valid integer;
  v_reserved_ptl integer;
  v_reserved_ptl_values integer;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'wrong_database_for_sandbox_publication_rule: expected neondb, got %', current_database();
  END IF;
  IF current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'wrong_role_for_sandbox_publication_rule: expected neondb_owner, got %', current_user;
  END IF;

  SELECT count(*) INTO v_plan_versions
  FROM public.ttl_plan_versions_v2
  WHERE product_key='ttl_platform' AND version_number=1
    AND plan_key IN ('sandbox','professional','firm','institutional');

  SELECT count(*) INTO v_price_versions
  FROM public.ttl_price_versions_v2 pv
  JOIN public.ttl_plan_versions_v2 p USING(plan_version_id)
  WHERE p.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key IN ('sandbox','professional','firm','institutional');

  SELECT count(*) INTO v_published_plans
  FROM public.ttl_plan_versions_v2
  WHERE product_key='ttl_platform' AND version_number=1
    AND lifecycle_status='published';

  SELECT count(*) INTO v_published_prices
  FROM public.ttl_price_versions_v2 pv
  JOIN public.ttl_plan_versions_v2 p USING(plan_version_id)
  WHERE p.product_key='ttl_platform' AND p.version_number=1
    AND pv.lifecycle_status='published';

  SELECT count(*) INTO v_sandbox_valid
  FROM public.ttl_price_versions_v2 pv
  JOIN public.ttl_plan_versions_v2 p USING(plan_version_id)
  WHERE p.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key='sandbox'
    AND pv.currency='USD'
    AND pv.amount_minor=0
    AND pv.paddle_price_id IS NULL
    AND pv.billing_interval IN ('month','year');

  SELECT count(*) INTO v_paid_valid
  FROM public.ttl_price_versions_v2 pv
  JOIN public.ttl_plan_versions_v2 p USING(plan_version_id)
  WHERE p.product_key='ttl_platform' AND p.version_number=1
    AND (
      (p.plan_key='professional' AND pv.billing_interval='month'
        AND pv.currency='USD' AND pv.amount_minor=4900
        AND pv.paddle_price_id='pri_01m7tsw3kn68h8h2k2mgj764v6')
      OR (p.plan_key='professional' AND pv.billing_interval='year'
        AND pv.currency='USD' AND pv.amount_minor=49000
        AND pv.paddle_price_id='pri_01m7tsyp5hgrz1crddat5kcv24')
      OR (p.plan_key='firm' AND pv.billing_interval='month'
        AND pv.currency='USD' AND pv.amount_minor=24900
        AND pv.paddle_price_id='pri_01m7tt2ksxwfzvbat75ky3wzb9')
      OR (p.plan_key='firm' AND pv.billing_interval='year'
        AND pv.currency='USD' AND pv.amount_minor=249000
        AND pv.paddle_price_id='pri_01m7tt48ke1ph9t6a55etyc2xk')
      OR (p.plan_key='institutional' AND pv.billing_interval='month'
        AND pv.currency='USD' AND pv.amount_minor=99900
        AND pv.paddle_price_id='pri_01m7tt73ebk55w3az4vr4vc8kz')
      OR (p.plan_key='institutional' AND pv.billing_interval='year'
        AND pv.currency='USD' AND pv.amount_minor=999000
        AND pv.paddle_price_id='pri_01m7tt8a82e2kp1xkb80n4p9zw')
    );

  SELECT count(*) INTO v_reserved_ptl
  FROM public.ttl_entitlement_definitions_v2
  WHERE lifecycle_status='reserved_not_implemented';

  SELECT count(*) INTO v_reserved_ptl_values
  FROM public.ttl_plan_entitlement_values_v2 v
  JOIN public.ttl_entitlement_definitions_v2 e USING(entitlement_id)
  WHERE e.lifecycle_status='reserved_not_implemented';

  IF v_plan_versions <> 4 OR v_price_versions <> 8
     OR v_published_plans <> 0 OR v_published_prices <> 0
     OR v_sandbox_valid <> 2 OR v_paid_valid <> 6
     OR v_reserved_ptl <> 12 OR v_reserved_ptl_values <> 0 THEN
    RAISE EXCEPTION
      'sandbox_publication_preflight_failed: plans %, prices %, published plans %, published prices %, sandbox rows %, paid rows %, reserved PTL %, reserved PTL values %',
      v_plan_versions, v_price_versions, v_published_plans, v_published_prices,
      v_sandbox_valid, v_paid_valid, v_reserved_ptl, v_reserved_ptl_values;
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_products_v2
    WHERE product_key='ttl_platform' AND lifecycle_status <> 'draft'
  ) THEN
    RAISE EXCEPTION 'sandbox_publication_preflight_expected_product_draft';
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2
    WHERE product_key='ttl_platform' AND version_number=1 AND lifecycle_status <> 'draft'
  ) THEN
    RAISE EXCEPTION 'sandbox_publication_preflight_expected_plan_versions_draft';
  END IF;

  IF EXISTS (
    SELECT 1
    FROM public.ttl_price_versions_v2 pv
    JOIN public.ttl_plan_versions_v2 p USING(plan_version_id)
    WHERE p.product_key='ttl_platform' AND p.version_number=1
      AND pv.lifecycle_status <> 'approved'
  ) THEN
    RAISE EXCEPTION 'sandbox_publication_preflight_expected_all_eight_prices_approved';
  END IF;

  IF NOT (
    (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_plan_versions_v2'::regclass)
    AND
    (SELECT relrowsecurity AND relforcerowsecurity
     FROM pg_class WHERE oid='public.ttl_price_versions_v2'::regclass)
  ) THEN
    RAISE EXCEPTION 'sandbox_publication_preflight_catalogue_rls_force_rls_required';
  END IF;
END
$preflight$;

-- A Sandbox plan can never carry a Paddle product identifier. Paid published
-- plans must continue to carry one.
ALTER TABLE public.ttl_plan_versions_v2
  DROP CONSTRAINT IF EXISTS ck_ttl_published_plan_has_paddle_product_v241;

ALTER TABLE public.ttl_plan_versions_v2
  ADD CONSTRAINT ck_ttl_published_plan_has_paddle_product_v241
  CHECK (
    lifecycle_status <> 'published'
    OR (plan_key='sandbox' AND paddle_product_id IS NULL)
    OR (plan_key<>'sandbox' AND paddle_product_id IS NOT NULL)
  );

ALTER TABLE public.ttl_plan_versions_v2
  ADD CONSTRAINT ck_ttl_sandbox_plan_has_no_paddle_product_v2
  CHECK (plan_key <> 'sandbox' OR paddle_product_id IS NULL);

-- The generic published-price check now allows zero only when no Paddle price
-- identifier is present. The trigger below binds that combination exclusively
-- to the Sandbox plan key.
ALTER TABLE public.ttl_price_versions_v2
  DROP CONSTRAINT IF EXISTS ck_ttl_published_price_complete_v2;

ALTER TABLE public.ttl_price_versions_v2
  ADD CONSTRAINT ck_ttl_published_price_complete_v2
  CHECK (
    lifecycle_status <> 'published'
    OR (
      amount_minor IS NOT NULL
      AND amount_minor >= 0
      AND (
        (amount_minor=0 AND paddle_price_id IS NULL)
        OR (amount_minor>0 AND paddle_price_id IS NOT NULL)
      )
    )
  );

CREATE OR REPLACE FUNCTION public.ttl_billing_price_plan_binding_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_plan_key text;
  v_plan_status text;
  v_paddle_product_id text;
BEGIN
  SELECT p.plan_key, p.lifecycle_status, p.paddle_product_id
    INTO v_plan_key, v_plan_status, v_paddle_product_id
  FROM public.ttl_plan_versions_v2 p
  WHERE p.plan_version_id=NEW.plan_version_id;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'billing_price_plan_version_missing';
  END IF;

  IF v_plan_key='sandbox' THEN
    IF NEW.amount_minor IS DISTINCT FROM 0
       OR NEW.currency IS DISTINCT FROM 'USD'
       OR NEW.paddle_price_id IS NOT NULL
       OR v_paddle_product_id IS NOT NULL THEN
      RAISE EXCEPTION 'sandbox_price_must_be_usd_zero_and_unlinked_to_paddle';
    END IF;
    IF v_plan_status='published' AND NEW.lifecycle_status <> 'published' THEN
      RAISE EXCEPTION 'published_sandbox_plan_requires_published_zero_price_rows';
    END IF;
  ELSE
    IF NEW.amount_minor=0 THEN
      RAISE EXCEPTION 'zero_price_is_reserved_for_sandbox_plan';
    END IF;
    IF (NEW.lifecycle_status='published' OR v_plan_status='published')
       AND (
         NEW.amount_minor IS NULL
         OR NEW.amount_minor <= 0
         OR NEW.paddle_price_id IS NULL
         OR v_paddle_product_id IS NULL
       ) THEN
      RAISE EXCEPTION 'published_paid_price_requires_positive_amount_and_paddle_product_price_ids';
    END IF;
  END IF;

  RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS trg_ttl_billing_price_plan_binding_guard_v2
  ON public.ttl_price_versions_v2;

CREATE TRIGGER trg_ttl_billing_price_plan_binding_guard_v2
  BEFORE INSERT OR UPDATE OF plan_version_id, billing_interval, currency,
    amount_minor, paddle_price_id, lifecycle_status
  ON public.ttl_price_versions_v2
  FOR EACH ROW
  EXECUTE FUNCTION public.ttl_billing_price_plan_binding_guard_v2();

-- Publication is blocked unless each plan is complete: product is published,
-- every non-reserved entitlement definition is active, every corresponding
-- plan value is approved and present, every operation/page/quota mapping is
-- exact and validated, and both billing intervals match the approved schedule.
CREATE OR REPLACE FUNCTION public.ttl_billing_plan_publication_guard_v2()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $function$
DECLARE
  v_product_status text;
  v_plan_value_count integer;
  v_unapproved_value_count integer;
  v_missing_value_count integer;
  v_reserved_value_count integer;
  v_inactive_definition_count integer;
  v_missing_or_unverified_mapping_count integer;
  v_bad_mapping_count integer;
  v_price_count integer;
  v_bad_price_count integer;
BEGIN
  IF NEW.plan_key='sandbox' AND NEW.paddle_product_id IS NOT NULL THEN
    RAISE EXCEPTION 'sandbox_plan_must_not_have_paddle_product_id';
  END IF;

  IF NEW.lifecycle_status <> 'published' THEN
    RETURN NEW;
  END IF;

  SELECT lifecycle_status INTO v_product_status
  FROM public.ttl_products_v2
  WHERE product_key=NEW.product_key;

  IF v_product_status IS DISTINCT FROM 'published' THEN
    RAISE EXCEPTION 'published_plan_requires_published_product';
  END IF;

  IF NEW.plan_key <> 'sandbox' AND NEW.paddle_product_id IS NULL THEN
    RAISE EXCEPTION 'paid_plan_requires_paddle_product_id';
  END IF;

  SELECT count(*)::integer,
         count(*) FILTER (WHERE v.proposal_status <> 'approved')::integer
    INTO v_plan_value_count, v_unapproved_value_count
  FROM public.ttl_plan_entitlement_values_v2 v
  WHERE v.plan_version_id=NEW.plan_version_id;

  SELECT count(*)::integer INTO v_missing_value_count
  FROM public.ttl_entitlement_definitions_v2 e
  WHERE e.lifecycle_status <> 'reserved_not_implemented'
    AND NOT EXISTS (
      SELECT 1 FROM public.ttl_plan_entitlement_values_v2 v
      WHERE v.plan_version_id=NEW.plan_version_id
        AND v.entitlement_id=e.entitlement_id
    );

  SELECT count(*)::integer INTO v_reserved_value_count
  FROM public.ttl_plan_entitlement_values_v2 v
  JOIN public.ttl_entitlement_definitions_v2 e USING(entitlement_id)
  WHERE v.plan_version_id=NEW.plan_version_id
    AND e.lifecycle_status='reserved_not_implemented';

  SELECT count(*)::integer INTO v_inactive_definition_count
  FROM public.ttl_entitlement_definitions_v2 e
  WHERE e.lifecycle_status <> 'reserved_not_implemented'
    AND e.lifecycle_status <> 'active';

  SELECT count(*)::integer INTO v_missing_or_unverified_mapping_count
  FROM public.ttl_entitlement_definitions_v2 e
  WHERE e.lifecycle_status='active'
    AND e.enforcement_class IN ('operation','page_access','quota')
    AND (
      NOT EXISTS (
        SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 m
        WHERE m.entitlement_id=e.entitlement_id
          AND m.mapping_status='validated'
      )
      OR EXISTS (
        SELECT 1 FROM public.ttl_entitlement_resource_mappings_v2 m
        WHERE m.entitlement_id=e.entitlement_id
          AND m.mapping_status <> 'validated'
      )
    );

  SELECT count(*)::integer INTO v_price_count
  FROM public.ttl_price_versions_v2 pv
  WHERE pv.plan_version_id=NEW.plan_version_id;

  IF NEW.plan_key='sandbox' THEN
    SELECT count(*)::integer INTO v_bad_price_count
    FROM public.ttl_price_versions_v2 pv
    WHERE pv.plan_version_id=NEW.plan_version_id
      AND NOT (
        pv.lifecycle_status='published'
        AND pv.currency='USD'
        AND pv.amount_minor=0
        AND pv.paddle_price_id IS NULL
        AND pv.billing_interval IN ('month','year')
      );
  ELSE
    SELECT count(*)::integer INTO v_bad_price_count
    FROM public.ttl_price_versions_v2 pv
    WHERE pv.plan_version_id=NEW.plan_version_id
      AND NOT (
        pv.lifecycle_status='published'
        AND pv.currency='USD'
        AND pv.paddle_price_id IS NOT NULL
        AND (
          (NEW.plan_key='professional' AND pv.billing_interval='month' AND pv.amount_minor=4900)
          OR (NEW.plan_key='professional' AND pv.billing_interval='year' AND pv.amount_minor=49000)
          OR (NEW.plan_key='firm' AND pv.billing_interval='month' AND pv.amount_minor=24900)
          OR (NEW.plan_key='firm' AND pv.billing_interval='year' AND pv.amount_minor=249000)
          OR (NEW.plan_key='institutional' AND pv.billing_interval='month' AND pv.amount_minor=99900)
          OR (NEW.plan_key='institutional' AND pv.billing_interval='year' AND pv.amount_minor=999000)
        )
      );
  END IF;

  IF v_plan_value_count <> 150
     OR v_unapproved_value_count <> 0
     OR v_missing_value_count <> 0
     OR v_reserved_value_count <> 0
     OR v_inactive_definition_count <> 0
     OR v_missing_or_unverified_mapping_count <> 0
     OR v_price_count <> 2
     OR v_bad_price_count <> 0 THEN
    RAISE EXCEPTION
      'commercial_plan_publication_gate_failed: plan %, values %, unapproved %, missing %, reserved %, inactive definitions %, bad mappings %, prices %, bad prices %',
      NEW.plan_key, v_plan_value_count, v_unapproved_value_count, v_missing_value_count,
      v_reserved_value_count, v_inactive_definition_count,
      v_missing_or_unverified_mapping_count, v_price_count, v_bad_price_count;
  END IF;

  IF NEW.plan_key='sandbox'
     AND (
       SELECT count(DISTINCT pv.billing_interval)
       FROM public.ttl_price_versions_v2 pv
       WHERE pv.plan_version_id=NEW.plan_version_id
     ) <> 2 THEN
    RAISE EXCEPTION 'sandbox_publication_requires_monthly_and_annual_zero_price_rows';
  END IF;

  IF NEW.plan_key <> 'sandbox'
     AND (
       SELECT count(DISTINCT pv.billing_interval)
       FROM public.ttl_price_versions_v2 pv
       WHERE pv.plan_version_id=NEW.plan_version_id
     ) <> 2 THEN
    RAISE EXCEPTION 'paid_plan_publication_requires_monthly_and_annual_price_rows';
  END IF;

  RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS trg_ttl_billing_plan_publication_guard_v2
  ON public.ttl_plan_versions_v2;

CREATE TRIGGER trg_ttl_billing_plan_publication_guard_v2
  BEFORE INSERT OR UPDATE OF product_key, plan_key, lifecycle_status,
    paddle_product_id, plan_version_id
  ON public.ttl_plan_versions_v2
  FOR EACH ROW
  EXECUTE FUNCTION public.ttl_billing_plan_publication_guard_v2();

COMMIT;
