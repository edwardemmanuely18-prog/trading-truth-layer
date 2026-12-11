from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from types import SimpleNamespace

import pytest

from institutional_evidence_connectivity.contracts.common import ContractValidationError
from institutional_evidence_connectivity.integrations.uea_metric_registry import UEASourceMetricRegistry


NOW = datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc)


def _metric_document():
    return {
        "metric_id": "risk-var:2026-10-16",
        "metric_key": "var_99_1d",
        "value": 4200.5,
        "unit": "USD",
        "currency": "USD",
        "period_start": "2026-10-15T12:00:00Z",
        "period_end": "2026-10-16T12:00:00Z",
        "granularity": "1d",
        "producer": "risk-core",
        "producer_version": "4.2",
        "source_metric_id": "native-var-1",
        "source_schema_version": "risk-v1",
        "source_system_id": "risk-core",
        "source_environment": "TEST",
        "source_environment_label": "test fixture",
        "metric_definition_id": "risk.var.99.1d",
        "period_semantics": "PERIOD_MAXIMUM",
        "quantity_dimension": "MONETARY",
        "methodology_name": "Historical simulation",
        "methodology_version": "2",
        "methodology_reference": "risk-policy-v2",
        "input_basis": "SOURCE_RECORDS",
        "input_evidence_refs": ["canonical-risk-snapshot-1"],
        "source_input_refs": [{
            "source_system_id": "risk-core",
            "record_type": "RISK_SNAPSHOT",
            "schema_version": "risk-v1",
            "source_record_id": "risk-snapshot-1",
            "scope": {"portfolio_id": "portfolio-1"},
        }],
        "reported_at": "2026-10-16T12:00:00Z",
        "scope": {"portfolio_id": "portfolio-1", "account_id": "account-1"},
        "precision": "0.1",
        "limitations": ["SOURCE_METHODOLOGY_NOT_PROVIDED"],
        "provenance_ref": "risk-report-1",
        "source_native_payload": {"var": 4200.5, "currency": "USD"},
    }


class DetailPersistence:
    def __init__(self, details=None):
        self.details = details or {}
        self.calls = []

    def get_by_evidence_hash(self, _evidence_hash, *, workspace_id=None):
        return None

    def get_detail(self, workspace_id, canonical_ref):
        self.calls.append((workspace_id, canonical_ref))
        return self.details.get(canonical_ref)


def _detail(canonical_ref="canonical-metric-1", *, workspace_id=7, evidence_type="SOURCE_METRIC", document=None):
    return {
        "canonical_evidence_id": canonical_ref,
        "workspace_id": workspace_id,
        "evidence_type": evidence_type,
        "canonical_payload": {
            "identity": {"canonical_evidence_id": canonical_ref},
            "metadata": {"source_metric": document if document is not None else _metric_document()},
        },
    }


def _registry(persistence):
    return UEASourceMetricRegistry(
        synchronizer_factory=lambda: SimpleNamespace(synchronize_batch=lambda _records: None),
        registry_persistence=persistence,
    )


def test_source_metric_registry_rehydrates_full_typed_document_from_canonical_registry():
    persistence = DetailPersistence({"canonical-metric-1": _detail()})
    registry = _registry(persistence)

    values = registry.read_source_metrics_by_canonical_refs(
        workspace_id=7, canonical_refs=("canonical-metric-1",),
    )

    assert len(values) == 1
    metric = values[0]
    assert metric.metric_key == "var_99_1d"
    assert metric.value == 4200.5
    assert metric.unit == "USD"
    assert metric.currency == "USD"
    assert metric.period_start == datetime(2026, 10, 15, 12, tzinfo=timezone.utc)
    assert metric.period_end == NOW
    assert metric.reported_at == NOW
    assert metric.scope == {"portfolio_id": "portfolio-1", "account_id": "account-1"}
    assert metric.input_evidence_refs == ("canonical-risk-snapshot-1",)
    assert metric.source_input_refs[0].source_record_id == "risk-snapshot-1"
    assert metric.source_environment == "TEST"
    assert metric.metric_definition_id == "risk.var.99.1d"
    assert metric.period_semantics == "PERIOD_MAXIMUM"
    assert metric.quantity_dimension == "MONETARY"
    assert metric.source_native_payload == {"var": 4200.5, "currency": "USD"}
    assert persistence.calls == [(7, "canonical-metric-1")]


