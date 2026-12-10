-- IIS-08-06 read-only post-deployment verification.
-- SELECT-only inventory checks: no DO block or dollar-quoted PL/pgSQL.
-- Execute in Neon production / neondb after migration 016.
BEGIN;
SET TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

WITH inventory AS (
    SELECT
        (
            to_regclass('public.ttl_iis_report_distribution_events_v2') IS NOT NULL
            AND to_regclass('public.ttl_iis_report_recipient_grants_v2') IS NOT NULL
        ) AS tables_present,
        (
            SELECT count(*) FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ttl_iis_report_distribution_events_v2'
        ) AS event_column_count,
        (
            SELECT count(*) FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ttl_iis_report_recipient_grants_v2'
        ) AS grant_column_count,
        (
            SELECT count(*)
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE n.nspname = 'public'
              AND t.relname IN (
                  'ttl_iis_report_distribution_events_v2',
                  'ttl_iis_report_recipient_grants_v2'
              )
              AND c.conname LIKE '%iis0806%'
              AND c.contype <> 't'
        ) AS ordinary_constraint_count,
        (
            SELECT count(*)
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE n.nspname = 'public'
              AND t.relname = 'ttl_iis_report_distribution_events_v2'
              AND c.conname = 'trg_iis0806_distribution_event_pair'
              AND c.contype = 't'
        ) AS deferred_constraint_trigger_catalog_count,
        (
            SELECT count(*) FROM pg_indexes
            WHERE schemaname = 'public'
              AND indexname LIKE 'ix_iis0806_%'
        ) AS index_count,
        (
            SELECT count(*)
            FROM pg_trigger tg
            JOIN pg_class t ON t.oid = tg.tgrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE n.nspname = 'public'
              AND t.relname IN (
                  'ttl_iis_report_distribution_events_v2',
                  'ttl_iis_report_recipient_grants_v2'
              )
              AND NOT tg.tgisinternal
              AND tg.tgname LIKE 'trg_iis0806_%'
        ) AS trigger_count,
        (
            SELECT count(*)
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public'
              AND p.proname LIKE 'ttl_iis0806_%'
        ) AS function_count,
        (
            SELECT count(*)
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public'
              AND p.proname IN (
                  'ttl_iis0806_validate_distribution_event_insert',
                  'ttl_iis0806_validate_recipient_grant_insert',
                  'ttl_iis0806_distribution_event_pair_guard'
              )
        ) AS critical_function_count,
        (
            SELECT count(*)
            FROM pg_trigger tg
            JOIN pg_class t ON t.oid = tg.tgrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            JOIN pg_proc p ON p.oid = tg.tgfoid
            JOIN pg_namespace pn ON pn.oid = p.pronamespace
            WHERE n.nspname = 'public'
              AND t.relname = 'ttl_iis_report_distribution_events_v2'
              AND tg.tgname = 'trg_iis0806_distribution_event_pair'
              AND NOT tg.tgisinternal
              AND tg.tgconstraint <> 0::oid
              AND tg.tgdeferrable
              AND tg.tginitdeferred
              AND pn.nspname = 'public'
              AND p.proname = 'ttl_iis0806_distribution_event_pair_guard'
        ) AS valid_deferred_trigger_count
),
evaluated AS (
    SELECT inventory.*,
        (
            tables_present
            AND event_column_count = 31
            AND grant_column_count = 33
            AND ordinary_constraint_count = 38
            AND deferred_constraint_trigger_catalog_count = 1
            AND index_count = 6
            AND trigger_count = 7
            AND function_count = 5
            AND critical_function_count = 3
            AND valid_deferred_trigger_count = 1
        ) AS all_checks_passed
    FROM inventory
)
SELECT
    CASE
        WHEN all_checks_passed THEN 'IIS08_06_POSTCHECK_PASSED'
        ELSE 'IIS08_06_POSTCHECK_FAILED'
    END AS deployment_gate,
    tables_present,
    event_column_count,
    grant_column_count,
    ordinary_constraint_count,
    deferred_constraint_trigger_catalog_count,
    index_count,
    trigger_count,
    function_count,
    critical_function_count,
    valid_deferred_trigger_count,
    all_checks_passed
FROM evaluated;

COMMIT;