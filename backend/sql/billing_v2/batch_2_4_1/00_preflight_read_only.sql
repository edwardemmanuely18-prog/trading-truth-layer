-- TTL Batch 2.4.1 | Paddle product/price identity binding | READ ONLY
-- Target: production neondb / neondb_owner. No schema or data changes.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '120s';
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path TO public;

DO $guard$
BEGIN
  IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
    RAISE EXCEPTION 'Batch 2.4.1 preflight requires neondb as neondb_owner';
  END IF;
  IF to_regclass('public.ttl_products_v2') IS NULL
     OR to_regclass('public.ttl_plan_versions_v2') IS NULL
     OR to_regclass('public.ttl_price_versions_v2') IS NULL THEN
    RAISE EXCEPTION 'Batch 2.4.1 preflight: TTL V2 commercial catalogue tables are incomplete';
  END IF;
END
$guard$;

-- RESULT 1: current column existence. paddle_product_id is expected to be absent.
SELECT table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name IN ('ttl_products_v2','ttl_plan_versions_v2','ttl_price_versions_v2')
  AND column_name IN ('product_key','plan_key','plan_version_id','paddle_product_id','price_version_id','paddle_price_id')
ORDER BY table_name, ordinal_position;

-- RESULT 2: exact three paid plan rows. All must remain draft and version 1.
SELECT p.plan_key, p.plan_label, p.version_number, p.lifecycle_status,
       p.plan_version_id::text AS plan_version_id,
       CASE WHEN 'paddle_product_id' = ANY (
         SELECT column_name FROM information_schema.columns
         WHERE table_schema='public' AND table_name='ttl_plan_versions_v2'
       ) THEN 'column_present' ELSE 'column_absent' END AS product_mapping_column_state
FROM public.ttl_plan_versions_v2 p
WHERE p.product_key='ttl_platform'
  AND p.plan_key IN ('professional','firm','institutional')
ORDER BY CASE p.plan_key WHEN 'professional' THEN 1 WHEN 'firm' THEN 2 ELSE 3 END;

-- RESULT 3: all eight version-1 draft prices; expected amounts and IDs before mapping.
SELECT p.plan_key, pr.billing_interval, pr.currency, pr.amount_minor,
       pr.lifecycle_status AS price_status,
       pr.paddle_price_id,
       p.lifecycle_status AS plan_status,
       prod.lifecycle_status AS platform_product_status
FROM public.ttl_products_v2 prod
JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
WHERE prod.product_key='ttl_platform' AND p.version_number=1
ORDER BY CASE p.plan_key WHEN 'sandbox' THEN 0 WHEN 'professional' THEN 1 WHEN 'firm' THEN 2 ELSE 3 END,
         CASE pr.billing_interval WHEN 'month' THEN 1 ELSE 2 END;

-- RESULT 4: guarded aggregate. Expected plans=4, prices=8, paid_price_rows=6,
-- expected_price_amount_matches=8, paid_unmapped=6, sandbox_unmapped=2.
SELECT
  count(DISTINCT p.plan_version_id) AS plan_count,
  count(pr.price_version_id) AS price_count,
  count(*) FILTER (WHERE p.plan_key <> 'sandbox') AS paid_price_rows,
  count(*) FILTER (WHERE
    (p.plan_key='sandbox' AND pr.amount_minor=0 AND pr.currency='USD') OR
    (p.plan_key='professional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 4900 ELSE 49000 END AND pr.currency='USD') OR
    (p.plan_key='firm' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 24900 ELSE 249000 END AND pr.currency='USD') OR
    (p.plan_key='institutional' AND pr.amount_minor=CASE pr.billing_interval WHEN 'month' THEN 99900 ELSE 999000 END AND pr.currency='USD')
  ) AS expected_price_amount_matches,
  count(*) FILTER (WHERE p.plan_key <> 'sandbox' AND pr.paddle_price_id IS NULL) AS paid_unmapped_rows,
  count(*) FILTER (WHERE p.plan_key='sandbox' AND pr.paddle_price_id IS NULL) AS sandbox_unmapped_rows,
  count(*) FILTER (WHERE prod.lifecycle_status='draft' AND p.lifecycle_status='draft' AND pr.lifecycle_status='draft') AS all_draft_rows
FROM public.ttl_products_v2 prod
JOIN public.ttl_plan_versions_v2 p ON p.product_key=prod.product_key
JOIN public.ttl_price_versions_v2 pr ON pr.plan_version_id=p.plan_version_id
WHERE prod.product_key='ttl_platform' AND p.version_number=1;

-- RESULT 5: detect conflicting existing mapping column if one has already been introduced.
SELECT CASE
  WHEN NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema='public' AND table_name='ttl_plan_versions_v2' AND column_name='paddle_product_id'
  ) THEN 'PASS: paddle_product_id column absent; migration can add it'
  ELSE 'REVIEW: paddle_product_id already exists; inspect values before applying'
END AS product_mapping_preflight;

-- RESULT 6: update privilege and currently applicable FORCE-RLS policies for the
-- two catalogue tables that the guarded mapping transaction must update.
SELECT current_user AS execution_role,
       has_table_privilege(current_user, 'public.ttl_plan_versions_v2', 'UPDATE') AS can_update_plan_versions,
       has_table_privilege(current_user, 'public.ttl_price_versions_v2', 'UPDATE') AS can_update_price_versions;

SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname='public'
  AND tablename IN ('ttl_plan_versions_v2','ttl_price_versions_v2')
ORDER BY tablename, policyname;

COMMIT;
