-- TTL G0-P0-B Authentication, MFA & Secure Session
-- READ-ONLY POSTCHECK. Run only after 001_g0_p0_b_auth_mfa_sessions.sql committed.
-- This script makes no changes.

SELECT
    table_name,
    (to_regclass('public.' || table_name) IS NOT NULL) AS exists
FROM (
    VALUES
        ('users'),
        ('workspace_invites'),
        ('user_sessions'),
        ('user_mfa_authenticators'),
        ('user_mfa_recovery_codes'),
        ('user_auth_challenges'),
        ('user_auth_throttles')
) AS required_tables(table_name)
ORDER BY table_name;

SELECT
    table_name,
    column_name,
    data_type,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND (
      (table_name = 'users' AND column_name = 'auth_version')
      OR (table_name = 'workspace_invites' AND column_name IN ('token', 'token_hash'))
  )
ORDER BY table_name, column_name;

SELECT
    COUNT(*) AS user_count,
    COUNT(*) FILTER (WHERE auth_version IS NULL) AS users_missing_auth_version
FROM public.users;

SELECT
    COUNT(*) AS invite_count,
    COUNT(*) FILTER (WHERE token IS NOT NULL) AS plaintext_invite_tokens_remaining,
    COUNT(*) FILTER (WHERE status = 'pending' AND token_hash IS NULL) AS unusable_pending_invites_remaining,
    COUNT(*) FILTER (WHERE status = 'revoked' AND token_hash IS NULL) AS legacy_invites_revoked
FROM public.workspace_invites;

SELECT
    conname,
    pg_get_constraintdef(oid) AS definition,
    convalidated
FROM pg_constraint
WHERE conrelid = 'public.workspace_invites'::regclass
  AND conname = 'ck_workspace_invites_no_plaintext_token';

SELECT
    indexname,
    tablename,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN (
      'workspace_invites',
      'user_sessions',
      'user_mfa_authenticators',
      'user_mfa_recovery_codes',
      'user_auth_challenges',
      'user_auth_throttles'
  )
ORDER BY tablename, indexname;

-- Required pass conditions:
--   * All seven tables exist.
--   * users_missing_auth_version = 0.
--   * plaintext_invite_tokens_remaining = 0.
--   * unusable_pending_invites_remaining = 0.
--   * ck_workspace_invites_no_plaintext_token exists and convalidated = true.
--   * Required indexes appear in the index listing.
