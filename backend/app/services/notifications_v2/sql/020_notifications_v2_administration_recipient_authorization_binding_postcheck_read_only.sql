-- TTL Notifications 02B-05D — read-only postcheck. No writes or DDL.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='20s';
DO $postcheck$
DECLARE v_oid oid; v_def text; v_owner text; v_config text[]; v_prosecdef boolean; v_count integer;
BEGIN
    IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
       OR current_setting('transaction_read_only')<>'on' THEN
        RAISE EXCEPTION '02B_05D_POSTCHECK_WRONG_DATABASE_ROLE_OR_TRANSACTION_MODE';
    END IF;
    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_administration_active_admin_recipients_v2(integer)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_POSTCHECK_RESOLVER_MISSING'; END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_prosecdef,v_config,v_def FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner<>'neondb_owner' OR NOT v_prosecdef
       OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_config,ARRAY[]::text[])))
       OR NOT ('statement_timeout=10s'=ANY(COALESCE(v_config,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_def,'DISTINCT ON (m.user_id)')=0
       OR pg_catalog.strpos(v_def,'a.id::bigint AS access_assignment_id')=0
       OR pg_catalog.strpos(v_def,'s.id::bigint AS access_scope_assignment_id')=0
       OR pg_catalog.strpos(v_def,'d.id::bigint AS domain_access_grant_id')=0
       OR pg_catalog.strpos(v_def,'e.id::bigint AS elevated_permission_grant_id')=0
       OR pg_catalog.strpos(v_def,'workspace_founder_bootstraps_v2')=0
       OR pg_catalog.strpos(v_def,'active_workspace_admin_assignment')=0
       OR pg_catalog.strpos(v_def,'d.scope_assignment_id=s.id')=0
       OR pg_catalog.strpos(v_def,'e.scope_assignment_id=s.id')=0
       OR pg_catalog.strpos(v_def,'s.resource_kind IS NULL')=0
       OR pg_catalog.strpos(v_def,'s.resource_id IS NULL')=0 THEN
        RAISE EXCEPTION '02B_05D_POSTCHECK_RESOLVER_BINDING_CONTRACT_MISMATCH';
    END IF;

    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_POSTCHECK_APPEND_ENGINE_MISSING'; END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_prosecdef,v_config,v_def FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner<>'neondb_owner' OR NOT v_prosecdef
       OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_config,ARRAY[]::text[])))
       OR NOT ('statement_timeout=10s'=ANY(COALESCE(v_config,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_def,'administration_membership_roles_v2')=0
       OR pg_catalog.strpos(v_def,'02B_05D_ADMIN_AUTHORIZATION_BINDING_INVALID')=0
       OR pg_catalog.strpos(v_def,'02B_05D_UNEXPECTED_AUTHORIZATION_BINDING')=0
       OR pg_catalog.strpos(v_def,'access_assignment_id bigint')=0
       OR pg_catalog.strpos(v_def,'access_scope_assignment_id bigint')=0
       OR pg_catalog.strpos(v_def,'domain_access_grant_id bigint')=0
       OR pg_catalog.strpos(v_def,'elevated_permission_grant_id bigint')=0
       OR pg_catalog.strpos(v_def,'access_assignment_id,access_scope_assignment_id,domain_access_grant_id,elevated_permission_grant_id')=0
       OR pg_catalog.strpos(v_def,'administration_membership_roles_v1')=0
       OR pg_catalog.strpos(v_def,'v_rec.access_assignment_id')=0
       OR pg_catalog.strpos(v_def,'v_rec.access_scope_assignment_id')=0
       OR pg_catalog.strpos(v_def,'v_rec.domain_access_grant_id')=0
       OR pg_catalog.strpos(v_def,'v_rec.elevated_permission_grant_id')=0 THEN
        RAISE EXCEPTION '02B_05D_POSTCHECK_APPEND_ENGINE_BINDING_CONTRACT_MISMATCH';
    END IF;

    SELECT count(*) INTO v_count
      FROM (VALUES
        ('ttl_notification_source_event_recipients_v2','access_assignment_id','bigint'),
        ('ttl_notification_source_event_recipients_v2','access_scope_assignment_id','bigint'),
        ('ttl_notification_source_event_recipients_v2','domain_access_grant_id','bigint'),
        ('ttl_notification_source_event_recipients_v2','elevated_permission_grant_id','bigint'),
        ('workspace_member_access_assignments','id','integer_or_bigint'),
        ('workspace_access_scope_assignments','id','integer_or_bigint'),
        ('workspace_access_scope_assignments','resource_kind',NULL),
        ('workspace_access_scope_assignments','resource_id',NULL),
        ('workspace_domain_access_grants','id','integer_or_bigint'),
        ('workspace_elevated_permission_grants','id','integer_or_bigint')
      ) AS req(table_name,column_name,expected_type)
      JOIN information_schema.columns c ON c.table_schema='public' AND c.table_name=req.table_name
       AND c.column_name=req.column_name AND (req.expected_type IS NULL OR c.data_type=req.expected_type
            OR (req.expected_type='integer_or_bigint' AND c.data_type IN ('integer','bigint')));
    IF v_count<>10 THEN RAISE EXCEPTION '02B_05D_POSTCHECK_SCHEMA_COLUMNS_MISSING_OR_WRONG_TYPE'; END IF;

    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_POSTCHECK_PROJECTOR_API_MISSING'; END IF;
    SELECT pg_catalog.pg_get_functiondef(v_oid) INTO v_def;
    IF pg_catalog.strpos(v_def,'g.id=v_recipient.domain_access_grant_id')=0
       OR pg_catalog.strpos(v_def,'eg.id=v_recipient.elevated_permission_grant_id')=0
       OR pg_catalog.strpos(v_def,'s.id=v_recipient.access_scope_assignment_id')=0
       OR pg_catalog.strpos(v_def,'a.id=v_recipient.access_assignment_id')=0 THEN
        RAISE EXCEPTION '02B_05D_POSTCHECK_PROJECTOR_AUTHORIZATION_RECHECK_MISMATCH';
    END IF;

    IF EXISTS (
        SELECT 1
          FROM pg_catalog.pg_proc p
          CROSS JOIN LATERAL pg_catalog.aclexplode(
              COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))
          ) a
         WHERE p.oid IN (
             pg_catalog.to_regprocedure('public.ttl_notifications_administration_active_admin_recipients_v2(integer)'),
             pg_catalog.to_regprocedure('public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)')
         ) AND a.grantee=0 AND a.privilege_type='EXECUTE'
    ) OR pg_catalog.has_function_privilege('ttl_app_runtime',
           'public.ttl_notifications_administration_active_admin_recipients_v2(integer)','EXECUTE')
       OR pg_catalog.has_function_privilege('ttl_app_runtime',
           'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION '02B_05D_POSTCHECK_PRIVATE_FUNCTION_PRIVILEGE_CHANGED';
    END IF;
END;
$postcheck$;

SELECT p.proname AS function_name,pg_catalog.pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer,p.proconfig AS function_settings,
       pg_catalog.has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS app_execute
FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN (
 'ttl_notifications_administration_active_admin_recipients_v2',
 'ttl_notifications_administration_append_event_internal_v2'
) ORDER BY p.proname;
SELECT '02B-05D POSTCHECK: PASS' AS result;
COMMIT;
