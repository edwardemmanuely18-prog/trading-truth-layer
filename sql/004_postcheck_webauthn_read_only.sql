-- TTL G0-P0-B.2 WebAuthn/passkeys
-- READ-ONLY POSTCHECK. Run after migration 003 commits.

SELECT current_database() AS database_name, now() AS checked_at;

SELECT
    to_regclass('public.user_webauthn_credentials') AS passkey_table;

SELECT column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'user_webauthn_credentials'
ORDER BY ordinal_position;

SELECT indexname, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'user_webauthn_credentials'
ORDER BY indexname;

SELECT
    COUNT(*) AS passkey_records,
    COUNT(*) FILTER (WHERE revoked_at IS NULL) AS active_passkeys,
    COUNT(*) FILTER (WHERE revoked_at IS NOT NULL) AS revoked_passkeys
FROM public.user_webauthn_credentials;

SELECT
    conname,
    pg_get_constraintdef(oid) AS definition,
    convalidated
FROM pg_constraint
WHERE conrelid = 'public.user_webauthn_credentials'::regclass
ORDER BY conname;

-- Required: table exists, all 12 expected columns are visible, the credential_id
-- unique constraint is validated, and the two user_id indexes are present.
