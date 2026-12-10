-- TTL Public Report Verification V2 — Slice 5 read-only postcheck.
DO $verify$
DECLARE
    v_branch text;
    v_rls boolean;
    v_forced boolean;
    v_policy_count integer;
    v_trigger_count integer;
    v_exec boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_WRONG_NEON_TARGET';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public'
          AND table_name='ttl_ptl_report_publication_reviews_v2'
          AND column_name='public_report_id'
          AND data_type='character varying'
          AND is_nullable='NO'
    ) THEN RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_RPT2_COLUMN_MISSING'; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND c.conname='ck_ttl_ptl_report_review_public_report_id_v2'
          AND c.convalidated
    ) THEN RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_RPT2_FORMAT_CHECK_MISSING'; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND c.conname='uq_ttl_ptl_report_review_public_report_id_v2'
          AND c.contype='u'
    ) THEN RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_RPT2_UNIQUENESS_MISSING'; END IF;
    SELECT relrowsecurity, relforcerowsecurity INTO v_rls, v_forced
    FROM pg_class WHERE oid='public.ttl_ptl_report_publication_reviews_v2'::regclass;
    IF v_rls IS NOT TRUE OR v_forced IS NOT TRUE THEN
        RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_REVIEW_RLS_CHANGED';
    END IF;
    SELECT has_function_privilege('ttl_app_runtime','public.ttl_ptl_report_review_source_guard_v2()','EXECUTE') INTO v_exec;
    IF v_exec THEN RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_RUNTIME_SOURCE_GUARD_EXECUTE_GRANTED'; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        WHERE t.tgrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND t.tgname='trg_ttl_ptl_report_review_source_guard_v2'
          AND NOT t.tgisinternal
    ) THEN RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_SOURCE_GUARD_TRIGGER_MISSING'; END IF;
    SELECT count(*) INTO v_policy_count
    FROM pg_policies
    WHERE schemaname='public'
      AND policyname IN (
        'ttl_ptl_report_review_workspace_scope_v2',
        'ttl_ptl_report_review_submitter_insert_v2',
        'ttl_ptl_report_review_event_workspace_scope_v2',
        'ttl_ptl_report_review_event_actor_insert_v2'
      );
    IF v_policy_count<>4 THEN RAISE EXCEPTION 'TTL_PRV2_S5_VERIFY_POLICY_COUNT_CHANGED'; END IF;
    RAISE NOTICE 'TTL_PRV2_S5_VERIFY_PASSED branch=%', v_branch;
END
$verify$;

SELECT current_database() AS database_name,
       current_user AS sql_role,
       current_setting('neon.branch_id', true) AS branch_id,
       count(*) AS existing_report_reviews,
       count(*) FILTER (WHERE public_report_id ~ '^RPT2-[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$') AS valid_rpt2_identities
FROM public.ttl_ptl_report_publication_reviews_v2;