def test_source_metric_registry_readback_rejects_cross_workspace_record():
    persistence = DetailPersistence({"canonical-metric-1": _detail(workspace_id=8)})
    with pytest.raises(ContractValidationError, match="crossed workspace scope"):
        _registry(persistence).read_source_metrics_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-metric-1",),
        )


def test_source_metric_registry_readback_rejects_non_metric_record():
    persistence = DetailPersistence({"canonical-metric-1": _detail(evidence_type="RISK_SNAPSHOT")})
    with pytest.raises(ContractValidationError, match="does not identify the requested source-metric"):
        _registry(persistence).read_source_metrics_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-metric-1",),
        )


def test_source_metric_registry_readback_fails_closed_when_full_payload_is_missing():
    persistence = DetailPersistence({"canonical-metric-1": {
        "canonical_evidence_id": "canonical-metric-1",
        "workspace_id": 7,
        "evidence_type": "SOURCE_METRIC",
        "canonical_payload": {"identity": {"canonical_evidence_id": "canonical-metric-1"}, "metadata": {}},
    }})
    with pytest.raises(ContractValidationError, match="typed document is unavailable"):
        _registry(persistence).read_source_metrics_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-metric-1",),
        )


def test_source_metric_registry_readback_rejects_duplicate_and_malformed_refs():
    registry = _registry(DetailPersistence())
    with pytest.raises(ContractValidationError, match="duplicate canonical references"):
        registry.read_source_metrics_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-metric-1", "canonical-metric-1"),
        )
    with pytest.raises(ContractValidationError, match="invalid canonical reference"):
        registry.read_source_metrics_by_canonical_refs(workspace_id=7, canonical_refs=("",))


def test_source_metric_registry_readback_rejects_naive_persisted_timestamps():
    document = _metric_document()
    document["period_start"] = "2026-10-15T12:00:00"
    persistence = DetailPersistence({"canonical-metric-1": _detail(document=document)})
    with pytest.raises(ContractValidationError, match="not timezone-aware"):
        _registry(persistence).read_source_metrics_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-metric-1",),
        )


