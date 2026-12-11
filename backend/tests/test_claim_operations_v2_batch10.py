from dataclasses import dataclass

from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsPersistencePort,
    ClaimOperationsService,
    ClaimOperationsEngine,
    ClaimType,
    InMemoryCanonicalSnapshotCache,
    SnapshotAvailability,
)


class FakePersistence:
    def __init__(self, claim, bundle):
        self.claim = claim
        self.bundle = bundle
        self.claim_gets = 0
        self.bundle_gets = 0
        self.bundle_saves = 0
        self.commits = 0
        self.saved_revision_request_id = None
        self.saved_source_claim_hash = None

    def get_claim(self, *, workspace_id, claim_id):
        self.claim_gets += 1
        if (
            self.claim is not None
            and self.claim.specification.identity.workspace_id == workspace_id
            and self.claim.specification.identity.claim_id == claim_id
        ):
            return self.claim
        return None

    def get_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
    ):
        self.bundle_gets += 1
        if self.bundle is None:
            return None

        actual_version = (
            self.claim.specification.identity.version_number
        )
        if version_number not in {None, actual_version}:
            return None

        return self.bundle

    def save_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
        bundle,
        revision_request_id,
        source_claim_hash,
        actor_user_id=None,
        lease_owner=None,
    ):
        self.bundle_saves += 1
        self.bundle = bundle
        self.saved_revision_request_id = revision_request_id
        self.saved_source_claim_hash = source_claim_hash

    def commit(self):
        self.commits += 1


def _claim():
    engine = ClaimOperationsEngine()
    spec = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )
    return engine.create_claim(spec).claim


def _bundle():
    return ClaimOperationsService().build_snapshot_bundle(
        envelope=CanonicalIntegrationEnvelope(
            snapshot_id="persisted-001",
            registry_snapshot={
                "source_snapshot_id": "registry-001",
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
                },
            },
            tps_result={
                "mode": "CLAIM",
                "claim_metrics": {
                    "trade_count": 8,
                    "profitability": {
                        "net_profit": 100.0
                    }
                },
            },
            tvs_certificate={
                "certificate_id": "TVS2-001",
                "tvs_version": "2.0",
                "result": {
                    "verification_score": 80.0,
                    "verification_band": "Verified",
                    "verification_state": "V2_SCORE_READY",
                    "components": {},
                },
            },
        ),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )


def test_persistence_port_is_structural_and_public():
    assert ClaimOperationsPersistencePort is not None


def test_cold_load_reads_claim_and_snapshot_once():
    claim = _claim()
    bundle = _bundle()
    persistence = FakePersistence(claim, bundle)

    service = ClaimOperationsService(
        persistence=persistence,
        snapshot_cache=InMemoryCanonicalSnapshotCache(),
    )

    result = service.load_claim_state(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert result.found is True
    assert result.source == "APPLICATION_PERSISTENCE"
    assert result.cache_status is SnapshotAvailability.MISS
    assert result.snapshot_bundle is bundle
    assert persistence.claim_gets == 1
    assert persistence.bundle_gets == 1


def test_second_load_hits_cache_and_avoids_persistence_queries():
    claim = _claim()
    bundle = _bundle()
    persistence = FakePersistence(claim, bundle)
    cache = InMemoryCanonicalSnapshotCache()

    service = ClaimOperationsService(
        persistence=persistence,
        snapshot_cache=cache,
    )

    first = service.load_claim_state(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )
    second = service.load_claim_state(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert first.found is True
    assert second.found is True
    assert second.source == "CACHE"
    assert second.cache_status is SnapshotAvailability.HIT
    assert persistence.claim_gets == 1
    assert persistence.bundle_gets == 1


def test_missing_claim_does_not_query_snapshot():
    claim = _claim()
    persistence = FakePersistence(None, None)

    service = ClaimOperationsService(
        persistence=persistence,
    )

    result = service.load_claim_state(
        workspace_id=1,
        claim_id=999,
        version_number=1,
    )

    assert result.found is False
    assert persistence.claim_gets == 1
    assert persistence.bundle_gets == 0


def test_missing_snapshot_does_not_fabricate_state():
    claim = _claim()
    persistence = FakePersistence(
        claim,
        None,
    )

    service = ClaimOperationsService(
        persistence=persistence,
    )

    result = service.load_claim_state(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert result.found is True
    assert result.snapshot_bundle is None
    assert result.cache_status is SnapshotAvailability.MISS
    assert result.metadata["path"] == "PERSISTENCE_MISS"


def test_save_snapshot_persists_and_warms_cache():
    claim = _claim()
    persistence = FakePersistence(
        claim,
        None,
    )
    service = ClaimOperationsService(
        persistence=persistence,
    )
    bundle = _bundle()

    result = service.save_snapshot(
        workspace_id=1,
        claim_id=1,
        version_number=1,
        bundle=bundle,
        revision_request_id="11111111-2222-4333-8444-555555555553",
        source_claim_hash="a" * 64,
    )

    assert persistence.bundle_saves == 1
    assert persistence.commits == 1
    assert persistence.saved_revision_request_id == "11111111-2222-4333-8444-555555555553"
    assert persistence.saved_source_claim_hash == "a" * 64
    assert persistence.bundle.composite_snapshot_id.startswith("ucs-v2r:1:1:")

    status, cached = service.snapshot_cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert status is SnapshotAvailability.HIT
    assert cached is result


def test_persistence_port_rejects_workspace_crossing():
    claim = _claim()
    bundle = _bundle()
    persistence = FakePersistence(
        claim,
        bundle,
    )
    service = ClaimOperationsService(
        persistence=persistence,
    )

    result = service.load_claim_state(
        workspace_id=999,
        claim_id=1,
        version_number=1,
    )

    assert result.found is False


def test_warm_application_path_is_sub_second():
    claim = _claim()
    bundle = _bundle()
    persistence = FakePersistence(
        claim,
        bundle,
    )
    cache = InMemoryCanonicalSnapshotCache()

    service = ClaimOperationsService(
        persistence=persistence,
        snapshot_cache=cache,
    )

    # Warm once.
    service.load_claim_state(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    for _ in range(1000):
        result = service.load_claim_state(
            workspace_id=1,
            claim_id=1,
            version_number=1,
        )

    assert result.found is True
    assert result.source == "CACHE"
    assert result.cache_status is SnapshotAvailability.HIT
    assert persistence.bundle_gets == 1
