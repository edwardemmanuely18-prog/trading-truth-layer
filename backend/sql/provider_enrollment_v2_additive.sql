-- Trading Truth Layer — Provider Enrollment V2 additive schema.
-- Target: provider-validation-staging-20261223 (Neon branch only).
-- This script creates new tables and policies; it does not alter canonical
-- ProviderConnection, Evidence Acquisition, Gateway, Financial or production data.
-- Apply through Neon direct SQL after preflight. Do not use Alembic.

BEGIN;

CREATE TABLE IF NOT EXISTS public.provider_enrollments (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    created_by_user_id INTEGER NOT NULL,
    provider_key VARCHAR(64) NOT NULL,
    authorization_method VARCHAR(32) NOT NULL,
    status VARCHAR(40) NOT NULL DEFAULT 'created',
    connection_name VARCHAR(160) NOT NULL,
    synchronization_profile VARCHAR(64) NOT NULL,
    requested_evidence_categories JSONB NOT NULL DEFAULT '[]'::jsonb,
    idempotency_key VARCHAR(128) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    selected_snapshot_id VARCHAR(36) NULL,
    selected_snapshot_revision VARCHAR(64) NULL,
    selected_account_ref VARCHAR(96) NULL,
    terminal_reason_code VARCHAR(64) NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_enrollments_workspace_idempotency
        UNIQUE (workspace_id, idempotency_key),
    CONSTRAINT ck_provider_enrollments_workspace_positive
        CHECK (workspace_id > 0),
    CONSTRAINT ck_provider_enrollments_actor_positive
        CHECK (created_by_user_id > 0),
    CONSTRAINT ck_provider_enrollments_categories_array
        CHECK (jsonb_typeof(requested_evidence_categories) = 'array'),
    CONSTRAINT ck_provider_enrollments_metadata_object
        CHECK (jsonb_typeof(metadata_json) = 'object'),
    CONSTRAINT ck_provider_enrollments_status
        CHECK (status IN (
            'created', 'authorizing', 'authorized', 'account_discovery_required',
            'account_selection_required', 'account_selected',
            'connector_pairing_required', 'finalizing', 'completed',
            'cancelled', 'expired', 'failed'
        ))
);

CREATE TABLE IF NOT EXISTS public.provider_authorizations (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    enrollment_id VARCHAR(36) NOT NULL,
    provider_key VARCHAR(64) NOT NULL,
    provider_subject_ref_hash VARCHAR(64) NULL,
    scopes JSONB NOT NULL DEFAULT '[]'::jsonb,
    credential_vault_ref VARCHAR(256) NULL,
    credential_ciphertext TEXT NULL,
    state_hash VARCHAR(64) NULL,
    authorization_context_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    expires_at TIMESTAMPTZ NULL,
    authorized_at TIMESTAMPTZ NULL,
    revoked_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_authorizations_workspace_enrollment
        UNIQUE (workspace_id, enrollment_id),
    CONSTRAINT ck_provider_authorizations_workspace_positive CHECK (workspace_id > 0),
    CONSTRAINT ck_provider_authorizations_scopes_array CHECK (jsonb_typeof(scopes) = 'array'),
    CONSTRAINT ck_provider_authorizations_context_object CHECK (jsonb_typeof(authorization_context_json) = 'object'),
    CONSTRAINT ck_provider_authorizations_status
        CHECK (status IN ('pending', 'authorized', 'expired', 'revoked', 'failed'))
);

