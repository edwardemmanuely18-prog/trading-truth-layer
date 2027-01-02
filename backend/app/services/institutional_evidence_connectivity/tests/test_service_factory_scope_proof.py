import unittest
from datetime import timedelta
from types import SimpleNamespace

from institutional_evidence_connectivity.contracts.capability import CapabilityProfile
from institutional_evidence_connectivity.contracts.common import CapabilityEvidenceBasis, RegistrationOutcome, TransportOutcome
from institutional_evidence_connectivity.contracts.request import EvidenceScope, TimeScope
from institutional_evidence_connectivity.integrations.factory import (
    build_institutional_source_iec_service,
    build_scoped_mt5_iec_service,
  )
from institutional_evidence_connectivity.services.engine_dispatch import RegistrationReceipt
from institutional_evidence_connectivity.services.topology_service import InstitutionalTopologyService, MemoryTopologyRepository
from .helpers import NOW, make_grant, make_profile, make_request, make_requirement, make_source


class FakeMT5Adapter:
    provider_name = "MetaTrader 5"

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def acquire_scoped_deals(self, *, account_id, start_time, end_time):
        self.calls.append((account_id, start_time, end_time))
        return self.payload


class FakeConnectionsService:
    def __init__(self, runtime):
        self.runtime = runtime
        self.calls = []

    def _load_connection(self, *, workspace_id, connection_id, connect=True):
        self.calls.append((workspace_id, connection_id, connect))
        return self.runtime


class SpyRawEvidenceAdapter:
    def __init__(self):
        from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import (
            DesktopPackageRawEvidenceAdapter,
        )
        self.delegate = DesktopPackageRawEvidenceAdapter()
        self.records = ()

    def adapt(self, package, *, workspace_id, provider_source_context_id):
        self.records = tuple(self.delegate.adapt(
            package, workspace_id=workspace_id, provider_source_context_id=provider_source_context_id
        ))
        return list(self.records)


class FakeRegistrationPort:
    def __init__(self):
        self.calls = []

    def register(self, *, request, route, payload):
        self.calls.append((request.request_id, route.route_id, tuple(payload.registration_payload or ())))
        return RegistrationReceipt(
            outcome=RegistrationOutcome.REGISTERED,
            registered_evidence_refs=("canonical-evidence-test-1",),
            uea_synchronization_id="uea-test-run-1",
        )


