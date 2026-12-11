-- TTL Notifications 02B-05E.2
-- Dedicated source-projector workspace-scoped source-read privileges.
-- APPLY ONLY on the established non-production Notifications acceptance branch.
-- This changes only SELECT grants on 14 source tables and adds one SELECT-only
-- RLS policy per table for the capability role. Several source tables are also
-- restricted to the exact terminal/registered state and event types validated
-- by the application.
--
-- Expected identity: database neondb; current_user/session_user neondb_owner.
-- The worker role remains NOLOGIN. A later batch owns credentials and activation.

BEGIN;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = pg_catalog, public;

DO $ttl_02b05e2_preflight$
DECLARE
    v_role record;
    v_table text;
    v_oid oid;
    v_source_tables text[] := ARRAY[
        'workspace_memberships',
        'workspace_member_access_assignments',
        'workspace_access_scope_assignments',
        'workspace_domain_access_grants',
        'workspace_elevated_permission_grants',
        'workspace_founder_bootstraps_v2',
        'workspace_invites',
        'audit_events',
        'iean_evidence_requests',
        'iean_invitations',
        'iean_submission_sessions',
        'iean_submissions',
        'market_environment_acquisition_runs',
        'market_environment_audit_events'
    ];
    v_protected_tables text[] := ARRAY[
        'ttl_notification_source_event_outbox_v2',
        'ttl_notification_source_event_recipients_v2',
        'ttl_notification_event_receipts_v2',
        'ttl_notifications_inbox_v2',
        'ttl_notification_delivery_outbox_v2',
        'ttl_notification_delivery_attempts_v2'
    ];
BEGIN
    IF current_database() <> 'neondb'
       OR current_user <> 'neondb_owner'
       OR session_user <> 'neondb_owner'
       OR current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION '02B_05E2_DATABASE_CONTEXT_INVALID';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
         WHERE rolname = 'ttl_notifications_source_projector'
           AND NOT rolcanlogin AND NOT rolsuper AND NOT rolbypassrls
           AND rolinherit
    ) THEN
        RAISE EXCEPTION '02B_05E2_CAPABILITY_ROLE_STATE_INVALID';
    END IF;

    SELECT * INTO v_role
      FROM pg_catalog.pg_roles
     WHERE rolname = 'ttl_notifications_source_projector';

    IF NOT FOUND OR v_role.rolcanlogin OR v_role.rolsuper OR v_role.rolbypassrls OR NOT v_role.rolinherit THEN
        RAISE EXCEPTION '02B_05E2_CAPABILITY_ROLE_STATE_INVALID';
    END IF;

    SELECT * INTO v_role
      FROM pg_catalog.pg_roles
     WHERE rolname = 'ttl_notifications_source_projector_worker';

    IF NOT FOUND
       OR v_role.rolcanlogin
       OR v_role.rolsuper
       OR v_role.rolbypassrls
       OR NOT v_role.rolinherit
       OR v_role.rolconnlimit <> 2
       OR NOT pg_catalog.pg_has_role(
            'ttl_notifications_source_projector_worker',
            'ttl_notifications_source_projector',
            'MEMBER'
       )
       OR NOT EXISTS (
            SELECT 1
              FROM pg_catalog.pg_auth_members am
              JOIN pg_catalog.pg_roles m ON m.oid = am.member
              JOIN pg_catalog.pg_roles g ON g.oid = am.roleid
             WHERE m.rolname = 'ttl_notifications_source_projector_worker'
               AND g.rolname = 'ttl_notifications_source_projector'
               AND am.inherit_option
               AND NOT am.set_option
       ) THEN
        RAISE EXCEPTION '02B_05E2_WORKER_ROLE_MEMBERSHIP_INVALID';
    END IF;

    IF NOT pg_catalog.has_schema_privilege('ttl_notifications_source_projector_worker','public','USAGE')
       OR pg_catalog.has_schema_privilege('ttl_notifications_source_projector_worker','public','CREATE')
       OR NOT pg_catalog.has_schema_privilege('ttl_notifications_source_projector','public','USAGE')
       OR pg_catalog.has_schema_privilege('ttl_notifications_source_projector','public','CREATE') THEN
        RAISE EXCEPTION '02B_05E2_SCHEMA_PRIVILEGE_BASELINE_INVALID';
    END IF;

    FOREACH v_table IN ARRAY v_source_tables LOOP
        SELECT c.oid INTO v_oid
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_table
           AND c.relkind IN ('r','p')
           AND c.relrowsecurity;

        IF v_oid IS NULL THEN
            RAISE EXCEPTION '02B_05E2_SOURCE_TABLE_MISSING_OR_RLS_DISABLED:%', v_table;
        END IF;

        IF pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'SELECT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'SELECT') THEN
            RAISE EXCEPTION '02B_05E2_SOURCE_SELECT_BASELINE_NOT_EMPTY:%', v_table;
        END IF;

        IF pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'TRUNCATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'TRUNCATE') THEN
            RAISE EXCEPTION '02B_05E2_SOURCE_MUTATION_PRIVILEGE_PRESENT:%', v_table;
        END IF;

        IF EXISTS (
            SELECT 1 FROM pg_catalog.pg_policy p
             WHERE p.polrelid = v_oid
               AND p.polname = 'ttl_notifications_source_projector_workspace_select_v1'
        ) THEN
            RAISE EXCEPTION '02B_05E2_POLICY_NAME_ALREADY_EXISTS:%', v_table;
        END IF;
    END LOOP;

    FOREACH v_table IN ARRAY v_protected_tables LOOP
        SELECT c.oid INTO v_oid
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relname = v_table
           AND c.relkind IN ('r','p');

        IF v_oid IS NULL THEN
            RAISE EXCEPTION '02B_05E2_PROTECTED_TABLE_MISSING:%', v_table;
        END IF;

        IF pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'SELECT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'TRUNCATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'SELECT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'TRUNCATE') THEN
            RAISE EXCEPTION '02B_05E2_PROTECTED_TABLE_PRIVILEGE_PRESENT:%', v_table;
        END IF;
    END LOOP;
