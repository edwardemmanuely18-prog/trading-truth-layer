-- TTL Administration V2 Batch 1 — READ-ONLY Neon preflight.
-- Run this before 001_administration_v2_foundation.sql.

DO $$
DECLARE
    required_table text;
BEGIN
    FOREACH required_table IN ARRAY ARRAY[
        'users','workspaces','workspace_memberships','workspace_invites',
        'authorization_v2_grants','audit_events'
    ] LOOP
        IF to_regclass('public.' || required_table) IS NULL THEN
            RAISE EXCEPTION 'Batch 1 preflight failed: missing public.% table', required_table;
        END IF;
    END LOOP;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.workspace_memberships'::regclass
          AND conname = 'uq_workspace_membership_workspace_user'
          AND contype = 'u'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: expected workspace membership unique constraint missing';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.workspace_invites'::regclass
          AND conname = 'ck_workspace_invites_no_plaintext_token'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: plaintext invitation-token constraint missing';
    END IF;


    -- Validate the historical audit and invitation fields used by the
    -- provenance-preserving membership timestamp backfill.
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'audit_events'
          AND column_name = 'created_at' AND data_type = 'timestamp with time zone'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'audit_events'
          AND column_name = 'entity_id'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'audit_events'
          AND column_name = 'event_type'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'audit_events'
          AND column_name = 'entity_type'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: audit_events provenance columns do not match the validated schema';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'workspace_invites'
          AND column_name = 'accepted_at'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'workspace_invites'
          AND column_name = 'accepted_by_user_id'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: workspace invitation history columns are missing';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'workspaces'
          AND column_name = 'member_limit'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: workspaces.member_limit is missing';
    END IF;

    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'workspace_memberships'
          AND column_name IN ('created_at','updated_at')
          AND data_type <> 'timestamp with time zone'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: existing workspace_memberships timestamps are not timestamptz';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'workspace_invites'
          AND column_name = 'updated_at'
          AND data_type <> 'timestamp with time zone'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: existing workspace_invites.updated_at is not timestamptz';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.authorization_v2_grants'::regclass
          AND conname = 'ck_authorization_v2_scope_kind'
    ) THEN
        RAISE EXCEPTION 'Batch 1 preflight failed: canonical Authorization V2 scope constraint missing';
    END IF;
END $$;

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    to_regclass('public.workspace_memberships') AS memberships_table,
    to_regclass('public.workspace_invites') AS invites_table,
    to_regclass('public.authorization_v2_grants') AS authorization_grants_table,
    to_regclass('public.audit_events') AS audit_events_table;

-- Confirm current RLS state for the deferred security gate. This script does
-- not change it; audit_events is expected to remain RLS-disabled until Gate 4.
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS rls_forced
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('audit_events','workspace_memberships','workspace_invites','authorization_v2_grants')
ORDER BY c.relname;
