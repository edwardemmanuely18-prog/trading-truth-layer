-- TTL Notifications 02B-05E.5A — Runtime acceptance contract/queue safety inventory
-- READ ONLY. Execute only on Neon branch ttl-02b04a-notifications-acceptance,
-- database neondb, session user neondb_owner. Do not start the worker from this script.

BEGIN TRANSACTION READ ONLY;

-- 1. Confirm the connected database and role context.
SELECT
    current_database() AS database_name,
    session_user AS session_user_name,
    current_user AS current_user_name,
    current_setting('transaction_read_only') AS transaction_read_only,
    current_setting('server_version') AS server_version;

-- 2. Presence, ownership and RLS state of projector/protected/source tables.
WITH required_tables(table_name, table_group) AS (
    VALUES
      ('ttl_notification_source_event_outbox_v2', 'projector_source'),
      ('ttl_notification_source_event_recipients_v2', 'projector_source'),
      ('ttl_notification_event_receipts_v2', 'protected_projection'),
      ('ttl_notifications_inbox_v2', 'protected_projection'),
      ('ttl_notification_delivery_outbox_v2', 'protected_email'),
      ('ttl_notification_delivery_attempts_v2', 'protected_email'),
      ('market_environment_acquisition_runs', 'source_fact'),
      ('market_environment_audit_events', 'source_fact'),
      ('audit_events', 'source_fact'),
      ('iean_evidence_requests', 'source_fact'),
      ('iean_submissions', 'source_fact'),
      ('workspace_invites', 'source_fact'),
      ('workspace_memberships', 'source_fact'),
      ('workspace_member_access_assignments', 'source_fact'),
      ('workspace_elevated_permission_grants', 'source_fact')
)
SELECT
    r.table_group,
    r.table_name,
    to_regclass('public.' || r.table_name)::text AS resolved_relation,
    CASE WHEN c.oid IS NULL THEN NULL ELSE pg_get_userbyid(c.relowner) END AS owner_name,
    COALESCE(c.relrowsecurity, false) AS rls_enabled,
    COALESCE(c.relforcerowsecurity, false) AS force_rls
FROM required_tables r
LEFT JOIN pg_class c ON c.oid = to_regclass('public.' || r.table_name)
ORDER BY r.table_group, r.table_name;

-- 3. Exact installed column contracts. This also reveals lease, cursor,
-- fencing and lifecycle fields without returning event IDs or recipient IDs.
SELECT
    table_name,
    ordinal_position,
    column_name,
    data_type,
    udt_name,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN (
      'ttl_notification_source_event_outbox_v2',
      'ttl_notification_source_event_recipients_v2',
      'ttl_notification_event_receipts_v2',
      'ttl_notifications_inbox_v2',
      'ttl_notification_delivery_outbox_v2',
      'ttl_notification_delivery_attempts_v2',
      'market_environment_acquisition_runs',
      'market_environment_audit_events',
      'audit_events',
      'workspace_memberships'
  )
ORDER BY table_name, ordinal_position;

-- 4. The worker-facing function definitions are needed to design the
-- rollback-only integration fixture and verify exact lease/result contracts.
WITH required_functions(signature) AS (
    VALUES
      ('public.ttl_notifications_source_projector_claim_v2(integer)'),
      ('public.ttl_notifications_source_projector_next_recipient_batch_v2(uuid,uuid,bigint,integer)'),
      ('public.ttl_notifications_source_projector_renew_lease_v2(uuid,uuid,bigint,integer)'),
      ('public.ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)'),
      ('public.ttl_notifications_source_projector_record_failure_v2(uuid,uuid,bigint,text,integer)')
), resolved AS (
    SELECT signature, to_regprocedure(signature) AS function_oid
    FROM required_functions
)
SELECT
    r.signature AS expected_signature,
    p.oid::regprocedure::text AS resolved_signature,
    CASE WHEN p.oid IS NULL THEN NULL ELSE pg_get_userbyid(p.proowner) END AS owner_name,
    p.prosecdef AS security_definer,
    p.proconfig AS function_settings,
    pg_get_functiondef(p.oid) AS function_definition
FROM resolved r
LEFT JOIN pg_proc p ON p.oid = r.function_oid
ORDER BY r.signature;

-- 5. Existing queue state, grouped only by lifecycle/source classification.
-- No event IDs, workspace IDs, payloads or recipient identities are exposed.
SELECT
    projection_status,
    source_domain,
    source_event_type,
    count(*)::bigint AS event_count,
    count(*) FILTER (WHERE recipient_snapshot_sealed_at IS NULL)::bigint AS unsealed_event_count,
    min(occurred_at) AS oldest_occurred_at,
    max(occurred_at) AS newest_occurred_at
FROM public.ttl_notification_source_event_outbox_v2
GROUP BY projection_status, source_domain, source_event_type
ORDER BY projection_status, source_domain, source_event_type;

-- 6. Snapshot population, grouped by resolver policy and event classification.
-- Recipient user IDs and membership/authorization IDs are intentionally omitted.
SELECT
    e.projection_status,
    e.source_domain,
    e.source_event_type,
    r.resolver_policy_key,
    count(r.recipient_user_id)::bigint AS snapshot_row_count,
    count(DISTINCT r.recipient_user_id)::bigint AS distinct_recipient_count
FROM public.ttl_notification_source_event_outbox_v2 e
LEFT JOIN public.ttl_notification_source_event_recipients_v2 r
  ON r.source_outbox_event_id = e.source_outbox_event_id
GROUP BY e.projection_status, e.source_domain, e.source_event_type, r.resolver_policy_key
ORDER BY e.projection_status, e.source_domain, e.source_event_type, r.resolver_policy_key;

ROLLBACK;

-- Expected: transaction_read_only=on. No DDL, DML, claim, lease, projection,
-- inbox write, email enqueue, role change or worker startup is performed.
