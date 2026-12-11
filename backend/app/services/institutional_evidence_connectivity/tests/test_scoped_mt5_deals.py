import unittest
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

from institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from institutional_evidence_connectivity.contracts.common import (
    AcquisitionPurpose, AuthorizationDenied, ContractValidationError, MetricPolicy,
)
from institutional_evidence_connectivity.contracts.request import EvidenceScope, TimeScope
from institutional_evidence_connectivity.contracts.route import AcquisitionRoute
from institutional_evidence_connectivity.integrations.scoped_mt5_deals import (
    MT5_DEAL_LINEAGE_FIELDS,
    ScopedMT5DealAcquisitionHandler,
)
from .helpers import NOW, make_grant, make_request, make_requirement, make_source


class FakeRawAdapter:
    def __init__(self, records):
        self.records = records
        self.calls = []

    def adapt(self, package, *, workspace_id, provider_source_context_id):
        self.calls.append((workspace_id, provider_source_context_id))
        return self.records


class FakeMT5Adapter:
    provider_name = "MetaTrader 5"

    def __init__(self, payload=None, error=None):
        self.payload = payload or {"deals": []}
        self.error = error
        self.calls = []

    def acquire_scoped_deals(self, *, account_id, start_time, end_time):
        self.calls.append((account_id, start_time, end_time))
        if self.error:
            raise self.error
        return self.payload


class FakeEvidence:
    def __init__(self, *, evidence_type="DEAL", workspace_id=7, account_id="acct-1", psc_id="psc-a",
                 symbol="EURUSD", event_time=None, raw_payload=None):
        self.evidence_type = SimpleNamespace(value=evidence_type)
        self.metadata = SimpleNamespace(
            workspace=SimpleNamespace(workspace_id=workspace_id),
            account=SimpleNamespace(broker_account_id=account_id),
            transport=SimpleNamespace(payload_hash="0" * 64, evidence_hash="0" * 64, payload_size=0),
        )
        self.custom_fields = {"provider_source_context_id": psc_id}
        self.instrument = SimpleNamespace(symbol=symbol)
        self.timing = SimpleNamespace(executed_at=event_time or (NOW - timedelta(days=2)))
        self.raw_payload = raw_payload or {
            "deal_id": "deal-100",
            "deal_time": NOW - timedelta(days=2),
            "symbol": symbol,
            "realized_pnl": 12.5,
            "commission": -0.7,
            "price": 1.2345,
            "unrequested_private_field": "must not leave the handler",
        }


class FakeConnection:
    id = "connection-source-a"
    workspace_id = 7
    configuration = {"provider_source_context_id": "psc-a"}


class FakeProvider:
    connected = True

    def __init__(self, adapter):
        self.connector = SimpleNamespace(adapter=adapter, pipeline=SimpleNamespace(run=lambda payload: {"package": payload}))


