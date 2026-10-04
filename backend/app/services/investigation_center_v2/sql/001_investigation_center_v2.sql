BEGIN;

CREATE TABLE IF NOT EXISTS ttl_investigation_cases_v2 (
    investigation_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    claim_id INTEGER,
    version_number INTEGER,
    calculation_run_id TEXT,
    case_type VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    materiality VARCHAR(32) NOT NULL,
    trigger_source VARCHAR(64) NOT NULL,
    trigger_key CHAR(64) NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor_id VARCHAR(128),
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_iis_trigger_key UNIQUE (workspace_id, trigger_key),
    CONSTRAINT ck_iis_case_status CHECK (status IN ('OPEN','TRIAGE','IN_REVIEW','REMEDIATION','RESOLVED','CLOSED','REOPENED')),
    CONSTRAINT ck_iis_materiality CHECK (materiality IN ('MATERIAL','UNKNOWN','NON_MATERIAL'))
);
CREATE INDEX IF NOT EXISTS ix_iis_workspace_status_detected ON ttl_investigation_cases_v2(workspace_id,status,detected_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_claim ON ttl_investigation_cases_v2(workspace_id,claim_id,version_number);

CREATE TABLE IF NOT EXISTS ttl_investigation_findings_v2 (
    finding_id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES ttl_investigation_cases_v2(investigation_id) ON DELETE CASCADE,
    finding_type VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    materiality VARCHAR(32) NOT NULL,
    statement TEXT NOT NULL,
    evidence_refs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    root_cause TEXT,
    decision_impact TEXT,
    detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT ck_iis_finding_status CHECK (status IN ('OPEN','VALIDATED','DISPUTED','RESOLVED','REJECTED')),
    CONSTRAINT ck_iis_finding_materiality CHECK (materiality IN ('MATERIAL','UNKNOWN','NON_MATERIAL'))
);
CREATE INDEX IF NOT EXISTS ix_iis_findings_case ON ttl_investigation_findings_v2(investigation_id,detected_at);

CREATE TABLE IF NOT EXISTS ttl_investigation_remediations_v2 (
    remediation_id TEXT PRIMARY KEY,
    investigation_id TEXT NOT NULL REFERENCES ttl_investigation_cases_v2(investigation_id) ON DELETE CASCADE,
    action_type VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    action TEXT NOT NULL,
    owner VARCHAR(255),
    due_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT ck_iis_remediation_status CHECK (status IN ('OPEN','IN_PROGRESS','COMPLETED','CANCELLED'))
);

CREATE TABLE IF NOT EXISTS ttl_investigation_events_v2 (
    event_id TEXT PRIMARY KEY,
    workspace_id INTEGER NOT NULL,
    investigation_id TEXT NOT NULL REFERENCES ttl_investigation_cases_v2(investigation_id) ON DELETE CASCADE,
    event_type VARCHAR(64) NOT NULL,
    actor_id VARCHAR(128),
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_iis_events_workspace_time ON ttl_investigation_events_v2(workspace_id,occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_iis_events_case_time ON ttl_investigation_events_v2(investigation_id,occurred_at DESC);

COMMIT;
