-- UCS Materialization Worker v1 — READ-ONLY POSTCHECK
-- Execute as neondb_owner after the additive locator apply.

BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '30s';

DO $postcheck$
DECLARE
    v_function pg_catalog.pg_proc%ROWTYPE;
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_POSTCHECK_CONTEXT_INVALID';
    END IF;
    SELECT * INTO v_function
      FROM pg_catalog.pg_proc
     WHERE oid=pg_catalog.to_regprocedure(
       'public.ttl_ucs_materialization_next_request_v1()'
     );
    IF NOT FOUND
       OR NOT v_function.prosecdef
       OR pg_catalog.pg_get_userbyid(v_function.proowner) <> 'neondb_owner'
       OR NOT ('search_path=pg_catalog, public' = ANY(COALESCE(v_function.proconfig,ARRAY[]::text[])))
       OR NOT ('statement_timeout=5s' = ANY(COALESCE(v_function.proconfig,ARRAY[]::text[])))
       OR EXISTS (
           SELECT 1
             FROM pg_catalog.aclexplode(
               COALESCE(
                 v_function.proacl,
                 pg_catalog.acldefault('f', v_function.proowner)
               )
             ) acl
            WHERE acl.grantee = 0
              AND acl.privilege_type = 'EXECUTE'
       )
       OR pg_catalog.has_function_privilege('ttl_app_runtime','public.ttl_ucs_materialization_next_request_v1()','EXECUTE')
       OR NOT pg_catalog.has_function_privilege('ttl_ucs_materialization_worker_login','public.ttl_ucs_materialization_next_request_v1()','EXECUTE')
       OR NOT pg_catalog.pg_has_role('ttl_ucs_materialization_worker_login','ttl_app_runtime','MEMBER')
       OR position('session_user <> ''ttl_ucs_materialization_worker_login''' in pg_catalog.pg_get_functiondef(v_function.oid)) = 0
       OR position('u.email_verified IS TRUE' in pg_catalog.pg_get_functiondef(v_function.oid)) = 0
       OR position('m.membership_status = ''active''' in pg_catalog.pg_get_functiondef(v_function.oid)) = 0
    THEN
        RAISE EXCEPTION 'UCS_MATERIALIZATION_WORKER_LOCATOR_CONTRACT_INVALID';
    END IF;
END;
$postcheck$;

SELECT p.oid::regprocedure AS function_signature,
       pg_catalog.pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_configuration,
       pg_catalog.has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS app_runtime_execute,
       pg_catalog.has_function_privilege('ttl_ucs_materialization_worker_login',p.oid,'EXECUTE') AS worker_login_execute,
       pg_catalog.pg_has_role('ttl_ucs_materialization_worker_login','ttl_app_runtime','MEMBER') AS worker_inherits_app_runtime,
       EXISTS (
           SELECT 1
             FROM pg_catalog.aclexplode(
               COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))
             ) acl
            WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) AS public_execute
  FROM pg_catalog.pg_proc p
 WHERE p.oid=pg_catalog.to_regprocedure(
   'public.ttl_ucs_materialization_next_request_v1()'
 );

SELECT 'UCS MATERIALIZATION WORKER POSTCHECK COMPLETE' AS result;
COMMIT;
