import unittest
from dataclasses import dataclass, field
from datetime import datetime, timezone

from institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily, ContractValidationError, InformationClass, MetricInputBasis,
    MetricPolicy, Pillar, RegistrationOutcome, TransportOutcome, to_primitive,
)
from institutional_evidence_connectivity.contracts.metrics import SourceMetric
from institutional_evidence_connectivity.contracts.provenance import RawArtifactRef
from institutional_evidence_connectivity.contracts.result import RouteAcquisitionResult
from institutional_evidence_connectivity.contracts.request import EvidenceAcquisitionRequest, TimeScope
from institutional_evidence_connectivity.contracts.events import ConnectionEvent
from .helpers import NOW, make_requirement, make_request, make_source, make_grant


class ContractTests(unittest.TestCase):
    def test_request_serialization_preserves_contract_and_enum_values(self):
        request = make_request()
        serialized = to_primitive(request)
        self.assertEqual(serialized["contract_name"], "TTL_UNIVERSAL_EVIDENCE_CONTRACT")
        self.assertEqual(serialized["contract_version"], "1.0")
        self.assertEqual(serialized["purpose"], "CLAIM_EVIDENCE")
        self.assertEqual(serialized["requirements"][0]["pillar_refs"], ["TRADING"])
        self.assertEqual(serialized["created_at"], NOW.isoformat())

    def test_rejects_direct_trust_intelligence_raw_acquisition(self):
        with self.assertRaises(ContractValidationError):
            make_requirement(pillar_refs=(Pillar.TRUST_INTELLIGENCE,))

    def test_rejects_naive_temporal_scope(self):
        with self.assertRaises(ContractValidationError):
            TimeScope(start=datetime(2026, 1, 1))

    def test_rejects_duplicate_requirement_ids(self):
        requirement = make_requirement()
        with self.assertRaises(ContractValidationError):
            make_request(requirements=(requirement, requirement))

    def test_grant_rejects_mutating_source_operation(self):
        from .helpers import make_grant, make_source
        with self.assertRaises(ContractValidationError):
            make_grant(make_source(), operations=("READ_EVIDENCE", "PLACE_ORDER"))

    def test_connection_event_rejects_secret_material_in_state(self):
        with self.assertRaises(ContractValidationError):
            ConnectionEvent(
                event_id="event-secret", workspace_id=7, institutional_profile_id="institution-7",
                event_type="CONNECTION_UPDATED", after_state={"credentials": {"api_key": "do-not-store"}},
            )

    def test_source_metric_rejects_nested_non_finite_values(self):
        with self.assertRaises(ContractValidationError):
            SourceMetric(
                metric_id="metric-nan", metric_key="nested-vector", value={"values": [1.0, float("nan")]},
                unit=None, currency=None, period_start=None, period_end=None, granularity=None,
                producer="RiskSystem", producer_version="1", source_metric_id="sys-1",
                methodology_name="Test", methodology_version="1", methodology_reference=None,
            )

    def test_source_metric_requires_producer_and_preserves_methodology(self):
        metric = SourceMetric(
            metric_id="metric-1", metric_key="source_return", value=0.12,
            unit="fraction", currency=None, period_start=NOW, period_end=NOW,
            granularity="annual", producer="Risk System X", producer_version="4.2",
            source_metric_id="x-return-1", methodology_name="TWR", methodology_version="2",
            methodology_reference="methodology://twr-v2", input_basis=MetricInputBasis.SOURCE_RECORDS,
            input_evidence_refs=("source-record-1",), reported_at=NOW,
        )
        serialized = to_primitive(metric)
        self.assertEqual(serialized["producer"], "Risk System X")
        self.assertEqual(serialized["methodology_version"], "2")
        self.assertEqual(serialized["input_basis"], "SOURCE_RECORDS")

    def test_rejects_non_finite_source_metric(self):
        with self.assertRaises(ValueError):
            SourceMetric(
                metric_id="metric-1", metric_key="source_return", value=float("nan"),
                unit="fraction", currency=None, period_start=None, period_end=None,
                granularity=None, producer="Risk System X", producer_version=None,
                source_metric_id=None, methodology_name=None, methodology_version=None,
                methodology_reference=None,
            )

    def test_derived_artifact_requires_derivation_lineage(self):
        with self.assertRaises(ValueError):
            RawArtifactRef(
                artifact_id="a1", information_class=InformationClass.TTL_DERIVED_ANALYTIC,
                storage_ref="blob://a1", media_type="application/json", byte_length=5,
                content_hash="abc123", metadata={},
            )

    def test_grant_rejects_nested_secret_material(self):
        source = make_source()
        with self.assertRaises(ContractValidationError):
            make_grant(source, metadata={"adapter": {"api_key": "never-persist-this"}})

    def test_connection_event_requires_workspace_and_profile_identity(self):
        event = ConnectionEvent(
            event_id="event-1", workspace_id=7, institutional_profile_id="institution-7",
            event_type="AUTHORIZATION_REVOKED", occurred_at=NOW,
        )
        self.assertEqual(to_primitive(event)["event_type"], "AUTHORIZATION_REVOKED")

    def test_internal_only_dataclass_fields_are_not_serialized(self):
        @dataclass(frozen=True)
        class InternalPayloadEnvelope:
            public_ref: str
            raw_source_payload: dict = field(default_factory=dict, metadata={"serialize": False})

        serialized = to_primitive(InternalPayloadEnvelope(
            public_ref="canonical-evidence-1",
            raw_source_payload={"sensitive_source_field": "internal-only"},
        ))
        self.assertEqual(serialized, {"public_ref": "canonical-evidence-1"})

    def test_route_result_does_not_serialize_internal_raw_source_payloads(self):
        result = RouteAcquisitionResult(
            route_id="route-1", source_node_id="node-1", psc_id="psc-1",
            engine_name=None, adapter_ref="institutional-https-json-v1",
            transport_outcome=TransportOutcome.SUCCEEDED,
            registration_outcome=RegistrationOutcome.REGISTERED,
            canonical_availability_state="AVAILABLE",
            registered_evidence_refs=("canonical-evidence-1",),
            dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            started_at=NOW, completed_at=NOW,
            institutional_source_records=({"raw_payload": {"confidential": "internal"}},),
        )
        serialized = to_primitive(result)
        self.assertIn("registered_evidence_refs", serialized)
        self.assertNotIn("institutional_source_records", serialized)
        self.assertNotIn("confidential", repr(serialized))


if __name__ == "__main__":
    unittest.main()
