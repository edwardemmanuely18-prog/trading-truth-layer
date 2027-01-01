from __future__ import annotations

from datetime import timedelta
from dataclasses import replace
from types import SimpleNamespace

import pytest
import hashlib
import json

from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    MetricInputBasis,
    MetricPolicy,
    RegistrationOutcome,
    TransportOutcome,
)
from institutional_evidence_connectivity.contracts.metrics import SourceMetric
from institutional_evidence_connectivity.contracts.route import AcquisitionRoute
from institutional_evidence_connectivity.integrations.uea_metric_registry import UEASourceMetricRegistry
from institutional_evidence_connectivity.tests.helpers import NOW, make_requirement, make_request, make_source
from app.services.universal_evidence_adapter.domain.transport.raw_evidence import EvidenceType


class FakePersistence:
    def __init__(self):
        self.rows = {}
        self.lookups = []

    def get_by_evidence_hash(self, evidence_hash, *, workspace_id=None):
        self.lookups.append((evidence_hash, workspace_id))
        return self.rows.get((workspace_id, evidence_hash))


class BulkFakePersistence(FakePersistence):
    def __init__(self):
        super().__init__()
        self.bulk_lookups = []

    def get_receipts_by_evidence_hashes(self, evidence_hashes, *, workspace_id):
        hashes = tuple(evidence_hashes)
        self.bulk_lookups.append((hashes, workspace_id))
        output = {}
        for evidence_hash in hashes:
            row = self.rows.get((workspace_id, evidence_hash))
            if row is not None:
                output[evidence_hash] = {
                    "workspace_id": row.workspace_id,
                    "evidence_hash": row.evidence_hash,
                    "canonical_evidence_id": row.canonical_evidence_id,
                    "evidence_type": row.evidence_type,
                }
        return output


class FakeSynchronizer:
    def __init__(self, persistence, *, hide_receipts=False, enum_receipts=False, include_commit_receipts=False):
        self.persistence = persistence
        self.hide_receipts = hide_receipts
        self.enum_receipts = enum_receipts
        self.include_commit_receipts = include_commit_receipts
        self.calls = []

    def synchronize_batch(self, records):
        records = tuple(records)
        self.calls.append(records)
        commit_receipts = {}
        if not self.hide_receipts:
            for index, evidence in enumerate(records):
                row = SimpleNamespace(
                    workspace_id=7,
                    evidence_hash=evidence.evidence_hash,
                    evidence_type=(evidence.evidence_type if self.enum_receipts else evidence.evidence_type.value),
                    canonical_evidence_id=f"canonical-metric-{index}",
                )
                self.persistence.rows[(7, evidence.evidence_hash)] = row
                if self.include_commit_receipts:
                    commit_receipts[evidence.evidence_hash] = {
                        "workspace_id": row.workspace_id,
                        "evidence_hash": row.evidence_hash,
                        "evidence_type": row.evidence_type,
                        "canonical_evidence_id": row.canonical_evidence_id,
                    }
        return SimpleNamespace(
            errors=[], metrics=SimpleNamespace(failed=0), synchronization_id="sync-metrics-1",
            durable_registry_receipts=commit_receipts,
        )


def _fixture(*, hide_receipts=False, enum_receipts=False):
    requirement = make_requirement(
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
    )
    request = make_request(requirement)
    source = make_source()
    route = AcquisitionRoute(
        route_id="route-risk-metric",
        workspace_id=7,
        institutional_profile_id="institution-7",
        request_id=request.request_id,
        requirement_id=requirement.requirement_id,
        source_node_id=source.source_node_id,
        psc_id=source.psc_id,
        connection_id="iec-inst-api:connection-7",
        engine_name=None,
        adapter_ref="institutional-https-json-v1",
        authorization_grant_ref="grant-source-a",
        capability_ref="capability-risk-api",
        capability_evidence_basis="TESTED",
        selected_by_policy="ALL_ELIGIBLE",
        selection_explanation=("bounded risk metric test",),
        requested_time_scope=requirement.time_scope,
        requested_fields=requirement.required_fields,
        requested_record_types=requirement.record_types,
        requested_metric_keys=("var_99_1d",),
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )
    persistence = FakePersistence()
    synchronizer = FakeSynchronizer(
        persistence, hide_receipts=hide_receipts, enum_receipts=enum_receipts,
    )
    registry = UEASourceMetricRegistry(
        synchronizer_factory=lambda: synchronizer,
        registry_persistence=persistence,
    )
    metric = SourceMetric(
        metric_id="risk-var:2026-10-12",
        metric_key="var_99_1d",
        value=12345.67,
        unit="USD",
        currency="USD",
        period_start=NOW - timedelta(days=1),
        period_end=NOW,
        granularity="DAILY",
        producer="Risk Platform",
        producer_version="risk-v1",
        source_metric_id="native-var-0001",
        methodology_name="Historical simulation",
        methodology_version="3",
        methodology_reference=None,
        input_basis=MetricInputBasis.SOURCE_RECORDS,
        input_evidence_refs=(),
        reported_at=NOW,
        scope={"account_id": "acct-1", "portfolio_id": "portfolio-1"},
        limitations=(),
        source_input_refs=("risk-snapshot-123",),
        source_schema_version="risk-v1",
        source_system_id="RISK_ENGINE_PROD",
        metric_definition_id="risk.var.99.1d",
        period_semantics="PERIOD_MAXIMUM",
        quantity_dimension="MONETARY",
        source_native_payload={"metric": "var_99_1d", "value": 12345.67, "unit": "USD"},
    )
    return request, route, persistence, synchronizer, registry, metric


