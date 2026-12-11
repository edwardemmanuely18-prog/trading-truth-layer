-- TTL Notifications 02B-05E — Source Projector Application / Least-Privilege Inventory
-- READ ONLY. Target branch: ttl-02b04a-notifications-acceptance; database: neondb.
-- Execute as neondb_owner. This script inspects metadata and aggregate queue state only.
-- It does not execute any source-projector, reconciliation, enqueue, inbox, or email function.
-- It performs no DDL, DML, GRANT, REVOKE, role activation, or worker startup.

BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '30s';

-- RESULT 1: connection identity and transaction safety.
SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       current_setting('server_version') AS postgres_version,
       current_setting('transaction_read_only') AS transaction_read_only;

DO $identity_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION '02B_05E_INVENTORY_WRONG_DATABASE_ROLE_OR_TRANSACTION_MODE';
    END IF;
END;
$identity_guard$;

-- RESULT 2: service and capability role attributes. The worker remains NOLOGIN here.
SELECT r.rolname,
       r.rolcanlogin,
       r.rolsuper,
       r.rolbypassrls,
       r.rolinherit,
       r.rolcreatedb,
       r.rolcreaterole,
       r.rolreplication,
       r.rolconnlimit,
       r.rolconfig
  FROM pg_catalog.pg_roles r
 WHERE r.rolname IN (
     'ttl_app_runtime',
     'ttl_notifications_source_projector',
     'ttl_notifications_source_projector_worker',
     'ttl_notifications_dispatcher_worker'
 )
 ORDER BY r.rolname;

-- RESULT 3: direct membership edges for the dedicated worker capability.
SELECT member_role.rolname AS member_role,
       granted_role.rolname AS granted_role,
       am.admin_option,
       am.inherit_option,
       am.set_option
  FROM pg_catalog.pg_auth_members am
  JOIN pg_catalog.pg_roles member_role ON member_role.oid=am.member
  JOIN pg_catalog.pg_roles granted_role ON granted_role.oid=am.roleid
 WHERE member_role.rolname IN ('ttl_notifications_source_projector_worker','ttl_app_runtime','ttl_notifications_dispatcher_worker')
    OR granted_role.rolname='ttl_notifications_source_projector'
 ORDER BY member_role.rolname,granted_role.rolname;

-- RESULT 4: exact installed projector function signatures and execution boundaries.
WITH required(function_name, signature, expected_timeout, expected_security_definer) AS (
    VALUES
      ('ttl_notifications_source_projector_assert_caller_v2', 'public.ttl_notifications_source_projector_assert_caller_v2()', NULL::text, false),
      ('ttl_notifications_source_projector_claim_v2', 'public.ttl_notifications_source_projector_claim_v2(integer)', 'statement_timeout=10s', true),
      ('ttl_notifications_source_projector_next_recipient_batch_v2', 'public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)', 'statement_timeout=10s', true),
      ('ttl_notifications_source_projector_renew_lease_v2', 'public.ttl_notifications_source_projector_renew_lease_v2(uuid,uuid,bigint,integer)', 'statement_timeout=5s', true),
      ('ttl_notifications_source_projector_project_v2', 'public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)', 'statement_timeout=20s', true),
      ('ttl_notifications_source_projector_record_failure_v2', 'public.ttl_notifications_source_projector_record_failure_v2(uuid,uuid,bigint,text,integer)', 'statement_timeout=5s', true)
)
SELECT req.function_name,
       req.signature,
       req.expected_timeout,
       p.oid IS NOT NULL AS function_exists,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.pg_get_userbyid(p.proowner) END AS owner,
       p.prosecdef AS security_definer,
       COALESCE(p.proconfig,ARRAY[]::text[]) AS function_settings,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_notifications_source_projector_worker',p.oid,'EXECUTE') ELSE false END AS worker_execute,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_notifications_source_projector',p.oid,'EXECUTE') ELSE false END AS capability_execute,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_app_runtime',p.oid,'EXECUTE') ELSE false END AS app_execute,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.has_function_privilege('ttl_notifications_dispatcher_worker',p.oid,'EXECUTE') ELSE false END AS dispatcher_execute,
       CASE WHEN p.oid IS NOT NULL THEN EXISTS (
           SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) acl
            WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
       ) ELSE false END AS public_execute,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.pg_get_function_identity_arguments(p.oid) END AS identity_arguments,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.pg_get_function_result(p.oid) END AS result_type,
       CASE WHEN p.oid IS NOT NULL THEN pg_catalog.pg_get_functiondef(p.oid) END AS function_definition
  FROM required req
  LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(req.signature)
 ORDER BY req.function_name;

