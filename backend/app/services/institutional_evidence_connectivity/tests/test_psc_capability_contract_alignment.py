from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    CapabilityEvidenceBasis,
)
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.psc_adapter import (
    capability_profiles_from_psc,
    family_scoped_metric_declarations,
)
from .helpers import NOW, make_capability, make_requirement, make_source


class PSCCapabilityContractAlignmentTests(unittest.TestCase):
    def test_source_metric_declarations_remain_bound_to_their_evidence_family(self):
        workspace_declared = {"var_99_1d"}
        risk_metadata, risk_discovered, risk_declared = family_scoped_metric_declarations(
            ({"metric_key": "var_99_1d", "unit": "USD"},),
            workspace_declared,
        )
        compliance_metadata, compliance_discovered, compliance_declared = family_scoped_metric_declarations(
            ({"metric_key": "breach_rate", "unit": "ratio"},),
            workspace_declared,
        )

        self.assertEqual(risk_discovered, ("var_99_1d",))
        self.assertEqual(risk_declared, ("var_99_1d",))
        self.assertEqual(risk_metadata, ({"metric_key": "var_99_1d", "unit": "USD"},))
        self.assertEqual(compliance_discovered, ("breach_rate",))
        self.assertEqual(compliance_declared, ())
        self.assertEqual(compliance_metadata, ())

    def test_nested_family_history_is_projected_into_iec_capability_profile(self):
        source = make_source()
        capability = SimpleNamespace(
            capability_key="iec-institutional-api:fixture:trading_activity",
            workspace_id=source.workspace_id,
            psc_id=source.psc_id,
            evidence_domain="TRADING_ACTIVITY",
            record_types=("DEAL",),
            fields=("deal_id", "account_id", "deal_time", "symbol", "realized_pnl", "commission"),
            acquisition_engines=(),
            supported_operations=("DISCOVER_CAPABILITIES", "TEST_CONNECTION", "ACQUIRE_EVIDENCE"),
            historical_coverage={
                "history": {
                    "coverage_state": "BOUNDED",
                    "start": "2026-01-01T00:00:00Z",
                    "end": "2027-01-01T00:00:00Z",
                    "notes": "SYNTHETIC_FIXTURE_ONLY",
                },
                "granularities": ["transaction"],
                "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "adapter_ref": "institutional-https-json-v1",
                "transport_methods": ["HTTPS_JSON_API"],
                "authentication_methods": ["NONE"],
                "last_tested_at": "2026-10-13T16:00:00Z",
                "capability_discovery_completed": True,
            },
            state=SimpleNamespace(value="NOT_REQUESTED"),
            evidence_basis="SOURCE_DECLARED_CAPABILITY_DOCUMENT",
            discovered_at=NOW,
            effective_from=NOW,
            effective_to=None,
        )

        profiles = capability_profiles_from_psc(
            capability,
            source_node=source,
            adapter_ref_resolver=lambda _engine: None,
        )

        self.assertEqual(len(profiles), 1)
        profile = profiles[0]
        self.assertEqual(profile.dispatch_family, AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER)
        self.assertEqual(profile.state, "SUPPORTED")
        self.assertEqual(profile.granularities, ("transaction",))
        self.assertEqual(profile.history_coverage_state.value, "BOUNDED")
        self.assertEqual(profile.historical_start, datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(profile.historical_end, datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(profile.last_tested_at, datetime(2026, 10, 13, 16, 0, tzinfo=timezone.utc))

    def test_psc_projection_uses_exact_active_persisted_evidence_profile_identity(self):
        source = make_source()
        capability = SimpleNamespace(
            capability_key="psc-cap-risk-profile",
            workspace_id=source.workspace_id,
            psc_id=source.psc_id,
            evidence_domain="RISK",
            record_types=("RISK_SNAPSHOT",),
            fields=("portfolio_id", "as_of", "gross_exposure"),
            acquisition_engines=(),
            supported_operations=("READ_EVIDENCE",),
            historical_coverage={
                "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "adapter_ref": "institutional-risk-adapter:v2",
                "capability_discovery_completed": True,
            },
            state=SimpleNamespace(value="AVAILABLE"),
            evidence_basis="TESTED",
            discovered_at=NOW,
            effective_from=NOW - timedelta(days=1),
            effective_to=None,
        )
        evidence_profile = SimpleNamespace(
            profile_id="psc-profile-risk-v2",
            workspace_id=source.workspace_id,
            psc_id=source.psc_id,
            version=2,
            schema_identity="risk-schema-v4",
            active=True,
            effective_from=NOW - timedelta(days=1),
            effective_to=None,
        )

        projected = capability_profiles_from_psc(
            capability,
            source_node=source,
            adapter_ref_resolver=lambda _engine: None,
            source_evidence_profile=evidence_profile,
        )

        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0].metadata["source_profile_id"], "psc-profile-risk-v2")
        self.assertEqual(projected[0].metadata["source_evidence_profile_version"], 2)
        self.assertEqual(projected[0].metadata["source_schema_version"], "risk-schema-v4")
        self.assertEqual(projected[0].metadata["adapter_ref"], "institutional-risk-adapter:v2")

    def test_psc_projection_rejects_an_evidence_profile_from_another_workspace_or_psc(self):
        source = make_source()
        capability = SimpleNamespace(
            capability_key="psc-cap-risk-profile",
            workspace_id=source.workspace_id,
            psc_id=source.psc_id,
            evidence_domain="RISK",
            record_types=("RISK_SNAPSHOT",),
            fields=("portfolio_id", "as_of", "gross_exposure"),
            acquisition_engines=(),
            supported_operations=("READ_EVIDENCE",),
            historical_coverage={
                "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "adapter_ref": "institutional-risk-adapter:v2",
                "capability_discovery_completed": True,
            },
            state=SimpleNamespace(value="AVAILABLE"),
            evidence_basis="TESTED",
            discovered_at=NOW,
            effective_from=NOW - timedelta(days=1),
            effective_to=None,
        )
        foreign_profile = SimpleNamespace(
            profile_id="foreign-risk-profile",
            workspace_id=source.workspace_id + 1,
            psc_id=source.psc_id,
            version=1,
            schema_identity="risk-schema-v1",
            active=True,
            effective_from=NOW - timedelta(days=1),
            effective_to=None,
        )

        with self.assertRaisesRegex(ValueError, "same workspace and PSC"):
            capability_profiles_from_psc(
                capability,
                source_node=source,
                adapter_ref_resolver=lambda _engine: None,
                source_evidence_profile=foreign_profile,
            )

    def test_requirement_granularity_matches_source_case_insensitively(self):
        capability = make_capability(
            acquisition_engines=(),
            dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
            metadata={"adapter_ref": "institutional-https-json-v1"},
            state="SUPPORTED",
            evidence_basis=CapabilityEvidenceBasis.SOURCE_DOCUMENTED,
            granularities=("transaction",),
        )

        result = CapabilityResolver(clock=lambda: NOW).evaluate(
            make_requirement(granularity="TRANSACTION"), capability
        )

        self.assertTrue(result.eligible, result.reason_codes)
        self.assertNotIn("REQUIRED_GRANULARITY_NOT_SUPPORTED", result.reason_codes)

    def test_unknown_history_stays_unknown_when_no_bounds_or_state_are_declared(self):
        source = make_source()
        capability = SimpleNamespace(
            capability_key="iec-institutional-api:unknown-history",
            workspace_id=source.workspace_id,
            psc_id=source.psc_id,
            evidence_domain="TRADING_ACTIVITY",
            record_types=("DEAL",),
            fields=("deal_id",),
            acquisition_engines=(),
            supported_operations=(),
            historical_coverage={
                "history": {"notes": "SYNTHETIC_FIXTURE_ONLY"},
                "granularities": ["transaction"],
                "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "adapter_ref": "institutional-https-json-v1",
                "capability_discovery_completed": True,
            },
            state=SimpleNamespace(value="NOT_REQUESTED"),
            evidence_basis="SOURCE_DECLARED_CAPABILITY_DOCUMENT",
            discovered_at=NOW,
            effective_from=NOW,
            effective_to=None,
        )
        profile = capability_profiles_from_psc(
            capability,
            source_node=source,
            adapter_ref_resolver=lambda _engine: None,
        )[0]
        self.assertEqual(profile.history_coverage_state.value, "UNKNOWN")
        self.assertIsNone(profile.historical_start)
        self.assertIsNone(profile.historical_end)


if __name__ == "__main__":
    unittest.main()
