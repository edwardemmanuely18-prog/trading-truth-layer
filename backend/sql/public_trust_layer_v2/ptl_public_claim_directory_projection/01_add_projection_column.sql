-- ACCEPTANCE TARGET: Neon project trading-truth-layer, branch ttl-02b04a-notifications-acceptance, database neondb, role neondb_owner.
-- Verify the Neon branch selector visually before running. PostgreSQL cannot
-- independently identify the Neon branch from current_database()/current_user.
-- Additive projection column only. No GRANT/REVOKE and no RLS changes.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

DO $$
BEGIN
    IF current_database() <> 'neondb' THEN
        RAISE EXCEPTION 'STOP: expected database neondb; current database is %', current_database();
    END IF;
    IF current_user <> 'neondb_owner' THEN
        RAISE EXCEPTION 'STOP: execute as neondb_owner; current role is %', current_user;
    END IF;
    IF current_user = 'ttl_app_runtime' THEN
        RAISE EXCEPTION 'STOP: schema operator must not be ttl_app_runtime.';
    END IF;
    IF to_regclass('public.ucs_claim_snapshots') IS NULL THEN
        RAISE EXCEPTION 'Required table public.ucs_claim_snapshots does not exist.';
    END IF;
    IF to_regrole('ttl_app_runtime') IS NULL THEN
        RAISE EXCEPTION 'Required role ttl_app_runtime does not exist.';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_class
        WHERE oid='public.ucs_claim_snapshots'::regclass AND relrowsecurity=TRUE
    ) THEN
        RAISE EXCEPTION 'Snapshot RLS must already be enabled; refusing schema change.';
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='ucs_claim_snapshots'
          AND column_name='public_claim_directory_projection_json'
          AND (data_type <> 'jsonb' OR is_nullable <> 'YES')
    ) THEN
        RAISE EXCEPTION 'Existing projection column is not nullable JSONB; refusing to continue.';
    END IF;
END
$$;

ALTER TABLE public.ucs_claim_snapshots
    ADD COLUMN IF NOT EXISTS public_claim_directory_projection_json JSONB NULL;

DO $$
BEGIN
    IF NOT has_column_privilege(
        'ttl_app_runtime','public.ucs_claim_snapshots',
        'public_claim_directory_projection_json','SELECT'
    ) THEN
        RAISE EXCEPTION 'Runtime lacks SELECT on the projection column; no privilege was changed.';
    END IF;
    IF NOT has_column_privilege(
        'ttl_app_runtime','public.ucs_claim_snapshots',
        'public_claim_directory_projection_json','INSERT'
    ) OR NOT has_column_privilege(
        'ttl_app_runtime','public.ucs_claim_snapshots',
        'public_claim_directory_projection_json','UPDATE'
    ) THEN
        RAISE EXCEPTION 'Runtime lacks required projection INSERT/UPDATE privilege; no privilege was changed.';
    END IF;
END
$$;

COMMIT;
