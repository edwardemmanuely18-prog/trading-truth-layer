-- IIS Batch 1: add a dedicated, workplan-only reviewer case role.
-- This migration changes only the existing role CHECK constraint.
-- It does not alter rows, RLS, policies, table privileges or grant data.

BEGIN;

DO $$
DECLARE
    role_constraint_definition text;
    existing_roles text[];
    baseline_roles text[] := ARRAY[
        'APPROVER', 'CASE_LEAD', 'CASE_MANAGER', 'INVESTIGATOR', 'OBSERVER', 'REVIEWER'
    ];
    upgraded_roles text[] := ARRAY[
        'APPROVER', 'CASE_LEAD', 'CASE_MANAGER', 'INVESTIGATOR', 'OBSERVER',
        'REVIEWER', 'WORKPLAN_REVIEWER'
    ];
BEGIN
    IF to_regclass('public.ttl_iis_case_access_v2') IS NULL THEN
        RAISE EXCEPTION 'Required table public.ttl_iis_case_access_v2 does not exist';
    END IF;
    IF to_regclass('public.authorization_v2_grants') IS NULL THEN
        RAISE EXCEPTION 'Required table public.authorization_v2_grants does not exist';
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
        RAISE EXCEPTION 'Authorization V2 grant table lacks investigation-scope columns; apply the established Administration V2 scope foundation first';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.authorization_v2_grants'::regclass
          AND conname='ck_authorization_v2_scope_kind'
          AND pg_get_constraintdef(oid) ILIKE '%investigation%'
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid='public.authorization_v2_grants'::regclass
          AND conname='ck_authorization_v2_scope_resource'
          AND pg_get_constraintdef(oid) ILIKE '%investigation%'
    ) THEN
        RAISE EXCEPTION 'Authorization V2 does not have the canonical investigation-scope constraints required by this migration';
    END IF;

    SELECT pg_get_constraintdef(oid)
      INTO role_constraint_definition
    FROM pg_constraint
    WHERE conrelid='public.ttl_iis_case_access_v2'::regclass
      AND conname='ck_iis_case_access_role';

    IF role_constraint_definition IS NULL THEN
        RAISE EXCEPTION 'Existing ck_iis_case_access_role constraint is missing; refusing to guess the role catalogue';
    END IF;

    SELECT array_agg(DISTINCT captures[1] ORDER BY captures[1])
      INTO existing_roles
    FROM regexp_matches(role_constraint_definition, '''([A-Z_]+)''', 'g') AS matches(captures);

    IF existing_roles = upgraded_roles THEN
        -- Safe idempotent rerun: role is already supported.
        NULL;
    ELSIF existing_roles = baseline_roles THEN
        ALTER TABLE public.ttl_iis_case_access_v2
            DROP CONSTRAINT ck_iis_case_access_role;

        ALTER TABLE public.ttl_iis_case_access_v2
            ADD CONSTRAINT ck_iis_case_access_role
            CHECK (role IN (
                'CASE_LEAD',
                'CASE_MANAGER',
                'INVESTIGATOR',
                'REVIEWER',
                'WORKPLAN_REVIEWER',
                'APPROVER',
                'OBSERVER'
            )) NOT VALID;

        ALTER TABLE public.ttl_iis_case_access_v2
            VALIDATE CONSTRAINT ck_iis_case_access_role;
    ELSE
        RAISE EXCEPTION 'Unexpected existing IIS role catalogue: %. Expected the known baseline or the already-upgraded catalogue. No changes applied.', existing_roles;
    END IF;
END;
$$;

COMMIT;
