-- TTL G0-P0-B Authentication, MFA & Secure Session
-- READ-ONLY PREFLIGHT. This script makes no changes.
-- Hotfix v1.0.1: safely inspects optional token_hash/token columns before migration.
-- Run in the Neon SQL Editor before 001_g0_p0_b_auth_mfa_sessions.sql.

SELECT
    current_database() AS database_name,
    current_schema() AS current_schema,
    current_user AS database_user,
    now() AS checked_at;

SELECT
    to_regclass('public.users') AS users_table,
    to_regclass('public.workspace_invites') AS workspace_invites_table;

SELECT
    table_name,
    column_name,
    data_type,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (
      (table_name = 'users' AND column_name IN ('id', 'email', 'auth_version'))
      OR
      (table_name = 'workspace_invites' AND column_name IN ('id', 'token', 'token_hash', 'status'))
  )
ORDER BY table_name, ordinal_position;

-- Use to_jsonb(row) for optional columns. Directly naming token_hash here
-- would fail during a legitimate first-run preflight where the column is absent.
SELECT
    COUNT(*) FILTER (
        WHERE to_jsonb(wi)->>'status' = 'pending'
    ) AS pending_invites,
    COUNT(*) FILTER (
        WHERE to_jsonb(wi)->>'status' = 'pending'
          AND to_jsonb(wi)->>'token_hash' IS NULL
    ) AS pending_legacy_invites_to_revoke,
    COUNT(*) FILTER (
        WHERE to_jsonb(wi)->>'token' IS NOT NULL
    ) AS rows_with_plaintext_invite_token
FROM public.workspace_invites AS wi;

SELECT
    expected.table_name,
    (to_regclass('public.' || expected.table_name) IS NOT NULL) AS already_exists
FROM (
    VALUES
        ('user_sessions'),
        ('user_mfa_authenticators'),
        ('user_mfa_recovery_codes'),
        ('user_auth_challenges'),
        ('user_auth_throttles')
) AS expected(table_name)
ORDER BY expected.table_name;

-- Expected on a first application:
--   * users and workspace_invites exist.
--   * users.auth_version and workspace_invites.token_hash may be absent.
--   * New user_* tables normally report already_exists = false.
--   * pending_legacy_invites_to_revoke reports how many old invitations will be revoked.
-- Stop and investigate if users/workspace_invites are absent or existing structures
-- differ from the collected source contract. Do not execute migration against the wrong DB.
