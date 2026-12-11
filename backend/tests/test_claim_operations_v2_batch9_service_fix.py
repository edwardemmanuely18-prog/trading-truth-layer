from types import SimpleNamespace

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimType,
    InMemoryCanonicalSnapshotCache,
    SnapshotAvailability,
)


def _claim():
    engine = ClaimOperationsEngine()
    spec = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )
    return engine.create_claim(spec).claim


def _envelope():
    return CanonicalIntegrationEnvelope(
        registry_snapshot={
            "source_snapshot_id": "registry-009",
            "evidence_profile": {
                "total_objects": 25,
                "providers": {"MT5": 20, "IBKR": 5},
                "evidence_types": {
                    "TRADE": 8,
                    "EXECUTION": 8,
                    "POSITION": 9,
                },
                "coverage": {"coverage_ratio": 1.0},
                "freshness_status": "FRESH",
                "reconciliation_status": "RECONCILED",
            },
        },
        tps_result=SimpleNamespace(
            mode="CLAIM",
            claim_metrics=SimpleNamespace(
                trade_count=8,
                performance_band="STRONG",
                profitability=SimpleNamespace(
                    net_profit=100.0,
                ),
            ),
        ),
        tvs_certificate=SimpleNamespace(
            certificate_id="TVS2-009",
            tvs_version="2.0",
            result=SimpleNamespace(
                verification_score=80.0,
                verification_band="Verified",
                verification_state="V2_SCORE_READY",
                components=SimpleNamespace(),
            ),
        ),
        snapshot_id="composite-009",
    )


def test_snapshot_bundle_can_be_reassembled():
    service = ClaimOperationsService()
    claim = _claim()

    bundle = service.build_snapshot_bundle(
        envelope=_envelope(),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    cache = InMemoryCanonicalSnapshotCache()
    cache.put(
        workspace_id=1,
        claim_id=1,
        version_number=1,
        bundle=bundle,
    )

    status, cached = cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    state = service.assemble_from_snapshot_bundle(
        claim,
        bundle=cached,
    )

    assert status is SnapshotAvailability.HIT
    assert state.status.value == "VERIFIED"
    assert state.evidence.evidence_count == 25
    assert state.performance.net_profit == 100.0
    assert state.verification.verification_score == 80.0
