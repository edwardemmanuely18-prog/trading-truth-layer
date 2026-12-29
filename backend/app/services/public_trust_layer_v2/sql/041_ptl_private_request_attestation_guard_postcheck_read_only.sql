-- Read-only postcheck for the PTL private request attestation guard fix.
BEGIN;
SET TRANSACTION READ ONLY;
DO $postcheck$
DECLARE v_guard text;
BEGIN
 IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_POSTCHECK_WRONG_TARGET_OR_OPERATOR';
 END IF;
 SELECT pg_get_functiondef('public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure)
   INTO v_guard;
 IF v_guard NOT ILIKE '%APPROVER_ATTESTED%'
    OR v_guard NOT ILIKE '%APPROVER_ATTESTATION%'
    OR v_guard NOT ILIKE '%GRANT_ATTESTED%'
    OR v_guard NOT ILIKE '%attestation.actor_user_id=rr.verified_by_user_id%'
    OR v_guard NOT ILIKE '%attestation.evidence_version=rr.version_number%'
    OR v_guard NOT ILIKE '%attestation.evidence_sha256=rr.evidence_sha256%'
    OR v_guard NOT ILIKE '%attestation.evidence_reference=rr.evidence_reference%' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_POSTCHECK_GUARD_CONTRACT_INVALID';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_proc p
    WHERE p.oid='public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure
      AND p.prosecdef AND pg_get_userbyid(p.proowner)='ttl_ptl_file_access_definer'
      AND p.proconfig @> ARRAY['search_path=pg_catalog, public']
 ) THEN RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_POSTCHECK_FUNCTION_SECURITY_INVALID'; END IF;
 IF NOT has_table_privilege('ttl_ptl_file_access_definer',
       'public.ttl_ptl_workspace_recipient_events_v2','SELECT') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_POSTCHECK_EVENT_SELECT_MISSING';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_ptl_workspace_recipient_events_v2'
      AND policyname='ttl_ptl_file_consumer_event_read_v2'
      AND cmd='SELECT' AND 'ttl_ptl_file_access_definer'=ANY(roles)
      AND qual ILIKE '%CURRENT_USER%'
      AND qual ILIKE '%ttl_ptl_file_access_definer%'
 ) THEN RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_POSTCHECK_EVENT_POLICY_INVALID'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_ptl_artifact_access_requests_v2'::regclass
      AND t.tgfoid='public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure
      AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
 ) THEN RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_POSTCHECK_TRIGGER_INVALID'; END IF;
END;
$postcheck$;
SELECT
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2
   WHERE workspace_id=1 AND lifecycle_state='VERIFIED' AND identity_assurance_level='APPROVER_ATTESTED') AS verified_attested_recipients,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2
   WHERE workspace_id=1 AND event_type='GRANT_ATTESTED' AND new_state='VERIFIED') AS attestation_events,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_requests_v2 WHERE workspace_id=1) AS private_requests,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_grants_v2 WHERE workspace_id=1) AS private_grants;
COMMIT;