class ScopedMT5FactoryIntegrationTests(unittest.TestCase):
    def test_factory_executes_bounded_mt5_request_through_raw_adapter_and_registry_port(self):
        from app.services.evidence_acquisition.desktop_trading_engine.normalizer import (
            desktop_evidence_normalizer,
        )
        from app.services.evidence_acquisition.desktop_trading_engine.translators import (
            DesktopTranslator, TranslationPipeline,
        )

        requirement = make_requirement(
            record_types=("DEAL",),
            required_fields=("realized_pnl",),
            optional_fields=("commission",),
            scope=EvidenceScope(account_ids=("acct-1",)),
            time_scope=TimeScope(start=NOW - timedelta(days=30), end=NOW),
        )
        request = make_request(requirement, scope=EvidenceScope(account_ids=("acct-1",)))
        source = make_source()
        topology = InstitutionalTopologyService(MemoryTopologyRepository())
        topology.register_profile(make_profile())
        topology.register_source_node(source)

        capability = CapabilityProfile(
            capability_id="capability-mt5-deals",
            workspace_id=7,
            institutional_profile_id="institution-7",
            source_node_id=source.source_node_id,
            psc_id=source.psc_id,
            evidence_families=("TRADING_ACTIVITY",),
            record_types=("DEAL",),
            fields=("deal_id", "deal_time", "symbol", "realized_pnl", "commission"),
            granularities=("transaction",),
            historical_start=NOW - timedelta(days=365),
            historical_end=NOW,
            acquisition_engines=("desktop_trading_engine",),
            state="AVAILABLE",
            evidence_basis=CapabilityEvidenceBasis.TESTED,
            discovered_at=NOW - timedelta(hours=1),
            last_tested_at=NOW - timedelta(minutes=5),
            metadata={"adapter_ref": "mt5-scoped-deals-v1"},
        )
        grant = make_grant(
            source,
            record_types=("DEAL",),
            fields=("deal_id", "deal_time", "symbol", "realized_pnl", "commission"),
            authorized_scope={"account_ids": ["acct-1"]},
            authorized_time_scope=TimeScope(start=NOW - timedelta(days=365), end=NOW + timedelta(days=1)),
        )

        adapter_payload = desktop_evidence_normalizer.normalize({
            "connector_name": "MetaTrader 5",
            "connector_version": "test",
            "schema_version": "1.0",
            "terminal": {},
            "user": None,
            "broker": None,
            "server": None,
            "account": {"login": "acct-1"},
            "financial": {},
            "symbols": [],
            "prices": [],
            "orders": [],
            "executions": [],
            "deals": [{
                "deal_id": "deal-100",
                "order_id": "order-100",
                "execution_id": None,
                "deal_type": "BUY",
                "side": "BUY",
                "symbol": "EURUSD",
                "volume": 1.0,
                "price": 1.1,
                "realized_pnl": 12.5,
                "commission": -0.7,
                "swap": 0.0,
                "fee": 0.0,
                "deal_time": NOW - timedelta(days=2),
                "external_reference": None,
            }],
            "trades": [],
            "positions": [],
            "history": [],
            "activity": [],
        })
        adapter = FakeMT5Adapter(payload=adapter_payload)
        provider = SimpleNamespace(
            connected=True,
            connector=SimpleNamespace(
                adapter=adapter,
                pipeline=TranslationPipeline(DesktopTranslator()),
            ),
        )
        connection = SimpleNamespace(
            id=source.connection_id,
            workspace_id=7,
            configuration={"provider_source_context_id": source.psc_id},
        )
        connections = FakeConnectionsService(SimpleNamespace(connection=connection, provider=provider))
        registration = FakeRegistrationPort()
        raw_adapter = SpyRawEvidenceAdapter()

        service = build_scoped_mt5_iec_service(
            topology=topology,
            provider_connections_service=connections,
            registration_port=registration,
            raw_evidence_adapter=raw_adapter,
            clock=lambda: NOW,
        )
        plan = service.plan_acquisition(request=request, capabilities=(capability,), grants=(grant,))
        self.assertEqual(len(plan.routes), 1)
        self.assertEqual(plan.routes[0].adapter_ref, "mt5-scoped-deals-v1")

        result = service.acquire(request=request, plan=plan, grants=(grant,))

        self.assertEqual(result.transport_outcome, TransportOutcome.SUCCEEDED)
        self.assertEqual(result.registration_outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(result.registered_evidence_refs, ("canonical-evidence-test-1",))
        self.assertEqual(result.metadata["claim_sufficiency_evaluated"], False)
        self.assertEqual(len(adapter.calls), 1)
        self.assertEqual(adapter.calls[0][0], "acct-1")
        self.assertEqual(connections.calls, [(7, source.connection_id, True)])
        self.assertEqual(len(registration.calls), 1)
        projected_records = registration.calls[0][2]
        self.assertEqual([item.evidence_type.value for item in raw_adapter.records], ["ACCOUNT", "DEAL"])
        self.assertEqual(len(projected_records), 1)
        self.assertEqual(projected_records[0].evidence_type.value, "DEAL")
        self.assertEqual(
            set(projected_records[0].raw_payload),
            {"deal_id", "deal_time", "symbol", "realized_pnl", "commission"},
        )
        self.assertNotIn("account", projected_records[0].raw_payload)


if __name__ == "__main__":
    unittest.main()


class InstitutionalOnlyFactoryTests(unittest.TestCase):
    def test_institutional_builder_registers_only_the_institutional_adapter(self):
        topology = InstitutionalTopologyService(MemoryTopologyRepository())
        registration = FakeRegistrationPort()

        service = build_institutional_source_iec_service(
            topology=topology,
            institutional_system_resolver=lambda _workspace, _profile, _connection: None,
            registration_port=registration,
            institutional_provider_dispatch_metering_exempt=False,
        )

        dispatch = service.acquisition_orchestrator.engine_dispatch
        self.assertEqual(dispatch._handlers, {})
        self.assertEqual(
            tuple(dispatch._institutional_source_handlers),
            ("institutional-https-json-v1",),
        )
        self.assertIs(service.topology, topology)


