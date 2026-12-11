from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest

from app.services.institutional_evidence_connectivity.contracts.common import Pillar
from app.services.institutional_evidence_connectivity.contracts.request import (
    EvidenceRequirement as IECRequirement,
    EvidenceScope,
    TimeScope,
)
from app.services.institutional_evidence_connectivity.services.ucs_claim_request_bridge import (
    UCSClaimRequestBridgeError,
    build_iec_request_from_ucs_claim,
)

UTC = timezone.utc
PERIOD_START = datetime(2026, 1, 1, tzinfo=UTC)
PERIOD_END = datetime(2026, 2, 1, tzinfo=UTC)


def _requirement(*, start=None, end=None, as_of=None):
    return IECRequirement(
        requirement_id="risk-snapshot",
        pillar_refs=(Pillar.RISK,),
        claim_family="RISK_CONTROLS",
        evidence_family="RISK",
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id", "observed_at", "gross_exposure"),
        scope=EvidenceScope(),
        time_scope=TimeScope(start=start, end=end, as_of=as_of),
    )


def _claim(*, scope_overrides=None, claim_type="RISK"):
    scope_data = {
        "resolution_status": "DEFINED",
        "period_start": PERIOD_START.isoformat(),
        "period_end": PERIOD_END.isoformat(),
        "entity_ids": ("entity-1",),
        "account_ids": ("account-1",),
        "member_ids": (),
        "asset_classes": (),
        "symbols": (),
        "strategies": ("macro",),
        "currencies": ("USD",),
        "jurisdictions": ("TZ",),
        "aggregation_level": None,
        "source_ids": (),
        "boundaries": (),
        "scope_notes": "Claim test scope",
    }
    scope_data.update(scope_overrides or {})
    scope = SimpleNamespace(**scope_data)
    return SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(workspace_id=1, claim_id=17, version_number=2),
            scope=scope,
            claim_type=SimpleNamespace(value=claim_type),
            evidence_requirements=SimpleNamespace(methodology_version="UCS-V2-EVIDENCE-4"),
        )
    )


def _resolver(requirement=None):
    item = requirement or _requirement()
    return lambda **kwargs: (item,)


