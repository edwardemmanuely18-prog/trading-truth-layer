from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationService,
)
from app.services.claim_operations_v2.evidence_eligibility import (
    ClaimEvidenceEligibilityResolver,
)
from app.services.claim_operations_v2.models import (
    CanonicalSnapshotBundle,
    ClaimScope,
    ClaimType,
    EvidenceStateSummary,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRequirementProfile,
    EvidenceRole,
)


def _utc(value: str) -> datetime:
    return datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )


def _claim() -> SimpleNamespace:
    claim_type = ClaimType.TRADING

    scope = ClaimScope(
        period_start=_utc("2026-08-01T00:00:00Z"),
        period_end=_utc("2026-08-24T23:59:59Z"),
        account_ids=("ACC-001",),
        symbols=("XAUUSD",),
    )

    specification = SimpleNamespace(
        identity=SimpleNamespace(
            claim_id=41,
            workspace_id=1,
            version_number=1,
        ),
        claim_type=claim_type,
        scope=scope,
        verification_method=SimpleNamespace(
            engine="TVS_V2",
        ),
        # Materialization passes the claim's persisted requirement profile into
        # the resolver. Persist the real profile dataclass so canonical lifecycle
        # normalization can safely apply dataclasses.replace() and re-version it.
        # Keep it aligned with the one-requirement evidence matrix injected by
        # the test rather than using the canonical four-requirement default.
        evidence_requirements=EvidenceRequirementProfile(
            claim_type=claim_type,
            requirements=(_requirement(),),
        ),
    )

    return SimpleNamespace(
        specification=specification,
    )


def _requirement() -> EvidenceRequirement:
    return EvidenceRequirement(
        evidence_type="trade",
        level=EvidenceRequirementLevel.REQUIRED,
        role=EvidenceRole.PRIMARY,
        origin=EvidenceOrigin.ACQUISITION,
        source_engines=("DESKTOP_TRADING_ENGINE",),
        min_independent_sources=1,
        coverage_required=True,
        freshness_required=False,
        reconciliation_required=False,
    )


class SpyTPSService:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def compute_claim_performance_from_registry(
        self,
        *,
        scope,
        registry_context,
    ):
        self.calls.append(
            {
                "scope": scope,
                "registry_context": registry_context,
            }
        )
        return self.result

    def compute_claim_performance_from_calculation_context(
        self,
        *,
        scope,
        normalized_calculation_context,
    ):
        # The current materializer passes the immutable CNS calculation context,
        # not the old raw Registry context. Preserve that production contract in
        # this spy while exposing the normalized, claim-scoped projection for
        # the existing eligibility assertions below.
        registry_context = getattr(
            normalized_calculation_context,
            "projected_registry_context",
            {},
        )
        self.calls.append(
            {
                "scope": scope,
                "registry_context": registry_context,
                "normalized_calculation_context": normalized_calculation_context,
            }
        )
        return self.result


class FakeVerificationResult:
    def __init__(self, certificate):
        self.certificate = certificate


class SpyTVSRuntime:
    def __init__(self, certificate):
        self.certificate = certificate
        self.engine = SimpleNamespace(VERSION="2.0")
        self.snapshots = []

    def verify_snapshot(self, snapshot):
        self.snapshots.append(snapshot)
        return FakeVerificationResult(
            self.certificate
        )


