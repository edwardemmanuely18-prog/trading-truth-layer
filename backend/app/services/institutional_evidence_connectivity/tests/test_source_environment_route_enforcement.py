"""Route-level environment guardrails for institutional-source acquisition.

These tests cover planning, canonical request preparation, execution-time
revalidation and the adapter's persisted-connection pre-read guard. They do not
enable a public HTTP acquisition endpoint or write to any Registry database.
"""
from __future__ import annotations

import unittest
from datetime import timedelta

from institutional_evidence_connectivity.contracts.capability import SourceMetricCapability
from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    AuthorizationDenied,
    CapabilityEvidenceBasis,
    HistoryCoverageState,
    MetricPolicy,
    Pillar,
    RegistrationOutcome,
    TransportOutcome,
)
from institutional_evidence_connectivity.contracts.request import RoutePolicy
from institutional_evidence_connectivity.contracts.source_environment import (
    SourceEnvironmentMode,
    SourceEnvironmentScope,
    source_environment_scope_from_claim_scope,
)
from institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    InstitutionalSourceAcquisitionHandler,
)
from institutional_evidence_connectivity.services.acquisition_orchestrator import AcquisitionOrchestrator
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload,
    EngineDispatch,
    EvidenceRegistrationPort,
    RegistrationReceipt,
)
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from institutional_evidence_connectivity.services.service import InstitutionalEvidenceConnectivityService
from .helpers import NOW, make_capability, make_grant, make_request, make_requirement, make_source

ADAPTER_REF = "institutional-https-json-v1"


def _risk_requirement():
    return make_requirement(
        requirement_id="risk-snapshot",
        pillar_refs=(Pillar.RISK,),
        claim_family="RISK_CONTROLS",
        evidence_family="RISK",
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id", "observed_at", "gross_exposure"),
        optional_fields=(),
        scope=make_requirement().scope,
        time_scope=make_requirement().time_scope.__class__(
            start=NOW - timedelta(days=30), end=NOW
        ),
        source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
        accepted_source_metric_keys=(),
    )


def _risk_source(source_id: str, environment: str):
    return make_source(
        source_id,
        f"psc-{source_id}",
        source_category="INSTITUTIONAL_RISK",
        metadata={
            "source_kind": "INSTITUTIONAL_SYSTEM",
            "institutional_source_environment": environment,
            "institutional_source_environment_label": environment,
        },
    )


def _risk_capability(source):
    return make_capability(
        source,
        evidence_families=("RISK",),
        record_types=("RISK_SNAPSHOT",),
        fields=("portfolio_id", "observed_at", "gross_exposure"),
        acquisition_engines=(),
        transport_methods=("HTTPS_JSON_API",),
        authentication_methods=("NONE",),
        state="AVAILABLE",
        evidence_basis=CapabilityEvidenceBasis.SOURCE_DOCUMENTED,
        source_metrics=(SourceMetricCapability(
            metric_key="var_99_1d",
            unit="USD",
            history_start=NOW - timedelta(days=365),
            history_end=NOW,
            history_coverage_state=HistoryCoverageState.BOUNDED,
        ),),
        metadata={"adapter_ref": ADAPTER_REF},
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )


def _risk_grant(source, *, operations=("READ_EVIDENCE",)):
    return make_grant(
        source,
        operations=operations,
        evidence_families=("RISK",),
        record_types=("RISK_SNAPSHOT",),
        fields=("portfolio_id", "observed_at", "gross_exposure"),
        source_metric_keys=("var_99_1d",),
    )


def _scope(mode="INCLUDE", values=("PRODUCTION",)):
    return SourceEnvironmentScope(SourceEnvironmentMode(mode), tuple(values))


