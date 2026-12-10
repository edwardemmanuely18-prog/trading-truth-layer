-- TTL Batch 2.4.4-D4A — IEAN invitation dispatch preflight.
-- Read-only metadata/security inspection. Target: ttl244_acceptance only.
-- Retain every result set. This file creates, updates and deletes nothing.
BEGIN TRANSACTION READ ONLY;

SELECT current_database() AS database_name,
       current_user AS executing_role,
       current_setting('transaction_read_only') AS transaction_read_only,
       version() AS postgres_version,
       clock_timestamp() AS inspected_at;

SELECT rolname,
       rolcanlogin AS can_login,
       rolsuper AS superuser,
       rolbypassrls AS bypass_rls,
       rolinherit AS inherit,
       rolcreaterole AS create_role,
       rolcreatedb AS create_database
FROM pg_roles
WHERE rolname IN (
    'neondb_owner', 'ttl_app_runtime',
    'ttl_notifications_dispatcher', 'ttl_notifications_dispatcher_worker'
)
ORDER BY rolname;

SELECT expected.rolname AS expected_role,
       (actual.oid IS NOT NULL) AS role_present,
       actual.rolcanlogin AS can_login,
       actual.rolsuper AS superuser,
       actual.rolbypassrls AS bypass_rls,
       actual.rolinherit AS inherit,
       actual.rolcreaterole AS create_role,
       actual.rolcreatedb AS create_database
FROM (VALUES
    ('neondb_owner'::name),
    ('ttl_app_runtime'::name),
    ('ttl_notifications_dispatcher'::name),
    ('ttl_notifications_dispatcher_worker'::name)
) AS expected(rolname)
LEFT JOIN pg_roles actual ON actual.rolname=expected.rolname
ORDER BY expected.rolname;

SELECT CASE
           WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_dispatcher_worker')
            AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname='ttl_notifications_dispatcher')
           THEN pg_has_role('ttl_notifications_dispatcher_worker','ttl_notifications_dispatcher','MEMBER')
           ELSE false
       END AS dispatcher_worker_inherits_dispatcher_group;

SELECT t.table_name,
       to_regclass('public.' || t.table_name) IS NOT NULL AS table_present,
       CASE WHEN to_regclass('public.' || t.table_name) IS NULL THEN NULL
            ELSE pg_get_userbyid(c.relowner) END AS table_owner,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls
FROM (VALUES
    ('iean_evidence_requests'),
    ('external_participants'),
    ('iean_invitations'),
    ('iean_submission_sessions'),
    ('authorization_v2_grants'),
    ('workspace_memberships'),
    ('workspaces'),
    ('ttl_iean_invitation_delivery_outbox_v2'),
    ('ttl_iean_invitation_delivery_attempts_v2')
) AS t(table_name)
LEFT JOIN pg_class c ON c.oid=to_regclass('public.' || t.table_name)
ORDER BY t.table_name;

-- Exact source columns and defaults consumed by D4A. In particular, both
-- inserted source tables must generate their BIGINT id columns automatically.
SELECT table_name, ordinal_position, column_name, data_type, udt_name,
       is_nullable, column_default, is_identity, identity_generation
FROM information_schema.columns
WHERE table_schema='public'
  AND table_name IN (
    'iean_evidence_requests', 'external_participants', 'iean_invitations',
    'iean_submission_sessions', 'authorization_v2_grants',
    'workspace_memberships', 'workspaces'
  )
  AND column_name IN (
    'id','workspace_id','request_id','participant_id','status','expires_at',
    'issued_at','issued_by_user_id','claim_id','claim_version','evidence_class',
    'revision','email','invitation_id','token_hash','revoked_at','accepted_at',
    'declined_at','session_id','session_token_hash','principal_kind','principal_id',
    'capability','resource_kind','resource_id','scope_kind','scope_resource_kind',
    'scope_resource_id','submission_id','issued_by_kind','issued_by_id','reason',
    'metadata_json','effective_at','created_at','updated_at','revoked_by_kind',
    'revoked_by_id','revocation_reason','membership_status','user_id','role'
  )
ORDER BY table_name, ordinal_position;

