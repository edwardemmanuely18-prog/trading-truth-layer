-- PTL-P01 account-aware activation function postcheck. READ ONLY.

SELECT p.oid::regprocedure AS function_signature,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_can_execute,
       EXISTS (
           SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
           WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_can_execute,
       pg_get_functiondef(p.oid) ILIKE '%PTL_ACCOUNT_SUBJECT_IDENTITY_NOT_VERIFIED%'
         AS account_identity_guard_present,
       pg_get_functiondef(p.oid) ILIKE '%PTL_ACCOUNT_SUBJECT_ACTIVE_AUTHORITATIVE_BINDING_REQUIRED%'
         AS active_binding_guard_present
FROM pg_proc p
WHERE p.oid=to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)');

SELECT has_column_privilege('ttl_app_runtime','public.ttl_ptl_subjects_v2','profile_status','UPDATE')
       AS runtime_can_directly_update_profile_status;

-- Expected: neondb_owner SECURITY DEFINER, fixed search_path, runtime EXECUTE
-- only, PUBLIC EXECUTE false, both account guards true, direct status UPDATE false.
