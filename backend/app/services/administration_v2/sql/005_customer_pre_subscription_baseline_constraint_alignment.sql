-- APPLY ONLY after reviewing 01_preflight_read_only.sql.
-- Target: isolated branch br-tiny-night-aln5l5c9 / neondb.
-- Run as the database owner. Do not run against production or a default branch.
-- This aligns the database check with SYSTEM_ACCESS_BASELINE_CODES in
-- administration_v2/access_catalog.py. Workspace-owner identity remains
-- distinct in the application catalog; this merely allows the separate
-- customer_pre_subscription_v2 marker already issued by provisioning.

BEGIN;

LOCK TABLE public.workspace_member_access_assignments IN ACCESS EXCLUSIVE MODE;

ALTER TABLE public.workspace_member_access_assignments
    DROP CONSTRAINT IF EXISTS ck_access_assignment_baseline_code;

ALTER TABLE public.workspace_member_access_assignments
    ADD CONSTRAINT ck_access_assignment_baseline_code
    CHECK (
        baseline_code IS NULL
        OR baseline_code IN (
            'workspace_owner_v1',
            'workspace_owner_v2',
            'customer_pre_subscription_v2'
        )
    ) NOT VALID;

ALTER TABLE public.workspace_member_access_assignments
    VALIDATE CONSTRAINT ck_access_assignment_baseline_code;

COMMIT;
