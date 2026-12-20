-- TTL V2 Institutional Source Topology
-- Workspace Account Registry
--
-- This table is canonical for account identity/scope.
-- It is not an evidence store. Provider credentials remain in Provider
-- Connections. PSC remains the durable source context. Evidence Registry is
-- used only as a discovery/backfill source during reconciliation.

BEGIN;

CREATE TABLE IF NOT EXISTS workspace_accounts (
    workspace_account_id VARCHAR(255) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    account_key VARCHAR(1024) NOT NULL,
    provider_id VARCHAR(128) NOT NULL,
    provider_name VARCHAR(255) NOT NULL,
    platform VARCHAR(255),
    environment VARCHAR(64) NOT NULL,
    provider_account_id VARCHAR(512) NOT NULL,
    account_name VARCHAR(255),
    account_type VARCHAR(128),
    currency VARCHAR(32),
    identity_state VARCHAR(32) NOT NULL DEFAULT 'UNKNOWN',
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_workspace_account_key UNIQUE (workspace_id, account_key),
    CONSTRAINT uq_workspace_account_workspace_id UNIQUE (workspace_id, workspace_account_id),
    CONSTRAINT ck_workspace_account_identity_state CHECK (
        identity_state IN ('DISCOVERED','VERIFIED','STALE','REVOKED','UNKNOWN')
    )
);

CREATE INDEX IF NOT EXISTS ix_workspace_accounts_workspace
    ON workspace_accounts (workspace_id);

CREATE INDEX IF NOT EXISTS ix_workspace_accounts_provider
    ON workspace_accounts (workspace_id, provider_id);

CREATE INDEX IF NOT EXISTS ix_workspace_accounts_native_id
    ON workspace_accounts (workspace_id, provider_account_id);

CREATE INDEX IF NOT EXISTS ix_workspace_accounts_state
    ON workspace_accounts (workspace_id, identity_state);

CREATE TABLE IF NOT EXISTS workspace_account_source_bindings (
    binding_id VARCHAR(255) PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    workspace_account_id VARCHAR(255) NOT NULL,
    source_type VARCHAR(64) NOT NULL,
    source_id VARCHAR(512) NOT NULL,
    provider_connection_id VARCHAR(255),
    psc_id VARCHAR(255),
    state VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    first_observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_observed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_workspace_account_source UNIQUE (
        workspace_account_id,
        source_type,
        source_id
    ),
    CONSTRAINT ck_workspace_account_binding_state CHECK (
        state IN ('ACTIVE','INACTIVE','REVOKED','EXPIRED')
    )
);

CREATE INDEX IF NOT EXISTS ix_workspace_account_binding_workspace
    ON workspace_account_source_bindings (workspace_id, state);

CREATE INDEX IF NOT EXISTS ix_workspace_account_binding_account
    ON workspace_account_source_bindings (workspace_account_id, last_observed_at DESC);

CREATE INDEX IF NOT EXISTS ix_workspace_account_binding_connection
    ON workspace_account_source_bindings (workspace_id, provider_connection_id);

CREATE INDEX IF NOT EXISTS ix_workspace_account_binding_psc
    ON workspace_account_source_bindings (workspace_id, psc_id);

-- Account identity and source-binding reads/writes are isolated by the
-- verified workspace scope inherited by Institutional Source Topology sessions.
ALTER TABLE workspace_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_accounts FORCE ROW LEVEL SECURITY;
ALTER TABLE workspace_account_source_bindings ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspace_account_source_bindings FORCE ROW LEVEL SECURITY;

CREATE POLICY workspace_accounts_workspace_scope_v2
ON workspace_accounts FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

CREATE POLICY workspace_account_bindings_workspace_scope_v2
ON workspace_account_source_bindings FOR ALL TO ttl_app_runtime
USING (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer)
WITH CHECK (workspace_id = NULLIF(current_setting('ttl.workspace_id', true), '')::integer);

GRANT SELECT ON workspace_accounts, workspace_account_source_bindings TO ttl_app_runtime;

COMMIT;