def test_source_metric_is_registered_as_typed_uea_record_with_durable_workspace_readback():
    request, route, persistence, synchronizer, registry, metric = _fixture()

    receipt = registry.register_source_metrics(
        request=request,
        route=route,
        metrics=(metric,),
        registered_evidence_lineage=(),
    )

    assert receipt.outcome is RegistrationOutcome.REGISTERED
    assert receipt.durable_verified is True
    assert receipt.registered_source_metric_refs == ("canonical-metric-0",)
    assert len(synchronizer.calls) == 1
    registered = synchronizer.calls[0][0]
    assert registered.evidence_type.value == "SOURCE_METRIC"
    assert registered.custom_fields["source_metric_key"] == "var_99_1d"
    assert registered.custom_fields["source_metric_producer"] == "Risk Platform"
    assert registered.custom_fields["source_metric_methodology_version"] == "3"
    assert registered.custom_fields["source_metric_definition_id"] == "risk.var.99.1d"
    assert registered.custom_fields["source_metric_period_semantics"] == "PERIOD_MAXIMUM"
    assert registered.custom_fields["source_metric_quantity_dimension"] == "MONETARY"
    assert registered.custom_fields["source_metric_scope"] == {"account_id": "acct-1", "portfolio_id": "portfolio-1"}
    # RawMetadata is a typed model, not a dict. Supplementary source semantics
    # are supplied through the UEA custom_fields contract and are promoted by
    # the registration/persistence bridge into TTL-owned Registry metadata.
    assert registered.custom_fields["institutional_source_scope"] == {"account_id": "acct-1", "portfolio_id": "portfolio-1"}
    assert registered.custom_fields["source_metric_definition_id"] == "risk.var.99.1d"
    assert registered.custom_fields["source_metric_period_semantics"] == "PERIOD_MAXIMUM"
    assert registered.custom_fields["source_metric_quantity_dimension"] == "MONETARY"
    assert registered.custom_fields["source_metric_source_input_refs"] == ["risk-snapshot-123"]
    assert registered.custom_fields["source_native_payload_hash"]
    assert persistence.lookups == [(registered.evidence_hash, 7)]


def test_source_metric_registry_accepts_enum_evidence_type_from_durable_readback():
    request, route, persistence, synchronizer, registry, metric = _fixture(enum_receipts=True)

    receipt = registry.register_source_metrics(
        request=request,
        route=route,
        metrics=(metric,),
        registered_evidence_lineage=(),
    )

    persisted = persistence.rows[(7, synchronizer.calls[0][0].evidence_hash)]
    assert persisted.evidence_type is EvidenceType.SOURCE_METRIC
    assert receipt.outcome is RegistrationOutcome.REGISTERED
    assert receipt.durable_verified is True
    assert receipt.registered_source_metric_refs == ("canonical-metric-0",)


def test_source_metric_registry_uses_bulk_durable_receipt_readback():
    request, route, _old_persistence, _old_synchronizer, _old_registry, metric = _fixture()
    persistence = BulkFakePersistence()
    synchronizer = FakeSynchronizer(persistence)
    registry = UEASourceMetricRegistry(
        synchronizer_factory=lambda: synchronizer,
        registry_persistence=persistence,
    )

    receipt = registry.register_source_metrics(
        request=request,
        route=route,
        metrics=(metric, replace(metric, metric_id="risk-var:2026-10-13", source_metric_id="native-var-0002")),
        registered_evidence_lineage=(),
    )

    assert receipt.outcome is RegistrationOutcome.REGISTERED
    assert receipt.durable_verified is True
    assert len(receipt.registered_source_metric_refs) == 2
    assert persistence.lookups == []
    assert len(persistence.bulk_lookups) == 1
    assert len(persistence.bulk_lookups[0][0]) == 2
    assert persistence.bulk_lookups[0][1] == 7


