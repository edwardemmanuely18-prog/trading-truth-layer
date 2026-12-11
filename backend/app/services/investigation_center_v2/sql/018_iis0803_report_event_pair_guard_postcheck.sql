-- IIS-08-03 report event-pair guard correction: READ-ONLY POSTCHECK.
-- Run after migration 018 has completed successfully.
BEGIN;
SET TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

-- 1. The replacement function must have distinct table-shape branches.
WITH f AS (
    SELECT p.prosrc
    FROM pg_proc p
    WHERE p.oid=to_regprocedure('public.ttl_iis0803_report_event_pair_guard()')
), positions AS (
    SELECT
        prosrc,
        position('IF TG_TABLE_NAME = ''ttl_iis_report_documents_v2'' THEN' IN prosrc) AS document_branch,
        position('ELSIF TG_TABLE_NAME = ''ttl_iis_report_artifacts_v2'' THEN' IN prosrc) AS artifact_branch
    FROM f
), branch_checks AS (
    SELECT
        document_branch > 0 AS document_branch_present,
        artifact_branch > document_branch AS artifact_branch_present,
        CASE WHEN artifact_branch > document_branch AND document_branch > 0
             THEN substring(prosrc FROM document_branch FOR (artifact_branch-document_branch))
             ELSE '' END AS document_branch_source,
        CASE WHEN artifact_branch > 0
             THEN substring(prosrc FROM artifact_branch)
             ELSE '' END AS artifact_branch_source
    FROM positions
)
SELECT
    document_branch_present,
    artifact_branch_present,
    position('NEW.artifact_id' IN document_branch_source)=0
      AND position('NEW.content_sha256' IN document_branch_source)=0
      AND position('NEW.artifact_status' IN document_branch_source)=0
        AS document_branch_uses_document_fields_only,
    position('NEW.artifact_id' IN artifact_branch_source)>0
      AND position('NEW.content_sha256' IN artifact_branch_source)>0
      AND position('NEW.artifact_status' IN artifact_branch_source)>0
        AS artifact_branch_checks_exact_artifact_fields
FROM branch_checks;

-- 2. Both original deferred constraint triggers must remain attached and enabled.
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
  AND t.tgname IN ('trg_iis0803_document_event_pair','trg_iis0803_artifact_event_pair')
  AND NOT t.tgisinternal
ORDER BY c.relname, t.tgname;

-- 3. Confirm the event table and both report registries retain RLS/policy posture.
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) AS policy_count
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
      'ttl_iis_report_documents_v2',
      'ttl_iis_report_artifacts_v2',
      'ttl_investigation_events_v2'
  )
ORDER BY c.relname;

COMMIT;
