-- Read-only preflight for the PTL private request attestation guard fix.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
BEGIN
 IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_PREFLIGHT_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_trigger t
    WHERE t.tgrelid='public.ttl_ptl_artifact_access_requests_v2'::regclass
      AND t.tgfoid='public.ttl_ptl_file_access_request_insert_guard_v2()'::regprocedure
      AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal
 ) THEN RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_PREFLIGHT_TRIGGER_MISSING'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_policies
    WHERE schemaname='public' AND tablename='ttl_ptl_workspace_recipient_events_v2'
      AND policyname='ttl_ptl_workspace_recipient_events_scope_v2'
      AND cmd='ALL' AND 'ttl_app_runtime'=ANY(roles)
 ) THEN RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_PREFLIGHT_RUNTIME_EVENT_POLICY_MISSING'; END IF;
 IF NOT EXISTS (
   SELECT 1 FROM pg_class c
    WHERE c.oid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
      AND c.relrowsecurity AND c.relforcerowsecurity
      AND pg_get_userbyid(c.relowner)='neondb_owner'
 ) THEN RAISE EXCEPTION 'PTL_PRIVATE_REQUEST_ATTESTATION_PREFLIGHT_EVENT_RLS_INVALID'; END IF;
END;
$preflight$;
SELECT
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2
   WHERE workspace_id=1 AND lifecycle_state='VERIFIED' AND identity_assurance_level='APPROVER_ATTESTED') AS verified_attested_recipients,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2
   WHERE workspace_id=1 AND event_type='GRANT_ATTESTED' AND new_state='VERIFIED') AS attestation_events,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_requests_v2 WHERE workspace_id=1) AS private_requests,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_grants_v2 WHERE workspace_id=1) AS private_grants;
COMMIT;