def test_source_metric_registry_uses_commit_receipts_without_followup_registry_query():
    request, route, _old_persistence, _old_synchronizer, _old_registry, metric = _fixture()
    persistence = BulkFakePersistence()
    synchronizer = FakeSynchronizer(persistence, include_commit_receipts=True)
    registry = UEASourceMetricRegistry(
        synchronizer_factory=lambda: synchronizer,
        registry_persistence=persistence,
    )

    receipt = registry.register_source_metrics(
        request=request,
        route=route,
        metrics=(metric,),
        registered_evidence_lineage=(),
    )

    assert receipt.outcome is RegistrationOutcome.REGISTERED
    assert receipt.durable_verified is True
    assert receipt.registered_source_metric_refs == ("canonical-metric-0",)
    assert persistence.bulk_lookups == []
    assert persistence.lookups == []


def test_source_metric_registry_fails_closed_without_durable_registry_readback():
    request, route, persistence, synchronizer, registry, metric = _fixture(hide_receipts=True)

    receipt = registry.register_source_metrics(
        request=request,
        route=route,
        metrics=(metric,),
        registered_evidence_lineage=(),
    )

    assert receipt.outcome is RegistrationOutcome.FAILED
    assert receipt.durable_verified is False
    assert receipt.registered_source_metric_refs == ()
    assert any(error["reason"] == "DURABLE_METRIC_RECEIPT_MISSING" for error in receipt.errors)


def test_source_metric_registry_rejects_metric_key_outside_route():
    request, route, persistence, synchronizer, registry, metric = _fixture()
    invalid = replace(metric, metric_key="unrequested_metric")
    with pytest.raises(Exception, match="source metric key exceeds the selected route"):
        registry.register_source_metrics(
            request=request,
            route=route,
            metrics=(invalid,),
            registered_evidence_lineage=(),
        )
    assert synchronizer.calls == []


def test_metric_identity_is_stable_across_connection_rotation_and_canonical_input_resolution():
    request, route, _persistence, synchronizer, registry, metric = _fixture()
    first = registry.register_source_metrics(
        request=request, route=route, metrics=(metric,), registered_evidence_lineage=(),
    )
    first_evidence = synchronizer.calls[0][0]

    # Canonical input refs are TTL-resolved lineage, not part of the source metric's identity.
    persistence2 = FakePersistence()
    synchronizer2 = FakeSynchronizer(persistence2)
    registry2 = UEASourceMetricRegistry(
        synchronizer_factory=lambda: synchronizer2, registry_persistence=persistence2,
    )
    metric_with_resolved_input = replace(metric, input_evidence_refs=("canonical-risk-snapshot-123",))
    route_with_rotated_connection = replace(route, connection_id="iec-inst-api:rotated-connection")
    second = registry2.register_source_metrics(
        request=request,
        route=route_with_rotated_connection,
        metrics=(metric_with_resolved_input,),
        registered_evidence_lineage=(),
    )
    second_evidence = synchronizer2.calls[0][0]

    assert first.outcome is RegistrationOutcome.REGISTERED
    assert second.outcome is RegistrationOutcome.REGISTERED
    assert first_evidence.evidence_hash == second_evidence.evidence_hash
    assert first_evidence.custom_fields["source_metric_input_evidence_refs"] == []
    assert second_evidence.custom_fields["source_metric_input_evidence_refs"] == ["canonical-risk-snapshot-123"]
    assert first_evidence.custom_fields["institutional_source_connection_id"] != second_evidence.custom_fields["institutional_source_connection_id"]


def test_typed_source_input_reference_is_preserved_in_source_metric_registry_metadata():
    from institutional_evidence_connectivity.contracts.metrics import SourceInputReference

    request, route, persistence, synchronizer, registry, metric = _fixture()
    typed = SourceInputReference(
        source_system_id="RISK_ENGINE_PROD",
        record_type="RISK_SNAPSHOT",
        schema_version="risk-v1",
        source_record_id="risk-snapshot-123",
        scope={"portfolio_id": "portfolio-1"},
    )
    receipt = registry.register_source_metrics(
        request=request, route=route, metrics=(replace(metric, source_input_refs=(typed,)),),
        registered_evidence_lineage=(),
    )
    assert receipt.outcome is RegistrationOutcome.REGISTERED
    evidence = synchronizer.calls[0][0]
    assert evidence.custom_fields["source_metric_source_input_refs"] == [{
        "source_system_id": "RISK_ENGINE_PROD",
        "record_type": "RISK_SNAPSHOT",
        "schema_version": "risk-v1",
        "source_record_id": "risk-snapshot-123",
        "scope": {"portfolio_id": "portfolio-1"},
    }]