CREATE TABLE IF NOT EXISTS public.provider_connectors (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    enrollment_id VARCHAR(36) NOT NULL,
    provider_key VARCHAR(64) NOT NULL,
    public_key TEXT NOT NULL,
    public_key_fingerprint VARCHAR(64) NOT NULL,
    software_name VARCHAR(96) NOT NULL,
    software_version VARCHAR(64) NOT NULL,
    device_label VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    paired_at TIMESTAMPTZ NULL,
    last_seen_at TIMESTAMPTZ NULL,
    revoked_at TIMESTAMPTZ NULL,
    revocation_reason VARCHAR(96) NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_connectors_workspace_key_fingerprint
        UNIQUE (workspace_id, public_key_fingerprint),
    CONSTRAINT ck_provider_connectors_workspace_positive CHECK (workspace_id > 0),
    CONSTRAINT ck_provider_connectors_fingerprint CHECK (public_key_fingerprint ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_provider_connectors_status
        CHECK (status IN (
            'pending', 'pairing', 'paired', 'connecting', 'connected',
            'degraded', 'reauth_required', 'disconnected', 'revoked', 'failed'
        ))
);

-- Connector lifecycle extension. The table may already exist on the
-- sanitized staging branch from the original six-table foundation, so evolve
-- it additively instead of relying on CREATE TABLE IF NOT EXISTS.
ALTER TABLE public.provider_connectors
    ADD COLUMN IF NOT EXISTS pairing_challenge_hash VARCHAR(64) NULL,
    ADD COLUMN IF NOT EXISTS pairing_expires_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS credential_token_hash VARCHAR(64) NULL,
    ADD COLUMN IF NOT EXISTS credential_issued_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS credential_expires_at TIMESTAMPTZ NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_provider_connectors_credential_token_hash
    ON public.provider_connectors (credential_token_hash)
    WHERE credential_token_hash IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_provider_connectors_pairing_expiry
    ON public.provider_connectors (workspace_id, status, pairing_expires_at);

CREATE INDEX IF NOT EXISTS ix_provider_connectors_credential_expiry
    ON public.provider_connectors (workspace_id, status, credential_expires_at);

CREATE TABLE IF NOT EXISTS public.provider_account_discovery_snapshots (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    enrollment_id VARCHAR(36) NOT NULL,
    connector_id VARCHAR(36) NULL,
    authorization_id VARCHAR(36) NULL,
    provider_key VARCHAR(64) NOT NULL,
    revision VARCHAR(64) NOT NULL,
    snapshot_sha256 VARCHAR(64) NOT NULL,
    accounts_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    observed_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_account_snapshots_workspace_enrollment_revision
        UNIQUE (workspace_id, enrollment_id, revision),
    CONSTRAINT ck_provider_account_snapshots_workspace_positive CHECK (workspace_id > 0),
    CONSTRAINT ck_provider_account_snapshots_revision CHECK (revision ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_provider_account_snapshots_hash CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_provider_account_snapshots_accounts_array CHECK (jsonb_typeof(accounts_json) = 'array'),
    CONSTRAINT ck_provider_account_snapshots_expiry CHECK (expires_at > observed_at)
);

CREATE TABLE IF NOT EXISTS public.provider_connection_account_bindings (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    provider_connection_id VARCHAR(128) NOT NULL,
    enrollment_id VARCHAR(36) NOT NULL,
    authorization_id VARCHAR(36) NULL,
    connector_id VARCHAR(36) NULL,
    snapshot_id VARCHAR(36) NOT NULL,
    account_ref VARCHAR(96) NOT NULL,
    account_identity_ciphertext TEXT NULL,
    account_projection_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    approved_by_user_id INTEGER NOT NULL,
    approved_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_connection_account_bindings_connection
        UNIQUE (provider_connection_id),
    CONSTRAINT uq_provider_connection_account_bindings_workspace_enrollment
        UNIQUE (workspace_id, enrollment_id),
    CONSTRAINT ck_provider_connection_bindings_workspace_positive CHECK (workspace_id > 0),
    CONSTRAINT ck_provider_connection_bindings_actor_positive CHECK (approved_by_user_id > 0),
    CONSTRAINT ck_provider_connection_bindings_projection_object
        CHECK (jsonb_typeof(account_projection_json) = 'object')
);

CREATE TABLE IF NOT EXISTS public.provider_connector_commands (
    id VARCHAR(36) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    connector_id VARCHAR(36) NOT NULL,
    provider_key VARCHAR(64) NOT NULL,
    account_ref VARCHAR(96) NULL,
    command_type VARCHAR(48) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    response_json JSONB NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    expires_at TIMESTAMPTZ NOT NULL,
    claimed_at TIMESTAMPTZ NULL,
    completed_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_provider_connector_commands_connector_idempotency
        UNIQUE (connector_id, idempotency_key),
    CONSTRAINT ck_provider_connector_commands_workspace_positive CHECK (workspace_id > 0),
    CONSTRAINT ck_provider_connector_commands_type
        CHECK (command_type IN (
            'discover_accounts', 'verify_connection',
            'synchronize_history', 'synchronize_incremental',
            'heartbeat', 'revoke_connector'
        )),
    CONSTRAINT ck_provider_connector_commands_status
        CHECK (status IN ('queued', 'claimed', 'completed', 'failed', 'expired', 'cancelled')),
    CONSTRAINT ck_provider_connector_commands_payload_object
        CHECK (jsonb_typeof(payload_json) = 'object'),
    CONSTRAINT ck_provider_connector_commands_response_object
        CHECK (response_json IS NULL OR jsonb_typeof(response_json) = 'object')
);

CREATE INDEX IF NOT EXISTS ix_provider_enrollments_workspace_status_expiry
    ON public.provider_enrollments(workspace_id, status, expires_at);
CREATE INDEX IF NOT EXISTS ix_provider_enrollments_workspace_created
    ON public.provider_enrollments(workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_provider_authorizations_workspace_provider_status
    ON public.provider_authorizations(workspace_id, provider_key, status);
CREATE INDEX IF NOT EXISTS ix_provider_authorizations_state_hash
    ON public.provider_authorizations(state_hash) WHERE state_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_provider_connectors_workspace_provider_status
    ON public.provider_connectors(workspace_id, provider_key, status);
CREATE INDEX IF NOT EXISTS ix_provider_account_snapshots_workspace_enrollment_observed
    ON public.provider_account_discovery_snapshots(workspace_id, enrollment_id, observed_at DESC);
CREATE INDEX IF NOT EXISTS ix_provider_connection_account_bindings_workspace_account_ref
    ON public.provider_connection_account_bindings(workspace_id, account_ref);
CREATE INDEX IF NOT EXISTS ix_provider_connector_commands_workspace_status_expiry
    ON public.provider_connector_commands(workspace_id, status, expires_at);
CREATE INDEX IF NOT EXISTS ix_provider_connector_commands_connector_status_created
    ON public.provider_connector_commands(connector_id, status, created_at);

-- Connector authentication verifiers. These are the only functions
-- allowed to disclose the workspace/connector identity before connector RLS
-- context is established. They return public identity fields only.
CREATE OR REPLACE FUNCTION public.ttl_provider_connector_pairing_lookup_v1(
    p_connector_id VARCHAR(36),
    p_challenge_hash VARCHAR(64)
) RETURNS TABLE (
    workspace_id INTEGER,
    connector_id VARCHAR(36),
    enrollment_id VARCHAR(36),
    public_key TEXT,
    public_key_fingerprint VARCHAR(64),
    pairing_expires_at TIMESTAMPTZ
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Provider connector pairing verifier requires ttl_app_runtime';
    END IF;
    RETURN QUERY
    SELECT c.workspace_id, c.id, c.enrollment_id, c.public_key,
           c.public_key_fingerprint, c.pairing_expires_at
      FROM public.provider_connectors AS c
     WHERE c.id = p_connector_id
       AND c.pairing_challenge_hash = p_challenge_hash
       AND c.status = 'pending'
       AND c.revoked_at IS NULL
       AND c.pairing_expires_at IS NOT NULL
       AND c.pairing_expires_at > clock_timestamp()
     LIMIT 1;
END;
$function$;

CREATE OR REPLACE FUNCTION public.ttl_provider_connector_authenticate_v1(
    p_connector_id VARCHAR(36),
    p_credential_token_hash VARCHAR(64)
) RETURNS TABLE (
    workspace_id INTEGER,
    connector_id VARCHAR(36)
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
BEGIN
    IF session_user <> 'ttl_app_runtime' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Provider connector credential verifier requires ttl_app_runtime';
    END IF;
    RETURN QUERY
    SELECT c.workspace_id, c.id
      FROM public.provider_connectors AS c
     WHERE c.id = p_connector_id
       AND c.credential_token_hash = p_credential_token_hash
       AND c.revoked_at IS NULL
       AND c.status IN ('paired', 'connected', 'degraded', 'disconnected', 'reauth_required')
     LIMIT 1;
END;
$function$;

REVOKE ALL ON FUNCTION public.ttl_provider_connector_pairing_lookup_v1(VARCHAR, VARCHAR) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.ttl_provider_connector_authenticate_v1(VARCHAR, VARCHAR) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.ttl_provider_connector_pairing_lookup_v1(VARCHAR, VARCHAR) TO ttl_app_runtime;
GRANT EXECUTE ON FUNCTION public.ttl_provider_connector_authenticate_v1(VARCHAR, VARCHAR) TO ttl_app_runtime;

-- Tenant isolation: every read/write policy uses the transaction-local
-- ttl.workspace_id set by the existing workspace RLS context hook.
ALTER TABLE public.provider_enrollments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_enrollments FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS provider_enrollments_workspace_select ON public.provider_enrollments;
CREATE POLICY provider_enrollments_workspace_select
    ON public.provider_enrollments FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR id = (
                SELECT c.enrollment_id
                  FROM public.provider_connectors AS c
                 WHERE c.id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
                   AND c.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                 LIMIT 1
            )
        ));
DROP POLICY IF EXISTS provider_enrollments_workspace_insert ON public.provider_enrollments;
CREATE POLICY provider_enrollments_workspace_insert
    ON public.provider_enrollments FOR INSERT TO ttl_app_runtime
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
DROP POLICY IF EXISTS provider_enrollments_workspace_update ON public.provider_enrollments;
CREATE POLICY provider_enrollments_workspace_update
    ON public.provider_enrollments FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR id = (
                SELECT c.enrollment_id
                  FROM public.provider_connectors AS c
                 WHERE c.id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
                   AND c.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                 LIMIT 1
            )
        ))
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR id = (
                SELECT c.enrollment_id
                  FROM public.provider_connectors AS c
                 WHERE c.id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
                   AND c.workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
                 LIMIT 1
            )
        ));
