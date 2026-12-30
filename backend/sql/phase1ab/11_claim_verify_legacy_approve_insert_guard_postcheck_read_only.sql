-- Read-only acceptance check for the legacy Claim Operations Approve INSERT guard.
-- Run after 10_claim_verify_legacy_approve_insert_guard_v1.sql.

SELECT
  tablename,
  policyname,
  permissive,
  cmd,
  roles,
  with_check
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'workspace_elevated_permission_grants'
  AND policyname IN (
    'ttl_c28_workspace_elevated_permission_grants_i',
    'ttl_claim_verify_legacy_approve_insert_guard_v1'
  )
ORDER BY policyname;

SELECT
  count(*) FILTER (
    WHERE domain_key = 'claim_operations' AND action_key = 'approve'
  ) AS historical_claim_approve_rows_preserved,
  count(*) FILTER (
    WHERE domain_key = 'claim_operations' AND action_key = 'verify'
  ) AS claim_verify_rows
FROM public.workspace_elevated_permission_grants;

-- Expected:
-- * Existing permissive pending-request INSERT policy remains present.
-- * The legacy guard is RESTRICTIVE, INSERT-only, and applies to ttl_app_runtime.
-- * Its WITH CHECK excludes only new claim_operations/approve rows.
-- * Existing historical approve rows remain present and unchanged.
