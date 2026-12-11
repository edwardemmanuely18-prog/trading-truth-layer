from __future__ import annotations

from app.services.source_native_contract_v2.contract import (
    MappingRule,
    describe_source_metric,
    describe_source_native_record,
)


def _registry_projection(*, object_kind: str, native_key: str) -> dict:
    evidence_id = f"registry:{object_kind.lower()}:001"
    metadata = {
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_system_id": "meridian-crown-identity-api",
        "source_schema_version": "mcc-identity-v1",
        "institutional_source_environment": "TEST",
        "observed_at": "2026-10-15T12:00:00Z",
        "effective_at": "2026-10-15T12:00:00Z",
    }
    if object_kind == "INSTITUTIONAL_SOURCE_RECORD":
        metadata.update({
            "institutional_source_record_type": native_key,
            "institutional_source_connection_id": "identity-connection-1",
            "institutional_source_fields": {"legal_entity_name": "Example Fund"},
            "institutional_source_scope": {"entity_id": "example-entity"},
        })
    else:
        metadata.update({
            "source_metric_key": native_key,
            "source_metric_value": 12,
            "source_metric_unit": "count",
            "source_metric_quantity_dimension": "COUNT",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-31",
            "source_metric_reported_at": "2026-10-24T00:00:00Z",
            "period_semantics": "PERIOD_TOTAL",
            "institutional_source_scope": {"entity_id": "example-entity"},
        })
    return {
        "canonical_evidence_id": evidence_id,
        "workspace_id": 1,
        "registered_at": "2026-10-24T04:00:00Z",
        "lifecycle": "ACTIVE",
        "evidence_type": object_kind,
        "metadata": {},  # serializer has popped __ttl_canonical_payload from this envelope
        "canonical_payload": {
            "identity": {"canonical_evidence_id": evidence_id},
            "metadata": metadata,
        },
    }


def test_serialized_registry_projection_restores_trusted_identity_environment():
    record = _registry_projection(object_kind="INSTITUTIONAL_SOURCE_RECORD", native_key="LEGAL_ENTITY")
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="mcc-identity-v1",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="LEGAL_ENTITY",
        target_semantic_type="LEGAL_ENTITY",
        mapping_version="test-registry-projection-v1",
        approved=True,
        source_system_id="meridian-crown-identity-api",
        allowed_environments=("TEST",),
        claim_types=("IDENTITY",),
        evidence_role="SUPPORTING",
    )

    descriptor = describe_source_native_record(record, mapping_rules=(rule,))

    assert descriptor["source_adapter_family"] == "INSTITUTIONAL_SOURCE_ADAPTER"
    assert descriptor["source_system_id"] == "meridian-crown-identity-api"
    assert descriptor["source_schema_version"] == "mcc-identity-v1"
    assert descriptor["environment"] == "TEST"
    assert descriptor["native_key"] == "LEGAL_ENTITY"
    assert descriptor["mapping_status"] == "APPROVED"


def test_serialized_registry_projection_restores_metric_key_environment_and_period():
    record = _registry_projection(object_kind="SOURCE_METRIC", native_key="ACCOUNT_COUNT")
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="mcc-identity-v1",
        native_object_kind="SOURCE_METRIC",
        native_key="ACCOUNT_COUNT",
        target_semantic_type="SOURCE_METRIC",
        mapping_version="test-registry-metric-projection-v1",
        approved=True,
        source_system_id="meridian-crown-identity-api",
        quantity_dimension="COUNT",
        allowed_environments=("TEST",),
        claim_types=("IDENTITY",),
        evidence_role="SUPPORTING",
    )

    descriptor = describe_source_metric(record, mapping_rules=(rule,))

    assert descriptor["source_adapter_family"] == "INSTITUTIONAL_SOURCE_ADAPTER"
    assert descriptor["source_system_id"] == "meridian-crown-identity-api"
    assert descriptor["source_schema_version"] == "mcc-identity-v1"
    assert descriptor["source_environment"] == "TEST"
    assert descriptor["native_key"] == "ACCOUNT_COUNT"
    assert descriptor["period_start"] == "2026-10-01"
    assert descriptor["period_end"] == "2026-10-31"
    assert descriptor["mapping_status"] == "APPROVED"


def test_arbitrary_source_canonical_payload_cannot_self_assert_trusted_environment():
    # Without the durable Registry identity/lifecycle envelope, a top-level
    # canonical_payload is not accepted as proof of source environment/identity.
    record = {
        "canonical_evidence_id": "source-controlled-id",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "canonical_payload": {
            "identity": {"canonical_evidence_id": "source-controlled-id"},
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "source_system_id": "meridian-crown-identity-api",
                "source_schema_version": "mcc-identity-v1",
                "institutional_source_environment": "TEST",
                "institutional_source_record_type": "LEGAL_ENTITY",
            },
        },
    }
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="mcc-identity-v1",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="LEGAL_ENTITY",
        target_semantic_type="LEGAL_ENTITY",
        mapping_version="test-registry-projection-v1",
        approved=True,
        source_system_id="meridian-crown-identity-api",
        allowed_environments=("TEST",),
        claim_types=("IDENTITY",),
        evidence_role="SUPPORTING",
    )

    descriptor = describe_source_native_record(record, mapping_rules=(rule,))
    assert descriptor["mapping_status"] != "APPROVED"