REVOKE ALL ON TABLE public.provider_enrollments FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE public.provider_enrollments TO ttl_app_runtime;

ALTER TABLE public.provider_authorizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_authorizations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS provider_authorizations_workspace_select ON public.provider_authorizations;
CREATE POLICY provider_authorizations_workspace_select
    ON public.provider_authorizations FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
DROP POLICY IF EXISTS provider_authorizations_workspace_insert ON public.provider_authorizations;
CREATE POLICY provider_authorizations_workspace_insert
    ON public.provider_authorizations FOR INSERT TO ttl_app_runtime
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
DROP POLICY IF EXISTS provider_authorizations_workspace_update ON public.provider_authorizations;
CREATE POLICY provider_authorizations_workspace_update
    ON public.provider_authorizations FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL)
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
REVOKE ALL ON TABLE public.provider_authorizations FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE public.provider_authorizations TO ttl_app_runtime;

ALTER TABLE public.provider_connectors ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_connectors FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS provider_connectors_workspace_select ON public.provider_connectors;
CREATE POLICY provider_connectors_workspace_select
    ON public.provider_connectors FOR SELECT TO ttl_app_runtime
    USING (
        (
            workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
            AND (
                (
                    NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                    AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
                )
                OR id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
            )
        )
        OR (
            NULLIF(current_setting('ttl.provider_connector_pairing_challenge_hash', true), '') IS NOT NULL
            AND pairing_challenge_hash = NULLIF(current_setting('ttl.provider_connector_pairing_challenge_hash', true), '')
            AND status = 'pending'
            AND pairing_expires_at > now()
        )
        OR (
            NULLIF(current_setting('ttl.provider_connector_credential_token_hash', true), '') IS NOT NULL
            AND credential_token_hash = NULLIF(current_setting('ttl.provider_connector_credential_token_hash', true), '')
            AND revoked_at IS NULL
            AND status IN ('paired', 'connected', 'degraded', 'disconnected')
            AND credential_expires_at > now()
        )
    );
