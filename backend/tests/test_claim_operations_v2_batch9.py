from time import perf_counter

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimType,
    InMemoryCanonicalSnapshotCache,
    SnapshotAvailability,
    SnapshotSourceType,
)


def _claim():
    engine = ClaimOperationsEngine()

    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )

    return engine.create_claim(
        specification
    ).claim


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
                "coverage": {
                    "coverage_ratio": 1.0
                },
                "freshness_status": "FRESH",
                "reconciliation_status": "RECONCILED",
            },
        },
        tps_result={
            "mode": "CLAIM",
            "claim_metrics": {
                "trade_count": 8,
                "profitability": {
                    "net_profit": 100.0
                }
            }
        },
        tvs_certificate={
            "certificate_id": "TVS2-009",
            "tvs_version": "2.0",
            "result": {
                "verification_score": 80.0,
                "verification_band": "Verified",
                "verification_state": "V2_SCORE_READY",
                "components": {},
            },
        },
        snapshot_id="composite-009",
        generated_at="2026-08-23T10:00:00+03:00",
    )


def test_build_snapshot_bundle_classifies_upstream_hits():
    service = ClaimOperationsService()
    claim = _claim()

    bundle = service.build_snapshot_bundle(
        envelope=_envelope(),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert bundle.evidence_meta is not None
    assert (
        bundle.evidence_meta.source_type
        is SnapshotSourceType.EVIDENCE_REGISTRY
    )
    assert (
        bundle.performance_meta.source_type
        is SnapshotSourceType.TPS
    )
    assert (
        bundle.verification_meta.source_type
        is SnapshotSourceType.TVS
    )
    assert bundle.composite_snapshot_id == "composite-009"


def test_cache_miss_and_hit_are_explicit():
    cache = InMemoryCanonicalSnapshotCache()

    status, bundle = cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert status is SnapshotAvailability.MISS
    assert bundle is None

    service = ClaimOperationsService()
    built = service.build_snapshot_bundle(
        envelope=_envelope(),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    cache.put(
        workspace_id=1,
        claim_id=1,
        version_number=1,
        bundle=built,
    )

    status, cached = cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert status is SnapshotAvailability.HIT
    assert cached is built


def test_cached_bundle_reaches_canonical_claim_state():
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
    assert state.snapshot_id == "composite-009"
    assert state.evidence.evidence_count == 25
    assert state.performance.net_profit == 100.0
    assert state.verification.verification_score == 80.0


def test_invalidate_removes_exact_claim_version():
    service = ClaimOperationsService()
    cache = InMemoryCanonicalSnapshotCache()

    bundle = service.build_snapshot_bundle(
        envelope=_envelope(),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    cache.put(
        workspace_id=1,
        claim_id=1,
        version_number=1,
        bundle=bundle,
    )
    cache.put(
        workspace_id=1,
        claim_id=1,
        version_number=2,
        bundle=bundle,
    )

    assert cache.invalidate(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    status, missing = cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )
    assert status is SnapshotAvailability.MISS
    assert missing is None

    status, existing = cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=2,
    )
    assert status is SnapshotAvailability.HIT
    assert existing is bundle


def test_workspace_clear_is_bounded_and_targeted():
    service = ClaimOperationsService()
    cache = InMemoryCanonicalSnapshotCache()
    bundle = service.build_snapshot_bundle(
        envelope=_envelope(),
        workspace_id=1,
    )

    cache.put(
        workspace_id=1,
        claim_id=1,
        version_number=1,
        bundle=bundle,
    )
    cache.put(
        workspace_id=1,
        claim_id=2,
        version_number=1,
        bundle=bundle,
    )
    cache.put(
        workspace_id=2,
        claim_id=1,
        version_number=1,
        bundle=bundle,
    )

    removed = cache.clear_workspace(1)

    assert removed == 2
    assert cache.size() == 1


def test_warm_cache_lookup_and_assembly_remain_sub_second():
    service = ClaimOperationsService()
    claim = _claim()
    cache = InMemoryCanonicalSnapshotCache()

    bundle = service.build_snapshot_bundle(
        envelope=_envelope(),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )
    cache.put(
        workspace_id=1,
        claim_id=1,
        version_number=1,
        bundle=bundle,
    )

    started = perf_counter()

    for _ in range(1000):
        status, cached = cache.get(
            workspace_id=1,
            claim_id=1,
            version_number=1,
        )
        assert status is SnapshotAvailability.HIT
        service.assemble_from_snapshot_bundle(
            claim,
            bundle=cached,
        )

    elapsed = perf_counter() - started

    assert elapsed < 1.0
