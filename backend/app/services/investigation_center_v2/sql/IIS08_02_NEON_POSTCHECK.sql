-- IIS-08-02 read-only Neon postcheck for migration 012.
-- Run in the same database/branch as the successful migration. Stop unless PASS marker is returned.
BEGIN;
SET TRANSACTION READ ONLY;
SET LOCAL search_path TO public;

DO $$
DECLARE v_missing TEXT[] := ARRAY[]::TEXT[];
BEGIN
    IF to_regclass('public.ttl_iis_reports_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_reports_v2'); END IF;
    IF to_regclass('public.ttl_iis_report_versions_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_report_versions_v2'); END IF;
    IF to_regclass('public.ttl_iis_report_reviews_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_report_reviews_v2'); END IF;
    IF to_regclass('public.ttl_iis_report_approvals_v2') IS NULL THEN v_missing := array_append(v_missing,'ttl_iis_report_approvals_v2'); END IF;
    IF cardinality(v_missing)>0 THEN RAISE EXCEPTION 'IIS-08-02 missing target tables: %', array_to_string(v_missing, ', '); END IF;

    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_reports_v2' AND column_name='current_version' AND data_type='integer')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='source_snapshot_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='source_snapshot_sha256' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='methodology_json' AND data_type='jsonb')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='submitted_by_user_id')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='submitted_by_assignment_id')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_versions_v2' AND column_name='submitted_at')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_reviews_v2' AND column_name='review_payload_hash' AND data_type='character')
       OR NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='ttl_iis_report_approvals_v2' AND column_name='approval_payload_hash' AND data_type='character') THEN
        RAISE EXCEPTION 'IIS-08-02 report contract columns or data types are incomplete';
    END IF;

    IF EXISTS (
        SELECT 1 FROM (VALUES
        ('ttl_iis_reports_v2','uq_iis08_report_case_identity'),
        ('ttl_iis_reports_v2','fk_iis08_report_case'),
        ('ttl_iis_reports_v2','fk_iis08_report_creator_assignment'),
        ('ttl_iis_reports_v2','ck_iis08_report_type'),
        ('ttl_iis_reports_v2','ck_iis08_report_current_version'),
        ('ttl_iis_reports_v2','fk_iis08_report_current_version'),
        ('ttl_iis_report_versions_v2','pk_iis08_report_version'),
        ('ttl_iis_report_versions_v2','uq_iis08_report_version_scope'),
        ('ttl_iis_report_versions_v2','uq_iis08_report_version_idempotency'),
        ('ttl_iis_report_versions_v2','fk_iis08_report_version_anchor'),
        ('ttl_iis_report_versions_v2','fk_iis08_report_version_scope'),
        ('ttl_iis_report_versions_v2','fk_iis08_report_version_supersedes'),
        ('ttl_iis_report_versions_v2','fk_iis08_report_version_author_assignment'),
        ('ttl_iis_report_versions_v2','fk_iis08_report_version_submitter_assignment'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_chain'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_scope'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_title'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_purpose'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_audience'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_layer'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_audience_layer'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_classification'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_layout'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_methodology'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_snapshot'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_contract'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_hashes'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_status'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_submitter_consistency'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_submission_state'),
        ('ttl_iis_report_versions_v2','ck_iis08_report_version_idempotency'),
        ('ttl_iis_report_reviews_v2','uq_iis08_report_review_version'),
        ('ttl_iis_report_reviews_v2','uq_iis08_report_review_identity'),
        ('ttl_iis_report_reviews_v2','uq_iis08_report_review_ref'),
        ('ttl_iis_report_reviews_v2','uq_iis08_report_review_idempotency'),
        ('ttl_iis_report_reviews_v2','fk_iis08_report_review_version'),
        ('ttl_iis_report_reviews_v2','fk_iis08_report_review_assignment'),
        ('ttl_iis_report_reviews_v2','ck_iis08_report_review_decision'),
        ('ttl_iis_report_reviews_v2','ck_iis08_report_review_rationale'),
        ('ttl_iis_report_reviews_v2','ck_iis08_report_review_hashes'),
        ('ttl_iis_report_reviews_v2','ck_iis08_report_review_key'),
        ('ttl_iis_report_approvals_v2','uq_iis08_report_approval_version'),
        ('ttl_iis_report_approvals_v2','uq_iis08_report_approval_identity'),
        ('ttl_iis_report_approvals_v2','uq_iis08_report_approval_idempotency'),
        ('ttl_iis_report_approvals_v2','fk_iis08_report_approval_version'),
        ('ttl_iis_report_approvals_v2','fk_iis08_report_approval_review'),
        ('ttl_iis_report_approvals_v2','fk_iis08_report_approval_assignment'),
        ('ttl_iis_report_approvals_v2','ck_iis08_report_approval_decision'),
        ('ttl_iis_report_approvals_v2','ck_iis08_report_approval_rationale'),
        ('ttl_iis_report_approvals_v2','ck_iis08_report_approval_hashes'),
        ('ttl_iis_report_approvals_v2','ck_iis08_report_approval_key')
        ) AS expected(table_name,constraint_name)
        LEFT JOIN pg_constraint c
          ON c.connamespace='public'::regnamespace AND c.conrelid=format('public.%I',expected.table_name)::regclass
         AND c.conname=expected.constraint_name
        WHERE c.oid IS NULL
    ) THEN RAISE EXCEPTION 'IIS-08-02 named constraint ownership/inventory check failed'; END IF;

    IF EXISTS (
        SELECT 1 FROM (VALUES
        ('ttl_iis_scope_versions_v2','uq_iis08_report_scope_case_identity'),
        ('ttl_iis_reports_v2','ix_iis08_reports_case_type_created'),
        ('ttl_iis_report_versions_v2','ix_iis08_report_versions_case_status'),
        ('ttl_iis_report_reviews_v2','ix_iis08_report_reviews_case_time'),
        ('ttl_iis_report_approvals_v2','ix_iis08_report_approvals_case_time')
        ) AS expected(table_name,index_name)
        LEFT JOIN pg_class idx ON idx.relname=expected.index_name
        LEFT JOIN pg_namespace n ON n.oid=idx.relnamespace AND n.nspname='public'
        LEFT JOIN pg_index pi ON pi.indexrelid=idx.oid
        LEFT JOIN pg_class tbl ON tbl.oid=pi.indrelid AND tbl.relname=expected.table_name
        WHERE idx.oid IS NULL OR n.oid IS NULL OR tbl.oid IS NULL
    ) THEN RAISE EXCEPTION 'IIS-08-02 named index ownership/inventory check failed'; END IF;

    IF EXISTS (
        SELECT 1 FROM (VALUES
        ('ttl_iis_reports_v2','trg_iis08_validate_report_identity_insert'),
        ('ttl_iis_reports_v2','trg_iis08_report_identity_guard'),
        ('ttl_iis_report_versions_v2','trg_iis08_validate_report_version_insert'),
        ('ttl_iis_report_versions_v2','trg_iis08_report_version_guard'),
        ('ttl_iis_report_reviews_v2','trg_iis08_report_review_append_only'),
        ('ttl_iis_report_approvals_v2','trg_iis08_report_approval_append_only'),
        ('ttl_iis_report_reviews_v2','trg_iis08_validate_report_review'),
        ('ttl_iis_report_approvals_v2','trg_iis08_validate_report_approval'),
        ('ttl_iis_reports_v2','trg_iis08_report_identity_event_pair'),
        ('ttl_iis_report_versions_v2','trg_iis08_report_version_event_pair'),
        ('ttl_iis_report_reviews_v2','trg_iis08_report_review_event_pair'),
        ('ttl_iis_report_approvals_v2','trg_iis08_report_approval_event_pair')
        ) AS expected(table_name,trigger_name)
        LEFT JOIN pg_trigger t ON t.tgname=expected.trigger_name AND NOT t.tgisinternal
        LEFT JOIN pg_class tbl ON tbl.oid=t.tgrelid AND tbl.relname=expected.table_name
        LEFT JOIN pg_namespace n ON n.oid=tbl.relnamespace AND n.nspname='public'
        WHERE t.oid IS NULL OR tbl.oid IS NULL OR n.oid IS NULL
    ) THEN RAISE EXCEPTION 'IIS-08-02 trigger ownership/inventory check failed'; END IF;

    IF (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
        WHERE c.relnamespace='public'::regnamespace AND NOT t.tgisinternal AND t.tgname IN (
          'trg_iis08_report_identity_event_pair','trg_iis08_report_version_event_pair',
          'trg_iis08_report_review_event_pair','trg_iis08_report_approval_event_pair'
        ) AND t.tgdeferrable AND t.tginitdeferred) <> 4 THEN
        RAISE EXCEPTION 'IIS-08-02 event-pair constraint triggers are not all deferred';
    END IF;

    IF to_regprocedure('public.ttl_iis08_validate_report_identity_insert()') IS NULL
       OR to_regprocedure('public.ttl_iis08_report_identity_guard()') IS NULL
       OR to_regprocedure('public.ttl_iis08_validate_report_version_insert()') IS NULL
       OR to_regprocedure('public.ttl_iis08_report_version_guard()') IS NULL
       OR to_regprocedure('public.ttl_iis08_report_decision_append_only()') IS NULL
       OR to_regprocedure('public.ttl_iis08_validate_report_review()') IS NULL
       OR to_regprocedure('public.ttl_iis08_validate_report_approval()') IS NULL
       OR to_regprocedure('public.ttl_iis08_report_event_pair_guard()') IS NULL THEN
        RAISE EXCEPTION 'IIS-08-02 report validation/immutability functions are incomplete';
    END IF;
