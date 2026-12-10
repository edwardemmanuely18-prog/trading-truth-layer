-- IIS-08-03 report event-pair guard correction: READ-ONLY PREFLIGHT.
-- Run in the same Neon project/branch/database as the report-generation failure.
-- Expected gate: READY_FOR_018_REPORT_EVENT_PAIR_GUARD_FIX.
BEGIN;
SET TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

-- 1. Required relations and function.
SELECT
    to_regclass('public.ttl_iis_report_documents_v2') IS NOT NULL AS document_table_present,
    to_regclass('public.ttl_iis_report_artifacts_v2') IS NOT NULL AS artifact_table_present,
    to_regclass('public.ttl_investigation_events_v2') IS NOT NULL AS case_event_table_present,
    to_regprocedure('public.ttl_iis0803_report_event_pair_guard()') IS NOT NULL AS guard_function_present;

-- 2. Required columns. A zero-row result means every expected column is present.
WITH required_columns(table_name, column_name) AS (
    VALUES
        ('ttl_iis_report_documents_v2','document_id'),
        ('ttl_iis_report_documents_v2','workspace_id'),
        ('ttl_iis_report_documents_v2','investigation_id'),
        ('ttl_iis_report_documents_v2','report_id'),
        ('ttl_iis_report_documents_v2','version_number'),
        ('ttl_iis_report_documents_v2','document_sha256'),
        ('ttl_iis_report_documents_v2','contract_hash'),
        ('ttl_iis_report_documents_v2','source_snapshot_sha256'),
        ('ttl_iis_report_documents_v2','created_by_user_id'),
        ('ttl_iis_report_documents_v2','idempotency_key'),
        ('ttl_iis_report_artifacts_v2','artifact_id'),
        ('ttl_iis_report_artifacts_v2','workspace_id'),
        ('ttl_iis_report_artifacts_v2','investigation_id'),
        ('ttl_iis_report_artifacts_v2','report_id'),
        ('ttl_iis_report_artifacts_v2','version_number'),
        ('ttl_iis_report_artifacts_v2','document_id'),
        ('ttl_iis_report_artifacts_v2','content_sha256'),
        ('ttl_iis_report_artifacts_v2','document_sha256'),
        ('ttl_iis_report_artifacts_v2','contract_hash'),
        ('ttl_iis_report_artifacts_v2','source_snapshot_sha256'),
        ('ttl_iis_report_artifacts_v2','artifact_status'),
        ('ttl_iis_report_artifacts_v2','created_by_user_id'),
        ('ttl_iis_report_artifacts_v2','idempotency_key'),
        ('ttl_investigation_events_v2','workspace_id'),
        ('ttl_investigation_events_v2','investigation_id'),
        ('ttl_investigation_events_v2','aggregate_type'),
        ('ttl_investigation_events_v2','aggregate_id'),
        ('ttl_investigation_events_v2','event_type'),
        ('ttl_investigation_events_v2','actor_id'),
        ('ttl_investigation_events_v2','payload_json')
)
SELECT r.table_name, r.column_name AS missing_column
FROM required_columns r
LEFT JOIN information_schema.columns c
  ON c.table_schema='public'
 AND c.table_name=r.table_name
 AND c.column_name=r.column_name
WHERE c.column_name IS NULL
ORDER BY r.table_name, r.column_name;

-- 3. Both exact deferred constraint triggers must remain installed and enabled.
SELECT
    c.relname AS table_name,
    t.tgname AS trigger_name,
    t.tgenabled AS trigger_enabled_state,
    t.tgdeferrable AS deferrable,
    t.tginitdeferred AS initially_deferred,
    pg_get_triggerdef(t.oid) AS trigger_definition
FROM pg_trigger t
JOIN pg_class c ON c.oid=t.tgrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
JOIN pg_proc p ON p.oid=t.tgfoid
WHERE n.nspname='public'
  AND p.oid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()')
  AND NOT t.tgisinternal
ORDER BY c.relname, t.tgname;