def test_metric_raw_payload_hash_matches_preserved_payload_and_is_not_mislabeled_as_native_when_absent():
    request, route, _persistence, synchronizer, registry, metric = _fixture()
    registry.register_source_metrics(
        request=request, route=route, metrics=(replace(metric, source_native_payload={}),),
        registered_evidence_lineage=(),
    )
    evidence = synchronizer.calls[0][0]
    serialized = json.dumps(evidence.raw_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    expected_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    assert evidence.custom_fields["raw_payload_hash"] == expected_hash
    assert evidence.custom_fields["source_native_payload_hash"] is None


def test_complete_approved_proof_registry_survives_source_metric_uea_persistence_and_readback():
    from app.services.claim_operations_v2.proof_alternative_registry import (
        DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
        PROOF_KIND_SOURCE_METRIC,
        ProofAlternative,
    )

    request, route, _persistence, synchronizer, registry, metric = _fixture()
    selected = ProofAlternative(
        alternative_id="risk-metric-selected",
        group_id="risk-metric-group",
        registry_version=DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
        claim_type="RISK",
        target_requirement="RISK_SNAPSHOT",
        proof_kind=PROOF_KIND_SOURCE_METRIC,
        approval_status="APPROVED",
        approval_reference="ADR-RISK-METRIC-SELECTED",
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_profile_id="risk-profile-a",
        source_evidence_profile_version=1,
        source_schema_version="risk-v1",
        source_adapter_ref="institutional-https-json-v1",
        accepted_metric_keys=("var_99_1d",),
        metadata={
            "claim_family": "RISK_CONTROLS",
            "pillar_refs": ("RISK",),
            "conditional_required": False,
            "requirement_level": "REQUIRED",
            "requirement_role": "PRIMARY",
        },
    )
    absent_sibling = ProofAlternative(
        alternative_id="risk-metric-absent-sibling",
        group_id="risk-valuation-group",
        registry_version=DEFAULT_PROOF_ALTERNATIVE_REGISTRY_VERSION,
        claim_type="RISK",
        target_requirement="RISK_SNAPSHOT",
        proof_kind=PROOF_KIND_SOURCE_METRIC,
        approval_status="APPROVED",
        approval_reference="ADR-RISK-METRIC-ABSENT",
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_profile_id="risk-profile-b",
        source_evidence_profile_version=2,
        source_schema_version="risk-v2",
        source_adapter_ref="institutional-https-json-v2",
        accepted_metric_keys=("portfolio_valuation_total",),
        metadata={
            "claim_family": "RISK_CONTROLS",
            "pillar_refs": ("RISK",),
            "conditional_required": False,
            "requirement_level": "REQUIRED",
            "requirement_role": "PRIMARY",
        },
    )
    payloads = (selected.to_payload(), absent_sibling.to_payload())
    qualified_metric = replace(
        metric,
        source_profile_id=selected.source_profile_id,
        source_evidence_profile_version=selected.source_evidence_profile_version,
        source_schema_version=selected.source_schema_version,
        source_adapter_ref=selected.source_adapter_ref,
        proof_alternative_group_id=selected.group_id,
        proof_alternative_id=selected.alternative_id,
        proof_alternative_contract=selected.to_payload(),
        proof_alternative_registry_contracts=payloads,
    )

    receipt = registry.register_source_metrics(
        request=request,
        route=route,
        metrics=(qualified_metric,),
        registered_evidence_lineage=(),
    )
    assert receipt.outcome is RegistrationOutcome.REGISTERED
    evidence = synchronizer.calls[0][0]
    assert evidence.custom_fields["proof_alternative_registry_contracts"] == payloads
    assert evidence.custom_fields["proof_alternative_id"] == selected.alternative_id

    detail = {
        "workspace_id": 7,
        "canonical_evidence_id": "canonical-metric-0",
        "evidence_type": "SOURCE_METRIC",
        "canonical_payload": {
            "identity": {"canonical_evidence_id": "canonical-metric-0"},
            "metadata": evidence.custom_fields,
        },
    }
    rehydrated = UEASourceMetricRegistry._source_metric_from_detail(
        detail,
        canonical_ref="canonical-metric-0",
    )
    assert rehydrated.proof_alternative_registry_contracts == payloads
    assert rehydrated.proof_alternative_contract == selected.to_payload()

