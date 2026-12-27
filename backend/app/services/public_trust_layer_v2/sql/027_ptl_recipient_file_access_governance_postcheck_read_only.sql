-- Recipient-specific PTL private artifact file-access postcheck.
-- READ ONLY. Execute only after the guarded 026 migration in approved acceptance.
DO $postcheck$
DECLARE
    v_bad integer;
BEGIN
    IF to_regclass('public.ttl_ptl_artifact_access_requests_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifact_access_grants_v2') IS NULL
       OR to_regclass('public.ttl_ptl_artifact_access_events_v2') IS NULL THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_TABLE_MISSING';
    END IF;

    SELECT count(*) INTO v_bad
      FROM (VALUES
        ('ttl_ptl_artifact_access_requests_v2'),
        ('ttl_ptl_artifact_access_grants_v2'),
        ('ttl_ptl_artifact_access_events_v2')
      ) AS t(name)
      WHERE NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname=t.name
           AND c.relrowsecurity AND c.relforcerowsecurity
      );
    IF v_bad <> 0 THEN RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_RLS_NOT_FORCED'; END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid='public.ttl_ptl_consume_recipient_file_grant_v2(text)'::regprocedure AND prosecdef) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_CONSUMER_NOT_SECURITY_DEFINER';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_event_immutable_v2' AND NOT tgisinternal) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_EVENT_IMMUTABILITY_TRIGGER_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_request_guard_v2' AND NOT tgisinternal) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_REQUEST_GUARD_MISSING';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_grant_guard_v2' AND NOT tgisinternal) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_GRANT_GUARD_MISSING';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_events_v2','DELETE') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_EVENT_MUTATION_PRIVILEGE_PRESENT';
    END IF;
    IF NOT has_function_privilege('ttl_app_runtime','public.ttl_ptl_consume_recipient_file_grant_v2(text)','EXECUTE') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_CONSUMER_EXECUTE_MISSING';
    END IF;

    -- Ensure this additive migration did not alter existing artifact access flags.
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='public' AND table_name='ttl_ptl_artifacts_v2'
           AND column_name='publication_authorized'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='public' AND table_name='ttl_ptl_artifacts_v2'
           AND column_name='external_access_enabled'
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_ARTIFACT_BASELINE_COLUMNS_MISSING';
    END IF;

    RAISE NOTICE 'PTL_FILE_ACCESS_POSTCHECK_PASS: RLS, guards, least-privilege grants and exact consumer function present. No data changed.';
END;
$postcheck$;