class SpyClaimService:
    def __init__(self):
        self.bundles = []
        self.persisted = []

    @staticmethod
    def _adapt_registry_snapshot(snapshot):
        # Reuse the canonical adapter rather than duplicating production mapping
        # logic inside the test double.
        from app.services.claim_operations_v2.claim_service import ClaimOperationsService

        return ClaimOperationsService._adapt_registry_snapshot(snapshot)

    @staticmethod
    def _adapt_tps_result(result):
        # Materialization consumes the canonical performance summary adapter.
        # Delegate so this spy tracks the real adaptation contract and does not
        # fabricate performance metrics inside the test fixture.
        from app.services.claim_operations_v2.claim_service import ClaimOperationsService

        return ClaimOperationsService._adapt_tps_result(result)

    @staticmethod
    def _adapt_tvs_certificate(certificate):
        # TVS owns verification semantics. Delegate to the canonical adapter rather
        # than fabricating score, state, band, components, or certificate metadata.
        from app.services.claim_operations_v2.claim_service import ClaimOperationsService

        return ClaimOperationsService._adapt_tvs_certificate(certificate)

    def build_snapshot_bundle(
        self,
        *,
        envelope,
        workspace_id,
        claim_id,
        version_number,
    ):
        # Keep the envelope as the assertion surface, but return the same typed
        # canonical bundle class used by ClaimOperationsService.build_snapshot_bundle.
        bundle_record = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "envelope": envelope,
        }
        self.bundles.append(bundle_record)
        return CanonicalSnapshotBundle(
            evidence=self._adapt_registry_snapshot(envelope.registry_snapshot),
            performance=(
                self._adapt_tps_result(envelope.tps_result)
                if envelope.tps_result is not None else None
            ),
            verification=(
                self._adapt_tvs_certificate(envelope.tvs_certificate)
                if envelope.tvs_certificate is not None else None
            ),
            observed_scope=envelope.observed_scope,
            findings=envelope.findings,
            claim_intelligence=dict(envelope.claim_intelligence),
            analytics=envelope.analytics,
            governance=envelope.governance,
            relationships=envelope.relationships,
            public_trust=envelope.public_trust,
            governance_history=envelope.governance_history,
            governance_metadata=envelope.governance_metadata,
            trust_intelligence=dict(envelope.trust_intelligence),
            normalized_calculation_context=envelope.normalized_calculation_context,
            das_result=envelope.das_result,
            evidence_reasoning_context=envelope.evidence_reasoning_context,
            calculation_run_id=envelope.calculation_run_id,
            composite_snapshot_id=envelope.snapshot_id,
            generated_at=envelope.generated_at,
        )

    def persist_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
        bundle,
    ):
        self.persisted.append(
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "bundle": bundle,
            }
        )

    def save_snapshot(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
        bundle,
        revision_request_id,
        source_claim_hash,
        actor_user_id=None,
    ):
        # Mirror the production save contract: append an immutable revision and
        # return the canonical typed bundle carrying the revision-owned identity.
        from app.services.claim_operations_v2.snapshot_revision_repository import (
            derive_snapshot_revision_id,
        )

        revision_id = derive_snapshot_revision_id(revision_request_id)
        revision_bundle = replace(
            bundle,
            composite_snapshot_id=(
                f"ucs-v2r:{int(claim_id)}:{int(version_number)}:{revision_id}"
            ),
        )
        self.persist_snapshot_bundle(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            bundle=revision_bundle,
        )
        self.persisted[-1]["revision_request_id"] = revision_request_id
        self.persisted[-1]["source_claim_hash"] = source_claim_hash
        self.persisted[-1]["actor_user_id"] = actor_user_id
        return revision_bundle


def test_claim_materialization_routes_eligible_evidence_through_tps_then_tvs():
    claim = _claim()

    in_scope_trade = {
        "canonical_evidence_id": "EV-001",
        "evidence_type": "trade",
        "origin": EvidenceOrigin.ACQUISITION.value,
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "timestamp": "2026-08-12T10:00:00Z",
        "account_id": "ACC-001",
        "symbol": "XAUUSD",
    }

    outside_window_trade = {
        "canonical_evidence_id": "EV-002",
        "evidence_type": "trade",
        "origin": EvidenceOrigin.ACQUISITION.value,
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "timestamp": "2026-07-31T23:59:59Z",
        "account_id": "ACC-001",
        "symbol": "XAUUSD",
    }

    wrong_scope_trade = {
        "canonical_evidence_id": "EV-003",
        "evidence_type": "trade",
        "origin": EvidenceOrigin.ACQUISITION.value,
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "timestamp": "2026-08-12T10:00:00Z",
        "account_id": "OTHER-ACCOUNT",
        "symbol": "XAUUSD",
    }

    registry_context = {
        "source_snapshot_id": "REG-2026-08-24-001",
        "evidence": {
            "trade": (
                in_scope_trade,
                outside_window_trade,
                wrong_scope_trade,
            )
        },
        "evidence_profile": {
            "total_objects": 3,
        },
        "metadata": {
            "registry_snapshot_id": "REG-2026-08-24-001",
        },
    }

    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={
            ClaimType.TRADING: (
                _requirement(),
            )
        }
    )

    tps_result = SimpleNamespace(
        source="TPS_V2",
        claim_metrics=SimpleNamespace(
            trade_count=1,
        ),
    )

    tvs_certificate = SimpleNamespace(
        certificate_id="TVS-001",
        source="TVS_V2",
    )

    claim_service = SpyClaimService()
    tps_service = SpyTPSService(
        tps_result
    )
    tvs_runtime = SpyTVSRuntime(
        tvs_certificate
    )

    service = ClaimMaterializationService(
        claim_service=claim_service,
        tps_service=tps_service,
        tvs_runtime=tvs_runtime,
        eligibility_resolver=resolver,
    )

    result = service.materialize(
        claim=claim,
        workspace=SimpleNamespace(
            id=1
        ),
        registry_context=registry_context,
        claim_type=ClaimType.TRADING,
        scope=claim.specification.scope,
        revision_request_id="11111111-2222-4333-8444-555555555551",
        source_claim_hash="a" * 64,
        actor_user_id=41,
    )

    assert result.tps_result is tps_result
    assert result.tvs_certificate is tvs_certificate
    assert isinstance(result.snapshot_bundle, CanonicalSnapshotBundle)
    assert result.snapshot_bundle.composite_snapshot_id == result.composite_snapshot_id
    assert result.composite_snapshot_id.startswith("ucs-v2r:41:1:")

    assert result.eligibility.counts["registered"] == 3
    assert result.eligibility.counts["eligible"] == 1
    assert result.eligibility.counts["excluded"] == 2

    assert len(tps_service.calls) == 1

    tps_registry = tps_service.calls[0][
        "registry_context"
    ]

    assert set(
        tps_registry["evidence"]
    ) == {"trades"}

    assert [
        item["canonical_evidence_id"]
        for item in tps_registry["evidence"]["trades"]
    ] == ["EV-001"]

    assert len(tvs_runtime.snapshots) == 1

    tvs_snapshot = tvs_runtime.snapshots[0]

    assert (
        tvs_snapshot.metadata["tps_performance"]
        is tps_result
    )

    tvs_trades = tvs_snapshot.registry_context["evidence"]["trades"]
    assert len(tvs_trades) == 1
    assert tvs_trades[0]["canonical_evidence_id"] == in_scope_trade["canonical_evidence_id"]
    assert (
        tvs_trades[0]["metadata"]["canonical_account_identity_resolution"]
        == "TOPOLOGY_BINDING_LOOKUP_UNAVAILABLE"
    )

    assert len(
        claim_service.bundles
    ) == 1
    assert len(
        claim_service.persisted
    ) == 1

    envelope = (
        claim_service.bundles[0]["envelope"]
    )

    assert envelope.tps_result is tps_result
    assert (
        envelope.tvs_certificate
        is tvs_certificate
    )

    # The canonical Plane-B snapshot is a typed summary, not a raw Registry
    # evidence dictionary. It must preserve the observed/mapped/eligible
    # population while the TPS/TVS projections remain strictly scope-filtered.
    assert isinstance(envelope.registry_snapshot, EvidenceStateSummary)
    assert envelope.registry_snapshot.evidence_count == 3
    assert envelope.registry_snapshot.mapped_count == 3
    assert envelope.registry_snapshot.eligible_count == 1
    assert envelope.registry_snapshot.excluded_count == 2


