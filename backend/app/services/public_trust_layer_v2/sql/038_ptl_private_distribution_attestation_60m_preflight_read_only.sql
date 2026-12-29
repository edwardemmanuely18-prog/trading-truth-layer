-- Read-only preflight for PTL private distribution attestation/60-minute controls.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
BEGIN
 IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_PREFLIGHT_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_artifact_access_grants_v2'::regclass
   AND conname='ck_ptl_file_grant_expiry_v2' AND convalidated
   AND pg_get_constraintdef(oid) LIKE '%15 minutes%') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_PREFLIGHT_EXPIRY_CONSTRAINT_INVALID';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_artifact_access_grants_v2'::regclass
   AND t.tgfoid='public.ttl_ptl_file_access_grant_insert_guard_v2()'::regprocedure
   AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_PREFLIGHT_TRIGGER_INVALID';
 END IF;
END;
$preflight$;
SELECT
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2 WHERE workspace_id=1 AND lifecycle_state='VERIFIED' AND identity_assurance_level='APPROVER_ATTESTED') AS attested_registrations,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_requests_v2) AS private_file_requests,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_grants_v2) AS private_file_grants,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_grants_v2 WHERE expires_at>created_at+interval '15 minutes') AS existing_grants_over_old_limit;
COMMIT;