class ScopedMT5DealTests(unittest.TestCase):
    def setUp(self):
        self.requirement = make_requirement(
            record_types=("DEAL",),
            required_fields=("realized_pnl",),
            optional_fields=("commission",),
            scope=EvidenceScope(account_ids=("acct-1",)),
            time_scope=TimeScope(start=NOW - timedelta(days=30), end=NOW),
            source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
        )
        self.request = make_request(self.requirement, scope=EvidenceScope(account_ids=("acct-1",)))
        self.source = make_source()
        self.grant = make_grant(
            self.source,
            record_types=("DEAL",),
            fields=("realized_pnl", "commission", "deal_id", "deal_time", "symbol"),
            authorized_scope={"account_ids": ["acct-1"]},
            authorized_time_scope=TimeScope(start=NOW - timedelta(days=365), end=NOW),
        )
        self.route = AcquisitionRoute(
            route_id="route-1", workspace_id=7, institutional_profile_id="institution-7",
            request_id=self.request.request_id, requirement_id=self.requirement.requirement_id,
            source_node_id="source-a", psc_id="psc-a", connection_id="connection-source-a",
            engine_name="desktop_trading_engine", adapter_ref="mt5-scoped-deals-v1",
            authorization_grant_ref=self.grant.grant_id, capability_ref="capability-a",
            capability_evidence_basis="TESTED", selected_by_policy="ALL_ELIGIBLE",
            selection_explanation=("bounded MT5 DEAL proof",),
            requested_scope={"account_ids": ["acct-1"]},
            requested_time_scope=self.requirement.time_scope,
            requested_fields=("commission", "realized_pnl"),
            requested_record_types=("DEAL",),
        )
        self.records = [FakeEvidence(), FakeEvidence(evidence_type="ACCOUNT")]
        self.adapter = FakeMT5Adapter(payload={"deals": [{"deal_id": "deal-100"}]})
        self.raw_adapter = FakeRawAdapter(self.records)
        self.provider = FakeProvider(self.adapter)
        self.runtime = SimpleNamespace(connection=FakeConnection(), provider=self.provider)
        self.handler = ScopedMT5DealAcquisitionHandler(
            connection_resolver=lambda workspace_id, connection_id: self.runtime,
            raw_evidence_adapter=self.raw_adapter,
            clock=lambda: NOW,
        )

    def test_only_scoped_deal_records_and_authorized_fields_cross_to_uea(self):
        payload = self.handler(self.request, self.route, self.grant)
        self.assertEqual(len(payload.registration_payload), 1)
        evidence = payload.registration_payload[0]
        self.assertEqual(evidence.evidence_type.value, "DEAL")
        self.assertEqual(evidence.raw_payload, {
            "commission": -0.7,
            "deal_id": "deal-100",
            "deal_time": NOW - timedelta(days=2),
            "realized_pnl": 12.5,
            "symbol": "EURUSD",
        })
        self.assertTrue(MT5_DEAL_LINEAGE_FIELDS.issubset(evidence.raw_payload))
        self.assertNotIn("unrequested_private_field", evidence.raw_payload)
        self.assertNotEqual(evidence.metadata.transport.evidence_hash, "0" * 64)
        self.assertEqual(self.adapter.calls[0][0], "acct-1")
        self.assertEqual(self.raw_adapter.calls, [(7, "psc-a")])
        self.assertEqual(payload.returned_scope["record_types"], ["DEAL"])
        self.assertEqual(payload.returned_scope["record_count"], 1)

    def test_no_deals_returns_not_observed_and_no_returned_period(self):
        self.raw_adapter.records = []
        payload = self.handler(self.request, self.route, self.grant)
        self.assertEqual(payload.availability_state, "NOT_OBSERVED")
        self.assertEqual(payload.registration_payload, ())
        self.assertIsNone(payload.returned_time_scope)

    def test_cross_workspace_runtime_is_denied(self):
        self.runtime.connection.workspace_id = 99
        with self.assertRaises(AuthorizationDenied):
            self.handler(self.request, self.route, self.grant)

    def test_psc_mismatch_is_denied_before_acquisition(self):
        self.runtime.connection.configuration = {"provider_source_context_id": "different-psc"}
        with self.assertRaises(AuthorizationDenied):
            self.handler(self.request, self.route, self.grant)
        self.assertEqual(self.adapter.calls, [])

    def test_grant_must_authorize_minimum_lineage_fields(self):
        narrow = replace(self.grant, fields=("realized_pnl", "commission"))
        with self.assertRaises(AuthorizationDenied):
            self.handler(self.request, self.route, narrow)
        self.assertEqual(self.adapter.calls, [])

    def test_source_metric_alternative_is_not_misrepresented_as_raw_deals(self):
        metric_req = replace(
            self.requirement,
            source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            accepted_source_metric_keys=("source_return",),
        )
        request = replace(self.request, requirements=(metric_req,))
        route = replace(self.route, requested_time_scope=metric_req.time_scope)
        with self.assertRaises(ContractValidationError):
            self.handler(request, route, self.grant)
        self.assertEqual(self.adapter.calls, [])

    def test_inconsistent_route_field_contract_is_denied(self):
        route = replace(self.route, requested_fields=("commission",))
        with self.assertRaises(AuthorizationDenied):
            self.handler(self.request, route, self.grant)
        self.assertEqual(self.adapter.calls, [])

    def test_route_time_scope_cannot_be_widened_or_changed(self):
        route = replace(
            self.route,
            requested_time_scope=TimeScope(start=NOW - timedelta(days=100), end=NOW),
        )
        with self.assertRaises(AuthorizationDenied):
            self.handler(self.request, route, self.grant)
        self.assertEqual(self.adapter.calls, [])

    def test_future_end_time_is_denied_using_injected_clock(self):
        future_req = replace(
            self.requirement,
            time_scope=TimeScope(start=NOW - timedelta(days=1), end=NOW + timedelta(seconds=1)),
        )
        request = replace(self.request, requirements=(future_req,))
        route = replace(self.route, requested_time_scope=future_req.time_scope)
        with self.assertRaises(ContractValidationError):
            self.handler(request, route, self.grant)
        self.assertEqual(self.adapter.calls, [])

    def test_requirement_may_narrow_outer_scope_but_multi_account_execution_is_denied(self):
        # A requirement may narrow a broader outer request, so this is permitted.
        narrow = self.handler(self.request, self.route, self.grant)
        self.assertEqual(narrow.returned_scope["account_ids"], ["acct-1"])

        broad_requirement = replace(self.requirement, scope=EvidenceScope())
        broad_request = replace(
            self.request,
            requirements=(broad_requirement,),
            scope=EvidenceScope(account_ids=("acct-1", "acct-2")),
        )
        broad_route = replace(self.route, requested_time_scope=broad_requirement.time_scope)
        with self.assertRaises(ContractValidationError):
            self.handler(broad_request, broad_route, self.grant)

    def test_only_mt5_adapter_is_accepted(self):
        self.provider.connector.adapter.provider_name = "Another Platform"
        with self.assertRaises(ContractValidationError):
            self.handler(self.request, self.route, self.grant)
        self.assertEqual(self.adapter.calls, [])


if __name__ == "__main__":
    unittest.main()
