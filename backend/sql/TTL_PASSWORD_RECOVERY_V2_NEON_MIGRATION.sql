-- TTL Password Recovery V2
-- Adds request cooldown and Resend submission observability to the existing
-- one-row-per-user reset-token table. It preserves RLS policies, grants and
-- password credentials. As an explicit cutover, it invalidates legacy reset tokens
-- whose provider-delivery state cannot be established.

BEGIN;

DO $$
DECLARE
    target_oid oid;
    rls_enabled boolean;
BEGIN
    target_oid := to_regclass('public.user_password_reset_tokens');
    IF target_oid IS NULL THEN
        RAISE EXCEPTION 'Required table public.user_password_reset_tokens does not exist';
    END IF;

    SELECT c.relrowsecurity
      INTO rls_enabled
      FROM pg_class AS c
     WHERE c.oid = target_oid;

    IF rls_enabled IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'RLS must already be enabled on public.user_password_reset_tokens; migration stopped without changing policy state';
    END IF;
END;
$$;

ALTER TABLE public.user_password_reset_tokens
    ADD COLUMN IF NOT EXISTS requested_at timestamp without time zone NULL,
    ADD COLUMN IF NOT EXISTS delivery_status varchar(24) NULL,
    ADD COLUMN IF NOT EXISTS provider_message_id varchar(128) NULL,
    ADD COLUMN IF NOT EXISTS delivery_error_type varchar(80) NULL;

COMMENT ON COLUMN public.user_password_reset_tokens.requested_at IS
    'UTC timestamp of the latest password-recovery request; used for per-account cooldown enforcement.';
COMMENT ON COLUMN public.user_password_reset_tokens.delivery_status IS
    'Password-recovery provider submission state: pending, accepted, failed, or consumed. Accepted means provider accepted, not inbox delivery.';
COMMENT ON COLUMN public.user_password_reset_tokens.provider_message_id IS
    'Resend message ID for correlating provider submission and delivery events; never contains a reset token.';
COMMENT ON COLUMN public.user_password_reset_tokens.delivery_error_type IS
    'Sanitized exception type from provider submission failure; never stores raw provider payloads or recipient addresses.';

-- Invalidate pre-V2 reset links whose delivery state cannot be established. This
-- one-time cutover is idempotent because V2 rows have a non-NULL delivery_status.
-- It also permits the account owner to request a fresh, observable recovery link.
UPDATE public.user_password_reset_tokens
   SET token_hash = NULL,
       expires_at = NULL,
       requested_at = NULL,
       delivery_status = 'cutover_invalidated',
       provider_message_id = NULL,
       delivery_error_type = NULL
 WHERE delivery_status IS NULL
   AND token_hash IS NOT NULL;

DO $$
DECLARE
    rls_enabled boolean;
    required_columns integer;
BEGIN
    SELECT c.relrowsecurity
      INTO rls_enabled
      FROM pg_class AS c
     WHERE c.oid = 'public.user_password_reset_tokens'::regclass;

    IF rls_enabled IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'RLS state changed unexpectedly on public.user_password_reset_tokens';
    END IF;

    SELECT count(*)
      INTO required_columns
      FROM information_schema.columns
     WHERE table_schema = 'public'
       AND table_name = 'user_password_reset_tokens'
       AND column_name IN (
            'requested_at',
            'delivery_status',
            'provider_message_id',
            'delivery_error_type'
       );

    IF required_columns <> 4 THEN
        RAISE EXCEPTION 'Password-recovery V2 column post-check failed; expected 4, found %', required_columns;
    END IF;
END;
$$;

COMMIT;

-- Post-migration verification (also safe to execute separately):
SELECT
    column_name,
    data_type,
    character_maximum_length,
    is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'user_password_reset_tokens'
  AND column_name IN (
      'requested_at',
      'delivery_status',
      'provider_message_id',
      'delivery_error_type'
  )
ORDER BY column_name;

SELECT
    c.relrowsecurity AS row_level_security_enabled,
    c.relforcerowsecurity AS row_level_security_forced
FROM pg_class AS c
WHERE c.oid = 'public.user_password_reset_tokens'::regclass;
