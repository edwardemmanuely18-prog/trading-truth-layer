-- IIS-08-03 additive correction 018.
-- Corrects the shared document/artifact AFTER INSERT constraint-trigger function.
-- The original function referenced NEW.artifact_id/NEW.content_sha256 from a
-- document-trigger execution path. PL/pgSQL record fields are table-specific;
-- SQL expressions can be prepared before boolean short-circuiting protects them.
-- Keep each table's NEW-field references inside its own IF/ELSIF branch.
-- No report, document, artifact, event, trigger, table, index, policy or RLS row is
-- inserted, updated, deleted, dropped or recreated by this correction.
BEGIN;
SET LOCAL search_path TO public;

DO $preflight$
DECLARE
    v_function_source TEXT;
    v_required_column_count INTEGER;
    v_missing_column_count INTEGER;
    v_trigger_count INTEGER;
    v_total_trigger_count INTEGER;
BEGIN
    IF to_regclass('public.ttl_iis_report_documents_v2') IS NULL
       OR to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL
       OR to_regclass('public.ttl_investigation_events_v2') IS NULL THEN
        RAISE EXCEPTION 'IIS-08-03 correction stopped: one or more required report/event tables are absent';
    END IF;

    IF to_regprocedure('public.ttl_iis0803_report_event_pair_guard()') IS NULL THEN
        RAISE EXCEPTION 'IIS-08-03 correction stopped: expected shared event-pair guard function is absent';
    END IF;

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
          ON c.table_schema='public'
         AND c.table_name=r.table_name
         AND c.column_name=r.column_name
        WHERE c.column_name IS NULL
    )
    SELECT (SELECT count(*) FROM required_columns),
           (SELECT count(*) FROM missing_columns)
      INTO v_required_column_count, v_missing_column_count;

    IF v_missing_column_count <> 0 THEN
        RAISE EXCEPTION 'IIS-08-03 correction stopped: % of % required columns are missing',
            v_missing_column_count, v_required_column_count;
    END IF;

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
        ),
        count(*)
      INTO v_trigger_count, v_total_trigger_count
    FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE t.tgfoid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()')
      AND NOT t.tgisinternal;

    IF v_trigger_count <> 2 OR v_total_trigger_count <> 2 THEN
        RAISE EXCEPTION 'IIS-08-03 correction stopped: expected exactly two enabled AFTER INSERT, initially-deferred event-pair triggers; valid %, total %',
            v_trigger_count, v_total_trigger_count;
    END IF;

    SELECT p.prosrc INTO v_function_source
    FROM pg_proc p
    WHERE p.oid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()');

    IF NOT (
        (position('NEW.artifact_id' IN v_function_source) > 0
         AND position('NEW.content_sha256' IN v_function_source) > 0)
        OR
        position('ELSIF TG_TABLE_NAME = ''ttl_iis_report_artifacts_v2'' THEN' IN v_function_source) > 0
    ) THEN
        RAISE EXCEPTION 'IIS-08-03 correction stopped: existing function definition is not the recognized original or corrected implementation';
    END IF;
END;
$preflight$;

