-- TTL G0-P0-B.2 WebAuthn/passkey credential registry
-- ADDITIVE, TRANSACTION-WRAPPED MIGRATION. No existing MFA/session records are altered.
BEGIN;

DO $$
BEGIN
    IF to_regclass('public.users') IS NULL THEN
        RAISE EXCEPTION 'Required table public.users is absent. Wrong database/branch?';
    END IF;
    IF to_regclass('public.user_sessions') IS NULL THEN
        RAISE EXCEPTION 'Required table public.user_sessions is absent. Apply P0-B first.';
    END IF;
    IF to_regclass('public.user_auth_challenges') IS NULL THEN
        RAISE EXCEPTION 'Required table public.user_auth_challenges is absent. Apply P0-B first.';
    END IF;
    IF to_regclass('public.user_mfa_authenticators') IS NULL THEN
        RAISE EXCEPTION 'Required table public.user_mfa_authenticators is absent. Apply P0-B first.';
    END IF;
    IF to_regclass('public.user_webauthn_credentials') IS NOT NULL THEN
        RAISE EXCEPTION 'public.user_webauthn_credentials already exists. Inspect before rerunning.';
    END IF;
END $$;

CREATE TABLE public.user_webauthn_credentials (
    id BIGSERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    credential_id VARCHAR(1024) NOT NULL CHECK (length(credential_id) > 0),
    credential_public_key TEXT NOT NULL,
    sign_count BIGINT NOT NULL DEFAULT 0 CHECK (sign_count >= 0),
    transports JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(transports) = 'array'),
    device_type VARCHAR(32),
    backed_up BOOLEAN NOT NULL DEFAULT FALSE,
    display_name VARCHAR(120) NOT NULL DEFAULT 'My passkey',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_used_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    CONSTRAINT uq_user_webauthn_credential_id UNIQUE (credential_id)
);

CREATE INDEX ix_user_webauthn_credentials_user_id
    ON public.user_webauthn_credentials(user_id);
CREATE INDEX ix_user_webauthn_credentials_user_active
    ON public.user_webauthn_credentials(user_id, created_at DESC)
    WHERE revoked_at IS NULL;

COMMENT ON TABLE public.user_webauthn_credentials IS
    'Internal user WebAuthn/passkey credentials. Credential public keys only; private keys remain on authenticators.';

COMMIT;
