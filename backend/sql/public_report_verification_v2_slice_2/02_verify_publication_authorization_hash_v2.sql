-- TTL Public Report Verification V2 — Slice 2 read-only postcheck
DO $verify$
DECLARE
    v_branch text;
    v_type text;
    v_rls boolean;
    v_forced boolean;
    v_policy_count integer;
    v_bad integer;
    v_source text;
BEGIN
    IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_WRONG_DATABASE_OR_ROLE';
    END IF;
    v_branch := current_setting('neon.branch_id', true);
    IF coalesce(v_branch, '') <> 'br-round-dust-al1pfdjf' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_WRONG_NEON_BRANCH';
    END IF;
    SELECT data_type INTO v_type
    FROM information_schema.columns
    WHERE table_schema='public'
      AND table_name='ttl_public_report_registry_events_v2'
      AND column_name='publication_authorization_sha256';
    IF v_type <> 'character' THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_AUTHORIZATION_HASH_COLUMN_MISSING_OR_WRONG_TYPE';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint c
        JOIN pg_class t ON t.oid=c.conrelid
        JOIN pg_namespace n ON n.oid=t.relnamespace
        WHERE n.nspname='public'
          AND t.relname='ttl_public_report_registry_events_v2'
          AND c.conname='ck_ttl_public_report_event_authorization_sha256_v2'
          AND c.convalidated
    ) THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_AUTHORIZATION_HASH_CONSTRAINT_MISSING';
    END IF;
    IF has_column_privilege('ttl_app_runtime', 'public.ttl_public_report_registry_events_v2', 'publication_authorization_sha256', 'SELECT') THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_AUTHORIZATION_HASH_COLUMN_EXPOSED_TO_RUNTIME_SELECT';
    END IF;
    SELECT c.relrowsecurity, c.relforcerowsecurity
      INTO v_rls, v_forced
      FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_public_report_registry_events_v2';
    IF v_rls IS NOT TRUE OR v_forced IS NOT TRUE THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_EVENT_RLS_BASELINE_CHANGED';
    END IF;
    SELECT pg_get_functiondef('public.ttl_prv2_validate_report_event()'::regprocedure)
      INTO v_source;
    IF position('publication_authorization_sha256' IN v_source) = 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_EVENT_TRIGGER_NOT_UPDATED';
    END IF;
    SELECT count(*) INTO v_policy_count
    FROM pg_policies
    WHERE schemaname='public' AND policyname LIKE 'ttl_prv2_%';
    IF v_policy_count <> 8 THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_BASE_POLICY_COUNT_CHANGED';
    END IF;
    SELECT count(*) INTO v_bad
    FROM public.ttl_public_report_registry_events_v2
    WHERE (event_type='PUBLISHED' AND (publication_authorization_sha256 IS NULL OR publication_authorization_sha256 !~ '^[0-9a-f]{64}$'))
       OR (event_type<>'PUBLISHED' AND publication_authorization_sha256 IS NOT NULL);
    IF v_bad <> 0 THEN
        RAISE EXCEPTION 'TTL_PRV2_S2_VERIFY_EVENT_AUTHORIZATION_HASH_INVARIANT_FAILED';
    END IF;
END
$verify$;

SELECT 'TTL_PRV2_S2_AUTHORIZATION_HASH_VERIFY_PASSED' AS verification_status;
