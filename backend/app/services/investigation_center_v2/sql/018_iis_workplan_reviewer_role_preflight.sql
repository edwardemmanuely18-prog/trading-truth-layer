-- IIS Batch 1: preflight for a dedicated workplan-only reviewer case role.
-- Read-only. Run before applying 018_iis_workplan_reviewer_role.sql.

DO $$
BEGIN
    IF to_regclass('public.ttl_iis_case_access_v2') IS NULL THEN
        RAISE EXCEPTION 'Preflight failed: public.ttl_iis_case_access_v2 does not exist';
    END IF;
    IF to_regclass('public.authorization_v2_grants') IS NULL THEN
        RAISE EXCEPTION 'Preflight failed: public.authorization_v2_grants does not exist';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='authorization_v2_grants'
          AND column_name='scope_resource_kind'
    ) OR NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema='public' AND table_name='authorization_v2_grants'
          AND column_name='scope_resource_id'
    ) THEN
        RAISE EXCEPTION 'Preflight failed: Authorization V2 grant table lacks investigation scope resource columns';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.authorization_v2_grants'::regclass
          AND conname='ck_authorization_v2_scope_kind'
          AND pg_get_constraintdef(oid) ILIKE '%investigation%'
    ) THEN
        RAISE EXCEPTION 'Preflight failed: Authorization V2 scope-kind constraint does not support investigation scope';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.authorization_v2_grants'::regclass
          AND conname='ck_authorization_v2_scope_resource'
          AND pg_get_constraintdef(oid) ILIKE '%investigation%'
    ) THEN
        RAISE EXCEPTION 'Preflight failed: Authorization V2 resource-scope constraint does not support investigation scope';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.ttl_iis_case_access_v2'::regclass
          AND conname='ck_iis_case_access_role'
    ) THEN
        RAISE EXCEPTION 'Preflight failed: existing IIS case-role constraint is missing';
    END IF;
END $$;

SELECT
    current_database() AS database_name,
    current_user AS executing_role,
    to_regclass('public.ttl_iis_case_access_v2') AS case_access_table,
    to_regclass('public.authorization_v2_grants') AS authorization_grants_table;

SELECT
    conname,
    pg_get_constraintdef(oid) AS definition,
    convalidated AS validated
FROM pg_constraint
WHERE conrelid = 'public.ttl_iis_case_access_v2'::regclass
  AND conname = 'ck_iis_case_access_role';

SELECT role, COUNT(*) AS row_count
FROM public.ttl_iis_case_access_v2
GROUP BY role
ORDER BY role;

SELECT
    column_name,
    data_type,
    is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'authorization_v2_grants'
  AND column_name IN (
      'grant_id', 'workspace_id', 'principal_kind', 'principal_id',
      'capability', 'resource_kind', 'resource_id', 'scope_kind',
      'scope_resource_kind', 'scope_resource_id', 'issued_at',
      'effective_at', 'expires_at', 'status', 'issued_by_kind',
      'issued_by_id', 'reason', 'metadata_json', 'revoked_at',
      'revoked_by_kind', 'revoked_by_id', 'revocation_reason'
  )
ORDER BY column_name;

-- Security inspection only. This migration deliberately does not change RLS,
-- table privileges, grants or policies. The runtime role must be able to create
-- and revoke the assignment-linked capability grant under existing controls.
SELECT
    c.relrowsecurity AS rls_enabled,
    c.relforcerowsecurity AS rls_forced,
    has_table_privilege(current_user, 'public.authorization_v2_grants', 'SELECT') AS can_select,
    has_table_privilege(current_user, 'public.authorization_v2_grants', 'INSERT') AS can_insert,
    has_table_privilege(current_user, 'public.authorization_v2_grants', 'UPDATE') AS can_update
FROM pg_class c
WHERE c.oid = 'public.authorization_v2_grants'::regclass;

SELECT policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'authorization_v2_grants'
ORDER BY policyname;
