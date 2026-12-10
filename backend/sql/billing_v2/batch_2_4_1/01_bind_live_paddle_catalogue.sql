-- TTL Batch 2.4.1 | Bind verified Paddle Live product/price identities to draft TTL plans.
-- Atomic, guarded, and draft-preserving. Direct Neon SQL; no Alembic.
-- Does NOT publish plans/prices, approve entitlements, create subscriptions/grants,
-- modify V1 records, alter .env values, or enable feature flags.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO public;

DO $ttl_batch_241_guard$
DECLARE
  v_plan_count integer;
  v_price_count integer;
  v_exact_amount_count integer;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'Batch 2.4.1 requires production neondb as neondb_owner';
  END IF;
  IF NOT pg_has_role(current_user, 'neon_superuser', 'MEMBER') THEN
    RAISE EXCEPTION 'Batch 2.4.1 executor is not an authorized Neon administrative member';
  END IF;
  IF to_regclass('public.ttl_products_v2') IS NULL
     OR to_regclass('public.ttl_plan_versions_v2') IS NULL
     OR to_regclass('public.ttl_price_versions_v2') IS NULL THEN
    RAISE EXCEPTION 'Batch 2.4.1 catalogue tables are missing';
  END IF;

  SELECT count(*) INTO v_plan_count
  FROM public.ttl_plan_versions_v2 p
  WHERE p.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key IN ('professional','firm','institutional')
    AND p.lifecycle_status='draft';

  SELECT count(*) INTO v_price_count
  FROM public.ttl_products_v2 prod
  JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
  JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
  WHERE prod.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key IN ('sandbox','professional','firm','institutional');

  SELECT count(*) INTO v_exact_amount_count
  FROM public.ttl_products_v2 prod
  JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
  JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
  WHERE prod.product_key='ttl_platform' AND p.version_number=1
    AND prod.lifecycle_status='draft' AND p.lifecycle_status='draft' AND pr.lifecycle_status='draft'
    AND pr.currency='USD'
    AND (
      (p.plan_key='sandbox' AND pr.amount_minor=0 AND pr.billing_interval IN ('month','year')) OR
      (p.plan_key='professional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END) OR
      (p.plan_key='firm' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END) OR
      (p.plan_key='institutional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END)
    );

  IF v_plan_count <> 3 OR v_price_count <> 8 OR v_exact_amount_count <> 8 THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: expected 3 paid draft plans, 8 draft prices and 8 exact approved amounts; found plans %, prices %, exact amounts %',
      v_plan_count, v_price_count, v_exact_amount_count;
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2 p
    WHERE p.product_key='ttl_platform' AND p.version_number=1
      AND p.plan_key IN ('professional','firm','institutional')
      AND p.lifecycle_status <> 'draft'
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: paid plan lifecycle is not draft';
  END IF;

  -- If a previous partial/alternate installation created the column, only NULL
  -- or the exact approved ID is accepted. Conflicting values stop the transaction.
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_plan_versions_v2' AND column_name='paddle_product_id'
  ) THEN
    IF EXISTS (
      SELECT 1
      FROM public.ttl_plan_versions_v2 p
      JOIN (VALUES
        ('professional','pro_01m7ts863ysq765gv873ph33ak'),
        ('firm','pro_01m7ts95g93v5nfymqsq88t6yq'),
        ('institutional','pro_01m7tsa1nehb1p66sgpy9z9ds7')
      ) AS v(plan_key, provider_product_id) ON v.plan_key=p.plan_key
      WHERE p.product_key='ttl_platform' AND p.version_number=1
        AND p.paddle_product_id IS NOT NULL
        AND p.paddle_product_id <> v.provider_product_id
    ) THEN
      RAISE EXCEPTION 'Batch 2.4.1 aborted: a paid plan already has a conflicting Paddle product ID';
    END IF;
  END IF;

  IF EXISTS (
    SELECT 1
    FROM public.ttl_products_v2 prod
    JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
    JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
    JOIN (VALUES
      ('professional','month','pri_01m7tsw3kn68h8h2k2mgj764v6'),
      ('professional','year','pri_01m7tsyp5hgrz1crddat5kcv24'),
      ('firm','month','pri_01m7tt2ksxwfzvbat75ky3wzb9'),
      ('firm','year','pri_01m7tt48ke1ph9t6a55etyc2xk'),
      ('institutional','month','pri_01m7tt73ebk55w3az4vr4vc8kz'),
      ('institutional','year','pri_01m7tt8a82e2kp1xkb80n4p9zw')
    ) AS v(plan_key,billing_interval,provider_price_id)
      ON v.plan_key=p.plan_key AND v.billing_interval=pr.billing_interval
    WHERE prod.product_key='ttl_platform' AND p.version_number=1
      AND pr.paddle_price_id IS NOT NULL
      AND pr.paddle_price_id <> v.provider_price_id
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: one or more price versions already contain a conflicting Paddle price ID';
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_price_versions_v2 pr
    WHERE pr.paddle_price_id IN (
      'pri_01m7tsw3kn68h8h2k2mgj764v6',
      'pri_01m7tsyp5hgrz1crddat5kcv24',
      'pri_01m7tt2ksxwfzvbat75ky3wzb9',
      'pri_01m7tt48ke1ph9t6a55etyc2xk',
      'pri_01m7tt73ebk55w3az4vr4vc8kz',
      'pri_01m7tt8a82e2kp1xkb80n4p9zw'
    )
    AND NOT EXISTS (
      SELECT 1
      FROM public.ttl_plan_versions_v2 p
      JOIN (VALUES
        ('professional','month','pri_01m7tsw3kn68h8h2k2mgj764v6'),
        ('professional','year','pri_01m7tsyp5hgrz1crddat5kcv24'),
        ('firm','month','pri_01m7tt2ksxwfzvbat75ky3wzb9'),
        ('firm','year','pri_01m7tt48ke1ph9t6a55etyc2xk'),
        ('institutional','month','pri_01m7tt73ebk55w3az4vr4vc8kz'),
        ('institutional','year','pri_01m7tt8a82e2kp1xkb80n4p9zw')
      ) AS intended(plan_key,billing_interval,provider_price_id)
        ON intended.plan_key=p.plan_key
      JOIN public.ttl_price_versions_v2 target_pr
        ON target_pr.plan_version_id=p.plan_version_id
       AND target_pr.billing_interval=intended.billing_interval
       AND target_pr.paddle_price_id=intended.provider_price_id
      WHERE target_pr.price_version_id=pr.price_version_id
        AND p.product_key='ttl_platform' AND p.version_number=1
    )
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: one of the supplied Paddle price IDs is already assigned outside its intended plan version';
  END IF;
END
$ttl_batch_241_guard$;

ALTER TABLE public.ttl_plan_versions_v2
  ADD COLUMN IF NOT EXISTS paddle_product_id text;

DO $ttl_batch_241_constraints$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_plan_versions_v2'::regclass
      AND conname='ck_ttl_plan_paddle_product_id_v241'
  ) THEN
    ALTER TABLE public.ttl_plan_versions_v2
      ADD CONSTRAINT ck_ttl_plan_paddle_product_id_v241
      CHECK (paddle_product_id IS NULL OR paddle_product_id ~ '^pro_[a-z0-9]{26}$');
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid='public.ttl_plan_versions_v2'::regclass
      AND conname='ck_ttl_published_plan_has_paddle_product_v241'
  ) THEN
    ALTER TABLE public.ttl_plan_versions_v2
      ADD CONSTRAINT ck_ttl_published_plan_has_paddle_product_v241
      CHECK (lifecycle_status <> 'published' OR paddle_product_id IS NOT NULL);
  END IF;
