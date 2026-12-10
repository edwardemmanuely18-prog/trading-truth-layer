-- TTL Notifications 02B-04C IEAN publisher preflight.
-- READ ONLY. Run in the acceptance branch, database neondb, as neondb_owner.
-- This script performs no DDL/DML, grants, role changes, or worker activation.

SELECT current_database() AS database_name,
       current_user AS current_user,
       session_user AS session_user,
       current_setting('server_version') AS server_version;

DO $check$
DECLARE
    v_constraint text;
BEGIN
    IF current_database()<>'neondb' OR current_user<>'neondb_owner' THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_WRONG_DATABASE_OR_ROLE';
    END IF;
    IF to_regclass('public.iean_submissions') IS NULL
       OR to_regclass('public.iean_evidence_requests') IS NULL
       OR to_regclass('public.iean_submission_sessions') IS NULL
       OR to_regclass('public.iean_invitations') IS NULL
       OR to_regclass('public.audit_events') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL
       OR to_regclass('public.ttl_notification_source_event_outbox_v2') IS NULL
       OR to_regclass('public.ttl_notification_source_event_recipients_v2') IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_REQUIRED_TABLE_MISSING';
    END IF;
    -- Fail closed if any source column used by the publishers differs from the
    -- inspected IEAN/audit/membership contract. These checks are metadata-only.
    IF EXISTS (
        SELECT 1
          FROM (VALUES
            ('iean_submissions','submission_id'),('iean_submissions','request_id'),
            ('iean_submissions','participant_id'),('iean_submissions','status'),
            ('iean_submissions','canonicalization_state'),('iean_submissions','canonical_evidence_id'),
            ('iean_submissions','updated_at'),('iean_submissions','artifact_metadata_json'),
            ('iean_evidence_requests','request_id'),('iean_evidence_requests','workspace_id'),
            ('iean_evidence_requests','requested_by_user_id'),('iean_evidence_requests','participant_id'),
            ('iean_evidence_requests','status'),
            ('iean_submission_sessions','session_id'),('iean_submission_sessions','invitation_id'),
            ('iean_submission_sessions','participant_id'),('iean_submission_sessions','status'),
            ('iean_submission_sessions','completed_at'),
            ('iean_invitations','invitation_id'),('iean_invitations','request_id'),
            ('iean_invitations','participant_id'),
            ('audit_events','id'),('audit_events','provenance_scope'),('audit_events','workspace_id'),
            ('audit_events','event_type'),('audit_events','entity_type'),('audit_events','entity_id'),
            ('audit_events','actor_id'),('audit_events','new_state'),('audit_events','created_at'),
            ('workspace_memberships','id'),('workspace_memberships','workspace_id'),
            ('workspace_memberships','user_id'),('workspace_memberships','membership_version'),
            ('workspace_memberships','membership_status'),
            ('ttl_notification_source_event_outbox_v2','source_outbox_event_id'),
            ('ttl_notification_source_event_outbox_v2','workspace_id'),
            ('ttl_notification_source_event_outbox_v2','source_domain'),
            ('ttl_notification_source_event_outbox_v2','source_event_id'),
            ('ttl_notification_source_event_outbox_v2','idempotency_key'),
            ('ttl_notification_source_event_outbox_v2','schema_version'),
            ('ttl_notification_source_event_outbox_v2','source_event_type'),
            ('ttl_notification_source_event_outbox_v2','source_entity_type'),
            ('ttl_notification_source_event_outbox_v2','source_entity_id'),
            ('ttl_notification_source_event_outbox_v2','occurred_at'),
            ('ttl_notification_source_event_outbox_v2','actor_kind'),
            ('ttl_notification_source_event_outbox_v2','actor_id'),
            ('ttl_notification_source_event_outbox_v2','severity'),
            ('ttl_notification_source_event_outbox_v2','visibility_class'),
            ('ttl_notification_source_event_outbox_v2','correlation_id'),
            ('ttl_notification_source_event_outbox_v2','causation_id'),
            ('ttl_notification_source_event_outbox_v2','safe_context_json'),
            ('ttl_notification_source_event_outbox_v2','payload_sha256'),
            ('ttl_notification_source_event_outbox_v2','recipient_policy_key'),
            ('ttl_notification_source_event_outbox_v2','resolver_version'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_sha256'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_count'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_inserted_count'),
            ('ttl_notification_source_event_outbox_v2','recipient_snapshot_sealed_at'),
            ('ttl_notification_source_event_outbox_v2','projection_status'),
            ('ttl_notification_source_event_recipients_v2','workspace_id'),
            ('ttl_notification_source_event_recipients_v2','source_outbox_event_id'),
            ('ttl_notification_source_event_recipients_v2','recipient_user_id'),
            ('ttl_notification_source_event_recipients_v2','membership_id'),
            ('ttl_notification_source_event_recipients_v2','membership_version'),
            ('ttl_notification_source_event_recipients_v2','resolver_policy_key'),
            ('ttl_notification_source_event_recipients_v2','resolver_version'),
            ('ttl_notification_source_event_recipients_v2','resolution_method'),
            ('ttl_notification_source_event_recipients_v2','resolution_provenance_json'),
            ('ttl_notification_source_event_recipients_v2','resolved_at'),
            ('ttl_notification_source_event_recipients_v2','snapshot_sha256')
          ) AS required(table_name,column_name)
         WHERE NOT EXISTS (
             SELECT 1 FROM information_schema.columns c
              WHERE c.table_schema='public'
                AND c.table_name=required.table_name
                AND c.column_name=required.column_name
         )
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_REQUIRED_SOURCE_COLUMN_MISSING';
    END IF;
    IF NOT has_table_privilege('neondb_owner','public.iean_submissions','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_evidence_requests','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_submission_sessions','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.iean_invitations','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.audit_events','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_memberships','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR NOT has_function_privilege('neondb_owner','public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)','EXECUTE')
       OR NOT has_function_privilege('neondb_owner','public.ttl_notifications_source_projector_assert_caller_v2()','EXECUTE')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR NOT has_schema_privilege('neondb_owner','public','USAGE')
       OR NOT has_schema_privilege('ttl_app_runtime','public','USAGE')
       OR NOT has_schema_privilege('ttl_notifications_source_projector','public','USAGE')
       OR NOT has_schema_privilege('neondb_owner','public','CREATE')
       OR has_schema_privilege('ttl_app_runtime','public','CREATE')
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL
       OR to_regprocedure('pg_catalog.pg_input_is_valid(text,text)') IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_DEFINER_PRIVILEGE_OR_RUNTIME_FUNCTION_CONTRACT_MISMATCH';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin AND NOT rolbypassrls)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector' AND NOT rolcanlogin AND NOT rolbypassrls)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector_worker' AND NOT rolcanlogin AND NOT rolbypassrls)
       OR NOT pg_has_role('ttl_notifications_source_projector_worker','ttl_notifications_source_projector','MEMBER') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_ROLE_STATE_UNEXPECTED';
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
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_RLS_STATE_UNEXPECTED';
    END IF;
    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','UPDATE') THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_DIRECT_APP_PRIVILEGES_UNEXPECTED';
    END IF;
    IF to_regprocedure('public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)') IS NULL
       OR to_regprocedure('public.ttl_notifications_source_projector_assert_caller_v2()') IS NULL THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_TRUSTED_HELPER_MISSING';
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public'
           AND p.proname IN (
               'ttl_notifications_iean_append_event_internal_v2',
               'ttl_notifications_iean_append_submission_v2',
               'ttl_notifications_iean_append_review_v2',
               'ttl_notifications_iean_reconcile_v2'
           )
    ) THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_NEW_FUNCTION_NAME_ALREADY_EXISTS_STOP_AND_REVIEW';
    END IF;

    SELECT pg_get_constraintdef(con.oid) INTO v_constraint
      FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
       AND con.conname='ck_ttl_notification_source_event_domain_type_v2';
    IF v_constraint IS NULL
       OR position('EVIDENCE_REQUEST_SUBMISSION_RECEIVED' IN v_constraint)=0
       OR position('EVIDENCE_SUBMISSION_REVIEWED' IN v_constraint)=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_EVENT_TYPE_CONSTRAINT_MISMATCH';
    END IF;
    SELECT pg_get_constraintdef(con.oid) INTO v_constraint
      FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
       AND con.conname='ck_ttl_notification_source_event_actor_v2';
    IF v_constraint IS NULL
       OR position('administration_iean_submission_service' IN v_constraint)=0
       OR position('INTERNAL_USER' IN v_constraint)=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_ACTOR_CONSTRAINT_MISMATCH';
    END IF;
    SELECT pg_get_constraintdef(con.oid) INTO v_constraint
      FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid
      JOIN pg_namespace n ON n.oid=c.relnamespace
     WHERE n.nspname='public' AND c.relname='ttl_notification_source_event_outbox_v2'
       AND con.conname='ck_ttl_notification_source_event_recipient_policy_pair_v2';
    IF v_constraint IS NULL
       OR position('request_owner_or_assigned_reviewer' IN v_constraint)=0
       OR position('request_owner_or_designated_internal_owner' IN v_constraint)=0 THEN
        RAISE EXCEPTION 'IEAN_NOTIFICATIONS_PREFLIGHT_RECIPIENT_POLICY_CONSTRAINT_MISMATCH';
    END IF;