CREATE OR REPLACE FUNCTION public.ttl_iis0803_report_event_pair_guard()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_TABLE_SCHEMA <> 'public' THEN
        RAISE EXCEPTION 'IIS-08-03 event-pair guard is restricted to the public report registries';
    END IF;

    IF TG_TABLE_NAME = 'ttl_iis_report_documents_v2' THEN
        -- Document path: reference document columns only. No artifact-only NEW fields
        -- are parsed or evaluated in this branch.
        IF NOT EXISTS (
            SELECT 1
            FROM public.ttl_investigation_events_v2 e
            WHERE e.workspace_id = NEW.workspace_id
              AND e.investigation_id = NEW.investigation_id
              AND e.aggregate_type = 'CASE'
              AND e.aggregate_id = NEW.investigation_id
              AND e.event_type = 'INVESTIGATION_REPORT_DOCUMENT_ASSEMBLED'
              AND e.actor_id = NEW.created_by_user_id
              AND e.payload_json->>'report_id' = NEW.report_id
              AND (e.payload_json->>'version_number')::integer = NEW.version_number
              AND e.payload_json->>'document_id' = NEW.document_id
              AND e.payload_json->>'document_sha256' = NEW.document_sha256
              AND e.payload_json->>'contract_hash' = NEW.contract_hash
              AND e.payload_json->>'source_snapshot_sha256' = NEW.source_snapshot_sha256
              AND e.payload_json->>'idempotency_key' = NEW.idempotency_key
        ) THEN
            RAISE EXCEPTION 'IIS-08-03 document insert must be paired with its exact append-only case event';
        END IF;

    ELSIF TG_TABLE_NAME = 'ttl_iis_report_artifacts_v2' THEN
        -- Artifact path: document lineage plus artifact identity, content hash and
        -- internal-review status must match the exact append-only case event.
        IF NOT EXISTS (
            SELECT 1
            FROM public.ttl_investigation_events_v2 e
            WHERE e.workspace_id = NEW.workspace_id
              AND e.investigation_id = NEW.investigation_id
              AND e.aggregate_type = 'CASE'
              AND e.aggregate_id = NEW.investigation_id
              AND e.event_type = 'INVESTIGATION_REPORT_ARTIFACT_RENDERED'
              AND e.actor_id = NEW.created_by_user_id
              AND e.payload_json->>'report_id' = NEW.report_id
              AND (e.payload_json->>'version_number')::integer = NEW.version_number
              AND e.payload_json->>'document_id' = NEW.document_id
              AND e.payload_json->>'document_sha256' = NEW.document_sha256
              AND e.payload_json->>'contract_hash' = NEW.contract_hash
              AND e.payload_json->>'source_snapshot_sha256' = NEW.source_snapshot_sha256
              AND e.payload_json->>'idempotency_key' = NEW.idempotency_key
              AND e.payload_json->>'artifact_id' = NEW.artifact_id
              AND e.payload_json->>'content_sha256' = NEW.content_sha256
              AND NEW.artifact_status = 'INTERNAL_REVIEW_COPY'
              AND e.payload_json->>'artifact_status' = 'INTERNAL_REVIEW_COPY'
        ) THEN
            RAISE EXCEPTION 'IIS-08-03 artifact insert must be paired with its exact append-only case event';
        END IF;

    ELSE
        RAISE EXCEPTION 'IIS-08-03 event-pair guard received an unsupported table: %', TG_TABLE_NAME;
    END IF;

    RETURN NULL;
END;
$function$;

DO $postcondition$
DECLARE
    v_function_source TEXT;
    v_doc_branch_position INTEGER;
    v_artifact_branch_position INTEGER;
    v_doc_branch TEXT;
    v_trigger_count INTEGER;
BEGIN
    SELECT p.prosrc INTO v_function_source
    FROM pg_proc p
    WHERE p.oid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()');

    v_doc_branch_position := position('IF TG_TABLE_NAME = ''ttl_iis_report_documents_v2'' THEN' IN v_function_source);
    v_artifact_branch_position := position('ELSIF TG_TABLE_NAME = ''ttl_iis_report_artifacts_v2'' THEN' IN v_function_source);

    IF v_doc_branch_position = 0 OR v_artifact_branch_position <= v_doc_branch_position THEN
        RAISE EXCEPTION 'IIS-08-03 correction postcondition failed: separate document/artifact branches are absent';
    END IF;

    v_doc_branch := substring(v_function_source FROM v_doc_branch_position FOR (v_artifact_branch_position - v_doc_branch_position));
    IF position('NEW.artifact_id' IN v_doc_branch) > 0
       OR position('NEW.content_sha256' IN v_doc_branch) > 0
       OR position('NEW.artifact_status' IN v_doc_branch) > 0 THEN
        RAISE EXCEPTION 'IIS-08-03 correction postcondition failed: document branch still references artifact-only fields';
    END IF;

    IF position('NEW.artifact_id' IN substring(v_function_source FROM v_artifact_branch_position)) = 0
       OR position('NEW.content_sha256' IN substring(v_function_source FROM v_artifact_branch_position)) = 0
       OR position('NEW.artifact_status' IN substring(v_function_source FROM v_artifact_branch_position)) = 0 THEN
        RAISE EXCEPTION 'IIS-08-03 correction postcondition failed: artifact branch lacks exact artifact-field checks';
    END IF;

    SELECT count(*) INTO v_trigger_count
    FROM pg_trigger t
    JOIN pg_class c ON c.oid=t.tgrelid
    JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND t.tgfoid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()')
      AND NOT t.tgisinternal
      AND t.tgenabled IN ('O','A')
      AND t.tgtype=5
      AND t.tgdeferrable
      AND t.tginitdeferred
      AND (
          (c.relname='ttl_iis_report_documents_v2' AND t.tgname='trg_iis0803_document_event_pair')
          OR
          (c.relname='ttl_iis_report_artifacts_v2' AND t.tgname='trg_iis0803_artifact_event_pair')
      );
    IF v_trigger_count <> 2 THEN
        RAISE EXCEPTION 'IIS-08-03 correction postcondition failed: expected two unchanged enabled deferred event-pair triggers';
    END IF;
END;
$postcondition$;

COMMIT;
