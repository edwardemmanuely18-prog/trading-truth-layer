-- PTL recipient identity-attestation guard preflight. Read-only.
BEGIN;
SET TRANSACTION READ ONLY;
DO $preflight$
BEGIN
 IF current_database() <> 'neondb' OR current_user <> 'neondb_owner' OR session_user <> 'neondb_owner'
    OR current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'
    OR current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462' THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_PREFLIGHT_WRONG_TARGET_OR_OPERATOR';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
     AND conname='ck_ttl_ptl_recipient_registration_assurance_v2' AND convalidated
     AND pg_get_constraintdef(oid) LIKE '%APPROVER_ATTESTED%')
    OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='public.ttl_ptl_workspace_recipient_events_v2'::regclass
     AND conname='ck_ttl_ptl_recipient_event_type_v2' AND convalidated
     AND pg_get_constraintdef(oid) LIKE '%GRANT_ATTESTED%') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_PREFLIGHT_MODEL_CONSTRAINTS_MISSING';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_recipient_grants_v2'::regclass
     AND t.tgfoid='public.ttl_ptl_recipient_require_verified_grant_registration_v2()'::regprocedure
     AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal)
    OR NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid='public.ttl_ptl_recipient_access_events_v2'::regclass
     AND t.tgfoid='public.ttl_ptl_recipient_access_event_registration_guard_v2()'::regprocedure
     AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal) THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_PREFLIGHT_TRIGGERS_INVALID';
 END IF;
 IF has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','INSERT')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','UPDATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','DELETE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grants_v2','TRUNCATE')
    OR has_table_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT')
    OR has_any_column_privilege('ttl_app_runtime','public.ttl_ptl_recipient_grant_events_v2','INSERT') THEN
  RAISE EXCEPTION 'PTL_RECIPIENT_ATTESTATION_GUARD_PREFLIGHT_RUNTIME_DML_INVALID';
 END IF;
END;
$preflight$;
SELECT current_database() AS database_name,
 current_setting('neon.branch_id',true) AS neon_branch_id,
 current_setting('neon.project_id',true) AS neon_project_id,
 current_user AS verification_role,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2) AS registrations,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_registrations_v2 WHERE identity_assurance_level='APPROVER_ATTESTED') AS approver_attested_registrations,
 (SELECT count(*) FROM public.ttl_ptl_workspace_recipient_events_v2 WHERE event_type='GRANT_ATTESTED') AS grant_attestation_events,
 (SELECT count(*) FROM public.ttl_ptl_recipient_grants_v2) AS grants;
COMMIT;