END
$ttl_batch_241_constraints$;

-- Non-unique by design: later immutable versions of the same plan family may
-- legitimately reuse its Paddle Product ID while receiving new Paddle Price IDs.
CREATE INDEX IF NOT EXISTS ix_ttl_plan_versions_v2_paddle_product_id_v241
  ON public.ttl_plan_versions_v2 (paddle_product_id)
  WHERE paddle_product_id IS NOT NULL;

-- FORCE RLS is enabled on both catalogue tables. Batch 1.3 created owner-only
-- SELECT and INSERT policies, but did not establish an UPDATE policy. Add narrow
-- transaction-scoped UPDATE policies for this exact mapping operation, then drop
-- them before COMMIT. If this transaction fails, policy DDL rolls back as well.
DO $ttl_batch_241_temp_update_policy_guard$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND policyname IN (
      'ttl_batch_241_temp_owner_update_plan',
      'ttl_batch_241_temp_owner_update_price'
    )
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: temporary policy name already exists; inspect RLS state';
  END IF;
END
$ttl_batch_241_temp_update_policy_guard$;

CREATE POLICY ttl_batch_241_temp_owner_update_plan
  ON public.ttl_plan_versions_v2
  FOR UPDATE TO neondb_owner
  USING (product_key='ttl_platform' AND plan_key IN ('professional','firm','institutional') AND version_number=1 AND lifecycle_status='draft')
  WITH CHECK (product_key='ttl_platform' AND plan_key IN ('professional','firm','institutional') AND version_number=1 AND lifecycle_status='draft');

