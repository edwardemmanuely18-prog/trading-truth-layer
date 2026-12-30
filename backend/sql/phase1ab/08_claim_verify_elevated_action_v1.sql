-- Claim Operations Verify elevated action — forward-only compatibility migration.
-- Adds the distinct claim_operations/verify action to the existing grant
-- constraint. Existing approve/publish/lock/export/administer rows are untouched.
-- No grants are issued by this migration and no RLS policies are changed.
--
-- Apply first on an isolated Neon acceptance branch. Production application
-- requires the normal reviewed migration sequence and a separate release decision.

BEGIN;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '180s';
SET LOCAL search_path TO pg_catalog, public;

LOCK TABLE public.workspace_elevated_permission_grants IN SHARE ROW EXCLUSIVE MODE;

DO $claim_verify_action_guard$
DECLARE
  v_definition text;
  v_rls_enabled boolean;
  v_rls_forced boolean;
BEGIN
  IF current_database() <> 'neondb' THEN
    RAISE EXCEPTION 'CLAIM_VERIFY_ACTION_WRONG_DATABASE: expected neondb';
  END IF;

  IF to_regclass('public.workspace_elevated_permission_grants') IS NULL THEN
    RAISE EXCEPTION 'CLAIM_VERIFY_ACTION_REQUIRED_TABLE_MISSING';
  END IF;

  SELECT c.relrowsecurity, c.relforcerowsecurity
    INTO v_rls_enabled, v_rls_forced
  FROM pg_class c
  WHERE c.oid = 'public.workspace_elevated_permission_grants'::regclass;

  IF v_rls_enabled IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'CLAIM_VERIFY_ACTION_RLS_NOT_ENABLED';
  END IF;

  SELECT pg_get_constraintdef(pc.oid)
    INTO v_definition
  FROM pg_constraint pc
  WHERE pc.conrelid = 'public.workspace_elevated_permission_grants'::regclass
    AND pc.conname = 'ck_elevated_permission_action'
    AND pc.contype = 'c';

  IF v_definition IS NULL THEN
    RAISE EXCEPTION 'CLAIM_VERIFY_ACTION_EXISTING_CONSTRAINT_NOT_FOUND';
  END IF;

  IF position('approve' IN lower(v_definition)) = 0
     OR position('publish' IN lower(v_definition)) = 0
     OR position('lock' IN lower(v_definition)) = 0
     OR position('export' IN lower(v_definition)) = 0
     OR position('administer' IN lower(v_definition)) = 0 THEN
    RAISE EXCEPTION 'CLAIM_VERIFY_ACTION_UNRECOGNIZED_CONSTRAINT: %', v_definition;
  END IF;

  -- If already migrated, accept only the expected action membership and leave
  -- the existing constraint and all grant rows unchanged.
  IF position('verify' IN lower(v_definition)) = 0 THEN
    ALTER TABLE public.workspace_elevated_permission_grants
      DROP CONSTRAINT ck_elevated_permission_action;

    ALTER TABLE public.workspace_elevated_permission_grants
      ADD CONSTRAINT ck_elevated_permission_action
      CHECK (action_key IN ('approve','verify','publish','lock','export','administer'))
      NOT VALID;

    ALTER TABLE public.workspace_elevated_permission_grants
      VALIDATE CONSTRAINT ck_elevated_permission_action;
  END IF;

  IF v_rls_forced IS DISTINCT FROM (
    SELECT c.relforcerowsecurity
    FROM pg_class c
    WHERE c.oid = 'public.workspace_elevated_permission_grants'::regclass
  ) THEN
    RAISE EXCEPTION 'CLAIM_VERIFY_ACTION_RLS_FORCE_STATE_CHANGED';
  END IF;
END
$claim_verify_action_guard$;

COMMIT;