DROP POLICY IF EXISTS provider_connectors_workspace_insert ON public.provider_connectors;
CREATE POLICY provider_connectors_workspace_insert
    ON public.provider_connectors FOR INSERT TO ttl_app_runtime
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
DROP POLICY IF EXISTS provider_connectors_workspace_update ON public.provider_connectors;
CREATE POLICY provider_connectors_workspace_update
    ON public.provider_connectors FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        ))
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        ));
REVOKE ALL ON TABLE public.provider_connectors FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE public.provider_connectors TO ttl_app_runtime;

ALTER TABLE public.provider_account_discovery_snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_account_discovery_snapshots FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS provider_account_snapshots_workspace_select ON public.provider_account_discovery_snapshots;
CREATE POLICY provider_account_snapshots_workspace_select
    ON public.provider_account_discovery_snapshots FOR SELECT TO ttl_app_runtime
    USING (
        workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR connector_id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        )
    );
DROP POLICY IF EXISTS provider_account_snapshots_workspace_insert ON public.provider_account_discovery_snapshots;
CREATE POLICY provider_account_snapshots_workspace_insert
    ON public.provider_account_discovery_snapshots FOR INSERT TO ttl_app_runtime
    WITH CHECK (
        workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR connector_id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        )
    );
REVOKE ALL ON TABLE public.provider_account_discovery_snapshots FROM PUBLIC;
GRANT SELECT, INSERT ON TABLE public.provider_account_discovery_snapshots TO ttl_app_runtime;

