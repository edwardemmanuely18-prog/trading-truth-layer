-- IIS-08-06 read-only deployment gate. Execute in Neon production / neondb.
BEGIN;
SET TRANSACTION READ ONLY;
SET LOCAL search_path TO public;
DO $$
BEGIN
  IF to_regclass('public.ttl_investigation_cases_v2') IS NULL
     OR to_regclass('public.ttl_investigation_events_v2') IS NULL
     OR to_regclass('public.ttl_iis_case_access_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_versions_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_documents_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_artifacts_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_generation_runs_v2') IS NULL
     OR to_regclass('public.ttl_iis_report_disclosures_v2') IS NULL THEN
    RAISE EXCEPTION 'IIS-08-06 prerequisites missing; require accepted migrations 012 through 015';
  END IF;
  IF to_regclass('public.ttl_iis_report_distribution_events_v2') IS NOT NULL
     OR to_regclass('public.ttl_iis_report_recipient_grants_v2') IS NOT NULL THEN
    RAISE EXCEPTION 'IIS-08-06 target table already exists; inspect IIS08_06_NEON_POSTCHECK.sql before proceeding';
  END IF;
  IF to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NULL
     OR to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NULL THEN
    RAISE EXCEPTION 'IIS-07 assignment/conflict policy guards are missing';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_disclosures_v2' AND column_name='projection_sha256' AND data_type='character')
     OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_disclosures_v2' AND column_name='redaction_manifest_sha256' AND data_type='character')
     OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_disclosures_v2' AND column_name='policy_snapshot_json' AND data_type='jsonb')
     OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='workflow_status' AND data_type='character varying') THEN
    RAISE EXCEPTION 'IIS-08-05 or report-version schema differs from the accepted contract';
  END IF;
END $$;
SELECT 'READY_FOR_IIS08_06_MIGRATION' AS deployment_gate;
COMMIT;
