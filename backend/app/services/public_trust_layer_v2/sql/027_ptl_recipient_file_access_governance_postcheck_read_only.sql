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
        SELECT 1
          FROM pg_class c
          JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public'
           AND c.relname=t.name
           AND c.relrowsecurity
           AND c.relforcerowsecurity
      );
    IF v_bad <> 0 THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_RLS_NOT_FORCED';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_proc
         WHERE oid='public.ttl_ptl_consume_recipient_file_grant_v2(text,text)'::regprocedure
           AND prosecdef
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_CONSUMER_SIGNATURE_OR_SECURITY_NOT_VALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc
         WHERE oid='public.ttl_ptl_revoke_recipient_file_grant_v2(integer,uuid,integer,text)'::regprocedure
           AND prosecdef
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_REVOKER_SIGNATURE_OR_SECURITY_NOT_VALID';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc
         WHERE oid='public.ttl_ptl_get_recipient_file_grant_status_v2(integer,uuid)'::regprocedure
           AND prosecdef
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_proc
         WHERE oid='public.ttl_ptl_verify_recipient_file_access_event_chain_v2(integer,uuid)'::regprocedure
           AND prosecdef
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_SAFE_READ_FUNCTIONS_MISSING';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_event_immutable_v2' AND NOT tgisinternal)
       OR NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_event_prepare_v2' AND NOT tgisinternal)
       OR NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_request_insert_guard_v2' AND NOT tgisinternal)
       OR NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_request_guard_v2' AND NOT tgisinternal)
       OR NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_grant_insert_guard_v2' AND NOT tgisinternal)
       OR NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='trg_ptl_file_access_grant_guard_v2' AND NOT tgisinternal) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_REQUIRED_TRIGGERS_MISSING';
    END IF;

    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_events_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_events_v2','DELETE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_grants_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_grants_v2','DELETE') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_MUTATION_PRIVILEGE_PRESENT';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_grants_v2','SELECT')
       OR has_column_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_grants_v2','token_sha256','SELECT')
       OR NOT has_column_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_grants_v2','created_at','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_requests_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_events_v2','SELECT')
       OR NOT has_table_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_events_v2','INSERT') THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_RUNTIME_PRIVILEGES_MISSING_OR_GRANT_HASH_READABLE';
    END IF;
    IF NOT has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_consume_recipient_file_grant_v2(text,text)',
        'EXECUTE'
    ) OR NOT has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_revoke_recipient_file_grant_v2(integer,uuid,integer,text)',
        'EXECUTE'
    ) OR NOT has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_get_recipient_file_grant_status_v2(integer,uuid)',
        'EXECUTE'
    ) OR NOT has_function_privilege(
        'ttl_app_runtime',
        'public.ttl_ptl_verify_recipient_file_access_event_chain_v2(integer,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'PTL_FILE_ACCESS_POSTCHECK_FUNCTION_EXECUTE_MISSING';
    END IF;

    -- The migration must not enable external delivery or alter publication state.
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

    RAISE NOTICE 'PTL_FILE_ACCESS_POSTCHECK_PASS: RLS, exact SECURITY DEFINER functions, protected grants and append-only event controls present. No data changed.';
END;
$postcheck$;
