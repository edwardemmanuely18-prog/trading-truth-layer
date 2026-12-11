-- TTL V2 | Commercial draft-price correction | Batch 2.2
-- Transactional, guarded update. No Paddle IDs are assigned and no row is published.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO public;

DO $ttl_price_guard$
DECLARE
  v_expected integer;
  v_matching integer;
  v_updated integer;
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'TTL price correction requires production neondb as neondb_owner';
  END IF;
  IF NOT pg_has_role(current_user, 'neon_superuser', 'MEMBER') THEN
    RAISE EXCEPTION 'TTL price correction executor is not an authorized Neon administrative member';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM public.ttl_products_v2
    WHERE product_key = 'ttl_platform' AND lifecycle_status = 'draft'
  ) THEN
    RAISE EXCEPTION 'TTL price correction requires ttl_platform to remain draft';
  END IF;

  WITH expected(plan_key, billing_interval, old_amount_minor) AS (
    VALUES
      ('sandbox','month',0::bigint),
      ('sandbox','year',0::bigint),
      ('professional','month',4900::bigint),
      ('professional','year',49000::bigint),
      ('firm','month',19900::bigint),
      ('firm','year',199000::bigint),
      ('institutional','month',79900::bigint),
      ('institutional','year',799000::bigint)
  ), actual AS (
    SELECT p.plan_key, pr.billing_interval, pr.amount_minor, pr.currency,
           pr.lifecycle_status AS price_status, pr.paddle_price_id,
           p.lifecycle_status AS plan_status, prod.lifecycle_status AS product_status
    FROM public.ttl_products_v2 prod
    JOIN public.ttl_plan_versions_v2 p ON p.product_key = prod.product_key
    JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id = p.plan_version_id
    WHERE prod.product_key = 'ttl_platform' AND p.version_number = 1
      AND p.plan_key IN ('sandbox','professional','firm','institutional')
  )
  SELECT count(*)::integer,
         count(*) FILTER (
           WHERE a.amount_minor = e.old_amount_minor AND a.currency = 'USD'
             AND a.price_status = 'draft' AND a.paddle_price_id IS NULL
             AND a.plan_status = 'draft' AND a.product_status = 'draft'
         )::integer
  INTO v_expected, v_matching
  FROM expected e LEFT JOIN actual a USING (plan_key, billing_interval);

  IF v_expected <> 8 OR v_matching <> 8 THEN
    RAISE EXCEPTION 'TTL price correction aborted: expected 8 exact draft rows, found % rows and % guarded matches',
      v_expected, v_matching;
  END IF;

  UPDATE public.ttl_price_versions_v2 pr
  SET amount_minor = v.target_amount_minor
  FROM public.ttl_plan_versions_v2 p
  JOIN public.ttl_products_v2 prod ON prod.product_key = p.product_key
  JOIN (VALUES
    ('firm','month',24900::bigint),
    ('firm','year',249000::bigint),
    ('institutional','month',99900::bigint),
    ('institutional','year',999000::bigint)
  ) AS v(plan_key,billing_interval,target_amount_minor)
    ON v.plan_key = p.plan_key
  WHERE pr.plan_version_id = p.plan_version_id
    AND pr.billing_interval = v.billing_interval
    AND p.product_key = 'ttl_platform'
    AND p.version_number = 1
    AND prod.lifecycle_status = 'draft'
    AND p.lifecycle_status = 'draft'
    AND pr.lifecycle_status = 'draft'
    AND pr.paddle_price_id IS NULL;
  GET DIAGNOSTICS v_updated = ROW_COUNT;
  IF v_updated <> 4 THEN
    RAISE EXCEPTION 'TTL price correction aborted: expected 4 changed Firm/Institutional rows, updated %', v_updated;
  END IF;

  IF EXISTS (
    SELECT 1 FROM public.ttl_price_versions_v2 pr
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id = pr.plan_version_id
    WHERE p.product_key = 'ttl_platform' AND p.version_number = 1
      AND ((p.plan_key = 'sandbox' AND pr.amount_minor <> CASE pr.billing_interval WHEN 'month' THEN 0 ELSE 0 END)
        OR (p.plan_key = 'professional' AND pr.amount_minor <> CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END)
        OR (p.plan_key = 'firm' AND pr.amount_minor <> CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END)
        OR (p.plan_key = 'institutional' AND pr.amount_minor <> CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END)
        OR pr.lifecycle_status <> 'draft' OR pr.paddle_price_id IS NOT NULL)
  ) THEN
    RAISE EXCEPTION 'TTL price correction aborted: final draft catalogue does not match requested price matrix';
  END IF;
END
$ttl_price_guard$;

COMMIT;