END $$;

SELECT 'IIS08_02_POSTCHECK_PASSED' AS postcheck_result;
SELECT table_name, 'PRESENT' AS status FROM information_schema.tables
WHERE table_schema='public' AND table_name IN (
 'ttl_iis_reports_v2','ttl_iis_report_versions_v2','ttl_iis_report_reviews_v2','ttl_iis_report_approvals_v2'
) ORDER BY table_name;
SELECT c.relname AS owning_table, idx.relname AS index_name
FROM pg_class idx JOIN pg_index i ON i.indexrelid=idx.oid JOIN pg_class c ON c.oid=i.indrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public' AND idx.relname IN ('uq_iis08_report_scope_case_identity', 'ix_iis08_reports_case_type_created', 'ix_iis08_report_versions_case_status', 'ix_iis08_report_reviews_case_time', 'ix_iis08_report_approvals_case_time')
ORDER BY c.relname,idx.relname;
SELECT c.relname AS owning_table, t.tgname AS trigger_name, t.tgdeferrable, t.tginitdeferred
FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
WHERE c.relnamespace='public'::regnamespace AND NOT t.tgisinternal AND t.tgname IN ('trg_iis08_validate_report_identity_insert', 'trg_iis08_report_identity_guard', 'trg_iis08_validate_report_version_insert', 'trg_iis08_report_version_guard', 'trg_iis08_report_review_append_only', 'trg_iis08_report_approval_append_only', 'trg_iis08_validate_report_review', 'trg_iis08_validate_report_approval', 'trg_iis08_report_identity_event_pair', 'trg_iis08_report_version_event_pair', 'trg_iis08_report_review_event_pair', 'trg_iis08_report_approval_event_pair')
ORDER BY c.relname,t.tgname;
COMMIT;