def _raw_detail(canonical_ref="canonical-evidence-1", *, workspace_id=7, evidence_type="INSTITUTIONAL_SOURCE_RECORD", raw_payload=None):
    raw_payload = raw_payload or {"risk_snapshot_id": "risk-row-1", "gross_exposure": 126000.0}
    fields = {"risk_snapshot_id": "risk-row-1", "gross_exposure": 126000.0}
    scope = {"portfolio_id": "portfolio-1", "currency": "USD"}
    raw_hash = hashlib.sha256(
        json.dumps(raw_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    identity_material = {
        "workspace_id": workspace_id,
        "institutional_profile_id": "profile-1",
        "source_node_id": "node-1",
        "psc_id": "psc-1",
        "source_system_id": "risk-core",
        "source_schema_version": "risk-v1",
        "institutional_source_environment": "TEST",
        "record_type": "RISK_SNAPSHOT",
        "source_record_id": "risk-row-1",
        "observed_at": "2026-10-16T11:55:00Z",
        "effective_at": "2026-10-16T11:50:00Z",
        "scope": scope,
        "fields": fields,
        "raw_payload_hash": raw_hash,
    }
    evidence_hash = hashlib.sha256(
        json.dumps(identity_material, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()
    return {
        "canonical_evidence_id": canonical_ref,
        "workspace_id": workspace_id,
        "evidence_type": evidence_type,
        "evidence_hash": evidence_hash,
        "payload_hash": raw_hash,
        "registered_at_utc": "2026-10-16T12:00:00Z",
        "registered_at_timezone": "UTC",
        "provenance_payload": {"origin": "SYNTHETIC_TEST"},
        "canonical_payload": {
            "identity": {"canonical_evidence_id": canonical_ref},
            "metadata": {
                "institutional_source_system_id": "risk-core",
                "institutional_source_record_id": "risk-row-1",
                "institutional_source_record_type": "RISK_SNAPSHOT",
                "institutional_source_schema_version": "risk-v1",
                "source_schema_version": "risk-v1",
                "institutional_source_environment": "TEST",
                "institutional_source_environment_label": "synthetic fixture",
                "institutional_profile_id": "profile-1",
                "source_node_id": "node-1",
                "psc_id": "psc-1",
                "institutional_source_connection_id": "connection-1",
                "institutional_source_raw_payload": raw_payload,
                "institutional_source_fields": fields,
                "institutional_source_scope": scope,
                "raw_payload_hash": raw_hash,
                "source_native_payload_hash": raw_hash,
                "source_native_observed_at": "2026-10-16T11:55:00Z",
                "source_native_effective_at": "2026-10-16T11:50:00Z",
            },
        },
    }


def test_raw_evidence_readback_returns_typed_payload_and_verified_lineage():
    persistence = DetailPersistence({"canonical-evidence-1": _raw_detail()})
    registry = _registry(persistence)

    records = registry.read_institutional_raw_evidence_by_canonical_refs(
        workspace_id=7, canonical_refs=("canonical-evidence-1",),
    )

    assert len(records) == 1
    record = records[0]
    assert record.canonical_evidence_id == "canonical-evidence-1"
    assert record.workspace_id == 7
    assert record.source_system_id == "risk-core"
    assert record.source_record_id == "risk-row-1"
    assert record.record_type == "RISK_SNAPSHOT"
    assert record.schema_version == "risk-v1"
    assert record.source_environment == "TEST"
    assert record.institutional_profile_id == "profile-1"
    assert record.source_node_id == "node-1"
    assert record.psc_id == "psc-1"
    assert record.connection_id == "connection-1"
    assert record.scope == {"portfolio_id": "portfolio-1", "currency": "USD"}
    assert record.fields["gross_exposure"] == 126000.0
    assert record.raw_payload["gross_exposure"] == 126000.0
    assert record.registered_at == NOW
    assert record.provenance_payload == {"origin": "SYNTHETIC_TEST"}
    assert record.payload_hash == record.raw_payload_hash
    registry.verify_registered_raw_evidence_refs(
        workspace_id=7, canonical_refs=("canonical-evidence-1",),
    )
    assert persistence.calls == [(7, "canonical-evidence-1"), (7, "canonical-evidence-1")]


def test_raw_evidence_readback_rejects_wrong_type_or_workspace():
    wrong_type = DetailPersistence({"canonical-evidence-1": _raw_detail(evidence_type="SOURCE_METRIC")})
    with pytest.raises(ContractValidationError, match="not an institutional source record"):
        _registry(wrong_type).read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-evidence-1",),
        )

    wrong_workspace = DetailPersistence({"canonical-evidence-1": _raw_detail(workspace_id=8)})
    with pytest.raises(ContractValidationError, match="crossed workspace scope"):
        _registry(wrong_workspace).read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-evidence-1",),
        )


def test_raw_evidence_readback_rejects_tampered_preserved_payload():
    detail = _raw_detail()
    detail["canonical_payload"]["metadata"]["institutional_source_raw_payload"]["gross_exposure"] = 999999.0
    persistence = DetailPersistence({"canonical-evidence-1": detail})
    with pytest.raises(ContractValidationError, match="native payload hash does not match"):
        _registry(persistence).read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-evidence-1",),
        )


def test_raw_evidence_readback_rejects_identity_hash_mismatch():
    detail = _raw_detail()
    detail["canonical_payload"]["metadata"]["institutional_source_fields"]["gross_exposure"] = 999999.0
    # Keep the native payload hash intact while changing another identity field.
    # This demonstrates that the evidence identity digest binds the scoped fields too.
    persistence = DetailPersistence({"canonical-evidence-1": detail})
    with pytest.raises(ContractValidationError, match="identity hash does not match"):
        _registry(persistence).read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-evidence-1",),
        )


def test_raw_evidence_readback_fails_closed_when_required_lineage_is_missing():
    detail = _raw_detail()
    del detail["canonical_payload"]["metadata"]["institutional_source_system_id"]
    persistence = DetailPersistence({"canonical-evidence-1": detail})
    with pytest.raises(ContractValidationError, match="institutional_source_system_id is missing"):
        _registry(persistence).read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-evidence-1",),
        )


def test_raw_evidence_readback_rejects_duplicate_and_malformed_refs():
    registry = _registry(DetailPersistence())
    with pytest.raises(ContractValidationError, match="duplicate canonical references"):
        registry.read_institutional_raw_evidence_by_canonical_refs(
            workspace_id=7, canonical_refs=("canonical-evidence-1", "canonical-evidence-1"),
        )
    with pytest.raises(ContractValidationError, match="invalid canonical reference"):
        registry.read_institutional_raw_evidence_by_canonical_refs(workspace_id=7, canonical_refs=("",))
