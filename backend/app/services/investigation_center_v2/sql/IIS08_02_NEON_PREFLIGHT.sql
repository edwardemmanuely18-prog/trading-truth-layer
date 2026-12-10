-- IIS-08-02 read-only Neon preflight. Run in the target production branch/database.
-- Stop unless the result marker is READY_FOR_IIS08_02_MIGRATION and every prerequisite is PRESENT.
BEGIN;
SET TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

DO $$
DECLARE v_missing TEXT[] := ARRAY[]::TEXT[];
BEGIN
    IF to_regclass('public.ttl_investigation_cases_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_investigation_cases_v2'); END IF;
    IF to_regclass('public.ttl_investigation_events_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_investigation_events_v2'); END IF;
    IF to_regclass('public.ttl_iis_case_access_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_case_access_v2'); END IF;
    IF to_regclass('public.ttl_iis_scope_versions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_scope_versions_v2'); END IF;
    IF to_regclass('public.ttl_iis_findings_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_findings_v2'); END IF;
    IF to_regclass('public.ttl_iis_finding_versions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_finding_versions_v2'); END IF;
    IF to_regclass('public.ttl_iis_conclusions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_conclusions_v2'); END IF;
    IF to_regclass('public.ttl_iis_conclusion_versions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_conclusion_versions_v2'); END IF;
    IF to_regclass('public.ttl_iis_evidence_requirements_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_evidence_requirements_v2'); END IF;
    IF to_regclass('public.ttl_iis_derived_artifact_requests_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_derived_artifact_requests_v2'); END IF;
    IF to_regclass('public.ttl_iis_evidence_links_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_evidence_links_v2'); END IF;
    IF to_regclass('public.ttl_iis_action_versions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_action_versions_v2'); END IF;
    IF to_regclass('public.ttl_iis_analysis_workpapers_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_analysis_workpapers_v2'); END IF;
    IF to_regclass('public.ttl_iis_temporal_reconstructions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_temporal_reconstructions_v2'); END IF;
    IF to_regclass('public.ttl_iis_historical_replays_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_historical_replays_v2'); END IF;
    IF cardinality(v_missing) > 0 THEN
        RAISE EXCEPTION 'IIS-08-02 missing prerequisite tables: %', array_to_string(v_missing, ', ');
    END IF;

    IF to_regclass('public.ttl_iis_reports_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_report_versions_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_report_reviews_v2') IS NOT NULL
       OR to_regclass('public.ttl_iis_report_approvals_v2') IS NOT NULL THEN
        RAISE EXCEPTION 'IIS-08-02 target table already exists. Do not run migration 012; inspect current state and postcheck first.';
    END IF;

    IF to_regclass('public.uq_iis_cases_workspace_investigation') IS NULL
       OR to_regclass('public.uq_iis_scope_reference') IS NULL THEN
        RAISE EXCEPTION 'Required IIS case or scope identity indexes are missing';
    END IF;

    IF to_regprocedure('public.ttl_iis07_assignment_eligible(integer,text,character varying,character varying,character varying,character varying,timestamp with time zone)') IS NULL
       OR to_regprocedure('public.ttl_iis07_has_active_conflict(integer,text,character varying)') IS NULL THEN
        RAISE EXCEPTION 'IIS-07 assignment eligibility or conflict validator functions are missing';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_cases_v2' AND column_name='authority_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_cases_v2' AND column_name='initiated_by_user_id')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='payload_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='actor_id' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='event_sequence')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_investigation_events_v2' AND column_name='event_hash')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='actions_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_case_access_v2' AND column_name='access_boundary_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2' AND column_name='scope_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_scope_versions_v2' AND column_name='version_number' AND data_type='integer')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_finding_versions_v2' AND column_name='payload_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_finding_versions_v2' AND column_name='workflow_status' AND data_type='character varying')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_conclusion_versions_v2' AND column_name='payload_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_evidence_links_v2' AND column_name='evidence_version' AND data_type='integer')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_evidence_links_v2' AND column_name='evidence_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_evidence_requirements_v2' AND column_name='scope_version_id')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_derived_artifact_requests_v2' AND column_name='scope_version_id')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_action_versions_v2' AND column_name='plan_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_analysis_workpapers_v2' AND column_name='workplan_version' AND data_type='integer')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_temporal_reconstructions_v2' AND column_name='payload_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_historical_replays_v2' AND column_name='snapshot_hash' AND data_type='character') THEN
        RAISE EXCEPTION 'IIS-08-02 prerequisite columns or data types differ from the audited source baseline';
    END IF;
END $$;

SELECT 'READY_FOR_IIS08_02_MIGRATION' AS preflight_result;
SELECT table_name, 'PRESENT' AS prerequisite_status
FROM information_schema.tables
WHERE table_schema='public' AND table_name IN (
 'ttl_investigation_cases_v2','ttl_investigation_events_v2','ttl_iis_case_access_v2',
 'ttl_iis_scope_versions_v2','ttl_iis_findings_v2','ttl_iis_finding_versions_v2',
 'ttl_iis_conclusions_v2','ttl_iis_conclusion_versions_v2','ttl_iis_evidence_requirements_v2',
 'ttl_iis_derived_artifact_requests_v2','ttl_iis_evidence_links_v2','ttl_iis_action_versions_v2',
 'ttl_iis_analysis_workpapers_v2','ttl_iis_temporal_reconstructions_v2','ttl_iis_historical_replays_v2'
)
ORDER BY table_name;
COMMIT;
