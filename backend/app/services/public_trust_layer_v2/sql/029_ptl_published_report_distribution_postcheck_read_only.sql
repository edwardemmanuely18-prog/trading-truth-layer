-- Read-only verification of the direct published-report distribution upgrade.
DO $postcheck$
DECLARE
  v_status boolean;
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
     WHERE table_schema='public' AND table_name='ttl_ptl_artifact_access_requests_v2'
       AND column_name='publication_review_id' AND is_nullable='YES'
  ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_PUBLICATION_BINDING_COLUMN_MISSING'; END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_ptl_artifact_access_requests_v2'::regclass
       AND conname='fk_ptl_file_request_publication_review_v2'
  ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_REVIEW_FOREIGN_KEY_MISSING'; END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_proc WHERE oid='public.ttl_ptl_consume_recipient_file_grant_v2(text,text)'::regprocedure
      AND prosecdef AND pg_get_userbyid(proowner)='ttl_ptl_file_access_definer'
  ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_CONSUMER_FUNCTION_INVALID'; END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_proc WHERE oid='public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure
      AND pg_get_userbyid(proowner)='ttl_ptl_file_access_definer'
  ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_REQUEST_GUARD_MISSING'; END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
     WHERE conrelid='public.ttl_ptl_artifact_access_events_v2'::regclass
       AND pg_get_constraintdef(oid) LIKE '%DISTRIBUTION_AUTHORIZED%'
  ) THEN RAISE EXCEPTION 'PTL_DISTRIBUTION_AUDIT_EVENT_CONSTRAINT_MISSING'; END IF;
  IF pg_has_role('ttl_app_runtime','ttl_ptl_file_access_definer','MEMBER') THEN
    RAISE EXCEPTION 'PTL_DISTRIBUTION_RUNTIME_DEFiner_MEMBERSHIP_FORBIDDEN';
  END IF;
  IF has_column_privilege('ttl_app_runtime','public.ttl_ptl_artifact_access_grants_v2','token_sha256','SELECT') THEN
    RAISE EXCEPTION 'PTL_DISTRIBUTION_RUNTIME_TOKEN_HASH_READ_FORBIDDEN';
  END IF;
  RAISE NOTICE 'PTL_PUBLISHED_REPORT_DISTRIBUTION_POSTCHECK_PASS';
END;
$postcheck$;
