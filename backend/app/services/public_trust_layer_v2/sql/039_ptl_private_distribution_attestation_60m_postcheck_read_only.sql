-- Read-only postcheck for PTL private distribution attestation/60-minute controls.
BEGIN;
SET TRANSACTION READ ONLY;
DO $postcheck$
DECLARE v_trigger text; v_consumer text;
BEGIN
 IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_POSTCHECK_WRONG_TARGET_OR_OPERATOR';
 END IF;
 SELECT pg_get_functiondef('public.ttl_ptl_file_access_grant_insert_guard_v2()'::regprocedure) INTO v_trigger;
 SELECT pg_get_functiondef('public.ttl_ptl_consume_recipient_file_grant_v2(text,text)'::regprocedure) INTO v_consumer;
 IF v_trigger NOT ILIKE '%APPROVER_ATTESTED%'
    OR v_trigger NOT ILIKE '%GRANT_ATTESTED%'
    OR v_trigger NOT ILIKE '%interval ''60 minutes''%'
    OR v_consumer NOT ILIKE '%APPROVER_ATTESTED%'
    OR v_consumer NOT ILIKE '%GRANT_ATTESTED%' THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_POSTCHECK_FUNCTION_CONTRACT_INVALID';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_artifact_access_grants_v2'::regclass
   AND conname='ck_ptl_file_grant_expiry_v2' AND convalidated
   AND pg_get_constraintdef(oid) LIKE '%01:00:00%') THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_POSTCHECK_EXPIRY_CONSTRAINT_INVALID';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_artifact_access_grants_v2'::regclass
   AND t.tgfoid='public.ttl_ptl_file_access_grant_insert_guard_v2()'::regprocedure
   AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
  RAISE EXCEPTION 'PTL_PRIVATE_ATTESTATION_60M_POSTCHECK_TRIGGER_INVALID';
 END IF;
END;
$postcheck$;
SELECT
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2 WHERE workspace_id=1 AND lifecycle_state='VERIFIED' AND identity_assurance_level='APPROVER_ATTESTED') AS attested_registrations,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_requests_v2) AS private_file_requests,
 (SELECT count(*) FROM public.ttl_ptl_artifact_access_grants_v2) AS private_file_grants;
COMMIT;