SELECT table_name, column_name,
       pg_get_serial_sequence(format('%I.%I','public',table_name),column_name) AS serial_sequence
FROM (VALUES ('iean_invitations','id'),('authorization_v2_grants','id')) v(table_name,column_name)
ORDER BY table_name;

-- Existing key/foreign-key/check constraints. Confirm the IEAN_REQUEST,
-- EXTERNAL_PARTICIPANT and REQUEST-scope contract before any DDL is considered.
SELECT c.conrelid::regclass AS table_name,
       c.conname,
       c.contype,
       c.convalidated,
       pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
WHERE c.conrelid IN (
    to_regclass('public.iean_evidence_requests'),
    to_regclass('public.external_participants'),
    to_regclass('public.iean_invitations'),
    to_regclass('public.iean_submission_sessions'),
    to_regclass('public.authorization_v2_grants'),
    to_regclass('public.workspace_memberships')
)
ORDER BY table_name::text, c.conname;

-- D4A object collision detection. Expected values are NULL/false before apply.
SELECT to_regprocedure('public.ttl_iean_invitation_issue_context_v2(integer,character varying,integer)') AS issue_context_function,
       to_regprocedure('public.ttl_iean_issue_invitation_v2(integer,character varying,integer,character varying,character varying,timestamp with time zone,character varying,text,text)') AS issue_invitation_function,
       to_regprocedure('public.ttl_iean_claim_next_invitation_delivery_v2(text,integer)') AS claim_dispatch_function,
       to_regprocedure('public.ttl_iean_complete_invitation_delivery_v2(uuid,uuid,uuid,text,text,integer,text)') AS complete_dispatch_function,
       to_regprocedure('public.ttl_iean_cancel_pending_invitation_delivery_v2()') AS invitation_cancel_function,
       to_regprocedure('public.ttl_iean_cancel_request_invitation_delivery_v2()') AS request_cancel_function,
       to_regprocedure('public.ttl_iean_cancel_participant_invitation_delivery_v2()') AS participant_cancel_function,
       to_regclass('public.ttl_iean_invitation_delivery_outbox_v2') AS dispatch_outbox_table,
       to_regclass('public.ttl_iean_invitation_delivery_attempts_v2') AS dispatch_attempts_table;

-- Existing source trigger inventory.
SELECT tgrelid::regclass AS table_name, tgname, tgenabled AS trigger_enabled
FROM pg_trigger
WHERE NOT tgisinternal
  AND tgrelid IN (
    to_regclass('public.iean_invitations'),
    to_regclass('public.iean_evidence_requests'),
    to_regclass('public.external_participants')
  )
ORDER BY table_name::text, tgname;

-- Current direct table grants: D4A deliberately does not grant direct source
-- or outbox-table access to API/worker roles.
SELECT source_table, required_privilege,
       CASE WHEN to_regclass('public.' || source_table) IS NULL THEN false
            ELSE has_table_privilege('neondb_owner','public.' || source_table, required_privilege)
       END AS owner_has_privilege
FROM (VALUES
    ('workspace_memberships','SELECT'),
    ('iean_evidence_requests','SELECT'),
    ('iean_evidence_requests','UPDATE'),
    ('external_participants','SELECT'),
    ('iean_invitations','SELECT'),
    ('iean_invitations','INSERT'),
    ('iean_invitations','UPDATE'),
    ('iean_submission_sessions','UPDATE'),
    ('authorization_v2_grants','SELECT'),
    ('authorization_v2_grants','INSERT'),
    ('authorization_v2_grants','UPDATE')
) AS required(source_table,required_privilege)
ORDER BY source_table,required_privilege;

SELECT grantee, table_name, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema='public'
  AND table_name IN (
    'iean_evidence_requests','external_participants','iean_invitations',
    'iean_submission_sessions','authorization_v2_grants',
    'ttl_iean_invitation_delivery_outbox_v2',
    'ttl_iean_invitation_delivery_attempts_v2'
  )
  AND grantee IN (
    'ttl_app_runtime','ttl_notifications_dispatcher',
    'ttl_notifications_dispatcher_worker'
  )
ORDER BY table_name, grantee, privilege_type;

ROLLBACK;