class SourceEnvironmentRouteEnforcementTests(unittest.TestCase):
    def _plan(self, sources, scope):
        request = make_request(
            requirement=_risk_requirement(),
            source_environment_scope=scope,
            route_policy=RoutePolicy(),
        )
        capabilities = tuple(_risk_capability(source) for source in sources)
        grants = tuple(_risk_grant(source) for source in sources)
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW),
            CapabilityResolver(clock=lambda: NOW),
            id_factory=iter(f"route-{i}" for i in range(20)).__next__,
        ).plan(request=request, sources=sources, capabilities=capabilities, grants=grants)
        return request, plan, grants

    def test_production_only_boundary_excludes_demo_before_route_creation(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        demo = _risk_source("risk-demo", "DEMO")
        _request, plan, _grants = self._plan((prod, demo), _scope("INCLUDE", ("PROD",)))
        self.assertEqual([route.source_node_id for route in plan.routes], ["risk-prod"])
        self.assertTrue(any(
            rejection.source_node_id == "risk-demo"
            and "SOURCE_ENVIRONMENT_OUTSIDE_INCLUDE_SCOPE" in rejection.reason_codes
            for rejection in plan.rejections
        ))

    def test_explicit_mixed_environment_scope_routes_only_enumerated_sources(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        demo = _risk_source("risk-demo", "DEMO")
        test = _risk_source("risk-test", "TEST")
        _request, plan, _grants = self._plan(
            (prod, demo, test), _scope("INCLUDE", ("PRODUCTION", "DEMO"))
        )
        self.assertEqual({route.source_node_id for route in plan.routes}, {"risk-prod", "risk-demo"})
        self.assertNotIn("risk-test", {route.source_node_id for route in plan.routes})

    def test_absent_environment_boundary_preserves_existing_routing_behavior(self):
        demo = _risk_source("risk-demo", "DEMO")
        request = make_request(requirement=_risk_requirement(), source_environment_scope=None)
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)
        ).plan(
            request=request,
            sources=(demo,),
            capabilities=(_risk_capability(demo),),
            grants=(_risk_grant(demo),),
        )
        self.assertEqual([route.source_node_id for route in plan.routes], ["risk-demo"])
        self.assertIsNone(plan.routes[0].requested_scope["source_environment_scope"])

    def test_unknown_environment_fails_closed_for_explicit_boundary(self):
        unknown = _risk_source("risk-unknown", "UNKNOWN")
        _request, plan, _grants = self._plan((unknown,), _scope("INCLUDE", ("PRODUCTION",)))
        self.assertEqual(plan.routes, ())
        self.assertIn("risk-snapshot", plan.unrouteable_requirement_ids)
        self.assertTrue(any("SOURCE_ENVIRONMENT_UNRESOLVED" in item.reason_codes for item in plan.rejections))

    def test_unknown_can_only_be_allowed_by_explicit_include_unknown(self):
        unknown = _risk_source("risk-unknown", "UNKNOWN")
        _request, strict_plan, _grants = self._plan((unknown,), _scope("INCLUDE", ("PRODUCTION",)))
        _request, explicit_plan, _grants = self._plan((unknown,), _scope("INCLUDE", ("UNKNOWN",)))
        self.assertEqual(strict_plan.routes, ())
        self.assertEqual([route.source_node_id for route in explicit_plan.routes], ["risk-unknown"])

    def test_exclusion_scope_blocks_demo_and_unknown_but_keeps_production(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        demo = _risk_source("risk-demo", "DEMO")
        unknown = _risk_source("risk-unknown", "UNKNOWN")
        _request, plan, _grants = self._plan(
            (prod, demo, unknown), _scope("EXCLUDE", ("DEMO", "TEST"))
        )
        self.assertEqual([route.source_node_id for route in plan.routes], ["risk-prod"])

    def test_broker_account_environment_is_not_filtered_as_institutional_environment(self):
        broker = make_source(
            "broker-demo-account",
            "psc-broker-demo",
            source_category="TRADING",
            metadata={"account_environment": "DEMO", "provider": "broker"},
        )
        cap = make_capability(
            broker,
            evidence_families=("RISK",), record_types=("RISK_SNAPSHOT",),
            fields=("portfolio_id", "observed_at", "gross_exposure"),
        )
        grant = make_grant(
            broker,
            evidence_families=("RISK",), record_types=("RISK_SNAPSHOT",),
            fields=("portfolio_id", "observed_at", "gross_exposure"),
        )
        request = make_request(requirement=_risk_requirement(), source_environment_scope=_scope())
        plan = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)).plan(
            request=request, sources=(broker,), capabilities=(cap,), grants=(grant,)
        )
        self.assertEqual([route.source_node_id for route in plan.routes], ["broker-demo-account"])

    def test_claim_scope_mapper_uses_canonical_server_scope_values(self):
        scope = source_environment_scope_from_claim_scope({
            "boundaries": [{
                "boundary_type": "SOURCE_ENVIRONMENT",
                "mode": "INCLUDE",
                "values": ["PROD", "DEMO"],
            }]
        })
        self.assertIsNotNone(scope)
        self.assertEqual(scope.values, ("PRODUCTION", "DEMO"))
        self.assertTrue(scope.allows("LIVE"))
        self.assertFalse(scope.allows("STAGING"))

    def test_service_claim_route_resolves_canonical_scope_before_planning(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        demo = _risk_source("risk-demo", "DEMO")
        request = make_request(requirement=_risk_requirement(), claim_ref="claim:17")

        class Topology:
            def get_topology(self, workspace_id, profile_id):
                return (prod, demo), ()

        planner = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW))
        service = InstitutionalEvidenceConnectivityService(
            topology=Topology(),
            authorization=AuthorizationFacade(clock=lambda: NOW),
            capability_resolver=CapabilityResolver(clock=lambda: NOW),
            route_planner=planner,
        )
        grants = (_risk_grant(prod, operations=("ACQUIRE_EVIDENCE",)), _risk_grant(demo, operations=("ACQUIRE_EVIDENCE",)))
        capabilities = (_risk_capability(prod), _risk_capability(demo))
        with self.assertRaisesRegex(ValueError, "persisted canonical UCS scope"):
            service.plan_acquisition(request=request, capabilities=capabilities, grants=grants)

        prepared, plan = service.plan_claim_acquisition(
            request=request,
            canonical_claim_scope={"boundaries": [{
                "boundary_type": "SOURCE_ENVIRONMENT", "mode": "INCLUDE", "values": ["PRODUCTION"],
            }]},
            capabilities=capabilities,
            grants=grants,
        )
        self.assertTrue(prepared.canonical_claim_scope_resolved)
        self.assertEqual(prepared.source_environment_scope.values, ("PRODUCTION",))
        self.assertEqual([route.source_node_id for route in plan.routes], ["risk-prod"])

    def test_orchestrator_rechecks_environment_before_dispatch_if_topology_changes(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        demo_same_node = _risk_source("risk-prod", "DEMO")
        request, plan, grants = self._plan((prod,), _scope())
        called = []
        dispatch = EngineDispatch()
        dispatch.register_institutional_source_adapter(
            ADAPTER_REF,
            lambda req, route, grant: called.append(route.route_id) or EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.SUCCEEDED,
                availability_state="AVAILABLE", requested_scope={}, returned_scope={},
            ),
        )

        class Registry(EvidenceRegistrationPort):
            def register(self, *, request, route, payload):
                return RegistrationReceipt()

        orchestrator = AcquisitionOrchestrator(
            authorization=AuthorizationFacade(clock=lambda: NOW),
            engine_dispatch=dispatch,
            registration_port=Registry(),
            clock=lambda: NOW,
        )
        with self.assertRaisesRegex(AuthorizationDenied, "environment changed after route planning"):
            orchestrator.execute(request=request, plan=plan, sources=(demo_same_node,), grants=grants)
        self.assertEqual(called, [])

    def test_claim_scope_to_dispatch_and_registration_end_to_end_uses_only_allowed_environment(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        demo = _risk_source("risk-demo", "DEMO")
        called = []
        request = make_request(requirement=_risk_requirement(), claim_ref="claim:production-only")

        class Topology:
            def get_topology(self, workspace_id, profile_id):
                return (prod, demo), ()

        dispatch = EngineDispatch()
        dispatch.register_institutional_source_adapter(
            ADAPTER_REF,
            lambda req, route, grant: called.append(route.source_node_id) or EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.SUCCEEDED,
                availability_state="AVAILABLE",
                requested_scope={"institutional_source_environment": route.metadata.get("institutional_source_environment")},
                returned_scope={"portfolio_ids": ["portfolio-1"]},
                registration_payload=(object(),),
                raw_artifacts=(),
                source_metrics=(),
            ),
        )

        class Registry(EvidenceRegistrationPort):
            def register(self, *, request, route, payload):
                return RegistrationReceipt(
                    outcome=RegistrationOutcome.REGISTERED,
                    registered_evidence_refs=(f"registry:{route.source_node_id}:snapshot-1",),
                )

        authorization = AuthorizationFacade(clock=lambda: NOW)
        resolver = CapabilityResolver(clock=lambda: NOW)
        planner = RoutePlanner(authorization, resolver)
        orchestrator = AcquisitionOrchestrator(
            authorization=authorization,
            engine_dispatch=dispatch,
            registration_port=Registry(),
            clock=lambda: NOW,
        )
        service = InstitutionalEvidenceConnectivityService(
            topology=Topology(),
            authorization=authorization,
            capability_resolver=resolver,
            route_planner=planner,
            acquisition_orchestrator=orchestrator,
        )
        prepared, plan = service.plan_claim_acquisition(
            request=request,
            canonical_claim_scope={"boundaries": [{
                "boundary_type": "SOURCE_ENVIRONMENT", "mode": "INCLUDE", "values": ["PRODUCTION"],
            }]},
            capabilities=(_risk_capability(prod), _risk_capability(demo)),
            grants=(_risk_grant(prod, operations=("ACQUIRE_EVIDENCE",)), _risk_grant(demo, operations=("ACQUIRE_EVIDENCE",))),
        )
        result = service.acquire(
            request=prepared,
            plan=plan,
            grants=(_risk_grant(prod, operations=("ACQUIRE_EVIDENCE",)), _risk_grant(demo, operations=("ACQUIRE_EVIDENCE",))),
        )
        self.assertEqual(called, ["risk-prod"])
        self.assertEqual(result.registered_evidence_refs, ("registry:risk-prod:snapshot-1",))
        self.assertEqual(result.registration_outcome.value, "REGISTERED")
        self.assertNotIn("risk-demo", called)
        self.assertTrue(prepared.canonical_claim_scope_resolved)

    def test_discovered_connection_requires_persisted_successful_health_test(self):
        prod = _risk_source("risk-discovered", "PRODUCTION")
        request, plan, grants = self._plan((prod,), _scope())
        route = plan.routes[0]
        connection = {
            "system_connection_id": route.connection_id,
            "workspace_id": request.workspace_id,
            "institutional_profile_id": request.institutional_profile_id,
            "source_node_id": route.source_node_id,
            "psc_id": route.psc_id,
            "system_key": "RISK_DISCOVERED",
            "system_name": "Risk Discovered",
            "state": "CAPABILITIES_DISCOVERED",
            "last_test_at": NOW,
            "last_http_status": 200,
            "last_error_code": None,
            "auth_mode": "NONE",
            "environment": "PRODUCTION",
            "base_url": "https://risk.example.test",
            "acquisition_path": "/api/v1/ttl/acquire",
            "expected_schema_version": "risk-v1",
            # The adapter requires successful discovery to have pinned the
            # API-declared source system ID before it may dispatch acquisition.
            "discovered_capabilities_json": {"system_id": "risk-discovered"},
        }
        transport_called = []

        def stop_at_transport(*args, **kwargs):
            transport_called.append(True)
            raise RuntimeError("transport stub reached")

        handler = InstitutionalSourceAcquisitionHandler(
            connection_resolver=lambda workspace_id, profile_id, connection_id: connection,
            raw_evidence_adapter=None,
            acquire_fn=stop_at_transport,
            clock=lambda: NOW,
        )
        result = handler(request, route, grants[0])
        # The adapter intentionally converts transport exceptions into a bounded
        # failed acquisition result; reaching the stub proves the persisted health
        # evidence permitted dispatch without asserting acquisition success.
        self.assertEqual(transport_called, [True])
        self.assertEqual(result.availability_state, "EXTRACTION_FAILED")

    def test_discovered_connection_without_successful_health_proof_is_rejected_before_http(self):
        prod = _risk_source("risk-unhealthy-discovered", "PRODUCTION")
        request, plan, grants = self._plan((prod,), _scope())
        route = plan.routes[0]
        connection = {
            "system_connection_id": route.connection_id,
            "workspace_id": request.workspace_id,
            "institutional_profile_id": request.institutional_profile_id,
            "source_node_id": route.source_node_id,
            "psc_id": route.psc_id,
            "system_key": "RISK_UNHEALTHY_DISCOVERED",
            "system_name": "Risk Unhealthy Discovered",
            "state": "CAPABILITIES_DISCOVERED",
            "last_test_at": None,
            "last_http_status": None,
            "last_error_code": None,
            "auth_mode": "NONE",
            "environment": "PRODUCTION",
            "base_url": "https://risk.example.test",
            "acquisition_path": "/api/v1/ttl/acquire",
            "expected_schema_version": "risk-v1",
        }
        transport_called = []
        handler = InstitutionalSourceAcquisitionHandler(
            connection_resolver=lambda workspace_id, profile_id, connection_id: connection,
            raw_evidence_adapter=None,
            acquire_fn=lambda *args, **kwargs: transport_called.append(True),
            clock=lambda: NOW,
        )
        with self.assertRaisesRegex(AuthorizationDenied, "lacks a successful persisted connection-test result"):
            handler(request, route, grants[0])
        self.assertEqual(transport_called, [])

    def test_adapter_rechecks_persisted_connection_environment_before_http_read(self):
        prod = _risk_source("risk-prod", "PRODUCTION")
        request, plan, grants = self._plan((prod,), _scope())
        route = plan.routes[0]
        grant = grants[0]
        called = []
        connection = {
            "system_connection_id": route.connection_id,
            "workspace_id": request.workspace_id,
            "institutional_profile_id": request.institutional_profile_id,
            "source_node_id": route.source_node_id,
            "psc_id": route.psc_id,
            "system_key": "RISK_PROD",
            "system_name": "Risk Production",
            "state": "HEALTHY",
            "auth_mode": "NONE",
            "environment": "DEMO",  # stale route targets production; persisted config now says demo
            "base_url": "https://risk.example.test",
            "acquisition_path": "/api/v1/ttl/acquire",
            "expected_schema_version": "1.0",
        }
        handler = InstitutionalSourceAcquisitionHandler(
            connection_resolver=lambda workspace_id, profile_id, connection_id: connection,
            raw_evidence_adapter=None,
            acquire_fn=lambda *args, **kwargs: called.append(True),
            clock=lambda: NOW,
        )
        with self.assertRaisesRegex(AuthorizationDenied, "environment changed after route planning"):
            handler(request, route, grant)
        self.assertEqual(called, [])


if __name__ == "__main__":
    unittest.main()
