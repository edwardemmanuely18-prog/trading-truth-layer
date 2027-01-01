import unittest
from datetime import timedelta

from institutional_evidence_connectivity.contracts.capability import SourceMetricCapability
from institutional_evidence_connectivity.contracts.common import CapabilityEvidenceBasis, MetricPolicy, RouteSelectionMode
from institutional_evidence_connectivity.contracts.request import RoutePolicy
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from .helpers import NOW, make_capability, make_grant, make_request, make_requirement, make_source


class CapabilityRoutingTests(unittest.TestCase):
    def test_full_raw_capability_is_eligible(self):
        req = make_requirement()
        result = CapabilityResolver(clock=lambda: NOW).evaluate(req, make_capability(), allow_declared=False)
        self.assertTrue(result.eligible)
        self.assertEqual(result.match_state, "MATCH")
        self.assertEqual(result.missing_fields, ())

    def test_raw_requirement_rejects_missing_field(self):
        req = make_requirement()
        capability = make_capability(fields=("trade_id",))
        result = CapabilityResolver(clock=lambda: NOW).evaluate(req, capability)
        self.assertFalse(result.eligible)
        self.assertIn("REQUIRED_FIELDS_NOT_SUPPORTED", result.reason_codes)

    def test_institutional_adapter_requires_explicit_granularity_declaration(self):
        from institutional_evidence_connectivity.contracts.common import AcquisitionDispatchFamily

        capability = make_capability(
            acquisition_engines=(),
            dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            metadata={"adapter_ref": "institutional-https-json-v1"},
            granularities=(),
        )
        result = CapabilityResolver(clock=lambda: NOW).evaluate(make_requirement(granularity="transaction"), capability)
        self.assertFalse(result.eligible)
        self.assertIn("REQUIRED_GRANULARITY_NOT_DECLARED", result.reason_codes)

    def test_institutional_adapter_rejects_unsupported_declared_granularity(self):
        from institutional_evidence_connectivity.contracts.common import AcquisitionDispatchFamily

        capability = make_capability(
            acquisition_engines=(),
            dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            metadata={"adapter_ref": "institutional-https-json-v1"},
            granularities=("daily",),
        )
        result = CapabilityResolver(clock=lambda: NOW).evaluate(make_requirement(granularity="transaction"), capability)
        self.assertFalse(result.eligible)
        self.assertIn("REQUIRED_GRANULARITY_NOT_SUPPORTED", result.reason_codes)

    def test_source_metric_can_alternative_only_with_explicit_metric_key(self):
        req = make_requirement(
            required_fields=("account_id", "risk_value"),
            source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            accepted_source_metric_keys=("source_var_95",),
        )
        cap = make_capability(
            fields=("account_id",),
            source_metrics=(SourceMetricCapability(
                metric_key="source_var_95", unit="USD", methodology_name="Historical Simulation",
                history_start=NOW - timedelta(days=365), history_end=NOW,
            ),),
        )
        result = CapabilityResolver(clock=lambda: NOW).evaluate(req, cap)
        self.assertTrue(result.eligible)
        self.assertIn("risk_value", result.missing_fields)
        self.assertIn("REQUIRED_FIELDS_NOT_SUPPORTED", result.reason_codes)
        self.assertTrue(result.eligible, "accepted source metric should satisfy this requirement alternative without hiding the raw-field gap")

    def test_source_metric_policy_without_explicit_metric_key_is_rejected_at_contract_boundary(self):
        from institutional_evidence_connectivity.contracts.common import ContractValidationError
        with self.assertRaises(ContractValidationError):
            make_requirement(source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE, accepted_source_metric_keys=())

    def test_unknown_historical_coverage_requires_explicit_partial_history_policy(self):
        capability = make_capability(historical_start=None, historical_end=None)
        strict = CapabilityResolver(clock=lambda: NOW).evaluate(make_requirement(), capability)
        self.assertFalse(strict.eligible)
        self.assertIn("SOURCE_HISTORICAL_COVERAGE_UNKNOWN", strict.reason_codes)
        partial = CapabilityResolver(clock=lambda: NOW).evaluate(
            make_requirement(), capability, allow_partial_history=True
        )
        self.assertTrue(partial.eligible)
        self.assertIn("SOURCE_HISTORICAL_COVERAGE_UNKNOWN", partial.limitations)

    def test_declared_not_requested_capability_requires_explicit_policy_permission(self):
        # IEC discovery persists source-declared profiles as NOT_REQUESTED. They
        # remain ineligible by default and may only participate in planning when
        # the request policy explicitly permits declared capability reliance.
        cap = make_capability(
            evidence_basis=CapabilityEvidenceBasis.DECLARED,
            state="NOT_REQUESTED",
        )
        result = CapabilityResolver(clock=lambda: NOW).evaluate(make_requirement(), cap)
        self.assertFalse(result.eligible)
        self.assertIn("CAPABILITY_NOT_AVAILABLE", result.reason_codes)
        allowed = CapabilityResolver(clock=lambda: NOW).evaluate(
            make_requirement(), cap, allow_declared=True
        )
        self.assertTrue(allowed.eligible)
        self.assertNotIn("CAPABILITY_NOT_AVAILABLE", allowed.reason_codes)

    def test_historical_gap_is_rejected_unless_partial_history_allowed(self):
        req = make_requirement(time_scope=make_requirement().time_scope.__class__(start=NOW - timedelta(days=400), end=NOW))
        cap = make_capability(historical_start=NOW - timedelta(days=365))
        strict = CapabilityResolver(clock=lambda: NOW).evaluate(req, cap)
        self.assertFalse(strict.eligible)
        partial = CapabilityResolver(clock=lambda: NOW).evaluate(req, cap, allow_partial_history=True)
        self.assertTrue(partial.eligible)
        self.assertTrue(any("SOURCE_HISTORY_STARTS_AFTER_REQUESTED_PERIOD" in lim for lim in partial.limitations))

    def test_source_qualified_profile_revision_matches_as_an_integer_and_fails_closed(self):
        source = make_source()
        requirement = make_requirement(
            source_profile_id="psc-profile-risk-v2",
            source_evidence_profile_version=2,
            source_schema_version="risk-schema-v4",
            source_adapter_ref="institutional-risk-adapter:v2",
        )
        matching = make_capability(
            source,
            dispatch_family="INSTITUTIONAL_SOURCE_ADAPTER",
            acquisition_engines=(),
            metadata={
                "adapter_ref": "institutional-risk-adapter:v2",
                "source_profile_id": "psc-profile-risk-v2",
                "source_evidence_profile_version": 2,
                "source_schema_version": "risk-schema-v4",
            },
        )
        resolver = CapabilityResolver(clock=lambda: NOW)
        accepted = resolver.evaluate(requirement, matching)
        self.assertTrue(accepted.eligible, accepted.reason_codes)

        wrong_revision = make_capability(
            source,
            dispatch_family="INSTITUTIONAL_SOURCE_ADAPTER",
            acquisition_engines=(),
            metadata={
                "adapter_ref": "institutional-risk-adapter:v2",
                "source_profile_id": "psc-profile-risk-v2",
                "source_evidence_profile_version": 1,
                "source_schema_version": "risk-schema-v4",
            },
        )
        rejected = resolver.evaluate(requirement, wrong_revision)
        self.assertFalse(rejected.eligible)
        self.assertIn("SOURCE_EVIDENCE_PROFILE_VERSION_MISMATCH", rejected.reason_codes)

        string_revision = make_capability(
            source,
            dispatch_family="INSTITUTIONAL_SOURCE_ADAPTER",
            acquisition_engines=(),
            metadata={
                "adapter_ref": "institutional-risk-adapter:v2",
                "source_profile_id": "psc-profile-risk-v2",
                "source_evidence_profile_version": "2",
                "source_schema_version": "risk-schema-v4",
            },
        )
        rejected_string = resolver.evaluate(requirement, string_revision)
        self.assertFalse(rejected_string.eligible)
        self.assertIn("SOURCE_EVIDENCE_PROFILE_VERSION_MISMATCH", rejected_string.reason_codes)

    def test_route_selection_is_deterministic_and_preference_explained(self):
        source_a = make_source("source-a", "psc-a")
        source_b = make_source("source-b", "psc-b")
        caps = (make_capability(source_a), make_capability(source_b))
        grants = (make_grant(source_a), make_grant(source_b))
        req = make_request(route_policy=RoutePolicy(
            selection_mode=RouteSelectionMode.ALL_ELIGIBLE,
            preferred_source_ids=("source-b", "source-a"),
        ))
        counter = iter(["route-1", "route-2"])
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW),
            CapabilityResolver(clock=lambda: NOW),
            id_factory=lambda: next(counter),
        ).plan(request=req, sources=(source_a, source_b), capabilities=caps, grants=grants)
        self.assertEqual([route.source_node_id for route in plan.routes], ["source-b", "source-a"])
        self.assertTrue(all("no universal authority ranking" in " ".join(route.selection_explanation) for route in plan.routes))
        self.assertEqual(plan.unrouteable_requirement_ids, ())

    def test_route_records_optional_fields_only_when_supported_and_authorized(self):
        source = make_source()
        request = make_request()
        planner = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW), id_factory=lambda: "route-fields")
        full_plan = planner.plan(
            request=request,
            sources=(source,),
            capabilities=(make_capability(source),),
            grants=(make_grant(source),),
        )
        self.assertEqual(set(full_plan.routes[0].requested_fields), {"trade_id", "account_id", "commission"})

        narrow_grant = make_grant(source, fields=("trade_id", "account_id"))
        narrow_plan = planner.plan(
            request=request,
            sources=(source,),
            capabilities=(make_capability(source),),
            grants=(narrow_grant,),
        )
        self.assertEqual(set(narrow_plan.routes[0].requested_fields), {"trade_id", "account_id"})

    def test_route_omits_optional_fields_unsupported_by_source_capability(self):
        source = make_source()
        plan = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW), id_factory=lambda: "route-optional") .plan(
            request=make_request(),
            sources=(source,),
            capabilities=(make_capability(source, fields=("trade_id", "account_id")),),
            grants=(make_grant(source),),
        )
        self.assertEqual(set(plan.routes[0].requested_fields), {"trade_id", "account_id"})

    def test_no_grant_means_no_route(self):
        source = make_source()
        plan = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)).plan(
            request=make_request(), sources=(source,), capabilities=(make_capability(source),), grants=()
        )
        self.assertEqual(plan.routes, ())
        self.assertEqual(plan.unrouteable_requirement_ids, ("trading-records",))
        self.assertTrue(any("NO_GRANT_FOR_SOURCE" in reason for item in plan.rejections for reason in item.reason_codes))

    def test_psc_capability_splits_different_existing_engine_adapter_bindings(self):
        from types import SimpleNamespace
        from institutional_evidence_connectivity.services.psc_adapter import capability_profiles_from_psc
        source = make_source()
        capability = SimpleNamespace(
            capability_key="psc-cap-trading", workspace_id=7, evidence_domain="TRADING_ACTIVITY",
            record_types=("TRADE",), fields=("trade_id", "account_id"),
            acquisition_engines=("provider_reporting_engine", "gateway_engine"),
            evidence_basis="TESTED", state="AVAILABLE", discovered_at=NOW, effective_from=None, effective_to=None,
            historical_coverage={"granularities": ["transaction"], "start": (NOW - timedelta(days=30)).isoformat(), "end": NOW.isoformat()},
            supported_operations=("READ_EVIDENCE",),
        )
        adapters = {"provider_reporting_engine": "report-adapter:v1", "gateway_engine": "gateway-adapter:v2"}
        profiles = capability_profiles_from_psc(
            capability, source_node=source, adapter_ref_resolver=lambda name: adapters.get(name)
        )
        self.assertEqual(len(profiles), 2)
        self.assertEqual({profile.metadata["adapter_ref"] for profile in profiles}, set(adapters.values()))
        self.assertTrue(all(len(profile.acquisition_engines) == 1 for profile in profiles))
        self.assertEqual(len({profile.capability_id for profile in profiles}), 2)

    def test_unknown_engine_does_not_create_a_new_acquisition_path(self):
        source = make_source()
        capability = make_capability(source, acquisition_engines=("new_custom_engine",))
        plan = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)).plan(
            request=make_request(), sources=(source,), capabilities=(capability,), grants=(make_grant(source),)
        )
        self.assertEqual(plan.routes, ())
        self.assertEqual(plan.unrouteable_requirement_ids, ("trading-records",))
        self.assertTrue(any("CAPABILITY_HAS_NO_EXISTING_ENGINE_OR_ADAPTER_BINDING" in reason for item in plan.rejections for reason in item.reason_codes))

    def test_minimum_source_count_is_not_silently_weakened(self):
        source = make_source()
        req = make_requirement(minimum_independent_sources=2)
        plan = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)).plan(
            request=make_request(req), sources=(source,), capabilities=(make_capability(source),), grants=(make_grant(source),)
        )
        self.assertEqual(plan.routes, ())
        self.assertEqual(plan.unrouteable_requirement_ids, ("trading-records",))
        self.assertTrue(any("MINIMUM_REQUIRED_ROUTE_COUNT_NOT_MET" in reason for item in plan.rejections for reason in item.reason_codes))

    def test_one_routeable_source_qualified_alternative_satisfies_the_or_group(self):
        source_b = make_source("source-b", "psc-b")
        alternative_a = make_requirement(
            requirement_id="valuation-institution-a",
            proof_alternative_group_id="financial:portfolio-valuation",
            proof_alternative_id="institution-a-raw",
            source_profile_id="institution-a-profile",
            source_evidence_profile_version=1,
            source_schema_version="schema-a-v1",
            source_adapter_ref="institution-a-adapter:v1",
        )
        alternative_b = make_requirement(
            requirement_id="valuation-institution-b",
            proof_alternative_group_id="financial:portfolio-valuation",
            proof_alternative_id="institution-b-raw",
            source_profile_id="institution-b-profile",
            source_evidence_profile_version=1,
            source_schema_version="schema-b-v2",
            source_adapter_ref="institution-b-adapter:v2",
        )
        request = make_request(
            requirement=alternative_a,
            requirements=(alternative_a, alternative_b),
        )
        capability_b = make_capability(
            source_b,
            metadata={
                "adapter_ref": "institution-b-adapter:v2",
                "source_profile_id": "institution-b-profile",
                "source_evidence_profile_version": 1,
                "source_schema_version": "schema-b-v2",
            },
        )
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW),
            CapabilityResolver(clock=lambda: NOW),
        ).plan(
            request=request,
            sources=(source_b,),
            capabilities=(capability_b,),
            grants=(make_grant(source_b),),
        )

        self.assertEqual(len(plan.routes), 1)
        self.assertEqual(plan.routes[0].requirement_id, alternative_b.requirement_id)
        self.assertEqual(plan.unrouteable_requirement_ids, ())
        self.assertEqual(
            plan.routes[0].metadata["proof_alternative_group_id"],
            "financial:portfolio-valuation",
        )

    def test_partial_route_does_not_satisfy_an_alternative_group_threshold(self):
        source_b = make_source("source-b", "psc-b")
        alternative_a = make_requirement(
            requirement_id="valuation-institution-a",
            proof_alternative_group_id="financial:portfolio-valuation",
            proof_alternative_id="institution-a-raw",
            minimum_independent_sources=2,
            source_profile_id="institution-a-profile",
            source_evidence_profile_version=1,
            source_schema_version="schema-a-v1",
            source_adapter_ref="institution-a-adapter:v1",
        )
        alternative_b = make_requirement(
            requirement_id="valuation-institution-b",
            proof_alternative_group_id="financial:portfolio-valuation",
            proof_alternative_id="institution-b-raw",
            minimum_independent_sources=2,
            source_profile_id="institution-b-profile",
            source_evidence_profile_version=1,
            source_schema_version="schema-b-v2",
            source_adapter_ref="institution-b-adapter:v2",
        )
        request = make_request(
            requirement=alternative_a,
            requirements=(alternative_a, alternative_b),
            allow_partial_results=True,
        )
        capability_b = make_capability(
            source_b,
            metadata={
                "adapter_ref": "institution-b-adapter:v2",
                "source_profile_id": "institution-b-profile",
                "source_evidence_profile_version": 1,
                "source_schema_version": "schema-b-v2",
            },
        )
        plan = RoutePlanner(
            AuthorizationFacade(clock=lambda: NOW),
            CapabilityResolver(clock=lambda: NOW),
        ).plan(
            request=request,
            sources=(source_b,),
            capabilities=(capability_b,),
            grants=(make_grant(source_b),),
        )

        # Partial acquisitions remain available for diagnostics, but neither
        # alternative meets its two-source threshold, so the semantic OR group
        # remains unrouteable.
        self.assertEqual(len(plan.routes), 1)
        self.assertEqual(
            set(plan.unrouteable_requirement_ids),
            {alternative_a.requirement_id, alternative_b.requirement_id},
        )

    def test_preferred_mode_uses_explicit_policy_not_source_authority(self):
        source_a = make_source("source-a", "psc-a")
        source_b = make_source("source-b", "psc-b")
        req = make_request(route_policy=RoutePolicy(selection_mode=RouteSelectionMode.PREFER_ORDER, preferred_source_ids=("source-b",)))
        plan = RoutePlanner(AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW)).plan(
            request=req,
            sources=(source_a, source_b),
            capabilities=(make_capability(source_a), make_capability(source_b)),
            grants=(make_grant(source_a), make_grant(source_b)),
        )
        self.assertEqual(len(plan.routes), 1)
        self.assertEqual(plan.routes[0].source_node_id, "source-b")


if __name__ == "__main__":
    unittest.main()
