-- PTL-P01 activation guard replacement preflight.
-- READ ONLY. Existing PTL activation function must be installed first.
-- This checks that the account-subject schema is present before replacing the
-- controlled DRAFT-to-ACTIVE transition routine.

SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS login_role,
       current_user <> 'ttl_app_runtime' AS operator_is_not_runtime;

SELECT to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)') IS NOT NULL
       AS original_activation_function_present,
       to_regclass('public.workspace_accounts') IS NOT NULL AS workspace_accounts_present,
       to_regclass('public.workspace_account_source_bindings') IS NOT NULL AS account_bindings_present,
       to_regclass('public.ttl_ptl_subjects_v2') IS NOT NULL AS ptl_subjects_present;

SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name='ttl_ptl_subjects_v2'
  AND column_name IN ('workspace_id','subject_id','subject_type','workspace_account_id','profile_status','version');

SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name='workspace_accounts'
  AND column_name IN ('workspace_id','workspace_account_id','identity_state');

SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name='workspace_account_source_bindings'
  AND column_name IN ('workspace_id','workspace_account_id','source_type','state');

SELECT has_table_privilege('ttl_app_runtime','public.workspace_accounts','SELECT') AS runtime_can_read_accounts,
       has_table_privilege('ttl_app_runtime','public.workspace_account_source_bindings','SELECT') AS runtime_can_read_bindings,
       has_table_privilege('neondb_owner','public.workspace_accounts','SELECT') AS owner_can_read_accounts,
       has_table_privilege('neondb_owner','public.workspace_account_source_bindings','SELECT') AS owner_can_read_bindings;

SELECT p.oid::regprocedure AS function_signature,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS runtime_can_execute,
       EXISTS (
           SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) acl
           WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_can_execute
FROM pg_proc p
WHERE p.oid=to_regprocedure('public.ttl_ptl_activate_subject_v2(integer,uuid,integer,integer,text)');

-- Stop if the function is missing, if any account subject column is absent,
-- if runtime cannot read through the topology contract, or if function
-- ownership/SECURITY DEFINER/search_path/permissions differ from PTL 1.0.2.
