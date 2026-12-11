import unittest
from dataclasses import replace
from datetime import timedelta

from institutional_evidence_connectivity.contracts.common import AuthorizationDenied, ContractValidationError
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.topology_service import InstitutionalTopologyService, MemoryTopologyRepository
from .helpers import NOW, make_profile, make_source, make_request, make_requirement, make_grant


class TopologyAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.repository = MemoryTopologyRepository()
        self.service = InstitutionalTopologyService(self.repository)
        self.service.register_profile(make_profile())
        self.source = make_source()
        self.service.register_source_node(self.source)
        self.authorization = AuthorizationFacade(clock=lambda: NOW)
        self.requirement = make_requirement()
        self.request = make_request(self.requirement)
        self.grant = make_grant(self.source)

    def test_topology_is_workspace_scoped(self):
        nodes, relationships = self.service.get_topology(7, "institution-7")
        self.assertEqual([node.source_node_id for node in nodes], ["source-a"])
        self.assertEqual(relationships, ())
        with self.assertRaises(KeyError):
            self.service.get_topology(8, "institution-7")

    def test_topology_cannot_duplicate_same_psc(self):
        duplicate = make_source(source_id="source-a-duplicate", psc_id=self.source.psc_id)
        with self.assertRaises(ContractValidationError):
            self.service.register_source_node(duplicate)

    def test_authorization_allows_explicit_read_only_scope(self):
        decision = self.authorization.evaluate(
            request=self.request, requirement=self.requirement, source=self.source, grants=(self.grant,)
        )
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.grant_ref, self.grant.grant_id)

    def test_authorization_denies_cross_workspace(self):
        foreign_source = make_source(source_id="foreign", psc_id="foreign-psc", workspace_id=8)
        decision = self.authorization.evaluate(
            request=self.request, requirement=self.requirement, source=foreign_source, grants=(self.grant,)
        )
        self.assertFalse(decision.allowed)
        self.assertIn("TENANT_OR_PROFILE_MISMATCH", decision.reason_codes)

    def test_authorization_denies_expired_grant(self):
        expired = make_grant(self.source, expires_at=NOW - timedelta(seconds=1))
        decision = self.authorization.evaluate(
            request=self.request, requirement=self.requirement, source=self.source, grants=(expired,)
        )
        self.assertFalse(decision.allowed)
        self.assertTrue(any("GRANT_EXPIRED" in reason for reason in decision.reason_codes))

    def test_authorization_denies_missing_field_scope(self):
        narrow = make_grant(self.source, fields=("trade_id",))
        decision = self.authorization.evaluate(
            request=self.request, requirement=self.requirement, source=self.source, grants=(narrow,)
        )
        self.assertFalse(decision.allowed)
        self.assertTrue(any("FIELD_SCOPE_MISMATCH" in reason for reason in decision.reason_codes))

    def test_partial_history_never_expands_authorization_time_scope(self):
        outside = replace(
            self.requirement,
            time_scope=self.requirement.time_scope.__class__(start=NOW - timedelta(days=500), end=NOW),
        )
        request = make_request(outside, allow_partial_results=True)
        decision = self.authorization.evaluate(
            request=request, requirement=outside, source=self.source, grants=(self.grant,), allow_partial_scope=True
        )
        self.assertFalse(decision.allowed)
        self.assertTrue(any("TIME_SCOPE_START_EXCEEDS_GRANT" in reason for reason in decision.reason_codes))

    def test_source_native_scope_mode_is_not_an_authorization_bypass(self):
        wrong_scope = make_grant(
            self.source, authorized_scope={"account_ids": ["other-account"]},
            metadata={"scope_mode": "SOURCE_NATIVE_SCOPE"},
        )
        decision = self.authorization.evaluate(
            request=self.request, requirement=self.requirement, source=self.source, grants=(wrong_scope,)
        )
        self.assertFalse(decision.allowed)
        self.assertTrue(any("SCOPE_ACCOUNT_IDS_MISMATCH" in reason for reason in decision.reason_codes))

    def test_authorization_scope_reference_must_match_when_requested(self):
        request = replace(self.request, authorization_scope_ref="scope-approved-1")
        denied = self.authorization.evaluate(
            request=request, requirement=self.requirement, source=self.source, grants=(self.grant,)
        )
        self.assertFalse(denied.allowed)
        self.assertTrue(any("AUTHORIZATION_SCOPE_REFERENCE_MISMATCH" in reason for reason in denied.reason_codes))
        grant = make_grant(self.source, authorization_scope_ref="scope-approved-1")
        allowed = self.authorization.evaluate(
            request=request, requirement=self.requirement, source=self.source, grants=(grant,)
        )
        self.assertTrue(allowed.allowed)

    def test_source_metric_alternative_does_not_require_raw_record_or_field_grant(self):
        from institutional_evidence_connectivity.contracts.common import MetricPolicy
        metric_requirement = replace(
            self.requirement, source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            accepted_source_metric_keys=("source_var_95",),
        )
        request = make_request(metric_requirement)
        metric_grant = make_grant(
            self.source, record_types=(), fields=(), source_metric_keys=("source_var_95",),
        )
        decision = self.authorization.evaluate(
            request=request, requirement=metric_requirement, source=self.source, grants=(metric_grant,)
        )
        self.assertTrue(decision.allowed)

    def test_authorization_denies_account_scope_mismatch(self):
        wrong_scope = make_grant(self.source, authorized_scope={"account_ids": ["other-account"]})
        decision = self.authorization.evaluate(
            request=self.request, requirement=self.requirement, source=self.source, grants=(wrong_scope,)
        )
        self.assertFalse(decision.allowed)
        self.assertTrue(any("SCOPE_ACCOUNT_IDS_MISMATCH" in reason for reason in decision.reason_codes))


if __name__ == "__main__":
    unittest.main()
