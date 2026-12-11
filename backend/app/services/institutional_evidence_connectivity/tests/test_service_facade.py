import unittest

from institutional_evidence_connectivity.contracts.common import InformationClass, RegistrationOutcome, TransportOutcome
from institutional_evidence_connectivity.contracts.provenance import RawArtifactRef
from institutional_evidence_connectivity.services.acquisition_orchestrator import AcquisitionOrchestrator
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.coverage_service import CoverageService
from institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload, EngineDispatch, EvidenceRegistrationPort, RegistrationReceipt,
)
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from institutional_evidence_connectivity.services.service import InstitutionalEvidenceConnectivityService
from institutional_evidence_connectivity.services.topology_service import InstitutionalTopologyService, MemoryTopologyRepository
from .helpers import NOW, make_capability, make_grant, make_profile, make_request, make_source


class FakeRegistrationPipeline(EvidenceRegistrationPort):
    def register(self, *, request, route, payload):
        return RegistrationReceipt(
            outcome=RegistrationOutcome.REGISTERED,
            registered_evidence_refs=(f"registry:{request.request_id}:{route.route_id}",),
            uea_synchronization_id="uea:sync:proof",
        )


class ServiceFacadeTests(unittest.TestCase):
    def test_topology_plan_acquire_and_coverage_flow(self):
        source = make_source()
        capability = make_capability(source)
        grant = make_grant(source)
        request = make_request()

        repository = MemoryTopologyRepository()
        topology = InstitutionalTopologyService(repository)
        topology.register_profile(make_profile())
        topology.register_source_node(source)

        dispatcher = EngineDispatch()
        artifact = RawArtifactRef(
            artifact_id="raw:1", information_class=InformationClass.SOURCE_OBSERVED_RECORD,
            storage_ref="blob://immutable/raw-1", media_type="application/json", byte_length=25,
            content_hash="sha256:0123456789abcdef", source_native_id="source-row-1", captured_at=NOW,
        )
        dispatcher.register_existing_adapter(
            "provider_reporting_engine", "existing-reporting-adapter:v1",
            lambda req, route, grant: EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.SUCCEEDED,
                availability_state="AVAILABLE",
                requested_scope={"account_ids": ["acct-1"]},
                returned_scope={"account_ids": ["acct-1"]},
                registration_payload={"provider_report_ref": "report-1"},
                raw_artifacts=(artifact,),
                started_at=NOW,
                completed_at=NOW,
                returned_time_scope=req.requirements[0].time_scope,
            ),
        )
        authorization = AuthorizationFacade(clock=lambda: NOW)
        resolver = CapabilityResolver(clock=lambda: NOW)
        planner = RoutePlanner(authorization, resolver, id_factory=lambda: "route-proof-1")
        orchestrator = AcquisitionOrchestrator(
            authorization=authorization, engine_dispatch=dispatcher,
            registration_port=FakeRegistrationPipeline(), id_factory=lambda prefix: f"{prefix}:proof", clock=lambda: NOW,
        )
        service = InstitutionalEvidenceConnectivityService(
            topology=topology, authorization=authorization, capability_resolver=resolver,
            route_planner=planner, acquisition_orchestrator=orchestrator, coverage_service=CoverageService(),
        )

        plan = service.plan_acquisition(request=request, capabilities=(capability,), grants=(grant,))
        self.assertEqual(len(plan.routes), 1)
        result = service.acquire(request=request, plan=plan, grants=(grant,))
        self.assertEqual(result.registration_outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(result.route_results[0].requested_time_scope, request.requirements[0].time_scope)
        self.assertEqual(result.route_results[0].returned_time_scope, request.requirements[0].time_scope)
        self.assertFalse(result.metadata["claim_sufficiency_evaluated"])
        coverage_items = service.coverage_service.items_from_result(request=request, result=result)
        self.assertEqual(len(coverage_items), 1)
        self.assertEqual(coverage_items[0].request_scope, request.scope)
        self.assertEqual(coverage_items[0].requirement_scope, request.requirements[0].scope)
        self.assertEqual(coverage_items[0].registered_evidence_refs, result.registered_evidence_refs)

    def test_acquisition_fails_closed_without_existing_engine_registry_bridge(self):
        service = InstitutionalEvidenceConnectivityService(
            topology=InstitutionalTopologyService(MemoryTopologyRepository()),
            authorization=AuthorizationFacade(clock=lambda: NOW),
            capability_resolver=CapabilityResolver(clock=lambda: NOW),
            route_planner=RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)),
        )
        with self.assertRaises(RuntimeError):
            service.acquire(request=make_request(), plan=None, grants=())


if __name__ == "__main__":
    unittest.main()
