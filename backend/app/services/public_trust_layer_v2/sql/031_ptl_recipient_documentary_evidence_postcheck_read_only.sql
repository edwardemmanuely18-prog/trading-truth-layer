-- PTL D09 recipient documentary evidence postcheck.
-- Read-only inspection only. This file must never mutate schema or data.

BEGIN TRANSACTION READ ONLY;

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    current_setting('neon.branch_id', true) AS neon_branch_id,
    current_setting('neon.project_id', true) AS neon_project_id,
    to_regclass('public.ttl_ptl_workspace_recipient_registrations_v2') IS NOT NULL
        AS recipient_registration_table_present,
    to_regclass('public.ttl_ptl_workspace_recipient_events_v2') IS NOT NULL
        AS recipient_event_table_present,
    EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'ttl_ptl_workspace_recipient_registrations_v2'
          AND column_name = 'evidence_version'
          AND data_type = 'integer'
    ) AS registration_evidence_version_present,
    EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'ttl_ptl_workspace_recipient_events_v2'
          AND column_name = 'evidence_version'
          AND data_type = 'integer'
    ) AS event_evidence_version_present,
    EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.ttl_ptl_workspace_recipient_registrations_v2'::regclass
          AND conname = 'ck_ttl_ptl_recipient_registration_evidence_version_v2'
          AND convalidated
    ) AS registration_evidence_version_constraint_validated,
    EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.ttl_ptl_workspace_recipient_events_v2'::regclass
          AND conname = 'ck_ttl_ptl_recipient_event_evidence_version_v2'
          AND convalidated
    ) AS event_evidence_version_constraint_validated,
    EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.ttl_ptl_workspace_recipient_events_v2'::regclass
          AND conname = 'ck_ttl_ptl_recipient_event_type_v2'
          AND convalidated
    ) AS recipient_event_type_constraint_validated;

COMMIT;
