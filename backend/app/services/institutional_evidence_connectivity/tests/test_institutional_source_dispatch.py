"""Regression tests for the institutional-source adapter dispatch family.

These tests prove shared dispatch-contract behavior only. They do not claim a
live institutional API, RawEvidence translator, metric Registry, or app route has
been validated.
"""
import unittest
from datetime import timedelta

from institutional_evidence_connectivity.contracts.capability import SourceMetricCapability
from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    CapabilityEvidenceBasis,
    ContractValidationError,
    HistoryCoverageState,
    MetricPolicy,
    Pillar,
    RegistrationOutcome,
    TransportOutcome,
)
from institutional_evidence_connectivity.contracts.coverage import CoverageItem
from institutional_evidence_connectivity.services.acquisition_orchestrator import AcquisitionOrchestrator
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload,
    EngineDispatch,
    EvidenceRegistrationPort,
    RegistrationReceipt,
    SourceMetricRegistrationReceipt,
)
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from .helpers import NOW, make_capability, make_grant, make_request, make_requirement, make_source


ADAPTER_REF = "institutional-https-json-v1"


class InstitutionalSourceDispatchTests(unittest.TestCase):
    def _capability(self, source, **overrides):
        values = dict(
            acquisition_engines=(),
            dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            transport_methods=("HTTPS_JSON_API",),
            authentication_methods=("BEARER_ENV_REF",),
            evidence_basis=CapabilityEvidenceBasis.SOURCE_DOCUMENTED,
            source_metrics=(SourceMetricCapability(
                metric_key="var_99_1d",
                unit="USD",
                history_start=NOW - timedelta(days=30),
                history_end=NOW,
                history_coverage_state=HistoryCoverageState.BOUNDED,
            ),),
            metadata={"adapter_ref": ADAPTER_REF},
        )
        values.update(overrides)
        return make_capability(source, **values)

    def test_institutional_route_uses_adapter_family_not_a_fifth_engine(self):
        source = make_source("risk-system", "psc-risk", source_category="INSTITUTIONAL_RISK")
        request = make_request(make_requirement(
            requirement_id="risk-exposure",
            pillar_refs=(Pillar.RISK,),
            claim_family="RISK_CONTROLS",
            evidence_family="RISK",
            record_types=("RISK_SNAPSHOT",),
            required_fields=("portfolio_id", "observed_at", "gross_exposure"),
            optional_fields=(),
            source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
            accepted_source_metric_keys=(),
        ))
        grant = make_grant(
            source,
            evidence_families=("RISK",),
            record_types=("RISK_SNAPSHOT",),
            fields=("portfolio_id", "observed_at", "gross_exposure"),
            source_metric_keys=("var_99_1d",),
        )
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW),
            CapabilityResolver(clock=lambda: NOW),
            id_factory=lambda: "route-risk-1",
        ).plan(request=request, sources=(source,), capabilities=(self._capability(source, evidence_families=("RISK",), record_types=("RISK_SNAPSHOT",), fields=("portfolio_id", "observed_at", "gross_exposure")),), grants=(grant,))

        self.assertEqual(len(plan.routes), 1, msg=str(plan.rejections))
        route = plan.routes[0]
        self.assertEqual(route.dispatch_family, AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER)
        self.assertIsNone(route.engine_name)
        self.assertEqual(route.adapter_ref, ADAPTER_REF)
        self.assertEqual(route.connection_id, source.connection_id)
        # Raw-only requirements must not request optional source metrics.
        self.assertEqual(route.requested_metric_keys, ())
        self.assertEqual(route.requested_record_types, ("RISK_SNAPSHOT",))

    def test_dispatch_requires_explicit_institutional_adapter_registration(self):
        source = make_source("risk-system", "psc-risk")
        request = make_request()
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW),
            id_factory=lambda: "route-institutional-dispatch",
        ).plan(
            request=request,
            sources=(source,),
            capabilities=(self._capability(source),),
            grants=(make_grant(source),),
        )
        self.assertEqual(len(plan.routes), 1, msg=str(plan.rejections))
        route = plan.routes[0]
        dispatch = EngineDispatch()
        grant = make_grant(source)
        with self.assertRaisesRegex(RuntimeError, "institutional source adapter bridge is not configured"):
            dispatch.acquire(request, route, grant)

        called = []
        dispatch.register_institutional_source_adapter(
            ADAPTER_REF,
            lambda req, selected_route, selected_grant: called.append(selected_route.route_id) or EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.SUCCEEDED,
                availability_state="AVAILABLE",
                requested_scope={},
                returned_scope={},
                started_at=NOW,
                completed_at=NOW,
            ),
        )
        result = dispatch.acquire(request, route, grant)
        self.assertEqual(result.transport_outcome, TransportOutcome.SUCCEEDED)
        self.assertEqual(called, [route.route_id])
        with self.assertRaises(ContractValidationError):
            dispatch.register_existing_adapter("institutional_source_engine", ADAPTER_REF, lambda *_: None)

    def test_raw_and_metric_requirement_cannot_succeed_when_only_raw_is_registered(self):
        source = make_source("risk-system", "psc-risk")
        requirement = make_requirement(
            requirement_id="risk-with-vaR",
            claim_family="RISK_CONTROLS",
            evidence_family="TRADING_ACTIVITY",
            source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
            accepted_source_metric_keys=("var_99_1d",),
        )
        request = make_request(requirement)
        grant = make_grant(source, source_metric_keys=("var_99_1d",))
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW),
            id_factory=lambda: "route-raw-and-metric",
        ).plan(
            request=request,
            sources=(source,),
            capabilities=(self._capability(source),),
            grants=(grant,),
        )
        self.assertEqual(len(plan.routes), 1, msg=str(plan.rejections))

        dispatch = EngineDispatch()
        dispatch.register_institutional_source_adapter(
            ADAPTER_REF,
            lambda req, route, selected_grant: EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.SUCCEEDED,
                availability_state="AVAILABLE",
                requested_scope={},
                returned_scope={},
                registration_payload=(object(),),
                started_at=NOW,
                completed_at=NOW,
            ),
        )

        class RawOnlyRegistry(EvidenceRegistrationPort):
            def register(self, *, request, route, payload):
                return RegistrationReceipt(
                    outcome=RegistrationOutcome.REGISTERED,
                    registered_evidence_refs=("canonical-risk-record-1",),
                )

        result = AcquisitionOrchestrator(
            authorization=AuthorizationFacade(clock=lambda: NOW),
            engine_dispatch=dispatch,
            registration_port=RawOnlyRegistry(),
            id_factory=lambda prefix: f"{prefix}-raw-and-metric",
            clock=lambda: NOW,
        ).execute(request=request, plan=plan, sources=(source,), grants=(grant,))

        self.assertEqual(result.registration_outcome, RegistrationOutcome.PARTIAL)
        self.assertEqual(result.registered_evidence_refs, ("canonical-risk-record-1",))
        self.assertEqual(result.registered_source_metric_refs, ())
        self.assertIn(
            "REQUIRED_SOURCE_METRICS_NOT_DURABLY_REGISTERED",
            {error.get("reason") for error in result.errors},
        )

    def test_source_metric_registration_receipt_requires_durable_readback(self):
        with self.assertRaisesRegex(ValueError, "durable workspace-scoped readback"):
            SourceMetricRegistrationReceipt(
                outcome=RegistrationOutcome.REGISTERED,
                registered_source_metric_refs=("metric:one",),
                durable_verified=False,
            )
        valid = SourceMetricRegistrationReceipt(
            outcome=RegistrationOutcome.REGISTERED,
            registered_source_metric_refs=("metric:one",),
            durable_verified=True,
        )
        self.assertTrue(valid.durable_verified)

    def test_registered_coverage_requires_raw_or_metric_reference(self):
        with self.assertRaisesRegex(ValueError, "durable evidence or source-metric reference"):
            CoverageItem(
                requirement_id="risk-vs",
                evidence_family="RISK",
                availability_state="AVAILABLE",
                requested=True,
                capability_supported=True,
                access_authorized=True,
                returned=True,
                registered=True,
            )
        metric_coverage = CoverageItem(
            requirement_id="risk-var",
            evidence_family="RISK",
            availability_state="AVAILABLE",
            requested=True,
            capability_supported=True,
            access_authorized=True,
            returned=True,
            registered=True,
            registered_source_metric_refs=("metric:var:1",),
        )
        self.assertEqual(metric_coverage.registered_source_metric_refs, ("metric:var:1",))

    def test_metric_policy_enum_can_distinguish_raw_and_metric_request_shapes(self):
        raw_only = make_requirement(source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED)
        metric_only = make_requirement(
            source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            accepted_source_metric_keys=("var_99_1d",),
            record_types=(),
            required_fields=(),
            optional_fields=(),
        )
        both = make_requirement(
            source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
            accepted_source_metric_keys=("var_99_1d",),
        )
        self.assertEqual(raw_only.source_metric_policy, MetricPolicy.RAW_EVIDENCE_REQUIRED)
        self.assertEqual(metric_only.source_metric_policy, MetricPolicy.SOURCE_METRIC_ACCEPTABLE)
        self.assertEqual(both.source_metric_policy, MetricPolicy.RAW_AND_SOURCE_METRIC)


if __name__ == "__main__":
    unittest.main()