class UCSClaimRequestBridgeTests(unittest.TestCase):
    def test_builds_request_from_persisted_scope_and_constrains_requirement_period(self):
        claim = _claim()
        request = build_iec_request_from_ucs_claim(
            canonical_claim=claim,
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(),
        )
        self.assertEqual(request.workspace_id, 1)
        self.assertEqual(request.claim_ref, "ucs:1:17:v2")
        self.assertEqual(request.requirement_profile_version, "UCS-V2-EVIDENCE-4")
        self.assertFalse(request.canonical_claim_scope_resolved)
        self.assertEqual(request.scope.entity_ids, ("entity-1",))
        self.assertEqual(request.scope.account_ids, ("account-1",))
        self.assertEqual(request.scope.instrument_ids, ())
        self.assertEqual(request.requirements[0].time_scope.start, PERIOD_START)
        self.assertEqual(request.requirements[0].time_scope.end, PERIOD_END)
        self.assertFalse(request.route_policy.allow_declared_capabilities)

    def test_request_id_can_be_supplied_stably_for_idempotent_retries(self):
        request = build_iec_request_from_ucs_claim(
            canonical_claim=_claim(),
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(),
            idempotency_key="stable-idempotency-key-0001",
            correlation_id="stable-correlation-0001",
            request_id="iec-request:stable-request-0001",
        )
        self.assertEqual(request.request_id, "iec-request:stable-request-0001")
        self.assertEqual(request.idempotency_key, "stable-idempotency-key-0001")
        self.assertEqual(request.correlation_id, "stable-correlation-0001")
        retry = build_iec_request_from_ucs_claim(
            canonical_claim=_claim(),
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(),
            idempotency_key="stable-idempotency-key-0001",
            correlation_id="stable-correlation-0001",
            request_id="iec-request:stable-request-0001",
        )
        self.assertEqual(retry.request_id, request.request_id)
        self.assertEqual(retry.idempotency_key, request.idempotency_key)
        self.assertEqual(retry.correlation_id, request.correlation_id)

    def test_request_id_rejects_blank_or_oversized_explicit_values(self):
        for value in ("", "   ", "x" * 129):
            with self.subTest(value_length=len(value)), self.assertRaisesRegex(
                UCSClaimRequestBridgeError, "request_id must be a non-empty string"
            ):
                build_iec_request_from_ucs_claim(
                    canonical_claim=_claim(),
                    institutional_profile_id="profile-1",
                    requirement_resolver=_resolver(),
                    request_id=value,
                )

    def test_requirement_period_is_intersected_not_widened(self):
        start = PERIOD_START + timedelta(days=5)
        end = PERIOD_END - timedelta(days=5)
        request = build_iec_request_from_ucs_claim(
            canonical_claim=_claim(),
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(_requirement(start=start, end=end)),
        )
        self.assertEqual(request.requirements[0].time_scope.start, start)
        self.assertEqual(request.requirements[0].time_scope.end, end)

    def test_rejects_requirement_window_outside_claim_period(self):
        request_requirement = _requirement(
            start=PERIOD_END + timedelta(days=1),
            end=PERIOD_END + timedelta(days=2),
        )
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "does not intersect"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(request_requirement),
            )

    def test_intersects_include_boundaries_with_direct_scope(self):
        scope_boundary = SimpleNamespace(
            boundary_type="ACCOUNT", mode="INCLUDE", values=("account-1", "account-2")
        )
        request = build_iec_request_from_ucs_claim(
            canonical_claim=_claim(scope_overrides={"boundaries": (scope_boundary,)}),
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(),
        )
        self.assertEqual(request.scope.account_ids, ("account-1",))

    def test_rejects_contradictory_include_boundaries(self):
        scope_boundary = SimpleNamespace(
            boundary_type="ACCOUNT", mode="INCLUDE", values=("account-other",)
        )
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "contradictory ACCOUNT"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"boundaries": (scope_boundary,)}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )

    def test_rejects_exclusion_boundaries_without_exact_uec_enforcement(self):
        boundary = SimpleNamespace(boundary_type="ACCOUNT", mode="EXCLUDE", values=("account-2",))
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "EXCLUDE boundary cannot be enforced"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"boundaries": (boundary,)}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )

    def test_rejects_unrepresentable_member_asset_and_aggregation_scopes(self):
        for key, value, message in (
            ("member_ids", ("member-1",), "MEMBER scope"),
            ("asset_classes", ("METAL",), "ASSET scope"),
            ("symbols", ("XAUUSD",), "symbol scope is not representable"),
            ("aggregation_level", "PORTFOLIO", "aggregation scope"),
        ):
            with self.subTest(key=key), self.assertRaisesRegex(UCSClaimRequestBridgeError, message):
                build_iec_request_from_ucs_claim(
                    canonical_claim=_claim(scope_overrides={key: value}),
                    institutional_profile_id="profile-1",
                    requirement_resolver=_resolver(),
                )

    def test_rejects_noncanonical_instrument_ids_scope_field(self):
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "not a field in the current canonical UCS ClaimScope"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"instrument_ids": ("native-id-1",)}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )

    def test_source_boundary_requires_profile_scoped_resolver(self):
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "source ID resolver"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"source_ids": ("psc-1",)}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )

    def test_source_boundary_is_resolved_to_exact_eligible_node_ids(self):
        request = build_iec_request_from_ucs_claim(
            canonical_claim=_claim(scope_overrides={"source_ids": ("psc-1",)}),
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(),
            source_id_resolver=lambda workspace_id, profile_id, ids: ("node-1",),
        )
        self.assertEqual(request.eligible_source_ids, ("node-1",))

    def test_source_environment_boundary_is_preserved_for_service_resolution(self):
        boundary = SimpleNamespace(
            boundary_type="SOURCE_ENVIRONMENT", mode="INCLUDE", values=("PRODUCTION",)
        )
        request = build_iec_request_from_ucs_claim(
            canonical_claim=_claim(scope_overrides={"boundaries": (boundary,)}),
            institutional_profile_id="profile-1",
            requirement_resolver=_resolver(),
        )
        # The route must still run plan_claim_acquisition() with the same persisted scope.
        self.assertFalse(request.canonical_claim_scope_resolved)
        self.assertIsNone(request.source_environment_scope)

    def test_rejects_unresolved_scope_and_trust_intelligence_acquisition(self):
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "resolution_status DEFINED"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"resolution_status": "UNSET"}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "must not acquire raw evidence"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(claim_type="TRUST_INTELLIGENCE"),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )

    def test_rejects_empty_or_untyped_requirement_resolution(self):
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "returned no acquisition requirements"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(),
                institutional_profile_id="profile-1",
                requirement_resolver=lambda **kwargs: (),
            )
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "existing IEC Universal Evidence Contract"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(),
                institutional_profile_id="profile-1",
                requirement_resolver=lambda **kwargs: ({"evidence_family": "RISK"},),
            )

    def test_rejects_naive_or_open_ended_claim_period(self):
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "timezone-aware"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"period_start": "2026-01-01T00:00:00"}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )
        with self.assertRaisesRegex(UCSClaimRequestBridgeError, "both period_start and period_end"):
            build_iec_request_from_ucs_claim(
                canonical_claim=_claim(scope_overrides={"period_end": None}),
                institutional_profile_id="profile-1",
                requirement_resolver=_resolver(),
            )


if __name__ == "__main__":
    unittest.main()
