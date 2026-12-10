-- IIS-08-07 read-only Neon preflight. No DDL/DML and no procedural/dollar-quoted block.
BEGIN;
SET TRANSACTION READ ONLY;
WITH prerequisites AS (
  SELECT 'case table' AS check_name, to_regclass('public.ttl_investigation_cases_v2') IS NOT NULL AS present
  UNION ALL SELECT 'case event ledger', to_regclass('public.ttl_investigation_events_v2') IS NOT NULL
  UNION ALL SELECT 'case access assignments', to_regclass('public.ttl_iis_case_access_v2') IS NOT NULL
  UNION ALL SELECT 'authority mandates', to_regclass('public.ttl_iis_mandates_v2') IS NOT NULL
  UNION ALL SELECT 'approved scope versions', to_regclass('public.ttl_iis_scope_versions_v2') IS NOT NULL
  UNION ALL SELECT 'jurisdiction assessments', to_regclass('public.ttl_iis_jurisdiction_assessments_v2') IS NOT NULL
  UNION ALL SELECT 'approved workplans', to_regclass('public.ttl_iis_workplans_v2') IS NOT NULL
  UNION ALL SELECT 'finding versions', to_regclass('public.ttl_iis_finding_versions_v2') IS NOT NULL
  UNION ALL SELECT 'conclusion versions', to_regclass('public.ttl_iis_conclusion_versions_v2') IS NOT NULL
  UNION ALL SELECT 'actions and action versions', to_regclass('public.ttl_iis_actions_v2') IS NOT NULL AND to_regclass('public.ttl_iis_action_versions_v2') IS NOT NULL
  UNION ALL SELECT 'report approvals', to_regclass('public.ttl_iis_report_approvals_v2') IS NOT NULL
  UNION ALL SELECT 'report identities and current versions', to_regclass('public.ttl_iis_reports_v2') IS NOT NULL
  UNION ALL SELECT 'approved report versions', to_regclass('public.ttl_iis_report_versions_v2') IS NOT NULL
  UNION ALL SELECT 'report documents and PDF artifacts', to_regclass('public.ttl_iis_report_documents_v2') IS NOT NULL AND to_regclass('public.ttl_iis_report_artifacts_v2') IS NOT NULL
  UNION ALL SELECT 'report generation runs', to_regclass('public.ttl_iis_report_generation_runs_v2') IS NOT NULL
  UNION ALL SELECT 'report distribution event and recipient grant ledgers', to_regclass('public.ttl_iis_report_distribution_events_v2') IS NOT NULL AND to_regclass('public.ttl_iis_report_recipient_grants_v2') IS NOT NULL
  UNION ALL SELECT 'IIS-07 assignment eligibility guard', to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NOT NULL
  UNION ALL SELECT 'IIS case status constraint', EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_iis_case_status' AND conrelid='public.ttl_investigation_cases_v2'::regclass)
), targets AS (
  SELECT 'final snapshot table absent' AS check_name, to_regclass('public.ttl_iis_case_final_snapshots_v2') IS NULL AS present
  UNION ALL SELECT 'lifecycle event table absent', to_regclass('public.ttl_iis_case_lifecycle_events_v2') IS NULL
), combined AS (
  SELECT * FROM prerequisites UNION ALL SELECT * FROM targets
)
SELECT CASE WHEN bool_and(present) THEN 'READY_FOR_IIS08_07_MIGRATION' ELSE 'BLOCKED_IIS08_07_PREREQUISITES' END AS deployment_gate,
       count(*) FILTER (WHERE present) AS checks_passed,
       count(*) AS checks_total,
       jsonb_agg(jsonb_build_object('check',check_name,'result',CASE WHEN present THEN 'PRESENT' ELSE 'MISSING_OR_ALREADY_EXISTS' END) ORDER BY check_name) AS checks
FROM combined;
COMMIT;
