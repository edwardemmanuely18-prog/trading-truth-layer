-- Read-only acceptance check for the Claim Operations Verify action.
-- Run after 08_claim_verify_elevated_action_v1.sql on the target Neon branch.

SELECT
  c.relrowsecurity AS rls_enabled,
  c.relforcerowsecurity AS rls_forced,
  pg_get_constraintdef(pc.oid) AS elevated_action_constraint,
  position('verify' IN lower(pg_get_constraintdef(pc.oid))) > 0 AS verify_action_supported
FROM pg_class c
JOIN pg_constraint pc
  ON pc.conrelid = c.oid
 AND pc.conname = 'ck_elevated_permission_action'
 AND pc.contype = 'c'
WHERE c.oid = 'public.workspace_elevated_permission_grants'::regclass;

SELECT action_key, status, count(*) AS grant_count
FROM public.workspace_elevated_permission_grants
GROUP BY action_key, status
ORDER BY action_key, status;

SELECT count(*) AS invalid_elevated_action_rows
FROM public.workspace_elevated_permission_grants
WHERE action_key NOT IN ('approve','verify','publish','lock','export','administer');

-- Expected:
-- * verify_action_supported = true.
-- * The named action constraint includes verify and all five pre-existing keys.
-- * RLS remains enabled; its FORCE state is the pre-migration state.
-- * invalid_elevated_action_rows = 0.
-- * Existing grant rows are not rewritten by the migration.
