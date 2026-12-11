from __future__ import annotations

from datetime import timedelta

from institutional_evidence_connectivity.integrations.institutional_uea_adapter import InstitutionalRawEvidenceAdapter
from institutional_evidence_connectivity.tests.helpers import NOW


def test_raw_institutional_observation_identity_does_not_change_when_connection_rotates():
    adapter = InstitutionalRawEvidenceAdapter()
    kwargs = dict(
        records=({
            "record_type": "RISK_SNAPSHOT",
            "source_record_id": "risk-snapshot-123",
            "observed_at": NOW - timedelta(hours=1),
            "effective_at": NOW - timedelta(hours=1),
            "scope": {"entity_id": "FUND-1", "portfolio_id": "PORT-1"},
            "fields": {"gross_exposure": 250000.0},
            "raw_payload": {"risk_snapshot_id": "risk-snapshot-123", "gross_exposure": 250000.0},
        },),
        workspace_id=7,
        institutional_profile_id="institution-7",
        source_node_id="iec-source-node-7",
        psc_id="psc-risk-7",
        source_system_id="RISK_ENGINE_PROD",
        source_schema_version="risk-v1",
        acquired_at=NOW,
    )
    first = adapter.adapt_records(connection_id="iec-inst-api:connection-a", **kwargs)[0]
    second = adapter.adapt_records(connection_id="iec-inst-api:connection-b", **kwargs)[0]

    assert first.evidence_hash == second.evidence_hash
    assert first.custom_fields["institutional_source_connection_id"] != second.custom_fields["institutional_source_connection_id"]
    assert first.custom_fields["source_native_payload_hash"] == second.custom_fields["source_native_payload_hash"]
    assert first.custom_fields["institutional_source_record_id"] == "risk-snapshot-123"