-- 4. Consolidated migration gate. This includes relation/column completeness,
-- the exact trigger pair and whether the function is the known faulty or fixed form.
WITH required_columns(table_name, column_name) AS (
    VALUES
        ('ttl_iis_report_documents_v2','document_id'),
        ('ttl_iis_report_documents_v2','workspace_id'),
        ('ttl_iis_report_documents_v2','investigation_id'),
        ('ttl_iis_report_documents_v2','report_id'),
        ('ttl_iis_report_documents_v2','version_number'),
        ('ttl_iis_report_documents_v2','document_sha256'),
        ('ttl_iis_report_documents_v2','contract_hash'),
        ('ttl_iis_report_documents_v2','source_snapshot_sha256'),
        ('ttl_iis_report_documents_v2','created_by_user_id'),
        ('ttl_iis_report_documents_v2','idempotency_key'),
        ('ttl_iis_report_artifacts_v2','artifact_id'),
        ('ttl_iis_report_artifacts_v2','workspace_id'),
        ('ttl_iis_report_artifacts_v2','investigation_id'),
        ('ttl_iis_report_artifacts_v2','report_id'),
        ('ttl_iis_report_artifacts_v2','version_number'),
        ('ttl_iis_report_artifacts_v2','document_id'),
        ('ttl_iis_report_artifacts_v2','content_sha256'),
        ('ttl_iis_report_artifacts_v2','document_sha256'),
        ('ttl_iis_report_artifacts_v2','contract_hash'),
        ('ttl_iis_report_artifacts_v2','source_snapshot_sha256'),
        ('ttl_iis_report_artifacts_v2','artifact_status'),
        ('ttl_iis_report_artifacts_v2','created_by_user_id'),
        ('ttl_iis_report_artifacts_v2','idempotency_key'),
        ('ttl_investigation_events_v2','workspace_id'),
        ('ttl_investigation_events_v2','investigation_id'),
        ('ttl_investigation_events_v2','aggregate_type'),
        ('ttl_investigation_events_v2','aggregate_id'),
        ('ttl_investigation_events_v2','event_type'),
        ('ttl_investigation_events_v2','actor_id'),
        ('ttl_investigation_events_v2','payload_json')
), missing_columns AS (
    SELECT 1
    FROM required_columns r
    LEFT JOIN information_schema.columns c
      ON c.table_schema='public' AND c.table_name=r.table_name AND c.column_name=r.column_name
    WHERE c.column_name IS NULL
), trigger_state AS (
    SELECT
        count(*) FILTER (
            WHERE n.nspname='public'
              AND t.tgenabled IN ('O','A')
              AND t.tgtype=5
              AND t.tgdeferrable
              AND t.tginitdeferred
              AND (
                  (c.relname='ttl_iis_report_documents_v2' AND t.tgname='trg_iis0803_document_event_pair')
                  OR
                  (c.relname='ttl_iis_report_artifacts_v2' AND t.tgname='trg_iis0803_artifact_event_pair')
              )
        ) AS valid_trigger_count,
        count(*) AS total_trigger_count
    FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE t.tgfoid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()')
      AND NOT t.tgisinternal
), function_state AS (
    SELECT p.prosrc
    FROM pg_proc p
    WHERE p.oid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()')
), state AS (
    SELECT
      to_regclass('public.ttl_iis_report_documents_v2') IS NOT NULL
        AND to_regclass('public.ttl_iis_report_artifacts_v2') IS NOT NULL
        AND to_regclass('public.ttl_investigation_events_v2') IS NOT NULL
        AND to_regprocedure('public.ttl_iis0803_report_event_pair_guard()') IS NOT NULL
        AS required_objects_present,
      (SELECT count(*) FROM missing_columns) AS missing_column_count,
      (SELECT valid_trigger_count FROM trigger_state) AS valid_trigger_count,
      (SELECT total_trigger_count FROM trigger_state) AS total_trigger_count,
      (SELECT prosrc FROM function_state) AS function_source
)
SELECT CASE
    WHEN required_objects_present
     AND missing_column_count=0
     AND valid_trigger_count=2
     AND total_trigger_count=2
     AND position('ELSIF TG_TABLE_NAME = ''ttl_iis_report_artifacts_v2'' THEN' IN function_source)>0
      THEN 'ALREADY_CORRECTED'
    WHEN required_objects_present
     AND missing_column_count=0
     AND valid_trigger_count=2
     AND total_trigger_count=2
     AND position('NEW.artifact_id' IN function_source)>0
     AND position('NEW.content_sha256' IN function_source)>0
     AND position('ELSIF TG_TABLE_NAME = ''ttl_iis_report_artifacts_v2'' THEN' IN function_source)=0
      THEN 'READY_FOR_018_REPORT_EVENT_PAIR_GUARD_FIX'
    ELSE 'STOP_UNRECOGNIZED_OR_INCOMPLETE_DATABASE_STATE'
END AS migration_gate
FROM state;

COMMIT;