CREATE POLICY ttl_batch_241_temp_owner_update_price
  ON public.ttl_price_versions_v2
  FOR UPDATE TO neondb_owner
  USING (EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2 p
    WHERE p.plan_version_id=ttl_price_versions_v2.plan_version_id
      AND p.product_key='ttl_platform'
      AND p.plan_key IN ('professional','firm','institutional')
      AND p.version_number=1 AND p.lifecycle_status='draft'
  ))
  WITH CHECK (EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2 p
    WHERE p.plan_version_id=ttl_price_versions_v2.plan_version_id
      AND p.product_key='ttl_platform'
      AND p.plan_key IN ('professional','firm','institutional')
      AND p.version_number=1 AND p.lifecycle_status='draft'
  ));

-- A Paddle product may be reused by later immutable versions of the SAME plan family.
-- It must never be assigned to a different internal product or plan family.
DO $ttl_batch_241_product_family_guard$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM public.ttl_plan_versions_v2 existing
    JOIN (VALUES
      ('professional','pro_01m7ts863ysq765gv873ph33ak'),
      ('firm','pro_01m7ts95g93v5nfymqsq88t6yq'),
      ('institutional','pro_01m7tsa1nehb1p66sgpy9z9ds7')
    ) AS v(plan_key, provider_product_id)
      ON existing.paddle_product_id=v.provider_product_id
    WHERE NOT (existing.product_key='ttl_platform' AND existing.plan_key=v.plan_key)
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: a Paddle product ID is already assigned to a different internal product or plan family';
  END IF;
END
$ttl_batch_241_product_family_guard$;

DO $ttl_batch_241_bind_provider_ids$
DECLARE
  v_product_updated integer;
  v_price_updated integer;
BEGIN
  -- Bind Paddle Product IDs to the immutable paid plan version records.
  UPDATE public.ttl_plan_versions_v2 p
  SET paddle_product_id=v.provider_product_id
  FROM (VALUES
    ('professional','pro_01m7ts863ysq765gv873ph33ak'),
    ('firm','pro_01m7ts95g93v5nfymqsq88t6yq'),
    ('institutional','pro_01m7tsa1nehb1p66sgpy9z9ds7')
  ) AS v(plan_key,provider_product_id)
  WHERE p.product_key='ttl_platform' AND p.version_number=1
    AND p.plan_key=v.plan_key AND p.lifecycle_status='draft'
    AND (p.paddle_product_id IS NULL OR p.paddle_product_id=v.provider_product_id);
  GET DIAGNOSTICS v_product_updated = ROW_COUNT;
  IF v_product_updated <> 3 THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: expected 3 Paddle product mappings, updated %', v_product_updated;
  END IF;

  -- Bind the six provider Price IDs to their existing immutable price versions.
  UPDATE public.ttl_price_versions_v2 pr
  SET paddle_price_id=v.provider_price_id
  FROM public.ttl_plan_versions_v2 p
  JOIN (VALUES
    ('professional','month','pri_01m7tsw3kn68h8h2k2mgj764v6'),
    ('professional','year','pri_01m7tsyp5hgrz1crddat5kcv24'),
    ('firm','month','pri_01m7tt2ksxwfzvbat75ky3wzb9'),
    ('firm','year','pri_01m7tt48ke1ph9t6a55etyc2xk'),
    ('institutional','month','pri_01m7tt73ebk55w3az4vr4vc8kz'),
    ('institutional','year','pri_01m7tt8a82e2kp1xkb80n4p9zw')
  ) AS v(plan_key,billing_interval,provider_price_id)
    ON v.plan_key=p.plan_key
  WHERE pr.plan_version_id=p.plan_version_id
    AND pr.billing_interval=v.billing_interval
    AND p.product_key='ttl_platform' AND p.version_number=1
    AND p.lifecycle_status='draft' AND pr.lifecycle_status='draft'
    AND (pr.paddle_price_id IS NULL OR pr.paddle_price_id=v.provider_price_id);
  GET DIAGNOSTICS v_price_updated = ROW_COUNT;
  IF v_price_updated <> 6 THEN
    RAISE EXCEPTION 'Batch 2.4.1 aborted: expected 6 Paddle price mappings, updated %', v_price_updated;
  END IF;
