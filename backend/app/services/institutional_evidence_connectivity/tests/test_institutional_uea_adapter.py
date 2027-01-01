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


def test_raw_evidence_lineage_and_identity_bind_exact_source_evidence_profile_revision():
    adapter = InstitutionalRawEvidenceAdapter()
    kwargs = dict(
        records=({
            "record_type": "PORTFOLIO_VALUATION",
            "source_record_id": "valuation-record-001",
            "observed_at": NOW - timedelta(hours=1),
            "effective_at": NOW - timedelta(hours=1),
            "scope": {"portfolio_id": "PORT-1", "currency": "USD"},
            "fields": {"valuation": 1500000.0},
            "raw_payload": {"valuation_id": "valuation-record-001", "valuation": 1500000.0},
        },),
        workspace_id=7,
        institutional_profile_id="institution-7",
        source_node_id="iec-source-node-7",
        psc_id="psc-risk-7",
        connection_id="iec-inst-api:connection-a",
        source_system_id="FUND_ACCOUNTING",
        source_schema_version="valuation-schema-v3",
        acquired_at=NOW,
        source_profile_id="psc-profile-valuation-v3",
    )
    revision_three = adapter.adapt_records(
        source_evidence_profile_version=3,
        **kwargs,
    )[0]
    revision_four = adapter.adapt_records(
        source_evidence_profile_version=4,
        **kwargs,
    )[0]

    assert revision_three.evidence_hash != revision_four.evidence_hash
    for evidence, expected_version in ((revision_three, 3), (revision_four, 4)):
        assert evidence.custom_fields["source_profile_id"] == "psc-profile-valuation-v3"
        assert evidence.custom_fields["source_evidence_profile_version"] == expected_version
        assert evidence.custom_fields["institutional_source_schema_version"] == "valuation-schema-v3"
        assert evidence.custom_fields["provider_source_context_id"] == "psc-risk-7"


def test_registry_registration_metadata_preserves_trusted_source_environment():
    from app.services.universal_evidence_adapter.synchronization.evidence_registry import EvidenceRegistry

    adapter = InstitutionalRawEvidenceAdapter()
    evidence = adapter.adapt_records(
        records=({
            "record_type": "RISK_SNAPSHOT",
            "source_record_id": "risk-snapshot-environment-123",
            "observed_at": NOW - timedelta(hours=1),
            "effective_at": NOW - timedelta(hours=1),
            "scope": {"entity_id": "FUND-1"},
            "fields": {"gross_exposure": 250000.0},
            "raw_payload": {"risk_snapshot_id": "risk-snapshot-environment-123"},
        },),
        workspace_id=7,
        institutional_profile_id="institution-7",
        source_node_id="iec-source-node-7",
        psc_id="psc-risk-7",
        connection_id="iec-inst-api:connection-prod",
        source_system_id="RISK_ENGINE_PROD",
        source_schema_version="risk-v1",
        acquired_at=NOW,
        source_environment="PRODUCTION",
        source_environment_label="Production EU",
    )[0]

    registry_metadata = EvidenceRegistry._build_registration_metadata(evidence)

    assert registry_metadata["institutional_source_environment"] == "PRODUCTION"
    assert registry_metadata["institutional_source_environment_label"] == "Production EU"
    assert registry_metadata["institutional_source_environment_classification_version"] == "1.0"
    assert registry_metadata["environment"] == "institutional"  # generic account-state compatibility field, not source provenance

    from app.services.source_native_contract_v2 import MappingRule, resolve_mapping

    approved_rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="risk-v1",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="RISK_SNAPSHOT",
        target_semantic_type="RISK_SNAPSHOT",
        mapping_version="environment-provenance-regression-1",
        approved=True,
        source_system_id="RISK_ENGINE_PROD",
        allowed_environments=("PRODUCTION",),
        claim_types=("RISK",),
        evidence_role="SUPPORTING",
    )
    mapping = resolve_mapping(
        {"evidence_type": "INSTITUTIONAL_SOURCE_RECORD", "metadata": registry_metadata},
        (approved_rule,),
        object_kind="INSTITUTIONAL_SOURCE_RECORD",
    )
    assert mapping["mapping_status"] == "APPROVED"
    assert mapping["mapping_reason"] == "EXACT_APPROVED_SOURCE_SCHEMA_NATIVE_KEY_MATCH"
