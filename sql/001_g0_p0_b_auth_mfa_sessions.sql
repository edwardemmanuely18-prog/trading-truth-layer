-- TTL G0-P0-B Authentication, MFA & Secure Session
-- PostgreSQL / Neon additive migration.
-- Run manually in Neon SQL Editor only after reviewing 000_preflight_read_only.sql.
-- Transaction-wrapped. Safe to re-run after a successful application.
-- No Alembic. No DROP TABLE / DROP COLUMN.

BEGIN;

-- 1. Per-user authentication version for revoking previously issued service JWTs.
ALTER TABLE public.users
    ADD COLUMN IF NOT EXISTS auth_version INTEGER;

UPDATE public.users
SET auth_version = 1
WHERE auth_version IS NULL;

ALTER TABLE public.users
    ALTER COLUMN auth_version SET DEFAULT 1;

ALTER TABLE public.users
    ALTER COLUMN auth_version SET NOT NULL;

-- 2. Invitation tokens move to SHA-256 token_hash.
-- Old pending invites have no token_hash, so revoke them and require re-issuance.
-- Clear every plaintext token before adding a check constraint to prevent regressions.
ALTER TABLE public.workspace_invites
    ADD COLUMN IF NOT EXISTS token_hash VARCHAR(64);

ALTER TABLE public.workspace_invites
    ALTER COLUMN token DROP NOT NULL;

UPDATE public.workspace_invites
SET status = 'revoked'
WHERE status = 'pending'
  AND token_hash IS NULL;

UPDATE public.workspace_invites
SET token = NULL
WHERE token IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS ix_workspace_invites_token_hash
    ON public.workspace_invites (token_hash);

-- The legacy token column is compatibility-only and must remain NULL.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.workspace_invites'::regclass
          AND conname = 'ck_workspace_invites_no_plaintext_token'
    ) THEN
        ALTER TABLE public.workspace_invites
            ADD CONSTRAINT ck_workspace_invites_no_plaintext_token
            CHECK (token IS NULL) NOT VALID;
    END IF;
END
$$;

ALTER TABLE public.workspace_invites
    VALIDATE CONSTRAINT ck_workspace_invites_no_plaintext_token;

-- 3. Opaque browser sessions. Only SHA-256 session-token hashes are persisted.
CREATE TABLE IF NOT EXISTS public.user_sessions (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    idle_expires_at TIMESTAMPTZ NOT NULL,
    absolute_expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ NULL,
    revocation_reason VARCHAR(100) NULL,
    mfa_verified_at TIMESTAMPTZ NULL,
    ip_address VARCHAR(64) NULL,
    user_agent VARCHAR(500) NULL,
    rotated_from_session_id INTEGER NULL REFERENCES public.user_sessions(id)
);

CREATE INDEX IF NOT EXISTS ix_user_sessions_id
    ON public.user_sessions (id);
CREATE INDEX IF NOT EXISTS ix_user_sessions_user_id
    ON public.user_sessions (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_user_sessions_token_hash
    ON public.user_sessions (token_hash);
CREATE INDEX IF NOT EXISTS ix_user_sessions_idle_expires_at
    ON public.user_sessions (idle_expires_at);
CREATE INDEX IF NOT EXISTS ix_user_sessions_absolute_expires_at
    ON public.user_sessions (absolute_expires_at);
CREATE INDEX IF NOT EXISTS ix_user_sessions_revoked_at
    ON public.user_sessions (revoked_at);

-- 4. Encrypted TOTP authenticator material.
CREATE TABLE IF NOT EXISTS public.user_mfa_authenticators (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    secret_ciphertext VARCHAR(1024) NOT NULL,
    key_version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    enabled_at TIMESTAMPTZ NULL,
    last_used_step BIGINT NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS ix_user_mfa_authenticators_id
    ON public.user_mfa_authenticators (id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_user_mfa_authenticators_user_id
    ON public.user_mfa_authenticators (user_id);

-- 5. One-use recovery-code hashes.
CREATE TABLE IF NOT EXISTS public.user_mfa_recovery_codes (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    code_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    used_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_user_mfa_recovery_code_hash UNIQUE (user_id, code_hash)
);

CREATE INDEX IF NOT EXISTS ix_user_mfa_recovery_codes_id
    ON public.user_mfa_recovery_codes (id);
CREATE INDEX IF NOT EXISTS ix_user_mfa_recovery_codes_user_id
    ON public.user_mfa_recovery_codes (user_id);
CREATE INDEX IF NOT EXISTS ix_user_mfa_recovery_codes_used_at
    ON public.user_mfa_recovery_codes (used_at);

-- 6. Short-lived, one-use MFA enrollment/login challenges.
CREATE TABLE IF NOT EXISTS public.user_auth_challenges (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL,
    purpose VARCHAR(32) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    consumed_at TIMESTAMPTZ NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    metadata_json TEXT NULL
);

CREATE INDEX IF NOT EXISTS ix_user_auth_challenges_id
    ON public.user_auth_challenges (id);
CREATE INDEX IF NOT EXISTS ix_user_auth_challenges_user_id
    ON public.user_auth_challenges (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_user_auth_challenges_token_hash
    ON public.user_auth_challenges (token_hash);
CREATE INDEX IF NOT EXISTS ix_user_auth_challenges_purpose
    ON public.user_auth_challenges (purpose);
CREATE INDEX IF NOT EXISTS ix_user_auth_challenges_expires_at
    ON public.user_auth_challenges (expires_at);
CREATE INDEX IF NOT EXISTS ix_user_auth_challenges_consumed_at
    ON public.user_auth_challenges (consumed_at);

-- 7. Shared PostgreSQL-backed account/IP login throttles.
CREATE TABLE IF NOT EXISTS public.user_auth_throttles (
    key_hash VARCHAR(64) PRIMARY KEY,
    failure_count INTEGER NOT NULL DEFAULT 0,
    window_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    blocked_until TIMESTAMPTZ NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_user_auth_throttles_blocked_until
    ON public.user_auth_throttles (blocked_until);

COMMIT;
