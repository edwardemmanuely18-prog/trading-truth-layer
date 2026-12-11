-- TTL Notifications 02B-05D — read-only preflight. No writes or DDL.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout='20s';

DO $preflight$
DECLARE v_oid oid; v_owner text; v_prosecdef boolean; v_config text[]; v_def text; v_count integer;
BEGIN
    IF current_database()<>'neondb' OR current_user<>'neondb_owner' OR session_user<>'neondb_owner'
       OR current_setting('transaction_read_only')<>'on' THEN
        RAISE EXCEPTION '02B_05D_PREFLIGHT_WRONG_DATABASE_ROLE_OR_TRANSACTION_MODE';
    END IF;
    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_administration_active_admin_recipients_v2(integer)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_ADMIN_RESOLVER_MISSING'; END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_prosecdef,v_config,v_def FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner<>'neondb_owner' OR NOT v_prosecdef OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_config,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_def,'active_workspace_admin_assignment')=0 THEN
        RAISE EXCEPTION '02B_05D_ADMIN_RESOLVER_SECURITY_OR_CONTRACT_MISMATCH';
    END IF;
    v_oid:=pg_catalog.to_regprocedure('public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)');
    IF v_oid IS NULL THEN RAISE EXCEPTION '02B_05D_APPEND_ENGINE_MISSING'; END IF;
    SELECT pg_catalog.pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,pg_catalog.pg_get_functiondef(p.oid)
      INTO v_owner,v_prosecdef,v_config,v_def FROM pg_catalog.pg_proc p WHERE p.oid=v_oid;
    IF v_owner<>'neondb_owner' OR NOT v_prosecdef OR NOT ('search_path=pg_catalog'=ANY(COALESCE(v_config,ARRAY[]::text[])))
       OR pg_catalog.strpos(v_def,'administration_membership_roles_v1')=0
       OR pg_catalog.strpos(v_def,'02B_04D_RECIPIENT_RESOLVER_POLICY_INVALID')=0 THEN
        RAISE EXCEPTION '02B_05D_APPEND_ENGINE_SECURITY_OR_CONTRACT_MISMATCH';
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
    IF v_count<>10 THEN RAISE EXCEPTION '02B_05D_REQUIRED_SCHEMA_COLUMNS_MISSING_OR_WRONG_TYPE: %',v_count; END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_catalog.pg_proc p
          CROSS JOIN LATERAL pg_catalog.aclexplode(
              COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))
          ) a
         WHERE p.oid IN (
             pg_catalog.to_regprocedure('public.ttl_notifications_administration_active_admin_recipients_v2(integer)'),
             pg_catalog.to_regprocedure('public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)')
         )
           AND a.grantee=0 AND a.privilege_type='EXECUTE'
    ) OR pg_catalog.has_function_privilege('ttl_app_runtime',
           'public.ttl_notifications_administration_active_admin_recipients_v2(integer)','EXECUTE')
       OR pg_catalog.has_function_privilege('ttl_app_runtime',
           'public.ttl_notifications_administration_append_event_internal_v2(integer,character varying,character varying,character varying,character varying,character varying,timestamp with time zone,integer,character varying,character varying,character varying,character varying,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION '02B_05D_PRIVATE_FUNCTION_PRIVILEGE_MISMATCH';
    END IF;
END;
$preflight$;

SELECT p.proname AS function_name,pg_catalog.pg_get_userbyid(p.proowner) AS owner,
       p.prosecdef AS security_definer,p.proconfig AS function_settings,
       pg_catalog.has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS app_execute
FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public' AND p.proname IN (
 'ttl_notifications_administration_active_admin_recipients_v2',
 'ttl_notifications_administration_append_event_internal_v2'
) ORDER BY p.proname;

SELECT table_name,column_name,data_type,is_nullable
FROM information_schema.columns
WHERE table_schema='public' AND (
 (table_name='ttl_notification_source_event_recipients_v2' AND column_name IN
  ('access_assignment_id','access_scope_assignment_id','domain_access_grant_id','elevated_permission_grant_id'))
 OR (table_name IN ('workspace_member_access_assignments','workspace_access_scope_assignments',
  'workspace_domain_access_grants','workspace_elevated_permission_grants') AND column_name='id')
 OR (table_name='workspace_access_scope_assignments' AND column_name IN ('resource_kind','resource_id'))
) ORDER BY table_name,column_name;

SELECT '02B-05D PREFLIGHT: PASS — baseline and four authorization reference columns verified' AS result;
COMMIT;
