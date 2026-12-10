from __future__ import annotations

from datetime import datetime

from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.source_native_contract_v2.contract import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    describe_source_metric,
    describe_source_native_record,
    resolve_mapping,
)

FAMILY = "INSTITUTIONAL_SOURCE_ADAPTER"
SYSTEM = "meridian-crown-identity-api"
SCHEMA = "mcc-identity-v1"


def _canonical_record(*, native_key: str = "LEGAL_ENTITY", environment: str = "TEST") -> dict:
    return {
        "canonical_evidence_id": "canonical-legal-entity-1",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "origin": "ACQUISITION",
        "metadata": {
            "__ttl_canonical_payload": {
                "metadata": {
                    "source_adapter_family": FAMILY,
                    "institutional_source_system_id": SYSTEM,
                    "institutional_source_schema_version": SCHEMA,
                    "institutional_source_record_type": native_key,
                    "institutional_source_environment": environment,
                    "institutional_source_environment_label": "synthetic fixture",
                    "institutional_source_connection_id": "iec-identity-connection-1",
                    "institutional_profile_id": "institution-test-profile",
                    "source_node_id": "identity-node-test",
                    "psc_id": "psc-test",
                    "source_native_payload_hash": "sha256:canonical-test-hash",
                    "institutional_source_fields": {
                        "legal_entity_name": "Synthetic Example Fund",
                        "effective_at": "2026-10-15T12:00:00Z",
                    },
                    "institutional_source_scope": {"entity_id": "example-fund"},
                    "observed_at": "2026-10-15T12:00:00Z",
                    "effective_at": "2026-10-15T12:00:00Z",
                },
                "timing": {"observed_at": "2026-10-15T12:00:00Z"},
            }
        },
    }


def _default_rules():
    return DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG.rules


def test_canonical_payload_environment_resolves_existing_legal_entity_exact_map():
    record = _canonical_record()
    decision = resolve_mapping(record, _default_rules(), object_kind="INSTITUTIONAL_SOURCE_RECORD")
    descriptor = describe_source_native_record(record, mapping_rules=_default_rules())

    assert decision["mapping_status"] == "APPROVED"
    assert decision["mapping_reason"] == "EXACT_APPROVED_SOURCE_SCHEMA_NATIVE_KEY_MATCH"
    assert decision["target_semantic_type"] == "LEGAL_ENTITY"
    assert descriptor["environment"] == "TEST"
    assert descriptor["source_system_id"] == SYSTEM
    assert descriptor["source_schema_version"] == SCHEMA


def test_raw_payload_test_label_cannot_substitute_for_persisted_environment_context():
    record = {
        "canonical_evidence_id": "no-trusted-env-1",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "metadata": {
            "source_adapter_family": FAMILY,
            "institutional_source_system_id": SYSTEM,
            "institutional_source_schema_version": SCHEMA,
            "institutional_source_record_type": "LEGAL_ENTITY",
            "institutional_source_connection_id": "iec-identity-connection-1",
        },
        "raw_payload": {"institutional_source_environment": "TEST"},
    }
    decision = resolve_mapping(record, _default_rules(), object_kind="INSTITUTIONAL_SOURCE_RECORD")

    assert decision["mapping_status"] == "MAPPING_CONTRACT_MISMATCH"
    assert decision["mapping_reason"] == "SOURCE_ENVIRONMENT_NOT_ALLOWED_OR_MISSING"


def test_canonical_source_metric_metadata_resolves_exact_test_identity_metric_map():
    metric = {
        "canonical_evidence_id": "canonical-source-metric-1",
        "evidence_type": "SOURCE_METRIC",
        "metadata": {
            "__ttl_canonical_payload": {
                "metadata": {
                    "source_adapter_family": FAMILY,
                    "institutional_source_environment": "TEST",
                    "source_metric": {
                        "source_system_id": SYSTEM,
                        "source_schema_version": SCHEMA,
                        "source_metric_key": "account_count",
                        "source_metric_quantity_dimension": "COUNT",
                        "source_metric_period_start": "2026-10-01",
                        "source_metric_period_end": "2026-10-31",
                        "source_metric_reported_at": "2026-10-15T12:00:00Z",
                        "source_metric_value": 4,
                        "source_metric_unit": "COUNT",
                    },
                }
            }
        },
    }
    decision = resolve_mapping(metric, _default_rules(), object_kind="SOURCE_METRIC")
    descriptor = describe_source_metric(metric, mapping_rules=_default_rules())

    assert decision["mapping_status"] == "APPROVED"
    assert decision["target_semantic_type"] == "SOURCE_METRIC"
    assert descriptor["source_environment"] == "TEST"
    assert descriptor["native_key"] == "account_count"
    assert descriptor["period_start"] == "2026-10-01"
    assert descriptor["period_end"] == "2026-10-31"


def test_eligibility_reader_uses_persisted_canonical_connection_and_event_time():
    record = _canonical_record()
    resolver = ClaimEvidenceEligibilityResolver()

    assert resolver._first_value(record, "institutional_source_connection_id") == "iec-identity-connection-1"
    assert resolver._first_value(record, "institutional_source_environment") == "TEST"
    assert resolver._timestamp(record) == datetime.fromisoformat("2026-10-15T12:00:00+00:00")


def test_descriptor_does_not_promote_unsupported_native_key_after_context_resolution():
    record = _canonical_record(native_key="MCC_AUTHORIZED_PERSON")
    decision = resolve_mapping(record, _default_rules(), object_kind="INSTITUTIONAL_SOURCE_RECORD")

    assert decision["mapping_status"] == "UNMAPPED"
    assert decision["mapping_reason"] == "NO_APPROVED_EXACT_MAPPING"
