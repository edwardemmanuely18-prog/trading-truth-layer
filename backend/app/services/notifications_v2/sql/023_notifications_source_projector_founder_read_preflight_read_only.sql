-- TTL Notifications 02B-05E.1 — Founder provenance and source-read preflight
-- READ ONLY. Execute in Neon SQL Editor on neondb as neondb_owner.
-- Catalog inspection only; it does not change data, schema, privileges or worker state.

BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, public;

-- RESULT 1 — Execution identity and database safety context.
SELECT current_database() AS database_name,
       current_user AS executing_role,
       session_user AS session_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       current_setting('server_version') AS postgres_version;

-- RESULT 2 — Dedicated capability and worker role attributes.
SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolinherit,
       rolcreatedb,rolcreaterole,rolreplication,rolconnlimit,rolconfig
  FROM pg_catalog.pg_roles
 WHERE rolname IN ('ttl_notifications_source_projector','ttl_notifications_source_projector_worker')
 ORDER BY rolname;

-- RESULT 3 — Membership edge and inheritance semantics.
SELECT member_role.rolname AS member_role,
       granted_role.rolname AS granted_role,
       am.admin_option,am.inherit_option,am.set_option
  FROM pg_catalog.pg_auth_members am
  JOIN pg_catalog.pg_roles member_role ON member_role.oid=am.member
  JOIN pg_catalog.pg_roles granted_role ON granted_role.oid=am.roleid
 WHERE member_role.rolname='ttl_notifications_source_projector_worker'
    OR granted_role.rolname='ttl_notifications_source_projector'
 ORDER BY member_role.rolname,granted_role.rolname;

-- RESULT 4 — Complete source read set, including the founder-bootstrap row
-- queried inside canonical Authorization V2 resolve_member_access().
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
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.pg_get_userbyid(c.relowner) END AS table_owner,
       COALESCE(c.relrowsecurity,false) AS rls_enabled,
       COALESCE(c.relforcerowsecurity,false) AS force_rls,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'SELECT') ELSE false END AS worker_select,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector',c.oid,'SELECT') ELSE false END AS capability_select,
       CASE WHEN c.oid IS NOT NULL THEN (
           pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'TRUNCATE')
       ) ELSE false END AS worker_mutation
  FROM required req
  LEFT JOIN pg_catalog.pg_class c ON c.relname=req.table_name
  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
 WHERE c.oid IS NULL OR n.oid IS NOT NULL
 ORDER BY req.table_name;

-- RESULT 5 — Founder-bootstrap schema and exact current RLS policy.
SELECT c.relname AS table_name,
       pg_catalog.pg_get_userbyid(c.relowner) AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       pg_catalog.has_table_privilege('ttl_app_runtime',c.oid,'SELECT') AS app_select,
       pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'SELECT') AS worker_select,
       pg_catalog.has_table_privilege('ttl_notifications_source_projector',c.oid,'SELECT') AS capability_select
  FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='public' AND c.relname='workspace_founder_bootstraps_v2';

SELECT column_name,data_type,is_nullable
  FROM information_schema.columns
 WHERE table_schema='public' AND table_name='workspace_founder_bootstraps_v2'
 ORDER BY ordinal_position;

SELECT schemaname,tablename,policyname,permissive,roles,cmd,qual,with_check
  FROM pg_catalog.pg_policies
 WHERE schemaname='public' AND tablename='workspace_founder_bootstraps_v2'
 ORDER BY policyname;

-- RESULT 6 — All current workspace/source RLS policies for the 14-table read set.
SELECT schemaname,tablename,policyname,permissive,roles,cmd,qual,with_check
  FROM pg_catalog.pg_policies
 WHERE schemaname='public'
   AND tablename IN (
      'workspace_memberships','workspace_member_access_assignments',
      'workspace_access_scope_assignments','workspace_domain_access_grants',
      'workspace_elevated_permission_grants','workspace_founder_bootstraps_v2',
      'workspace_invites','audit_events','iean_submissions','iean_evidence_requests',
      'iean_submission_sessions','iean_invitations',
      'market_environment_acquisition_runs','market_environment_audit_events'
   )
 ORDER BY tablename,policyname;

-- RESULT 7 — Protected Notifications and email tables must remain function-only.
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
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'SELECT') ELSE false END AS worker_select,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'INSERT') ELSE false END AS worker_insert,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'UPDATE') ELSE false END AS worker_update,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',c.oid,'DELETE') ELSE false END AS worker_delete,
       CASE WHEN c.oid IS NOT NULL THEN pg_catalog.has_table_privilege('ttl_notifications_source_projector',c.oid,'SELECT') ELSE false END AS capability_select
  FROM protected req
  LEFT JOIN pg_catalog.pg_class c ON c.relname=req.table_name
  LEFT JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace AND n.nspname='public'
 WHERE c.oid IS NULL OR n.oid IS NOT NULL
 ORDER BY req.table_name;

-- RESULT 8 — Dedicated worker schema access and role-level process settings.
SELECT pg_catalog.has_schema_privilege('ttl_notifications_source_projector_worker','public','USAGE') AS worker_public_usage,
       pg_catalog.has_schema_privilege('ttl_notifications_source_projector_worker','public','CREATE') AS worker_public_create,
       pg_catalog.has_schema_privilege('ttl_notifications_source_projector','public','USAGE') AS capability_public_usage,
       pg_catalog.has_schema_privilege('ttl_notifications_source_projector','public','CREATE') AS capability_public_create,
       pg_catalog.has_database_privilege('ttl_notifications_source_projector_worker',current_database(),'CONNECT') AS worker_database_connect,
       pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker','public.ttl_notification_source_event_outbox_v2','SELECT') AS worker_outbox_select;

SELECT rolname,unnest(COALESCE(rolconfig,ARRAY[]::text[])) AS role_setting
  FROM pg_catalog.pg_roles
 WHERE rolname IN ('ttl_notifications_source_projector','ttl_notifications_source_projector_worker')
 ORDER BY rolname,role_setting;

SELECT '02B-05E.1 READ-ONLY FOUNDER/SOURCE READ PREFLIGHT: COMPLETE — REVIEW ALL RESULT SETS' AS result;
COMMIT;
