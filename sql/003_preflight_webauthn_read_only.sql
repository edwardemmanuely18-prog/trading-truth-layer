-- TTL G0-P0-B.2 WebAuthn/passkeys
-- READ-ONLY PREFLIGHT. Run against the intended Neon branch/database.
-- This file is safe before the passkey table exists.

SELECT
    current_database() AS database_name,
    current_schema() AS current_schema,
    current_user AS database_user,
    now() AS checked_at;

SELECT
    expected.table_name,
    (to_regclass('public.' || expected.table_name) IS NOT NULL) AS exists
FROM (
    VALUES
        ('users'),
        ('user_sessions'),
        ('user_auth_challenges'),
        ('user_mfa_authenticators'),
        ('user_webauthn_credentials')
) AS expected(table_name)
ORDER BY expected.table_name;

SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN (
      'users', 'user_sessions', 'user_auth_challenges',
      'user_mfa_authenticators', 'user_webauthn_credentials'
  )
ORDER BY table_name, ordinal_position;

-- Expected before migration 003: prerequisite P0-B tables exist and
-- public.user_webauthn_credentials does not yet exist.
-- Stop if users/user_sessions/user_auth_challenges/user_mfa_authenticators are absent.
-- If the passkey table already exists, inspect it and do not rerun migration 003.