-- RESULT 5: worker's required source-fact and Authorization V2 read access + RLS posture.
-- Includes workspace_founder_bootstraps_v2, which resolve_member_access reads for canonical founder provenance.
WITH required(table_name) AS (
    VALUES
      ('workspace_memberships'),
      ('workspace_member_access_assignments'),
      ('workspace_access_scope_assignments'),
      ('workspace_domain_access_grants'),
      ('workspace_elevated_permission_grants'),
      ('workspace_founder_bootstraps_v2'),
      ('workspace_invites'),
      ('audit_events'),
      ('iean_submissions'),
      ('iean_evidence_requests'),
      ('iean_submission_sessions'),
      ('iean_invitations'),
      ('market_environment_acquisition_runs'),
      ('market_environment_audit_events')
)
SELECT req.table_name,
       c.oid IS NOT NULL AS relation_exists,
       COALESCE(c.relrowsecurity,false) AS rls_enabled,
       COALESCE(c.relforcerowsecurity,false) AS force_rls,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'SELECT') ELSE false END AS worker_select,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector',c.oid,'SELECT') ELSE false END AS capability_select,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'INSERT') ELSE false END AS worker_insert,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'UPDATE') ELSE false END AS worker_update,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'DELETE') ELSE false END AS worker_delete,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'TRUNCATE') ELSE false END AS worker_truncate
  FROM required req
  LEFT JOIN pg_catalog.pg_class c ON c.relname=req.table_name
  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
 WHERE c.oid IS NULL OR n.oid IS NOT NULL
 ORDER BY req.table_name;

-- RESULT 6: effective RLS policy inventory on the source/Authorization V2 read set.
SELECT schemaname,tablename,policyname,permissive,roles,cmd,qual,with_check
  FROM pg_catalog.pg_policies
 WHERE schemaname='public'
   AND tablename IN (
      'workspace_memberships','workspace_member_access_assignments',
      'workspace_access_scope_assignments','workspace_domain_access_grants',
      'workspace_elevated_permission_grants','workspace_founder_bootstraps_v2','workspace_invites','audit_events',
      'iean_submissions','iean_evidence_requests','iean_submission_sessions',
      'iean_invitations','market_environment_acquisition_runs','market_environment_audit_events'
   )
 ORDER BY tablename,policyname;

-- RESULT 7: hard boundary — source-projector worker must not directly read or mutate notification/email data.
WITH protected(table_name) AS (
    VALUES
      ('ttl_notification_source_event_outbox_v2'),
      ('ttl_notification_source_event_recipients_v2'),
      ('ttl_notification_event_receipts_v2'),
      ('ttl_notifications_inbox_v2'),
      ('ttl_notification_delivery_outbox_v2'),
      ('ttl_notification_delivery_attempts_v2')
)
SELECT req.table_name,
       c.oid IS NOT NULL AS relation_exists,
       COALESCE(c.relrowsecurity,false) AS rls_enabled,
       COALESCE(c.relforcerowsecurity,false) AS force_rls,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'SELECT') ELSE false END AS worker_select,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'INSERT') ELSE false END AS worker_insert,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'UPDATE') ELSE false END AS worker_update,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'DELETE') ELSE false END AS worker_delete,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'TRUNCATE') ELSE false END AS worker_truncate,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'SELECT') ELSE false END AS app_select,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'INSERT') ELSE false END AS app_insert,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') ELSE false END AS app_update,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'DELETE') ELSE false END AS app_delete
  FROM protected req
  LEFT JOIN pg_catalog.pg_class c ON c.relname=req.table_name
  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
 WHERE c.oid IS NULL OR n.oid IS NOT NULL
 ORDER BY req.table_name;

-- RESULT 8: queue aggregate only; no event IDs, payloads, or recipient identifiers.
SELECT source_domain,source_event_type,projection_status,count(*) AS event_count,
       min(created_at) AS oldest_created_at,max(created_at) AS newest_created_at,
       min(next_attempt_at) FILTER (WHERE projection_status IN ('PENDING','RETRY_SCHEDULED')) AS earliest_due_retry,
       max(attempt_count) AS maximum_attempt_count
  FROM public.ttl_notification_source_event_outbox_v2
 GROUP BY source_domain,source_event_type,projection_status
 ORDER BY source_domain,source_event_type,projection_status;

SELECT '02B-05E READ-ONLY DATABASE INVENTORY: COMPLETE — REVIEW ALL RESULT SETS' AS result;
COMMIT;
-- No worker LOGIN activation, role grants, DDL, DML, queue claim, projection, or email dispatch is performed.