END;
$check$;

-- Existing object and permission state to retain as the before-image.
SELECT c.relname AS table_name,
       pg_get_userbyid(c.relowner) AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       has_table_privilege('ttl_app_runtime',c.oid,'SELECT') AS app_select,
       has_table_privilege('ttl_app_runtime',c.oid,'INSERT') AS app_insert,
       has_table_privilege('ttl_app_runtime',c.oid,'UPDATE') AS app_update
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN ('ttl_notification_source_event_outbox_v2','ttl_notification_source_event_recipients_v2')
ORDER BY c.relname;

SELECT rolname,rolcanlogin,rolbypassrls,rolconnlimit
FROM pg_roles
WHERE rolname IN ('ttl_app_runtime','ttl_notifications_source_projector',
                  'ttl_notifications_source_projector_worker')
ORDER BY rolname;

SELECT con.conname,md5(pg_get_constraintdef(con.oid)) AS definition_md5,
       pg_get_constraintdef(con.oid) AS definition
FROM pg_constraint con
JOIN pg_class c ON c.oid=con.conrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname='ttl_notification_source_event_outbox_v2'
  AND con.conname IN (
      'ck_ttl_notification_source_event_domain_type_v2',
      'ck_ttl_notification_source_event_actor_v2',
      'ck_ttl_notification_source_event_recipient_policy_pair_v2'
  )
ORDER BY con.conname;

SELECT source_domain,source_event_type,projection_status,count(*) AS event_count
FROM public.ttl_notification_source_event_outbox_v2
GROUP BY source_domain,source_event_type,projection_status
ORDER BY source_domain,source_event_type,projection_status;
