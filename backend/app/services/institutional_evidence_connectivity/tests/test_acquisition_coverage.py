import unittest
from dataclasses import replace
from datetime import timedelta

from institutional_evidence_connectivity.contracts.common import (
    AcquisitionPurpose, InformationClass, RegistrationOutcome, TransportOutcome,
)
from institutional_evidence_connectivity.contracts.coverage import CoverageItem
from institutional_evidence_connectivity.contracts.provenance import RawArtifactRef
from institutional_evidence_connectivity.services.acquisition_orchestrator import AcquisitionOrchestrator
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.coverage_service import CoverageService
from institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload, EngineDispatch, EvidenceRegistrationPort, RegistrationReceipt,
)
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from .helpers import NOW, make_capability, make_grant, make_request, make_source


class FakeRegistryPipeline(EvidenceRegistrationPort):
    def __init__(self, refs=("registry-evidence-1",), outcome=RegistrationOutcome.REGISTERED):
        self.refs = refs
        self.outcome = outcome
        self.calls = 0

    def register(self, *, request, route, payload):
        self.calls += 1
        return RegistrationReceipt(
            outcome=self.outcome,
            registered_evidence_refs=self.refs,
            uea_synchronization_id="uea-sync-1",
        )


class AcquisitionCoverageTests(unittest.TestCase):
    def setUp(self):
        self.source = make_source()
        self.capability = make_capability(self.source)
        self.grant = make_grant(self.source)
        self.request = make_request()
        self.authorization = AuthorizationFacade(clock=lambda: NOW)
        self.plan = RoutePlanner(
            self.authorization, CapabilityResolver(clock=lambda: NOW), id_factory=lambda: "route-1"
        ).plan(
            request=self.request,
            sources=(self.source,),
            capabilities=(self.capability,),
            grants=(self.grant,),
        )

    def _dispatcher(self, *, include_payload=True):
        dispatcher = EngineDispatch()
        artifact = RawArtifactRef(
            artifact_id="artifact-1", information_class=InformationClass.SOURCE_OBSERVED_RECORD,
            storage_ref="blob://raw/artifact-1", media_type="application/json", byte_length=42,
            content_hash="sha256:abcedf", source_native_id="source-row-1", captured_at=NOW,
        )
        def handler(request, route, grant):
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.SUCCEEDED,
                availability_state="AVAILABLE",
                requested_scope={"account_ids": ["acct-1"]},
                returned_scope={"account_ids": ["acct-1"]},
                registration_payload={"raw_evidence": [{"id": "source-row-1"}]} if include_payload else None,
                raw_artifacts=(artifact,) if include_payload else (),
                started_at=NOW,
                completed_at=NOW,
            )
        dispatcher.register_existing_adapter("provider_reporting_engine", "existing-reporting-adapter:v1", handler)
        return dispatcher

    def test_end_to_end_contract_distinguishes_transport_and_registration(self):
        pipeline = FakeRegistryPipeline()
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization,
            engine_dispatch=self._dispatcher(),
            registration_port=pipeline,
            id_factory=lambda prefix: f"{prefix}-1",
            clock=lambda: NOW,
        )
        result = orchestrator.execute(
            request=self.request, plan=self.plan, sources=(self.source,), grants=(self.grant,)
        )
        self.assertEqual(result.transport_outcome, TransportOutcome.SUCCEEDED)
        self.assertEqual(result.registration_outcome, RegistrationOutcome.REGISTERED)
        self.assertEqual(result.registered_evidence_refs, ("registry-evidence-1",))
        self.assertEqual(result.route_results[0].metadata["uea_synchronization_id"], "uea-sync-1")
        self.assertFalse(result.metadata["claim_sufficiency_evaluated"])
        self.assertEqual(pipeline.calls, 1)

    def test_successful_transport_without_registerable_payload_is_not_registration_success(self):
        pipeline = FakeRegistryPipeline(refs=(), outcome=RegistrationOutcome.NOT_ATTEMPTED)
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization,
            engine_dispatch=self._dispatcher(include_payload=False),
            registration_port=pipeline,
            id_factory=lambda prefix: f"{prefix}-2",
            clock=lambda: NOW,
        )
        result = orchestrator.execute(
            request=self.request, plan=self.plan, sources=(self.source,), grants=(self.grant,)
        )
        self.assertEqual(result.transport_outcome, TransportOutcome.SUCCEEDED)
        # A successful connection/transport with none of the raw evidence required
        # by the claim must not remain merely NOT_ATTEMPTED at the result layer.
        self.assertEqual(result.registration_outcome, RegistrationOutcome.FAILED)
        self.assertEqual(result.registered_evidence_refs, ())
        self.assertEqual(pipeline.calls, 0)
        self.assertIn(
            "REQUIRED_RAW_EVIDENCE_NOT_DURABLY_REGISTERED",
            {error.get("reason") for error in result.errors},
        )

    def test_grant_is_rechecked_at_execution_not_trusted_from_route_plan(self):
        grant = make_grant(self.source, expires_at=NOW + timedelta(minutes=1))
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW), id_factory=lambda: "route-time-check"
        ).plan(
            request=self.request, sources=(self.source,), capabilities=(self.capability,), grants=(grant,)
        )
        orchestrator = AcquisitionOrchestrator(
            authorization=AuthorizationFacade(clock=lambda: NOW + timedelta(minutes=2)),
            engine_dispatch=self._dispatcher(),
            registration_port=FakeRegistryPipeline(),
            clock=lambda: NOW + timedelta(minutes=2),
        )
        with self.assertRaises(PermissionError):
            orchestrator.execute(request=self.request, plan=plan, sources=(self.source,), grants=(grant,))

    def test_claim_scoped_execution_requires_acquire_operation_at_execution(self):
        claim_request = replace(
            self.request,
            claim_ref="claim:execution-authorization",
            canonical_claim_scope_resolved=True,
        )
        acquisition_grant = make_grant(
            self.source, operations=("ACQUIRE_EVIDENCE",)
        )
        plan = RoutePlanner(
            self.authorization,
            CapabilityResolver(clock=lambda: NOW),
            id_factory=lambda: "route-claim-operation",
        ).plan(
            request=claim_request,
            sources=(self.source,),
            capabilities=(self.capability,),
            grants=(acquisition_grant,),
            operation="ACQUIRE_EVIDENCE",
        )
        self.assertEqual(len(plan.routes), 1)

        # Simulate a read-only grant being substituted after planning.
        read_only_grant = make_grant(
            self.source, operations=("READ_EVIDENCE",)
        )
        pipeline = FakeRegistryPipeline()
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization,
            engine_dispatch=self._dispatcher(),
            registration_port=pipeline,
            clock=lambda: NOW,
        )

        with self.assertRaises(PermissionError):
            orchestrator.execute(
                request=claim_request,
                plan=plan,
                sources=(self.source,),
                grants=(read_only_grant,),
            )

        self.assertEqual(pipeline.calls, 0)
    def test_connection_test_never_runs_through_evidence_acquisition(self):
        request = replace(self.request, purpose=AcquisitionPurpose.CONNECTION_TEST)
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization,
            engine_dispatch=self._dispatcher(),
            registration_port=FakeRegistryPipeline(),
        )
        with self.assertRaises(ValueError):
            orchestrator.execute(request=request, plan=replace(self.plan, request_id=request.request_id), sources=(self.source,), grants=(self.grant,))

    def test_coverage_includes_requirement_with_no_authorized_route(self):
        request = make_request(allow_partial_results=True)
        plan = RoutePlanner(
            self.authorization, CapabilityResolver(clock=lambda: NOW), id_factory=lambda: "unused-route"
        ).plan(request=request, sources=(self.source,), capabilities=(self.capability,), grants=())
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization, engine_dispatch=self._dispatcher(),
            registration_port=FakeRegistryPipeline(), id_factory=lambda prefix: f"{prefix}-no-route",
            clock=lambda: NOW,
        )
        result = orchestrator.execute(request=request, plan=plan, sources=(self.source,), grants=())
        items = CoverageService().items_from_result(request=request, result=result)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].availability_state, "NOT_OBSERVED")
        self.assertFalse(items[0].returned)
        self.assertIn("NO_GRANT_FOR_SOURCE", items[0].reason_codes)
        self.assertNotIn("NO_ROUTE_PLANNED", items[0].reason_codes)

    def test_coverage_rejects_cross_profile_result(self):
        from dataclasses import replace
        pipeline = FakeRegistryPipeline()
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization, engine_dispatch=self._dispatcher(),
            registration_port=pipeline, id_factory=lambda prefix: f"{prefix}-profile", clock=lambda: NOW,
        )
        result = orchestrator.execute(request=self.request, plan=self.plan, sources=(self.source,), grants=(self.grant,))
        wrong_profile = replace(result, institutional_profile_id="another-institution")
        with self.assertRaises(ValueError):
            CoverageService().items_from_result(request=self.request, result=wrong_profile)

    def test_dispatch_rejects_new_engine(self):
        dispatcher = EngineDispatch()
        with self.assertRaises(ValueError):
            dispatcher.register_existing_adapter("custom_fifth_engine", "custom-adapter:v1", lambda request, route, grant: None)

    def test_coverage_aggregates_requirement_count_not_route_row_count(self):
        item_a = CoverageItem(
            requirement_id="trading-records", evidence_family="TRADING_ACTIVITY", availability_state="AVAILABLE",
            requested=True, capability_supported=True, access_authorized=True, returned=True, registered=True,
            registered_evidence_refs=("ev-1",), source_node_id="source-a", route_id="route-a",
        )
        item_b = CoverageItem(
            requirement_id="trading-records", evidence_family="TRADING_ACTIVITY", availability_state="NOT_OBSERVED",
            requested=True, capability_supported=True, access_authorized=True, returned=False, registered=False,
            reason_codes=("SOURCE_TIMEOUT",), source_node_id="source-b", route_id="route-b",
        )
        snapshot = CoverageService(id_factory=lambda: "coverage-1").build_snapshot(
            request=self.request, items=(item_a, item_b), run_id="run-1"
        )
        summary = snapshot.summary()
        self.assertEqual(summary["requirements_requested"], 1)
        self.assertEqual(summary["requirements_registered"], 1)
        self.assertEqual(summary["coverage_item_count"], 2)
        self.assertNotIn("verification_verdict", summary)

    def test_coverage_counts_or_alternatives_once_and_keeps_branch_gaps_visible(self):
        item_a = CoverageItem(
            requirement_id="trading-records",
            evidence_family="TRADING_ACTIVITY",
            availability_state="NOT_OBSERVED",
            requested=True,
            capability_supported=False,
            access_authorized=False,
            returned=False,
            registered=False,
            expected_fields=("trade_id", "account_id"),
            expected_record_types=("TRADE",),
            reason_codes=("SOURCE_PROFILE_MISMATCH",),
            proof_alternative_group_id="financial:valuation",
            proof_alternative_id="institution-a",
        )
        item_b = CoverageItem(
            requirement_id="trading-records",
            evidence_family="TRADING_ACTIVITY",
            availability_state="AVAILABLE",
            requested=True,
            capability_supported=True,
            access_authorized=True,
            returned=True,
            registered=True,
            expected_fields=("trade_id", "account_id"),
            observed_fields=("trade_id", "account_id"),
            expected_record_types=("TRADE",),
            observed_record_types=("TRADE",),
            registered_evidence_refs=("registry-evidence-b",),
            proof_alternative_group_id="financial:valuation",
            proof_alternative_id="institution-b",
        )
        snapshot = CoverageService(id_factory=lambda: "coverage-or").build_snapshot(
            request=self.request,
            items=(item_a, item_b),
        )

        summary = snapshot.summary()
        self.assertEqual(summary["requirement_count"], 1)
        self.assertEqual(summary["requirements_registered"], 1)
        self.assertEqual(summary["proof_alternative_count"], 2)
        self.assertEqual(summary["proof_alternatives_registered"], 1)
        self.assertEqual(summary["proof_alternatives_with_known_gaps"], 1)
        self.assertEqual(summary["requirements_with_known_gaps"], 0)

    def test_combined_proof_coverage_requires_raw_and_metric_registration(self):
        shared = dict(
            requirement_id="trading-records",
            evidence_family="TRADING_ACTIVITY",
            availability_state="AVAILABLE",
            requested=True,
            capability_supported=True,
            access_authorized=True,
            returned=True,
            expected_fields=("trade_id", "account_id"),
            observed_fields=("trade_id", "account_id"),
            expected_record_types=("TRADE",),
            observed_record_types=("TRADE",),
            registered_evidence_refs=("registry-raw-evidence",),
            source_metric_policy="RAW_AND_SOURCE_METRIC",
            required_source_metric_keys=("portfolio_nav",),
            source_metric_keys=("portfolio_nav",),
            proof_alternative_group_id="financial:valuation-combined",
            proof_alternative_id="institution-c-raw-and-metric",
        )
        raw_only = CoverageItem(
            **shared,
            registered=True,
            registered_source_metric_refs=(),
        )
        complete = CoverageItem(
            **{**shared, "proof_alternative_id": "institution-d-raw-and-metric"},
            registered=True,
            registered_source_metric_refs=("registry-source-metric",),
        )

        raw_only_snapshot = CoverageService(id_factory=lambda: "coverage-raw-only").build_snapshot(
            request=self.request,
            items=(raw_only,),
        )
        complete_snapshot = CoverageService(id_factory=lambda: "coverage-combined").build_snapshot(
            request=self.request,
            items=(complete,),
        )

        self.assertEqual(raw_only_snapshot.summary()["requirements_registered"], 0)
        self.assertEqual(complete_snapshot.summary()["requirements_registered"], 1)

    def test_coverage_projection_preserves_per_route_errors_and_refs(self):
        pipeline = FakeRegistryPipeline()
        orchestrator = AcquisitionOrchestrator(
            authorization=self.authorization, engine_dispatch=self._dispatcher(),
            registration_port=pipeline, id_factory=lambda prefix: f"{prefix}-3", clock=lambda: NOW,
        )
        result = orchestrator.execute(request=self.request, plan=self.plan, sources=(self.source,), grants=(self.grant,))
        service = CoverageService(id_factory=lambda: "coverage-2")
        items = service.items_from_result(request=self.request, result=result)
        snapshot = service.build_snapshot(request=self.request, items=items, run_id=result.run_id)
        self.assertEqual(items[0].source_node_id, "source-a")
        self.assertEqual(items[0].registered_evidence_refs, ("registry-evidence-1",))
        self.assertEqual(snapshot.summary()["requirements_registered"], 1)


if __name__ == "__main__":
    unittest.main()
