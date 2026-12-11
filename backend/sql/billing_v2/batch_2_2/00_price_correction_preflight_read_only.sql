-- TTL V2 | Commercial draft-price correction | Batch 2.2
-- READ ONLY. Run on production neondb as neondb_owner.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO public;

-- RESULT 1: Execution identity.
SELECT current_database() AS database_name,
       current_user AS execution_role,
       current_setting('server_version') AS postgres_version;

-- RESULT 2: All eight expected draft USD prices, their plan/product state and Paddle IDs.
SELECT p.plan_key, p.plan_label, p.version_number, p.lifecycle_status AS plan_status,
       pr.billing_interval, pr.currency, pr.amount_minor, pr.lifecycle_status AS price_status,
       pr.paddle_price_id, prod.lifecycle_status AS product_status
FROM public.ttl_products_v2 prod
JOIN public.ttl_plan_versions_v2 p ON p.product_key = prod.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id = p.plan_version_id
WHERE prod.product_key = 'ttl_platform'
  AND p.version_number = 1
  AND p.plan_key IN ('sandbox','professional','firm','institutional')
ORDER BY CASE p.plan_key WHEN 'sandbox' THEN 1 WHEN 'professional' THEN 2 WHEN 'firm' THEN 3 ELSE 4 END,
         CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END;

-- RESULT 3: Strict preconditions for a safe draft-only amount correction.
WITH expected(plan_key, billing_interval, old_amount_minor, target_amount_minor) AS (
  VALUES
    ('sandbox','month',0::bigint,0::bigint),
    ('sandbox','year',0::bigint,0::bigint),
    ('professional','month',4900::bigint,4900::bigint),
    ('professional','year',49000::bigint,49000::bigint),
    ('firm','month',19900::bigint,24900::bigint),
    ('firm','year',199000::bigint,249000::bigint),
    ('institutional','month',79900::bigint,99900::bigint),
    ('institutional','year',799000::bigint,999000::bigint)
), actual AS (
  SELECT p.plan_key, pr.billing_interval, pr.amount_minor,
         pr.currency, pr.lifecycle_status, pr.paddle_price_id,
         p.lifecycle_status AS plan_status, prod.lifecycle_status AS product_status
  FROM public.ttl_products_v2 prod
  JOIN public.ttl_plan_versions_v2 p ON p.product_key = prod.product_key
  JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id = p.plan_version_id
  WHERE prod.product_key = 'ttl_platform' AND p.version_number = 1
    AND p.plan_key IN ('sandbox','professional','firm','institutional')
)
SELECT count(*) AS expected_rows,
       count(*) FILTER (WHERE a.amount_minor = e.old_amount_minor
                         AND a.currency = 'USD'
                         AND a.lifecycle_status = 'draft'
                         AND a.paddle_price_id IS NULL
                         AND a.plan_status = 'draft'
                         AND a.product_status = 'draft') AS rows_matching_guard,
       count(*) FILTER (WHERE a.plan_key IN ('firm','institutional')) AS rows_to_update
FROM expected e
LEFT JOIN actual a USING (plan_key, billing_interval);

COMMIT;
