-- IIS-08-05 read-only Neon preflight. Execute in the same production/neondb target.
-- Do not run migration 015 unless the result is READY_FOR_IIS08_05_MIGRATION.
BEGIN;
SET TRANSACTION READ ONLY;
WITH checks AS (
    SELECT
      to_regclass('public.ttl_investigation_cases_v2') IS NOT NULL AS cases,
      to_regclass('public.ttl_investigation_events_v2') IS NOT NULL AS events,
      to_regclass('public.ttl_iis_case_access_v2') IS NOT NULL AS case_access,
      to_regclass('public.ttl_iis_report_versions_v2') IS NOT NULL AS report_versions,
      to_regclass('public.ttl_iis_report_documents_v2') IS NOT NULL AS report_documents,
      to_regclass('public.ttl_iis_report_artifacts_v2') IS NOT NULL AS report_artifacts,
      to_regclass('public.ttl_iis_report_generation_runs_v2') IS NOT NULL AS generation_runs,
      to_regclass('public.ttl_iis_report_disclosures_v2') IS NULL AS target_absent,
      to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NOT NULL AS assignment_guard,
      to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NOT NULL AS conflict_guard,
      EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='workflow_status' AND data_type='character varying') AS version_workflow_status,
      EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_documents_v2' AND column_name='document_json' AND data_type='jsonb') AS document_json,
      EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_documents_v2' AND column_name='document_sha256' AND data_type='character') AS document_hash,
      EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_generation_runs_v2' AND column_name='artifact_sha256' AND data_type='character') AS generation_artifact_hash,
      EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_generation_runs_v2' AND column_name='artifact_byte_length' AND data_type='bigint') AS generation_artifact_length,
      EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='event_hash' AND data_type='character') AS event_hash
)
SELECT CASE WHEN cases AND events AND case_access AND report_versions AND report_documents
                  AND report_artifacts AND generation_runs AND target_absent AND assignment_guard
                  AND conflict_guard AND version_workflow_status AND document_json AND document_hash
                  AND generation_artifact_hash AND generation_artifact_length AND event_hash
            THEN 'READY_FOR_IIS08_05_MIGRATION'
            ELSE 'STOP_IIS08_05_PREREQUISITE_OR_TARGET_STATE_MISMATCH' END AS migration_gate,
       *
FROM checks;
COMMIT;