END;
$ttl_02b05e2_preflight$;

GRANT SELECT ON TABLE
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
TO ttl_notifications_source_projector;

-- Workspace-authorized resolver state.

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_memberships
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_member_access_assignments
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_access_scope_assignments
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_domain_access_grants
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_elevated_permission_grants
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_founder_bootstraps_v2
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.workspace_invites
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer AND status = 'accepted'
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.audit_events
FOR SELECT
TO ttl_notifications_source_projector
USING (
    provenance_scope = 'WORKSPACE'
    AND workspace_id::text = NULLIF(current_setting('ttl.workspace_id', true), '')
    AND (
        (event_type = 'iean_submission_reviewed' AND entity_type = 'iean_submission')
        OR (event_type = 'workspace_invite_accepted' AND entity_type = 'workspace_invite')
        OR (event_type = 'workspace_membership_lifecycle_changed' AND entity_type = 'workspace_membership')
        OR (event_type = 'workspace_access_profile_assigned' AND entity_type = 'workspace_member_access_assignment')
        OR (event_type = 'workspace_elevated_permission_decision_recorded' AND entity_type = 'workspace_elevated_permission_grant')
    )
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.iean_evidence_requests
FOR SELECT
TO ttl_notifications_source_projector
USING (
    workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::bigint AND status = 'REGISTERED'
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.iean_invitations
FOR SELECT
TO ttl_notifications_source_projector
USING (
    EXISTS (
        SELECT 1
          FROM public.iean_evidence_requests AS r
         WHERE r.request_id = iean_invitations.request_id
           AND r.participant_id = iean_invitations.participant_id
           AND r.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::bigint
           AND r.status = 'REGISTERED'
    )
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.iean_submission_sessions
FOR SELECT
TO ttl_notifications_source_projector
USING (
    status = 'COMPLETED'
    AND completed_at IS NOT NULL
    AND EXISTS (
        SELECT 1
          FROM public.iean_invitations AS i
          JOIN public.iean_evidence_requests AS r
            ON r.request_id = i.request_id
           AND r.participant_id = i.participant_id
         WHERE i.invitation_id = iean_submission_sessions.invitation_id
           AND i.participant_id = iean_submission_sessions.participant_id
           AND r.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::bigint
           AND r.status = 'REGISTERED'
    )
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.iean_submissions
FOR SELECT
TO ttl_notifications_source_projector
USING (
    status = 'CANONICALIZED'
    AND canonicalization_state = 'REGISTERED'
    AND canonical_evidence_id IS NOT NULL
    AND canonical_evidence_id::text <> ''
    AND EXISTS (
        SELECT 1
          FROM public.iean_evidence_requests AS r
         WHERE r.request_id = iean_submissions.request_id
           AND r.participant_id = iean_submissions.participant_id
           AND r.evidence_class = iean_submissions.evidence_class
           AND r.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::bigint
           AND r.status = 'REGISTERED'
    )
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.market_environment_acquisition_runs
FOR SELECT
TO ttl_notifications_source_projector
USING (
    requested_workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer AND status IN ('SUCCEEDED','FAILED')
);

CREATE POLICY ttl_notifications_source_projector_workspace_select_v1
ON public.market_environment_audit_events
FOR SELECT
TO ttl_notifications_source_projector
USING (
    provenance_scope = 'WORKSPACE'
    AND workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
    AND entity_type = 'ACQUISITION_RUN'
    AND event_type IN ('ACQUISITION_SUCCEEDED','ACQUISITION_FAILED')
);

DO $ttl_02b05e2_postcheck$
DECLARE
    v_table text;
    v_oid oid;
    v_source_tables text[] := ARRAY[
        'workspace_memberships',
        'workspace_member_access_assignments',
        'workspace_access_scope_assignments',
        'workspace_domain_access_grants',
        'workspace_elevated_permission_grants',
        'workspace_founder_bootstraps_v2',
        'workspace_invites',
        'audit_events',
        'iean_evidence_requests',
        'iean_invitations',
        'iean_submission_sessions',
        'iean_submissions',
        'market_environment_acquisition_runs',
        'market_environment_audit_events'
    ];
    v_protected_tables text[] := ARRAY[
        'ttl_notification_source_event_outbox_v2',
        'ttl_notification_source_event_recipients_v2',
        'ttl_notification_event_receipts_v2',
        'ttl_notifications_inbox_v2',
        'ttl_notification_delivery_outbox_v2',
        'ttl_notification_delivery_attempts_v2'
    ];
BEGIN
    FOREACH v_table IN ARRAY v_source_tables LOOP
        SELECT c.oid INTO v_oid
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname=v_table;

        IF v_oid IS NULL
           OR NOT (SELECT relrowsecurity FROM pg_catalog.pg_class WHERE oid=v_oid)
           OR NOT pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'SELECT')
           OR NOT pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'SELECT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'TRUNCATE')
           OR NOT EXISTS (
                SELECT 1
                  FROM pg_catalog.pg_policy p
                 WHERE p.polrelid=v_oid
                   AND p.polname='ttl_notifications_source_projector_workspace_select_v1'
                   AND p.polcmd='r'
                   AND p.polpermissive
                   AND p.polroles=ARRAY[
                       (SELECT oid FROM pg_catalog.pg_roles WHERE rolname='ttl_notifications_source_projector')
                   ]::oid[]
                   AND pg_catalog.pg_get_expr(p.polqual,p.polrelid) ILIKE '%ttl.workspace_id%'
           ) THEN
            RAISE EXCEPTION '02B_05E2_SOURCE_RLS_POSTCHECK_FAILED:%', v_table;
        END IF;
    END LOOP;

    FOREACH v_table IN ARRAY v_protected_tables LOOP
        SELECT c.oid INTO v_oid
          FROM pg_catalog.pg_class c
          JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='public' AND c.relname=v_table;

        IF v_oid IS NULL
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'SELECT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector_worker',v_oid,'TRUNCATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'SELECT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'INSERT')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'UPDATE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'DELETE')
           OR pg_catalog.has_table_privilege('ttl_notifications_source_projector',v_oid,'TRUNCATE') THEN
            RAISE EXCEPTION '02B_05E2_PROTECTED_TABLE_POSTCHECK_FAILED:%', v_table;
        END IF;
    END LOOP;

    IF (SELECT rolcanlogin OR rolsuper OR rolbypassrls
          FROM pg_catalog.pg_roles
         WHERE rolname='ttl_notifications_source_projector_worker') THEN
        RAISE EXCEPTION '02B_05E2_WORKER_ROLE_ACTIVATION_BOUNDARY_CHANGED';
    END IF;
END;
$ttl_02b05e2_postcheck$;

SELECT
    '02B-05E.2 SOURCE READ RLS PROVISIONING: PASS' AS result,
    14 AS source_tables_granted_select,
    14 AS workspace_scoped_select_policies,
    'NO DML; NO PROTECTED NOTIFICATION TABLE ACCESS; WORKER REMAINS NOLOGIN' AS security_boundary;

COMMIT;
