-- TTL Notifications 02B-05E.2 — rollback only
-- Removes only the 14 SELECT grants and 14 policies created by SQL 024.
-- It does not alter roles, function grants, RLS enable/force flags, source rows,
-- Notification data, or email-delivery objects.
-- Execute only if the 02B-05E.2 apply has been accepted and a rollback is required.

BEGIN;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, public;

DO $ttl_02b05e2_rollback_guard$
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION '02B_05E2_ROLLBACK_DATABASE_CONTEXT_INVALID';
    END IF;
END;
$ttl_02b05e2_rollback_guard$;

DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_memberships;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_member_access_assignments;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_access_scope_assignments;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_domain_access_grants;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_elevated_permission_grants;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_founder_bootstraps_v2;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.workspace_invites;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.audit_events;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.iean_evidence_requests;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.iean_invitations;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.iean_submission_sessions;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.iean_submissions;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.market_environment_acquisition_runs;
DROP POLICY IF EXISTS ttl_notifications_source_projector_workspace_select_v1 ON public.market_environment_audit_events;

REVOKE SELECT ON TABLE
    public.workspace_memberships,
    public.workspace_member_access_assignments,
    public.workspace_access_scope_assignments,
    public.workspace_domain_access_grants,
    public.workspace_elevated_permission_grants,
    public.workspace_founder_bootstraps_v2,
    public.workspace_invites,
    public.audit_events,
    public.iean_evidence_requests,
    public.iean_invitations,
    public.iean_submission_sessions,
    public.iean_submissions,
    public.market_environment_acquisition_runs,
    public.market_environment_audit_events
FROM ttl_notifications_source_projector;

SELECT
    '02B-05E.2 ROLLBACK: COMPLETE' AS result,
    'Only this batch policies and capability-role SELECT grants were removed' AS scope;

COMMIT;
