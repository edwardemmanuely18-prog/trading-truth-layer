-- TTL V2 | Commercial draft-price correction | Batch 2.2
-- READ ONLY. Expected: 8 rows, all draft, all Paddle price IDs NULL.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '120s';
SET LOCAL search_path TO public;

SELECT current_database() AS database_name, current_user AS execution_role;

SELECT p.plan_key, p.plan_label, p.lifecycle_status AS plan_status,
       pr.billing_interval, pr.currency,
       pr.amount_minor,
       (pr.amount_minor::numeric / 100)::numeric(12,2) AS amount_usd,
       pr.lifecycle_status AS price_status,
       pr.paddle_price_id,
       CASE
         WHEN p.plan_key = 'sandbox' AND pr.amount_minor = 0 THEN 'PASS'
         WHEN p.plan_key = 'professional' AND pr.amount_minor = CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END THEN 'PASS'
         WHEN p.plan_key = 'firm' AND pr.amount_minor = CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END THEN 'PASS'
         WHEN p.plan_key = 'institutional' AND pr.amount_minor = CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END THEN 'PASS'
         ELSE 'FAIL'
       END AS requested_price_check
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id = p.plan_version_id
WHERE p.product_key = 'ttl_platform'
  AND p.version_number = 1
  AND p.plan_key IN ('sandbox','professional','firm','institutional')
ORDER BY CASE p.plan_key WHEN 'sandbox' THEN 1 WHEN 'professional' THEN 2 WHEN 'firm' THEN 3 ELSE 4 END,
         CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END;

SELECT count(*) AS expected_price_rows,
       count(*) FILTER (WHERE pr.lifecycle_status = 'draft' AND pr.paddle_price_id IS NULL) AS draft_without_paddle_ids,
       count(*) FILTER (WHERE
         (p.plan_key = 'sandbox' AND pr.amount_minor = 0)
         OR (p.plan_key = 'professional' AND pr.amount_minor = CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END)
         OR (p.plan_key = 'firm' AND pr.amount_minor = CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END)
         OR (p.plan_key = 'institutional' AND pr.amount_minor = CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END)
       ) AS prices_matching_requested_matrix
FROM public.ttl_plan_versions_v2 p
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id = p.plan_version_id
WHERE p.product_key = 'ttl_platform' AND p.version_number = 1
  AND p.plan_key IN ('sandbox','professional','firm','institutional');

COMMIT;
