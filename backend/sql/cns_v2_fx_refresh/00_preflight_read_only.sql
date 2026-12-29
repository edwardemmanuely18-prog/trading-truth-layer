-- CNS V2 ECB refresh preflight. Run against cns-fx-refresh-acceptance-20261229 only.
-- Read-only: this script does not create, alter or modify database objects.
SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('server_version') AS postgres_version,
       to_regclass('public.currency_rates') AS currency_rates_table,
       to_regclass('public.currency_sync_runs') AS currency_sync_runs_table;

SELECT rolname, rolcanlogin, rolsuper, rolbypassrls
FROM pg_roles
WHERE rolname IN ('neondb_owner', 'ttl_app_runtime', 'ttl_currency_writer')
ORDER BY rolname;

SELECT grantee, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name = 'currency_rates'
  AND grantee IN ('ttl_app_runtime', 'ttl_currency_writer')
ORDER BY grantee, privilege_type;

SELECT policyname, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'currency_rates'
ORDER BY policyname;

SELECT rate_date, COUNT(*) AS quote_rows
FROM public.currency_rates
WHERE provider = 'ECB'
GROUP BY rate_date
ORDER BY rate_date DESC
LIMIT 15;

-- Expected before apply:
-- * database_name = neondb; record and verify the reported Neon PostgreSQL version
-- * currency_rates exists with its existing 8-column structure
-- * ttl_app_runtime is SELECT-only on currency_rates
-- * ttl_currency_writer has SELECT/INSERT/UPDATE only and ECB-only RLS
-- * currency_sync_runs does not exist yet, or its exact schema has been reviewed.
