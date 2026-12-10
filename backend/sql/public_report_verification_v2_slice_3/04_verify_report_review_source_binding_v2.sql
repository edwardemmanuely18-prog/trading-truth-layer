-- Read-only verification of Slice 3 source/AIV2 binding hardening.
DO $verify$
DECLARE
    v_branch text;
    v_constraint boolean;
    v_trigger boolean;
    v_rls boolean;
    v_forced boolean;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_VERIFY_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf'
       OR current_setting('neon.project_id', true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_VERIFY_WRONG_NEON_TARGET';
    END IF;
    SELECT EXISTS (
        SELECT 1 FROM pg_constraint c
        WHERE c.conrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND c.conname='ck_ttl_ptl_report_review_classification_disclosure_v2'
          AND c.convalidated
    ) INTO v_constraint;
    SELECT EXISTS (
        SELECT 1 FROM pg_trigger t
        WHERE t.tgrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
          AND t.tgname='trg_ttl_ptl_report_review_source_guard_v2'
          AND NOT t.tgisinternal
    ) INTO v_trigger;
    SELECT c.relrowsecurity, c.relforcerowsecurity
      INTO v_rls, v_forced
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_ptl_report_publication_reviews_v2';
    IF NOT v_constraint OR NOT v_trigger OR v_rls IS NOT TRUE OR v_forced IS NOT TRUE THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_VERIFY_CONTRACT_MISSING';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_reviews_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_report_publication_reviews_v2','DELETE') THEN
        RAISE EXCEPTION 'TTL_PRV2_S3_HARDEN_VERIFY_RUNTIME_MUTATION_PRIVILEGE_PRESENT';
    END IF;
END
$verify$;
SELECT 'TTL_PRV2_S3_SOURCE_BINDING_VERIFY_PASSED' AS verification_status,
       current_setting('neon.branch_id',true) AS branch_id,
       (SELECT count(*) FROM public.ttl_ptl_report_publication_reviews_v2) AS review_count,
       (SELECT count(*) FROM pg_trigger t
         WHERE t.tgrelid='public.ttl_ptl_report_publication_reviews_v2'::regclass
           AND t.tgname='trg_ttl_ptl_report_review_source_guard_v2'
           AND NOT t.tgisinternal) AS source_binding_trigger_count;
