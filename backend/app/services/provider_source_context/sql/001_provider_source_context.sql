-- TTL V2 Provider Source Context (PSC)
-- PostgreSQL / Neon
-- Direct execution script; no Alembic dependency.
-- Run after the existing provider_connections/provider_connection table exists.

BEGIN;

CREATE TABLE IF NOT EXISTS provider_source_contexts (
    psc_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    source_key TEXT NOT NULL,
    provider_id VARCHAR(128) NOT NULL,
    provider_name VARCHAR(255) NOT NULL,
    vendor VARCHAR(255) NOT NULL,
    system_name VARCHAR(255) NOT NULL,
    environment VARCHAR(64) NOT NULL,
    source_type VARCHAR(64) NOT NULL DEFAULT 'PROVIDER_BACKED',
    external_source_reference VARCHAR(512),
    provider_version VARCHAR(255),
    schema_identity VARCHAR(255),
    source_role VARCHAR(64) NOT NULL,
    state VARCHAR(64) NOT NULL DEFAULT 'DRAFT',
    current_version INTEGER NOT NULL DEFAULT 1,
    scope_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    representation_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    authority_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    provenance_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    health_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    revoked_at TIMESTAMPTZ,
    archived_at TIMESTAMPTZ,
    CONSTRAINT uq_psc_workspace_source_key UNIQUE (workspace_id, source_key),
    CONSTRAINT ck_psc_state CHECK (state IN (
        'DRAFT','DISCOVERING','ESTABLISHING','ESTABLISHED','ACTIVE',
        'REFRESHING','DEGRADED','SUSPENDED','REVOKED','ARCHIVED'
    ))
);

CREATE INDEX IF NOT EXISTS ix_psc_workspace_state
    ON provider_source_contexts (workspace_id, state);
CREATE INDEX IF NOT EXISTS ix_psc_workspace_provider
    ON provider_source_contexts (workspace_id, provider_id);
CREATE INDEX IF NOT EXISTS ix_psc_workspace_role
    ON provider_source_contexts (workspace_id, source_role);

CREATE TABLE IF NOT EXISTS provider_source_context_versions (
    id BIGSERIAL PRIMARY KEY,
    psc_id TEXT NOT NULL REFERENCES provider_source_contexts(psc_id) ON DELETE CASCADE,
    workspace_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL,
    snapshot_hash CHAR(64) NOT NULL,
    snapshot_json JSONB NOT NULL,
    change_type VARCHAR(64) NOT NULL,
    change_reason TEXT,
    effective_at TIMESTAMPTZ NOT NULL,
    actor_type VARCHAR(64) NOT NULL,
    actor_id VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_psc_version_number UNIQUE (psc_id, version_number)
);

CREATE INDEX IF NOT EXISTS ix_psc_version_workspace_created
    ON provider_source_context_versions (workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_psc_version_psc_effective
    ON provider_source_context_versions (psc_id, effective_at DESC);

CREATE TABLE IF NOT EXISTS provider_source_context_events (
    id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    workspace_id INTEGER NOT NULL,
    psc_id TEXT NOT NULL REFERENCES provider_source_contexts(psc_id) ON DELETE CASCADE,
    event_type VARCHAR(128) NOT NULL,
    old_state VARCHAR(64),
    new_state VARCHAR(64),
    before_hash CHAR(64),
    after_hash CHAR(64),
    actor_type VARCHAR(64) NOT NULL,
    actor_id VARCHAR(255),
    reason TEXT,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_psc_event_workspace_occurred
    ON provider_source_context_events (workspace_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_psc_event_psc_occurred
    ON provider_source_context_events (psc_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS provider_source_connection_bindings (
    binding_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    psc_id TEXT NOT NULL REFERENCES provider_source_contexts(psc_id) ON DELETE CASCADE,
    provider_connection_id TEXT NOT NULL,
    binding_role VARCHAR(32) NOT NULL DEFAULT 'PRIMARY',
    state VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
    credential_reference VARCHAR(512),
    effective_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    effective_to TIMESTAMPTZ,
    authorization_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    notes TEXT,
    CONSTRAINT uq_psc_connection_binding UNIQUE (psc_id, provider_connection_id),
    CONSTRAINT ck_psc_binding_role CHECK (binding_role IN ('PRIMARY','SECONDARY','HISTORICAL')),
    CONSTRAINT ck_psc_binding_state CHECK (state IN ('ACTIVE','INACTIVE','REVOKED','EXPIRED'))
);

CREATE INDEX IF NOT EXISTS ix_psc_binding_workspace_state
    ON provider_source_connection_bindings (workspace_id, state);
CREATE INDEX IF NOT EXISTS ix_psc_binding_connection
    ON provider_source_connection_bindings (workspace_id, provider_connection_id);

CREATE TABLE IF NOT EXISTS provider_source_capabilities (
    capability_id BIGSERIAL PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    psc_id TEXT NOT NULL REFERENCES provider_source_contexts(psc_id) ON DELETE CASCADE,
    capability_key VARCHAR(255) NOT NULL,
    evidence_domain VARCHAR(128) NOT NULL,
    record_types_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    acquisition_engines_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    supported_operations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    historical_coverage_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    state VARCHAR(64) NOT NULL,
    discovered_at TIMESTAMPTZ,
    effective_from TIMESTAMPTZ,
    effective_to TIMESTAMPTZ,
    evidence_basis TEXT,
    notes TEXT,
    CONSTRAINT uq_psc_capability_key UNIQUE (psc_id, capability_key),
    CONSTRAINT ck_psc_capability_state CHECK (state IN (
        'AVAILABLE','NOT_PROVIDED','NOT_SUPPORTED','NOT_REQUESTED',
        'NOT_HISTORICALLY_AVAILABLE','NOT_OBSERVED','EXTRACTION_FAILED',
        'REDACTED_RESTRICTED','NOT_APPLICABLE'
    ))
);

CREATE INDEX IF NOT EXISTS ix_psc_cap_workspace_domain
    ON provider_source_capabilities (workspace_id, evidence_domain);
CREATE INDEX IF NOT EXISTS ix_psc_cap_workspace_state
    ON provider_source_capabilities (workspace_id, state);

CREATE TABLE IF NOT EXISTS provider_evidence_profiles (
    profile_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    psc_id TEXT NOT NULL REFERENCES provider_source_contexts(psc_id) ON DELETE CASCADE,
    report_family VARCHAR(128) NOT NULL,
    version INTEGER NOT NULL,
    source_format VARCHAR(64),
    expected_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    native_identifiers_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    schema_identity VARCHAR(255),
    fingerprints_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    coverage_rules_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    acquisition_methods_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    effective_from TIMESTAMPTZ,
    effective_to TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_psc_profile_family_version UNIQUE (psc_id, report_family, version)
);

CREATE INDEX IF NOT EXISTS ix_psc_profile_workspace_family
    ON provider_evidence_profiles (workspace_id, report_family, active);

COMMIT;
