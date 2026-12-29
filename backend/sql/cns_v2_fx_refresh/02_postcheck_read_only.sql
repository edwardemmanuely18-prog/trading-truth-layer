-- CNS V2 ECB refresh postcheck. Run against cns-fx-refresh-acceptance-20261229.
-- Read-only: validates the additive ledger and least-privilege access model.
SELECT to_regclass('public.currency_sync_runs') AS currency_sync_runs_table;

SELECT column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'currency_sync_runs'
ORDER BY ordinal_position;

SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'currency_sync_runs'
ORDER BY indexname;

SELECT c.relrowsecurity, c.relforcerowsecurity
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'currency_sync_runs';

SELECT policyname, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'currency_sync_runs'
ORDER BY policyname;

SELECT grantee, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name = 'currency_sync_runs'
  AND grantee IN ('ttl_app_runtime', 'ttl_currency_writer')
ORDER BY grantee, privilege_type;

SELECT COUNT(*) AS run_count,
       COUNT(*) FILTER (WHERE status = 'SUCCESS') AS success_count,
       COUNT(*) FILTER (WHERE status = 'FAILED') AS failure_count,
       COUNT(*) FILTER (WHERE status = 'RUNNING') AS running_count,
       MAX(latest_publication_date) AS latest_publication_date,
       MAX(finished_at) AS last_finished_at
FROM public.currency_sync_runs;

-- Required:
-- * RLS enabled and forced
-- * ttl_app_runtime: SELECT only
-- * ttl_currency_writer: SELECT/INSERT/UPDATE only
-- * exactly four ledger policies with ECB writer predicates
-- * no changes to existing currency_rates grants or RLS policies.
