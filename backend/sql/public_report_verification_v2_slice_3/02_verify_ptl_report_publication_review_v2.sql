-- TTL Public Report Verification V2 / Slice 3
-- Read-only post-install acceptance verification.

DO $verify$
DECLARE
    v_branch text;
    v_tables integer;
    v_policies integer;
    v_triggers integer;
    v_bad integer;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_WRONG_NEON_TARGET';
    END IF;

    SELECT count(*) INTO v_tables
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND c.relname IN ('ttl_ptl_report_publication_reviews_v2','ttl_ptl_report_publication_review_events_v2')
      AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity;
    IF v_tables <> 2 THEN RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_TABLE_OR_FORCED_RLS_MISSING'; END IF;

    SELECT count(*) INTO v_policies
    FROM pg_policies
    WHERE schemaname='public'
      AND policyname IN (
        'ttl_ptl_report_review_workspace_scope_v2',
        'ttl_ptl_report_review_submitter_insert_v2',
        'ttl_ptl_report_review_event_workspace_scope_v2',
        'ttl_ptl_report_review_event_actor_insert_v2'
      );
    IF v_policies <> 4 THEN RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_REQUIRED_RLS_POLICIES_MISSING'; END IF;

    SELECT count(*) INTO v_triggers
    FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='public'
      AND t.tgname IN (
        'trg_ttl_ptl_report_review_event_guard_v2',
        'trg_ttl_ptl_report_review_immutable_v2',
        'trg_ttl_ptl_report_review_reject_truncate_v2',
        'trg_ttl_ptl_report_review_events_immutable_v2',
        'trg_ttl_ptl_report_review_events_reject_truncate_v2'
      ) AND NOT t.tgisinternal;
    IF v_triggers <> 5 THEN RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_REQUIRED_TRIGGERS_MISSING'; END IF;

    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_reviews_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_reviews_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_review_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_review_events_v2','DELETE') THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_RUNTIME_MUTATION_PRIVILEGE_PRESENT';
    END IF;

    IF NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_reviews_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_reviews_v2','INSERT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_review_events_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_review_events_v2','INSERT') THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_RUNTIME_REQUIRED_PRIVILEGES_MISSING';
    END IF;

    IF to_regprocedure('public.ttl_ptl_report_review_event_guard_v2()') IS NULL THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_VERIFY_EVENT_GUARD_MISSING';
    END IF;
END
$verify$;

SELECT 'TTL_PRV2_S3_VERIFY_PASSED' AS verification_status,
       current_setting('neon.branch_id', true) AS branch_id,
       (SELECT count(*) FROM public.ttl_ptl_report_publication_reviews_v2) AS review_count,
       (SELECT count(*) FROM public.ttl_ptl_report_publication_review_events_v2) AS review_event_count,
       (SELECT count(*) FROM pg_policies WHERE schemaname='public' AND policyname LIKE 'ttl_ptl_report_review_%_v2') AS review_policy_count;
