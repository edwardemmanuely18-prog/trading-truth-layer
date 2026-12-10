-- NOTIFICATIONS-01C read-only postcheck hotfix 01.
-- Execute as neondb_owner after SQL 006 commits. This script performs no writes.
-- Returns one result set: one row per check plus a final __SUMMARY__ row.
WITH notification_delivery_check_rows(check_name, check_passed, observed) AS (
    SELECT 'operator_is_neondb_owner'::text, (CAST(current_user AS text) = 'neondb_owner'), CAST(current_user AS text)
    UNION ALL SELECT 'dispatcher_operator_has_forced_rls_bypass', EXISTS (SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)), 'neondb_owner superuser or BYPASSRLS'
    UNION ALL SELECT 'inbox_table_present'::text AS check_name, (to_regclass('public.ttl_notifications_inbox_v2') IS NOT NULL) AS passed, (COALESCE(to_regclass('public.ttl_notifications_inbox_v2')::text,'ABSENT'))::text AS observed
    UNION ALL SELECT 'outbox_table_present'::text AS check_name, (to_regclass('public.ttl_notification_delivery_outbox_v2') IS NOT NULL) AS passed, (COALESCE(to_regclass('public.ttl_notification_delivery_outbox_v2')::text,'ABSENT'))::text AS observed
    UNION ALL SELECT 'attempt_table_present'::text AS check_name, (to_regclass('public.ttl_notification_delivery_attempts_v2') IS NOT NULL) AS passed, (COALESCE(to_regclass('public.ttl_notification_delivery_attempts_v2')::text,'ABSENT'))::text AS observed
    UNION ALL SELECT 'all_delivery_tables_rls_enabled_and_forced'::text AS check_name, ((SELECT count(*)=3 AND bool_and(c.relrowsecurity AND c.relforcerowsecurity) FROM pg_class c WHERE c.oid IN (to_regclass('public.ttl_notifications_inbox_v2'),to_regclass('public.ttl_notification_delivery_outbox_v2'),to_regclass('public.ttl_notification_delivery_attempts_v2')))) AS passed, ((SELECT string_agg(c.relname || '=' || c.relrowsecurity || '/' || c.relforcerowsecurity, '; ' ORDER BY c.relname) FROM pg_class c WHERE c.oid IN (to_regclass('public.ttl_notifications_inbox_v2'),to_regclass('public.ttl_notification_delivery_outbox_v2'),to_regclass('public.ttl_notification_delivery_attempts_v2'))))::text AS observed
    UNION ALL SELECT 'inbox_recipient_select_update_policies_active_membership'::text AS check_name, (EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notifications_inbox_v2' AND policyname='ttl_notifications_inbox_recipient_select_v2' AND coalesce(qual,'') ILIKE '%ttl.workspace_id%' AND coalesce(qual,'') ILIKE '%ttl.user_id%' AND coalesce(qual,'') ILIKE '%membership_status%') AND EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='public' AND tablename='ttl_notifications_inbox_v2' AND policyname='ttl_notifications_inbox_recipient_update_v2' AND coalesce(qual,'') ILIKE '%membership_status%' AND coalesce(with_check,'') ILIKE '%membership_status%')) AS passed, ('select/update policies require workspace, self and active membership')::text AS observed
    UNION ALL SELECT 'inbox_receipt_and_membership_foreign_keys_present'::text AS check_name, ((SELECT count(*)=2 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notifications_inbox_v2') AND contype='f') AND EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notifications_inbox_v2') AND conname='fk_ttl_notifications_inbox_receipt_v2') AND EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notifications_inbox_v2') AND conname='fk_ttl_notifications_inbox_membership_v2')) AS passed, ((SELECT string_agg(pg_get_constraintdef(oid), '; ') FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notifications_inbox_v2') AND contype='f'))::text AS observed
    UNION ALL SELECT 'delivery_state_and_lease_constraints_present'::text AS check_name, ((SELECT count(*)=4 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notification_delivery_outbox_v2') AND conname IN ('ck_ttl_notification_delivery_lease_state_v2','ck_ttl_notification_delivery_accepted_state_v2','ck_ttl_notification_delivery_suppression_state_v2','ck_ttl_notification_delivery_status_code_v2'))) AS passed, ('lease, provider-acceptance, suppression and status-code constraints')::text AS observed
    UNION ALL SELECT 'attempt_completion_constraint_present'::text AS check_name, (EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=to_regclass('public.ttl_notification_delivery_attempts_v2') AND conname='ck_ttl_notification_delivery_attempt_completion_v2')) AS passed, ('STARTED is incomplete; all terminal attempt states have completed_at')::text AS observed
    UNION ALL SELECT 'dispatcher_group_and_worker_roles_safe'::text AS check_name, ((SELECT count(*)=2 AND bool_and(NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication AND NOT rolbypassrls) FROM pg_roles WHERE rolname IN ('ttl_notifications_dispatcher','ttl_notifications_dispatcher_worker')) AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_dispatcher' AND NOT rolcanlogin) AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_dispatcher_worker' AND rolcanlogin AND rolinherit AND rolconnlimit=2)) AS passed, ('capability=NOLOGIN; worker=LOGIN+INHERIT; both non-elevated; connection limit 2')::text AS observed
    UNION ALL SELECT 'worker_statement_timeout_is_30s'::text AS check_name, EXISTS (SELECT 1 FROM pg_db_role_setting s CROSS JOIN LATERAL unnest(s.setconfig) AS cfg(setting) WHERE s.setrole=(SELECT oid FROM pg_roles WHERE rolname='ttl_notifications_dispatcher_worker') AND s.setdatabase=0 AND cfg.setting='statement_timeout=30s') AS passed, ('worker statement_timeout=30s')::text AS observed
    UNION ALL SELECT 'worker_has_only_dispatcher_membership'::text AS check_name,
        (
            -- The worker has exactly one direct membership: the dispatcher capability.
            (SELECT count(*) = 1
             FROM pg_auth_members am
             JOIN pg_roles member_role ON member_role.oid = am.member
             JOIN pg_roles granted_role ON granted_role.oid = am.roleid
             WHERE member_role.rolname = 'ttl_notifications_dispatcher_worker'
               AND granted_role.rolname = 'ttl_notifications_dispatcher'
               AND NOT am.admin_option
               AND am.inherit_option
               AND NOT am.set_option)
            -- The only other direct member of the capability role is the Neon operator,
            -- with administrative membership only (no privilege inheritance or SET ROLE).
            AND (SELECT count(*) = 2
                 FROM pg_auth_members am
                 JOIN pg_roles member_role ON member_role.oid = am.member
                 JOIN pg_roles granted_role ON granted_role.oid = am.roleid
                 WHERE granted_role.rolname = 'ttl_notifications_dispatcher')
            AND EXISTS (
                SELECT 1
                FROM pg_auth_members am
                JOIN pg_roles member_role ON member_role.oid = am.member
                JOIN pg_roles granted_role ON granted_role.oid = am.roleid
                WHERE member_role.rolname = 'neondb_owner'
                  AND granted_role.rolname = 'ttl_notifications_dispatcher'
                  AND am.admin_option
                  AND NOT am.inherit_option
                  AND NOT am.set_option
            )
            -- Neon similarly grants the operator ADMIN OPTION over the worker login,
            -- without allowing it to inherit or SET ROLE to that login.
            AND (SELECT count(*) = 1
                 FROM pg_auth_members am
                 JOIN pg_roles member_role ON member_role.oid = am.member
                 JOIN pg_roles granted_role ON granted_role.oid = am.roleid
                 WHERE granted_role.rolname = 'ttl_notifications_dispatcher_worker'
                   AND member_role.rolname = 'neondb_owner'
                   AND am.admin_option
                   AND NOT am.inherit_option
                   AND NOT am.set_option)
            -- Reject any other direct membership granted to the worker login.
            AND NOT EXISTS (
                SELECT 1
                FROM pg_auth_members am
                JOIN pg_roles member_role ON member_role.oid = am.member
                JOIN pg_roles granted_role ON granted_role.oid = am.roleid
                WHERE member_role.rolname = 'ttl_notifications_dispatcher_worker'
                  AND granted_role.rolname <> 'ttl_notifications_dispatcher'
            )
            -- Reject all API-to-dispatcher role paths.
            AND NOT pg_has_role('ttl_app_runtime', 'ttl_notifications_dispatcher', 'MEMBER')
            AND NOT pg_has_role('ttl_app_runtime', 'ttl_notifications_dispatcher_worker', 'MEMBER')
        ) AS passed,
        ('worker has only dispatcher capability; Neon owner has ADMIN OPTION only with INHERIT/SET disabled; API has no membership')::text AS observed
    UNION ALL SELECT 'worker_schema_usage_without_create'::text AS check_name, (has_schema_privilege('ttl_notifications_dispatcher_worker','public','USAGE') AND NOT has_schema_privilege('ttl_notifications_dispatcher_worker','public','CREATE')) AS passed, ('USAGE=true; CREATE=false')::text AS observed
    UNION ALL SELECT 'api_and_worker_have_no_outbox_attempt_direct_privileges'::text AS check_name, NOT EXISTS (SELECT 1 FROM (VALUES ('ttl_app_runtime','public.ttl_notification_delivery_outbox_v2'),('ttl_app_runtime','public.ttl_notification_delivery_attempts_v2'),('ttl_notifications_dispatcher_worker','public.ttl_notifications_inbox_v2'),('ttl_notifications_dispatcher_worker','public.ttl_notification_delivery_outbox_v2'),('ttl_notifications_dispatcher_worker','public.ttl_notification_delivery_attempts_v2')) AS scoped(role_name,table_name) CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) AS privilege(privilege_name) WHERE has_table_privilege(scoped.role_name,scoped.table_name,privilege.privilege_name)) AS passed, ('API has no outbox/attempt privileges; worker has no direct privileges on inbox/outbox/attempts')::text AS observed
    UNION ALL SELECT 'capability_role_has_no_direct_table_privileges'::text AS check_name, NOT EXISTS (SELECT 1 FROM (VALUES ('ttl_notifications_dispatcher','public.ttl_notifications_inbox_v2'),('ttl_notifications_dispatcher','public.ttl_notification_delivery_outbox_v2'),('ttl_notifications_dispatcher','public.ttl_notification_delivery_attempts_v2')) AS scoped(role_name,table_name) CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE'),('REFERENCES'),('TRIGGER')) AS privilege(privilege_name) WHERE has_table_privilege(scoped.role_name,scoped.table_name,privilege.privilege_name)) AS passed, ('NOLOGIN capability receives function EXECUTE only')::text AS observed
    UNION ALL SELECT 'api_inbox_access_is_recipient_select_and_limited_update'::text AS check_name, (has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','SELECT') AND NOT (has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','INSERT') OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','DELETE') OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','TRUNCATE') OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','REFERENCES') OR has_table_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','TRIGGER')) AND has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','recipient_state','UPDATE') AND has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','read_at','UPDATE') AND has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','archived_at','UPDATE') AND has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','updated_at','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','title_text','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','summary_text','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','recipient_user_id','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','workspace_id','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','receipt_id','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','notification_id','UPDATE') AND NOT has_column_privilege('ttl_app_runtime','public.ttl_notifications_inbox_v2','in_app_visible','UPDATE')) AS passed, ('SELECT; only recipient_state/read/archive/updated timestamps update; no content/scope or structural changes')::text AS observed
    UNION ALL SELECT 'security_definer_functions_owned_by_neondb_owner_fixed_search_path'::text,
        (
            (
                SELECT count(*) = 3
                   AND bool_and(
                       p.prosecdef
                       AND pg_get_userbyid(p.proowner) = 'neondb_owner'
                       AND COALESCE(array_to_string(p.proconfig, ','), '') LIKE '%search_path=pg_catalog, public%'
                   )
                FROM pg_proc p
                WHERE p.oid IN (
                    to_regprocedure('public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)'),
                    to_regprocedure('public.ttl_notifications_claim_next_email_delivery_v2(text,integer)'),
                    to_regprocedure('public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)')
                )
            )
            AND EXISTS (
                SELECT 1 FROM pg_roles WHERE rolname='neondb_owner' AND (rolsuper OR rolbypassrls)
            )
        ),
        'three fixed-path SECURITY DEFINER functions owned by BYPASSRLS neondb_owner'::text
    UNION ALL SELECT 'required_function_execute_grants_are_scoped'::text AS check_name, (has_function_privilege('ttl_app_runtime','public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)','EXECUTE') AND has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_claim_next_email_delivery_v2(text,integer)','EXECUTE') AND has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)','EXECUTE') AND NOT has_function_privilege('ttl_app_runtime','public.ttl_notifications_claim_next_email_delivery_v2(text,integer)','EXECUTE') AND NOT has_function_privilege('ttl_app_runtime','public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)','EXECUTE') AND NOT has_function_privilege('ttl_notifications_dispatcher_worker','public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)','EXECUTE')) AS passed, ('enqueue=API; claim/complete=dispatcher only')::text AS observed
    UNION ALL SELECT 'security_definer_functions_not_public_execute'::text AS check_name, (NOT EXISTS (SELECT 1 FROM pg_proc fp CROSS JOIN LATERAL aclexplode(COALESCE(fp.proacl,acldefault('f',fp.proowner))) ax WHERE fp.oid IN (to_regprocedure('public.ttl_notifications_enqueue_recipient_v2(integer,uuid,integer,text,text,text)'),to_regprocedure('public.ttl_notifications_claim_next_email_delivery_v2(text,integer)'),to_regprocedure('public.ttl_notifications_complete_email_delivery_v2(uuid,uuid,uuid,text,text,integer,text)')) AND ax.grantee=0 AND ax.privilege_type='EXECUTE')) AS passed, ('PUBLIC execute revoked')::text AS observed
    UNION ALL SELECT 'new_tables_have_no_public_privileges'::text AS check_name, (NOT EXISTS (SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) ax WHERE c.oid IN (to_regclass('public.ttl_notifications_inbox_v2'),to_regclass('public.ttl_notification_delivery_outbox_v2'),to_regclass('public.ttl_notification_delivery_attempts_v2')) AND ax.grantee=0)) AS passed, ('PUBLIC has no table grants')::text AS observed
),
notification_delivery_check_summary AS (
    SELECT COALESCE(bool_and(check_passed), false) AS postcheck_passed,
           count(*) FILTER (WHERE NOT check_passed) AS failed_checks
    FROM notification_delivery_check_rows
)
SELECT check_name, passed, observed, postcheck_passed, failed_checks
FROM (
    SELECT check_name, check_passed AS passed, observed,
           NULL::boolean AS postcheck_passed, NULL::bigint AS failed_checks
    FROM notification_delivery_check_rows
    UNION ALL
    SELECT '__SUMMARY__'::text AS check_name,
           postcheck_passed AS passed,
           ('failed_checks=' || failed_checks::text) AS observed,
           postcheck_passed,
           failed_checks
    FROM notification_delivery_check_summary
) AS notification_delivery_postcheck_results
ORDER BY CASE WHEN check_name = '__SUMMARY__' THEN 1 ELSE 0 END, check_name;

-- Worker credentials must only be provisioned through Neon role management after all checks pass.
-- Keep the worker disabled until separately approved deployment and runtime acceptance.
