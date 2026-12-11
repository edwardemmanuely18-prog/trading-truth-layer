from app.services.claim_operations_v2 import (
    InMemoryCanonicalSnapshotCache,
    SnapshotAvailability,
)


def test_batch9_cache_is_publicly_exported():
    cache = InMemoryCanonicalSnapshotCache()

    status, bundle = cache.get(
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )

    assert status is SnapshotAvailability.MISS
    assert bundle is None