ALTER TABLE public.provider_connection_account_bindings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_connection_account_bindings FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS provider_connection_account_bindings_workspace_select ON public.provider_connection_account_bindings;
CREATE POLICY provider_connection_account_bindings_workspace_select
    ON public.provider_connection_account_bindings FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
DROP POLICY IF EXISTS provider_connection_account_bindings_workspace_insert ON public.provider_connection_account_bindings;
CREATE POLICY provider_connection_account_bindings_workspace_insert
    ON public.provider_connection_account_bindings FOR INSERT TO ttl_app_runtime
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
REVOKE ALL ON TABLE public.provider_connection_account_bindings FROM PUBLIC;
GRANT SELECT, INSERT ON TABLE public.provider_connection_account_bindings TO ttl_app_runtime;

ALTER TABLE public.provider_connector_commands ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.provider_connector_commands FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS provider_connector_commands_workspace_select ON public.provider_connector_commands;
CREATE POLICY provider_connector_commands_workspace_select
    ON public.provider_connector_commands FOR SELECT TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR connector_id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        ));
DROP POLICY IF EXISTS provider_connector_commands_workspace_insert ON public.provider_connector_commands;
CREATE POLICY provider_connector_commands_workspace_insert
    ON public.provider_connector_commands FOR INSERT TO ttl_app_runtime
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL);
DROP POLICY IF EXISTS provider_connector_commands_workspace_update ON public.provider_connector_commands;
CREATE POLICY provider_connector_commands_workspace_update
    ON public.provider_connector_commands FOR UPDATE TO ttl_app_runtime
    USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR connector_id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        ))
    WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer
        AND (
            (
                NULLIF(current_setting('ttl.user_id', true), '') IS NOT NULL
                AND NULLIF(current_setting('ttl.provider_connector_id', true), '') IS NULL
            )
            OR connector_id = NULLIF(current_setting('ttl.provider_connector_id', true), '')
        ));
REVOKE ALL ON TABLE public.provider_connector_commands FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON TABLE public.provider_connector_commands TO ttl_app_runtime;

COMMENT ON TABLE public.provider_enrollments IS
    'Temporary workspace-scoped provider enrollment; canonical ProviderConnection is created only after authorization and account selection.';
COMMENT ON TABLE public.provider_authorizations IS
    'Workspace-scoped provider authorization metadata with credentials held only as authenticated ciphertext.';
COMMENT ON TABLE public.provider_connectors IS
    'Workspace-scoped connector public identity; customer private keys never leave customer devices.';
COMMENT ON TABLE public.provider_account_discovery_snapshots IS
    'Short-lived immutable account discovery snapshots; browser-visible account identities are opaque references only.';
COMMENT ON TABLE public.provider_connection_account_bindings IS
    'Immutable explicit account approval binding to a canonical ProviderConnection.';
COMMENT ON TABLE public.provider_connector_commands IS
    'Idempotent, expiring allowlisted connector commands; arbitrary commands are not supported.';

COMMIT;
