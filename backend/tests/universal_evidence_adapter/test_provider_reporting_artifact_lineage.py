from __future__ import annotations

from uuid import uuid4

import pytest

from app.services.universal_evidence_adapter.domain.transport.artifact_lineage import (
    PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION,
    validate_provider_reporting_artifact_lineage,
)


def _lineage(workspace_id=17):
    return {
        "contract_version": PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION,
        "workspace_id": workspace_id,
        "reporting_connection_id": "reporting-connection-1",
        "provider_connection_id": "provider-connection-1",
        "provider_id": "sample_broker",
        "report_id": "account_statement",
        "provider_source_context_id": "psc-123",
        "source_artifact_id": str(uuid4()),
        "source_artifact_sha256": "a" * 64,
        "artifact_integrity_artifact_id": str(uuid4()),
        "artifact_integrity_artifact_version": 1,
        "artifact_integrity_manifest_sha256": "b" * 64,
        "artifact_integrity_registration_key": str(uuid4()),
        "artifact_integrity_classification": "CONFIDENTIAL",
    }


def test_provider_reporting_lineage_is_bounded_and_normalized():
    raw = _lineage()
    raw["untrusted_extra"] = "must not be projected"
    result = validate_provider_reporting_artifact_lineage(raw, workspace_id=17)
    assert result["workspace_id"] == 17
    assert result["artifact_integrity_classification"] == "CONFIDENTIAL"
    assert "untrusted_extra" not in result
    assert result["source_artifact_sha256"] == "a" * 64


def test_provider_reporting_lineage_rejects_cross_workspace_replay():
    with pytest.raises(ValueError, match="workspace"):
        validate_provider_reporting_artifact_lineage(_lineage(18), workspace_id=17)


def test_provider_reporting_lineage_rejects_invalid_hash_and_uuid():
    invalid_hash = _lineage()
    invalid_hash["source_artifact_sha256"] = "not-a-hash"
    with pytest.raises(ValueError, match="SHA-256"):
        validate_provider_reporting_artifact_lineage(invalid_hash, workspace_id=17)

    invalid_uuid = _lineage()
    invalid_uuid["artifact_integrity_artifact_id"] = "not-a-uuid"
    with pytest.raises(ValueError, match="UUID"):
        validate_provider_reporting_artifact_lineage(invalid_uuid, workspace_id=17)