END
$ttl_batch_241_bind_provider_ids$;

DO $ttl_batch_241_postguard$
DECLARE
  v_product_ids integer;
  v_price_ids integer;
  v_draft_rows integer;
BEGIN
  SELECT count(DISTINCT p.plan_version_id) FILTER (WHERE p.paddle_product_id IS NOT NULL),
         count(pr.price_version_id) FILTER (WHERE p.plan_key <> 'sandbox' AND pr.paddle_price_id IS NOT NULL),
         count(*) FILTER (WHERE prod.lifecycle_status='draft' AND p.lifecycle_status='draft' AND pr.lifecycle_status='draft')
  INTO v_product_ids,v_price_ids,v_draft_rows
  FROM public.ttl_products_v2 prod
  JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
  JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
  WHERE prod.product_key='ttl_platform' AND p.version_number=1;

  IF v_product_ids <> 3 OR v_price_ids <> 6 OR v_draft_rows <> 8 THEN
    RAISE EXCEPTION 'Batch 2.4.1 mapping verification failed: product mappings %, paid price mappings %, draft rows %',
      v_product_ids,v_price_ids,v_draft_rows;
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2 p
    JOIN (VALUES
      ('professional','pro_01m7ts863ysq765gv873ph33ak'),
      ('firm','pro_01m7ts95g93v5nfymqsq88t6yq'),
      ('institutional','pro_01m7tsa1nehb1p66sgpy9z9ds7')
    ) AS v(plan_key,provider_product_id) ON v.plan_key=p.plan_key
    WHERE p.product_key='ttl_platform' AND p.version_number=1
      AND p.paddle_product_id IS DISTINCT FROM v.provider_product_id
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 failed: Paddle product IDs do not match their intended plan versions';
  END IF;
  IF EXISTS (
    SELECT 1
    FROM public.ttl_plan_versions_v2 p
    JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
    JOIN (VALUES
      ('professional','month','pri_01m7tsw3kn68h8h2k2mgj764v6'),
      ('professional','year','pri_01m7tsyp5hgrz1crddat5kcv24'),
      ('firm','month','pri_01m7tt2ksxwfzvbat75ky3wzb9'),
      ('firm','year','pri_01m7tt48ke1ph9t6a55etyc2xk'),
      ('institutional','month','pri_01m7tt73ebk55w3az4vr4vc8kz'),
      ('institutional','year','pri_01m7tt8a82e2kp1xkb80n4p9zw')
    ) AS v(plan_key,billing_interval,provider_price_id)
      ON v.plan_key=p.plan_key AND v.billing_interval=pr.billing_interval
    WHERE p.product_key='ttl_platform' AND p.version_number=1
      AND pr.paddle_price_id IS DISTINCT FROM v.provider_price_id
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 failed: Paddle price IDs do not match their intended plan/interval versions';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2 p
    WHERE p.product_key='ttl_platform' AND p.plan_key='sandbox' AND p.paddle_product_id IS NOT NULL
  ) OR EXISTS (
    SELECT 1 FROM public.ttl_price_versions_v2 pr
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id=pr.plan_version_id
    WHERE p.product_key='ttl_platform' AND p.plan_key='sandbox' AND pr.paddle_price_id IS NOT NULL
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 failed: Sandbox must remain provider-unmapped';
  END IF;
  IF EXISTS (
    SELECT 1 FROM public.ttl_plan_versions_v2 p
    JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
    WHERE p.product_key='ttl_platform' AND p.version_number=1
      AND (p.lifecycle_status <> 'draft' OR pr.lifecycle_status <> 'draft')
  ) THEN
    RAISE EXCEPTION 'Batch 2.4.1 failed: plan or price lifecycle unexpectedly changed';
  END IF;
END
$ttl_batch_241_postguard$;

-- These narrowly scoped RLS policies exist only inside this transaction.
DROP POLICY ttl_batch_241_temp_owner_update_plan ON public.ttl_plan_versions_v2;
DROP POLICY ttl_batch_241_temp_owner_update_price ON public.ttl_price_versions_v2;

COMMIT;
