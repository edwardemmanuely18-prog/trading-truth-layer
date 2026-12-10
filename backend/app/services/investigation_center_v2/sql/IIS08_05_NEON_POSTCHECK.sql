-- IIS-08-05 read-only Neon postcheck. Require IIS08_05_POSTCHECK_PASSED.
BEGIN;
SET TRANSACTION READ ONLY;
WITH expected AS (
    SELECT
      to_regclass('public.ttl_iis_report_disclosures_v2') IS NOT NULL AS table_exists,
      to_regclass('public.ix_iis0805_disclosure_case_time') IS NOT NULL AS case_index,
      to_regclass('public.ix_iis0805_disclosure_report_version') IS NOT NULL AS report_index,
      to_regprocedure('public.ttl_iis0805_validate_disclosure_insert()') IS NOT NULL AS validate_function,
      to_regprocedure('public.ttl_iis0805_disclosure_append_only()') IS NOT NULL AS append_only_function,
      to_regprocedure('public.ttl_iis0805_disclosure_event_pair_guard()') IS NOT NULL AS event_pair_function,
      (SELECT count(*)=4 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='ttl_iis_report_disclosures_v2' AND NOT t.tgisinternal) AS trigger_count,
      (SELECT count(*)=18 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relname='ttl_iis_report_disclosures_v2') AS constraint_count,
      (SELECT count(*)=18 FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public' AND t.relname='ttl_iis_report_disclosures_v2'
          AND c.conname IN (
            'pk_iis0805_report_disclosure','uq_iis0805_disclosure_idempotency','uq_iis0805_disclosure_event',
            'fk_iis0805_disclosure_report_version','fk_iis0805_disclosure_document','fk_iis0805_disclosure_generation',
            'fk_iis0805_disclosure_assignment','ck_iis0805_disclosure_layer','ck_iis0805_disclosure_recipient',
            'ck_iis0805_disclosure_matrix','ck_iis0805_disclosure_status','ck_iis0805_disclosure_projection',
            'ck_iis0805_disclosure_redactions','ck_iis0805_disclosure_policy','ck_iis0805_disclosure_hashes',
            'ck_iis0805_disclosure_rationale','ck_iis0805_disclosure_key','ck_iis0805_disclosure_identity'
          )) AS named_constraints,
      (SELECT count(*)=4 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname='ttl_iis_report_disclosures_v2' AND NOT t.tgisinternal
          AND t.tgname IN ('trg_iis0805_validate_disclosure_insert','trg_iis0805_disclosure_no_update',
                           'trg_iis0805_disclosure_no_delete','trg_iis0805_disclosure_event_pair')) AS named_triggers,
      (SELECT count(*)=27 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ttl_iis_report_disclosures_v2'
          AND column_name IN ('disclosure_id','workspace_id','investigation_id','report_id','version_number',
            'document_id','disclosure_layer','recipient_class','projection_status','projection_json','projection_sha256',
            'redaction_count','redaction_manifest_json','redaction_manifest_sha256','policy_snapshot_json',
            'policy_sha256','document_sha256','contract_hash','source_snapshot_sha256','request_sha256',
            'rationale','created_by_user_id','created_by_assignment_id','idempotency_key','disclosure_event_id',
            'disclosure_event_hash','created_at')) AS required_columns
)
SELECT CASE WHEN table_exists AND case_index AND report_index AND validate_function
                  AND append_only_function AND event_pair_function AND trigger_count AND constraint_count
                  AND named_constraints AND named_triggers AND required_columns
            THEN 'IIS08_05_POSTCHECK_PASSED'
            ELSE 'IIS08_05_POSTCHECK_FAILED' END AS postcheck_gate,
       *
FROM expected;
COMMIT;
