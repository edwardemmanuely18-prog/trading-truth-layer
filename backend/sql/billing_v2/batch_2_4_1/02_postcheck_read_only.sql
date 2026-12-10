-- TTL Batch 2.4.1 | Postcheck | READ ONLY
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '120s';
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path TO public;

-- RESULT 1: three mapped Paddle products (plan versions remain draft).
SELECT p.plan_key, p.version_number, p.lifecycle_status,
       p.paddle_product_id,
       CASE WHEN p.paddle_product_id ~ '^pro_[a-z0-9]{26}$' THEN 'PASS' ELSE 'FAIL' END AS product_id_format,
       CASE WHEN p.paddle_product_id = v.provider_product_id THEN 'PASS' ELSE 'FAIL' END AS expected_mapping
FROM public.ttl_plan_versions_v2 p
JOIN (VALUES
  ('professional','pro_01m7ts863ysq765gv873ph33ak'),
  ('firm','pro_01m7ts95g93v5nfymqsq88t6yq'),
  ('institutional','pro_01m7tsa1nehb1p66sgpy9z9ds7')
) AS v(plan_key,provider_product_id) ON v.plan_key=p.plan_key
WHERE p.product_key='ttl_platform' AND p.version_number=1
ORDER BY CASE p.plan_key WHEN 'professional' THEN 1 WHEN 'firm' THEN 2 WHEN 'institutional' THEN 3 ELSE 4 END;

-- RESULT 2: six mapped Paddle prices, approved amounts/intervals and exact expected identifiers.
SELECT p.plan_key, pr.billing_interval, pr.currency, pr.amount_minor,
       pr.paddle_price_id, pr.lifecycle_status,
       CASE WHEN pr.paddle_price_id ~ '^pri_[a-z0-9]{26}$' THEN 'PASS' ELSE 'FAIL' END AS price_id_format,
       CASE WHEN pr.paddle_price_id = v.provider_price_id THEN 'PASS' ELSE 'FAIL' END AS expected_mapping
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
  AND p.plan_key IN ('professional','firm','institutional')
ORDER BY CASE p.plan_key WHEN 'professional' THEN 1 WHEN 'firm' THEN 2 ELSE 3 END,
         CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END;

-- RESULT 3: invariants. Expected product mappings=3, paid price mappings=6,
-- Sandbox product/price mappings=0, draft plans=4, draft prices=8.
SELECT
  count(DISTINCT p.plan_version_id) FILTER (WHERE p.paddle_product_id IS NOT NULL) AS mapped_plan_products,
  count(pr.price_version_id) FILTER (WHERE p.plan_key <> 'sandbox' AND pr.paddle_price_id IS NOT NULL) AS mapped_paid_prices,
  count(*) FILTER (WHERE p.plan_key='sandbox' AND (p.paddle_product_id IS NOT NULL OR pr.paddle_price_id IS NOT NULL)) AS sandbox_provider_mappings,
  count(DISTINCT p.plan_version_id) FILTER (WHERE p.lifecycle_status='draft') AS draft_plan_versions,
  count(pr.price_version_id) FILTER (WHERE pr.lifecycle_status='draft') AS draft_price_versions,
  (SELECT count(*)
   FROM public.ttl_plan_entitlement_values_v2 pev
   JOIN public.ttl_plan_versions_v2 ep ON ep.plan_version_id=pev.plan_version_id
   WHERE ep.product_key='ttl_platform' AND ep.version_number=1
     AND pev.proposal_status='proposed') AS proposed_entitlement_values,
  (SELECT count(*)
   FROM public.ttl_plan_entitlement_values_v2 pev
   JOIN public.ttl_plan_versions_v2 ep ON ep.plan_version_id=pev.plan_version_id
   WHERE ep.product_key='ttl_platform' AND ep.version_number=1
     AND pev.proposal_status='approved') AS approved_entitlement_values
FROM public.ttl_products_v2 prod
JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
WHERE prod.product_key='ttl_platform' AND p.version_number=1;

-- RESULT 4: RLS and FORCE RLS remain enabled on plan and price version tables.
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls, pg_get_userbyid(c.relowner) AS table_owner
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND c.relname IN ('ttl_plan_versions_v2','ttl_price_versions_v2');

-- RESULT 5: temporary FORCE-RLS owner UPDATE policies must not persist after mapping.
SELECT count(*) AS unexpected_temporary_policy_count,
       CASE WHEN count(*)=0 THEN 'PASS' ELSE 'FAIL' END AS temporary_policy_cleanup
FROM pg_policies
WHERE schemaname='public'
  AND policyname IN (
    'ttl_batch_241_temp_owner_update_plan',
    'ttl_batch_241_temp_owner_update_price'
  );

COMMIT;
