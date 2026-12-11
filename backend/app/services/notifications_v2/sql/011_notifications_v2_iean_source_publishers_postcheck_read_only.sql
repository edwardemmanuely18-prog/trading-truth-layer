-- TTL Notifications 02B-04C IEAN publisher postcheck.
-- READ ONLY. Run after the additive apply script, as neondb_owner.

DO $check$
DECLARE
    v_count integer;
BEGIN
    IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_WRONG_DATABASE_OR_ROLE';
    END IF;
    SELECT count(*) INTO v_count
      FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
     WHERE n.nspname='public'
       AND p.proname IN (
           'ttl_notifications_iean_append_event_internal_v2',
           'ttl_notifications_iean_append_submission_v2',
           'ttl_notifications_iean_append_review_v2',
           'ttl_notifications_iean_reconcile_v2');
    IF v_count<>4 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_FUNCTION_COUNT_MISMATCH: %',v_count;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public' AND p.proname='ttl_notifications_iean_append_submission_v2'
           AND p.prosecdef AND pg_get_userbyid(p.proowner)='neondb_owner'
           AND p.proconfig @> ARRAY['search_path=pg_catalog']
           AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
           AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public' AND p.proname='ttl_notifications_iean_append_review_v2'
           AND p.prosecdef AND pg_get_userbyid(p.proowner)='neondb_owner'
           AND p.proconfig @> ARRAY['search_path=pg_catalog']
           AND has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
           AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public' AND p.proname='ttl_notifications_iean_reconcile_v2'
           AND p.prosecdef AND pg_get_userbyid(p.proowner)='neondb_owner'
           AND p.proconfig @> ARRAY['search_path=pg_catalog']
           AND has_function_privilege('ttl_notifications_source_projector',p.oid,'EXECUTE')
           AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_FUNCTION_OWNER_ACL_OR_SECURITY_MISMATCH';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public' AND p.proname='ttl_notifications_iean_append_event_internal_v2'
           AND p.prosecdef AND pg_get_userbyid(p.proowner)='neondb_owner'
           AND p.proconfig @> ARRAY['search_path=pg_catalog']
           AND NOT has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE')
           AND NOT has_function_privilege('ttl_notifications_source_projector',p.oid,'EXECUTE')
           AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_PRIVATE_HELPER_ACL_MISMATCH';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','UPDATE') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_DIRECT_APP_TABLE_PRIVILEGES_CHANGED';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
           AND c.relrowsecurity AND c.relforcerowsecurity
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_recipients_v2'
           AND c.relrowsecurity AND c.relforcerowsecurity
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_RLS_CHANGED';
    END IF;
    IF has_schema_privilege('ttl_app_runtime','public','CREATE')
       OR NOT has_schema_privilege('ttl_app_runtime','public','USAGE')
       OR NOT has_schema_privilege('ttl_notifications_source_projector','public','USAGE') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_RUNTIME_SCHEMA_PRIVILEGES_MISMATCH';
    END IF;
    IF (SELECT rolcanlogin OR rolbypassrls FROM pg_roles WHERE rolname='ttl_notifications_source_projector_worker')
       OR (SELECT rolcanlogin OR rolbypassrls FROM pg_roles WHERE rolname='ttl_notifications_source_projector') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_POSTCHECK_SOURCE_PROJECTOR_ROLE_WAS_ACTIVATED_OR_ELEVATED';
    END IF;
END;
$check$;

SELECT p.oid::regprocedure::text AS function_signature,
       pg_get_userbyid(p.proowner) AS function_owner,
       p.prosecdef AS security_definer,
       p.proconfig AS function_settings,
       has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') AS app_execute,
       has_function_privilege('ttl_notifications_source_projector',p.oid,'EXECUTE') AS source_projector_group_execute,
       EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) acl WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE') AS public_execute
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname LIKE 'ttl_notifications_iean_%'
ORDER BY p.proname;

SELECT c.relname AS table_name,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime',c.oid,'SELECT') AS app_select,
       has_table_privilege('ttl_app_runtime',c.oid,'INSERT') AS app_insert,
       has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') AS app_update
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('ttl_notification_source_event_outbox_v2','ttl_notification_source_event_recipients_v2')
ORDER BY c.relname;

SELECT source_domain,source_event_type,projection_status,count(*) AS event_count
FROM public.ttl_notification_source_event_outbox_v2
GROUP BY source_domain,source_event_type,projection_status
ORDER BY source_domain,source_event_type,projection_status;

SELECT rolname,rolcanlogin,rolbypassrls,rolconnlimit
FROM pg_roles
WHERE rolname IN ('ttl_app_runtime','ttl_notifications_source_projector',
                  'ttl_notifications_source_projector_worker')
ORDER BY rolname;
