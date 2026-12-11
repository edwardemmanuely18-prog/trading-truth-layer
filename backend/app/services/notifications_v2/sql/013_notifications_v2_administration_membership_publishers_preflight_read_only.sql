-- TTL Notifications 02B-04D — Workspace Membership / Roles publisher preflight.
-- READ ONLY. Run as neondb_owner on the dedicated Notifications acceptance branch.
-- This script performs metadata inspection only and makes no DDL/DML changes.

DO $preflight$
DECLARE
    v_constraint text;
    v_missing text;
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION '02B_04D_WRONG_DATABASE: expected neondb, got %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION '02B_04D_OWNER_ROLE_REQUIRED: current_user must be neondb_owner';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_app_runtime' AND rolcanlogin AND NOT rolbypassrls)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector' AND NOT rolcanlogin AND NOT rolbypassrls)
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_source_projector_worker' AND NOT rolcanlogin AND NOT rolbypassrls)
       OR NOT pg_has_role('ttl_notifications_source_projector_worker','ttl_notifications_source_projector','MEMBER') THEN
        RAISE EXCEPTION '02B_04D_RUNTIME_ROLE_STATE_MISMATCH';
    END IF;

    IF to_regclass('public.workspace_invites') IS NULL
       OR to_regclass('public.workspace_memberships') IS NULL
       OR to_regclass('public.workspace_member_access_assignments') IS NULL
       OR to_regclass('public.workspace_access_scope_assignments') IS NULL
       OR to_regclass('public.workspace_domain_access_grants') IS NULL
       OR to_regclass('public.workspace_elevated_permission_grants') IS NULL
       OR to_regclass('public.workspace_founder_bootstraps_v2') IS NULL
       OR to_regclass('public.audit_events') IS NULL
       OR to_regclass('public.ttl_notification_source_event_outbox_v2') IS NULL
       OR to_regclass('public.ttl_notification_source_event_recipients_v2') IS NULL THEN
        RAISE EXCEPTION '02B_04D_REQUIRED_TABLE_MISSING';
    END IF;

    SELECT string_agg(required.table_name||'.'||required.column_name, ', ' ORDER BY required.table_name,required.column_name)
      INTO v_missing
      FROM (VALUES
        ('workspace_invites','id'),('workspace_invites','workspace_id'),
        ('workspace_invites','invited_by_user_id'),('workspace_invites','accepted_by_user_id'),
        ('workspace_invites','status'),('workspace_invites','accepted_at'),
        ('workspace_memberships','id'),('workspace_memberships','workspace_id'),
        ('workspace_memberships','user_id'),('workspace_memberships','membership_status'),
        ('workspace_memberships','membership_version'),('workspace_memberships','role'),
        ('workspace_member_access_assignments','id'),('workspace_member_access_assignments','workspace_id'),
        ('workspace_member_access_assignments','membership_id'),('workspace_member_access_assignments','status'),
        ('workspace_member_access_assignments','assignment_version'),('workspace_member_access_assignments','assignment_source'),
        ('workspace_member_access_assignments','profile_version_id'),('workspace_member_access_assignments','created_by_user_id'),
        ('workspace_member_access_assignments','created_at'),('workspace_member_access_assignments','baseline_code'),
        ('workspace_member_access_assignments','starts_at'),('workspace_member_access_assignments','expires_at'),
        ('workspace_access_scope_assignments','id'),('workspace_access_scope_assignments','assignment_id'),
        ('workspace_access_scope_assignments','workspace_id'),('workspace_access_scope_assignments','scope_kind'),
        ('workspace_access_scope_assignments','domain_key'),('workspace_access_scope_assignments','effective_at'),
        ('workspace_access_scope_assignments','expires_at'),
        ('workspace_domain_access_grants','assignment_id'),('workspace_domain_access_grants','workspace_id'),
        ('workspace_domain_access_grants','domain_key'),('workspace_domain_access_grants','access_level'),
        ('workspace_domain_access_grants','scope_assignment_id'),('workspace_domain_access_grants','status'),
        ('workspace_domain_access_grants','expires_at'),
        ('workspace_elevated_permission_grants','id'),('workspace_elevated_permission_grants','assignment_id'),
        ('workspace_elevated_permission_grants','workspace_id'),('workspace_elevated_permission_grants','domain_key'),
        ('workspace_elevated_permission_grants','action_key'),('workspace_elevated_permission_grants','scope_assignment_id'),
        ('workspace_elevated_permission_grants','status'),('workspace_elevated_permission_grants','requested_by_user_id'),
        ('workspace_elevated_permission_grants','granted_by_user_id'),('workspace_elevated_permission_grants','approved_by_user_id'),
        ('workspace_elevated_permission_grants','decided_by_user_id'),('workspace_elevated_permission_grants','decided_at'),
        ('workspace_elevated_permission_grants','decision_reason'),('workspace_elevated_permission_grants','effective_at'),
        ('workspace_elevated_permission_grants','expires_at'),('workspace_elevated_permission_grants','founder_bootstrap_id'),
        ('workspace_founder_bootstraps_v2','id'),('workspace_founder_bootstraps_v2','bootstrap_key'),
        ('workspace_founder_bootstraps_v2','workspace_id'),('workspace_founder_bootstraps_v2','membership_id'),
        ('workspace_founder_bootstraps_v2','founder_user_id'),('workspace_founder_bootstraps_v2','assignment_id'),
        ('workspace_founder_bootstraps_v2','assignment_version'),('workspace_founder_bootstraps_v2','permission_manifest_json'),
        ('audit_events','id'),('audit_events','event_type'),('audit_events','entity_type'),
        ('audit_events','entity_id'),('audit_events','actor_id'),('audit_events','workspace_id'),
        ('audit_events','provenance_scope'),('audit_events','new_state'),('audit_events','created_at'),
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
     );

    IF v_missing IS NOT NULL THEN
        RAISE EXCEPTION '02B_04D_REQUIRED_COLUMN_MISSING: %', v_missing;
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
        RAISE EXCEPTION '02B_04D_NOTIFICATION_OUTBOX_RLS_STATE_MISMATCH';
    END IF;

    IF has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR has_table_privilege('ttl_app_runtime','public.ttl_notification_source_event_recipients_v2','UPDATE') THEN
        RAISE EXCEPTION '02B_04D_DIRECT_APP_OUTBOX_PRIVILEGES_MUST_REMAIN_REVOKED';
    END IF;

    IF NOT has_table_privilege('neondb_owner','public.workspace_invites','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_memberships','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_member_access_assignments','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_access_scope_assignments','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_domain_access_grants','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_elevated_permission_grants','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.workspace_founder_bootstraps_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.audit_events','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','INSERT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_outbox_v2','UPDATE')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_recipients_v2','SELECT')
       OR NOT has_table_privilege('neondb_owner','public.ttl_notification_source_event_recipients_v2','INSERT')
       OR NOT has_function_privilege('neondb_owner','public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)','EXECUTE')
       OR NOT has_function_privilege('neondb_owner','public.ttl_notifications_source_projector_assert_caller_v2()','EXECUTE')
       OR NOT has_schema_privilege('neondb_owner','public','CREATE')
       OR has_schema_privilege('ttl_app_runtime','public','CREATE')
       OR to_regprocedure('pg_catalog.sha256(bytea)') IS NULL
       OR to_regprocedure('pg_catalog.pg_input_is_valid(text,text)') IS NULL THEN
        RAISE EXCEPTION '02B_04D_DEFINER_PRIVILEGE_OR_RUNTIME_FUNCTION_CONTRACT_MISMATCH';
    END IF;

    SELECT pg_get_constraintdef(con.oid)
      INTO v_constraint
      FROM pg_constraint con
     WHERE con.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND con.conname='ck_ttl_notification_source_event_domain_type_v2';
    IF v_constraint IS NULL
       OR position('WORKSPACE_INVITATION_ACCEPTED' IN v_constraint)=0
       OR position('WORKSPACE_MEMBER_LIFECYCLE_CHANGED' IN v_constraint)=0
       OR position('WORKSPACE_ACCESS_PROFILE_ASSIGNED' IN v_constraint)=0
       OR position('ELEVATED_PERMISSION_DECISION_RECORDED' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_EVENT_TYPE_CONSTRAINT_MISMATCH';
    END IF;

    SELECT pg_get_constraintdef(con.oid)
      INTO v_constraint
      FROM pg_constraint con
     WHERE con.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND con.conname='ck_ttl_notification_source_event_actor_v2';
    IF v_constraint IS NULL OR position('INTERNAL_USER' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_ACTOR_CONSTRAINT_MISMATCH';
    END IF;

    SELECT pg_get_constraintdef(con.oid)
      INTO v_constraint
      FROM pg_constraint con
     WHERE con.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
       AND con.conname='ck_ttl_notification_source_event_recipient_policy_pair_v2';
    IF v_constraint IS NULL
       OR position('original_inviter_or_active_admin' IN v_constraint)=0
       OR position('active_workspace_admin_or_affected_member' IN v_constraint)=0
       OR position('affected_member' IN v_constraint)=0
       OR position('original_requester' IN v_constraint)=0 THEN
        RAISE EXCEPTION '02B_04D_RECIPIENT_POLICY_CONSTRAINT_MISMATCH';
    END IF;

    IF to_regprocedure('public.ttl_notifications_source_event_seal_recipient_snapshot_v2(uuid)') IS NULL
       OR to_regprocedure('public.ttl_notifications_source_projector_assert_caller_v2()') IS NULL THEN
        RAISE EXCEPTION '02B_04D_TRUSTED_NOTIFICATION_HELPERS_MISSING';
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname='public'
           AND p.proname IN (
               'ttl_notifications_administration_active_admin_recipients_v2',
               'ttl_notifications_administration_append_event_internal_v2',
               'ttl_notifications_administration_append_invitation_accepted_v2',
               'ttl_notifications_administration_append_membership_lifecycle_v2',
               'ttl_notifications_administration_append_access_profile_assigned',
               'ttl_notifications_administration_append_elevated_permission_dec',
               'ttl_notifications_administration_reconcile_v2'
           )
    ) THEN
        RAISE EXCEPTION '02B_04D_FUNCTION_NAME_COLLISION_STOP_AND_REVIEW';
    END IF;
END;
$preflight$;

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    session_user AS session_role,
    current_setting('server_version') AS postgres_version,
    'PASS' AS preflight_status;

SELECT
    c.conname,
    pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
WHERE c.conrelid='public.ttl_notification_source_event_outbox_v2'::regclass
  AND c.conname IN (
      'ck_ttl_notification_source_event_domain_type_v2',
      'ck_ttl_notification_source_event_actor_v2',
      'ck_ttl_notification_source_event_recipient_policy_pair_v2'
  )
ORDER BY c.conname;

SELECT
    table_name,
    bool_or(column_name='id') AS has_id
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name IN (
      'workspace_invites','workspace_memberships',
      'workspace_member_access_assignments','workspace_access_scope_assignments',
      'workspace_domain_access_grants','workspace_elevated_permission_grants',
      'workspace_founder_bootstraps_v2','audit_events'
  )
GROUP BY table_name
ORDER BY table_name;

SELECT
    p.proname,
    pg_get_userbyid(p.proowner) AS function_owner,
    p.prosecdef AS security_definer,
    p.proconfig AS function_configuration
FROM pg_proc p
JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname IN (
      'ttl_notifications_source_event_seal_recipient_snapshot_v2',
      'ttl_notifications_source_projector_assert_caller_v2'
  )
ORDER BY p.proname;

SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    has_table_privilege('ttl_app_runtime', c.oid, 'SELECT') AS app_select,
    has_table_privilege('ttl_app_runtime', c.oid, 'INSERT') AS app_insert,
    has_table_privilege('ttl_app_runtime', c.oid, 'UPDATE') AS app_update
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='public'
  AND c.relname IN (
      'ttl_notification_source_event_outbox_v2',
      'ttl_notification_source_event_recipients_v2'
  )
ORDER BY c.relname;