def test_claim_materialization_does_not_call_tps_for_non_tps_claim_type():
    non_tps_claim_types = tuple(
        claim_type
        for claim_type in ClaimType
        if claim_type
        not in ClaimMaterializationService.TPS_REQUIRED_CLAIM_TYPES
    )

    assert non_tps_claim_types, (
        "The canonical ClaimType enum must contain at least "
        "one non-TPS claim type."
    )

    claim_type = non_tps_claim_types[0]

    scope = ClaimScope(
        period_start=_utc("2026-08-01T00:00:00Z"),
        period_end=_utc("2026-08-24T23:59:59Z"),
    )

    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(
                claim_id=51,
                workspace_id=1,
                version_number=1,
            ),
            claim_type=claim_type,
            scope=scope,
            verification_method=SimpleNamespace(
                engine="TVS_V2",
            ),
        )
    )

    requirement = EvidenceRequirement(
        evidence_type="session",
        level=EvidenceRequirementLevel.REQUIRED,
        role=EvidenceRole.PRIMARY,
        origin=EvidenceOrigin.ACQUISITION,
        source_engines=("GATEWAY_ENGINE",),
        min_independent_sources=1,
        coverage_required=True,
        freshness_required=False,
        reconciliation_required=False,
    )

    registry_context = {
        "source_snapshot_id": "REG-OP-001",
        "evidence": {
            "session": (
                {
                    "canonical_evidence_id": "EV-SESSION-001",
                    "evidence_type": "session",
                    "origin": EvidenceOrigin.ACQUISITION.value,
                    "source_engine": "GATEWAY_ENGINE",
                    "timestamp": "2026-08-10T10:00:00Z",
                },
            )
        },
        "metadata": {
            "registry_snapshot_id": "REG-OP-001",
        },
    }

    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={
            claim_type: (
                requirement,
            )
        }
    )

    tps_service = SpyTPSService(
        SimpleNamespace(
            source="TPS_V2"
        )
    )

    tvs_certificate = SimpleNamespace(
        certificate_id="TVS-OP-001"
    )

    tvs_runtime = SpyTVSRuntime(
        tvs_certificate
    )

    claim_service = SpyClaimService()

    service = ClaimMaterializationService(
        claim_service=claim_service,
        tps_service=tps_service,
        tvs_runtime=tvs_runtime,
        eligibility_resolver=resolver,
    )

    result = service.materialize(
        claim=claim,
        workspace=SimpleNamespace(
            id=1
        ),
        registry_context=registry_context,
        claim_type=claim_type,
        scope=scope,
        revision_request_id="11111111-2222-4333-8444-555555555552",
        source_claim_hash="b" * 64,
        actor_user_id=41,
    )

    assert result.tps_result is None
    assert isinstance(result.snapshot_bundle, CanonicalSnapshotBundle)
    assert result.snapshot_bundle.composite_snapshot_id == result.composite_snapshot_id
    assert result.composite_snapshot_id.startswith("ucs-v2r:51:1:")
    assert not tps_service.calls
    assert len(tvs_runtime.snapshots) == 1
    assert (
        tvs_runtime.snapshots[0]
        .metadata
        .get("tps_performance")
        is None
    )
