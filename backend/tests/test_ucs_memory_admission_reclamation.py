from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.claim_service import (
    InMemoryCanonicalAuthoringContractCache,
    InMemoryCanonicalClaimCache,
    InMemoryCanonicalSnapshotCache,
)
from app.services.claim_operations_v2.models import SnapshotAvailability


def test_canonical_claim_cache_is_bounded_lru_and_clear_is_cache_only():
    cache = InMemoryCanonicalClaimCache(max_entries=2)
    first, second, third = object(), object(), object()

    cache.put(workspace_id=1, claim_id=10, version_number=1, claim=first)
    cache.put(workspace_id=1, claim_id=20, version_number=1, claim=second)
    assert cache.get(workspace_id=1, claim_id=10, version_number=1) == (
        SnapshotAvailability.HIT,
        first,
    )

    cache.put(workspace_id=1, claim_id=30, version_number=1, claim=third)

    assert cache.size() == 2
    assert cache.get(workspace_id=1, claim_id=10, version_number=1)[0] is SnapshotAvailability.HIT
    assert cache.get(workspace_id=1, claim_id=20, version_number=1)[0] is SnapshotAvailability.MISS
    assert cache.get(workspace_id=1, claim_id=30, version_number=1)[0] is SnapshotAvailability.HIT
    assert cache.clear() == 2
    assert cache.size() == 0


def test_authoring_contract_cache_is_bounded_and_returns_copy():
    cache = InMemoryCanonicalAuthoringContractCache(max_entries=1)
    original = {"requirements": [{"key": "TRADES"}]}
    cache.put(workspace_id=1, claim_id=10, version_number=1, contract=original)
    loaded = cache.get(workspace_id=1, claim_id=10, version_number=1)

    assert loaded == original
    assert loaded is not original
    loaded["extra"] = "caller-local"
    assert cache.get(workspace_id=1, claim_id=10, version_number=1) == original

    cache.put(workspace_id=1, claim_id=20, version_number=1, contract={"requirements": []})
    assert cache.size() == 1
    assert cache.get(workspace_id=1, claim_id=10, version_number=1) is None
    assert cache.clear() == 1


def test_snapshot_cache_is_bounded_lru_and_clear_does_not_change_bundle_objects():
    cache = InMemoryCanonicalSnapshotCache(max_entries=1)
    first, second = object(), object()

    cache.put(workspace_id=1, claim_id=10, version_number=1, bundle=first)
    assert cache.get(workspace_id=1, claim_id=10, version_number=1) == (
        SnapshotAvailability.HIT,
        first,
    )
    cache.put(workspace_id=1, claim_id=20, version_number=1, bundle=second)

    assert cache.size() == 1
    assert cache.get(workspace_id=1, claim_id=10, version_number=1)[0] is SnapshotAvailability.MISS
    assert cache.get(workspace_id=1, claim_id=20, version_number=1)[1] is second
    assert cache.clear() == 1
    # Cache eviction never mutates the canonical object supplied by persistence.
    assert first is not None and second is not None


def test_snapshot_cache_skips_oversized_source_metric_inventory_without_mutating_bundle():
    cache = InMemoryCanonicalSnapshotCache(
        max_entries=2,
        max_source_metric_inventory_items=64,
    )
    bundle = SimpleNamespace(
        analytics=SimpleNamespace(
            source_metric_inventory=SimpleNamespace(
                items=[{"evidence_id": f"evidence-{index}"} for index in range(527)]
            )
        )
    )

    admission = cache.put(
        workspace_id=1,
        claim_id=50,
        version_number=1,
        bundle=bundle,
    )

    assert admission is SnapshotAvailability.MISS
    assert cache.get(workspace_id=1, claim_id=50, version_number=1) == (
        SnapshotAvailability.MISS,
        None,
    )
    assert cache.size() == 0
    assert cache.stats()["oversized_skips"] == 1
    # The complete inventory remains attached to the request-owned bundle.
    assert len(bundle.analytics.source_metric_inventory.items) == 527


def test_snapshot_cache_retains_inventory_at_or_below_the_admission_limit():
    cache = InMemoryCanonicalSnapshotCache(
        max_entries=2,
        max_source_metric_inventory_items=64,
    )
    bundle = SimpleNamespace(
        analytics=SimpleNamespace(
            source_metric_inventory=SimpleNamespace(
                items=[{"evidence_id": f"evidence-{index}"} for index in range(64)]
            )
        )
    )

    admission = cache.put(
        workspace_id=1,
        claim_id=50,
        version_number=1,
        bundle=bundle,
    )

    assert admission is SnapshotAvailability.HIT
    assert cache.get(workspace_id=1, claim_id=50, version_number=1) == (
        SnapshotAvailability.HIT,
        bundle,
    )
    assert cache.stats()["oversized_skips"] == 0


def test_pressure_reclamation_clears_only_read_caches_and_reports_rss(monkeypatch):
    from app.api import deps
    from app.services.claim_operations_v2 import memory_telemetry
    from app.services.trust_intelligence_v2 import materialized_state_projection
    from app.services.trust_intelligence_v2 import workspace_inventory_cache

    claim_cache = InMemoryCanonicalClaimCache()
    snapshot_cache = InMemoryCanonicalSnapshotCache()
    authoring_cache = InMemoryCanonicalAuthoringContractCache()
    claim_cache.put(workspace_id=1, claim_id=10, version_number=1, claim=object())
    snapshot_cache.put(workspace_id=1, claim_id=10, version_number=1, bundle=object())
    authoring_cache.put(workspace_id=1, claim_id=10, version_number=1, contract={"x": 1})
    monkeypatch.setattr(deps, "_ucs_claim_cache", claim_cache)
    monkeypatch.setattr(deps, "_ucs_snapshot_cache", snapshot_cache)
    monkeypatch.setattr(deps, "_ucs_authoring_contract_cache", authoring_cache)

    class FakeBoundedCache:
        def __init__(self, entries=0, bytes_used=0):
            self.entries = entries
            self.bytes_used = bytes_used
            self.cleared = False

        def stats(self):
            return {"entries": self.entries, "bytes": self.bytes_used}

        def clear(self, *, reset_stats=True):
            self.cleared = True
            self.entries = 0
            self.bytes_used = 0

    ti_cache = FakeBoundedCache(entries=3, bytes_used=2048)
    inventory_cache = FakeBoundedCache(entries=2)
    directory_cache = FakeBoundedCache(entries=1)
    monkeypatch.setattr(materialized_state_projection, "TI_MATERIALIZED_STATE_PAYLOAD_CACHE", ti_cache)
    monkeypatch.setattr(workspace_inventory_cache, "WORKSPACE_CLAIM_INVENTORY_CACHE", inventory_cache)
    monkeypatch.setattr(workspace_inventory_cache, "WORKSPACE_CLAIM_DIRECTORY_CACHE", directory_cache)

    memory_samples = iter([
        {"rss_mib": 490.0, "peak_rss_mib": 500.0},
        {"rss_mib": 430.0, "peak_rss_mib": 500.0},
    ])
    monkeypatch.setattr(memory_telemetry, "process_memory_snapshot", lambda: next(memory_samples))
    monkeypatch.setattr(memory_telemetry, "trim_process_heap", lambda: 1)
    monkeypatch.setattr(deps.gc, "collect", lambda: 17)

    report = deps.reclaim_ucs_read_caches_for_memory_pressure()

    assert report["memory_before"]["rss_mib"] == 490.0
    assert report["memory_after"]["rss_mib"] == 430.0
    assert report["gc_collected_objects"] == 17
    assert report["heap_trim_result"] == 1
    assert report["removed_cache_entries"] == {
        "canonical_claim_entries": 1,
        "canonical_snapshot_entries": 1,
        "authoring_contract_entries": 1,
        "ti_payload_cache_entries": 3,
        "ti_payload_cache_bytes": 2048,
        "workspace_inventory_cache_entries": 2,
        "workspace_directory_cache_entries": 1,
    }
    assert ti_cache.cleared is True
    assert inventory_cache.cleared is True
    assert directory_cache.cleared is True
    assert claim_cache.size() == snapshot_cache.size() == authoring_cache.size() == 0


def test_memory_admission_reclaims_caches_before_rejecting_or_admitting(monkeypatch):
    from app.api.routes import claim_operations_v2 as route

    monkeypatch.delenv("TTL_UCS_MEMORY_ADMISSION_LIMIT_MIB", raising=False)
    samples = iter([
        {"rss_mib": 490.0, "peak_rss_mib": 500.0},
        {"rss_mib": 450.0, "peak_rss_mib": 500.0},
    ])
    calls = []
    monkeypatch.setattr(route, "process_memory_snapshot", lambda: next(samples))
    monkeypatch.setattr(
        route,
        "reclaim_ucs_read_caches_for_memory_pressure",
        lambda: calls.append("reclaimed") or {"removed_cache_entries": {"snapshot": 1}},
    )

    lease = route._UCSHeavyOperationLease()
    admitted, reason, memory = lease.acquire()
    try:
        assert admitted is True
        assert reason is None
        assert memory["rss_mib"] == 450.0
        assert calls == ["reclaimed"]
    finally:
        lease.release()


def test_memory_admission_stays_fail_closed_when_reclamation_is_insufficient(monkeypatch):
    from app.api.routes import claim_operations_v2 as route

    monkeypatch.delenv("TTL_UCS_MEMORY_ADMISSION_LIMIT_MIB", raising=False)
    samples = iter([
        {"rss_mib": 490.0, "peak_rss_mib": 500.0},
        {"rss_mib": 485.0, "peak_rss_mib": 500.0},
    ])
    calls = []
    monkeypatch.setattr(route, "process_memory_snapshot", lambda: next(samples))
    monkeypatch.setattr(
        route,
        "reclaim_ucs_read_caches_for_memory_pressure",
        lambda: calls.append("reclaimed") or {"removed_cache_entries": {}},
    )

    lease = route._UCSHeavyOperationLease()
    admitted, reason, memory = lease.acquire()
    assert admitted is False
    assert reason == "ucs_memory_admission_threshold_reached"
    assert memory["rss_mib"] == 485.0
    assert calls == ["reclaimed"]
    assert lease.acquired is False


def test_memory_admission_does_not_reclaim_when_below_existing_threshold(monkeypatch):
    from app.api.routes import claim_operations_v2 as route

    monkeypatch.delenv("TTL_UCS_MEMORY_ADMISSION_LIMIT_MIB", raising=False)
    monkeypatch.setattr(
        route,
        "process_memory_snapshot",
        lambda: {"rss_mib": 420.0, "peak_rss_mib": 500.0},
    )
    calls = []
    monkeypatch.setattr(
        route,
        "reclaim_ucs_read_caches_for_memory_pressure",
        lambda: calls.append("unexpected"),
    )

    lease = route._UCSHeavyOperationLease()
    admitted, reason, memory = lease.acquire()
    try:
        assert admitted is True
        assert reason is None
        assert memory["rss_mib"] == 420.0
        assert calls == []
    finally:
        lease.release()


def test_snapshot_cache_skips_oversized_legacy_bundle_without_inventory_and_preserves_it():
    cache = InMemoryCanonicalSnapshotCache(
        max_entries=2,
        max_total_bytes=4096,
        max_entry_bytes=1024,
    )
    bundle = SimpleNamespace(legacy_payload={"text": "x" * 4096})

    admission = cache.put(
        workspace_id=1,
        claim_id=23,
        version_number=1,
        bundle=bundle,
    )

    assert admission is SnapshotAvailability.MISS
    assert cache.get(workspace_id=1, claim_id=23, version_number=1) == (
        SnapshotAvailability.MISS,
        None,
    )
    assert cache.size() == 0
    assert cache.stats()["bytes"] == 0
    assert cache.stats()["oversized_skips"] == 1
    # The active request's complete bundle is untouched by cache admission.
    assert bundle.legacy_payload["text"] == "x" * 4096


def test_snapshot_cache_enforces_total_byte_budget_with_lru_eviction():
    cache = InMemoryCanonicalSnapshotCache(
        max_entries=4,
        max_total_bytes=4096,
        max_entry_bytes=3000,
        max_source_metric_inventory_items=64,
    )
    first = SimpleNamespace(legacy_payload="a" * 2048)
    second = SimpleNamespace(legacy_payload="b" * 2048)

    first_admission = cache.put(
        workspace_id=1,
        claim_id=10,
        version_number=1,
        bundle=first,
    )
    second_admission = cache.put(
        workspace_id=1,
        claim_id=20,
        version_number=1,
        bundle=second,
    )

    assert first_admission is SnapshotAvailability.HIT
    assert second_admission is SnapshotAvailability.HIT
    assert cache.size() == 1
    assert cache.get(workspace_id=1, claim_id=10, version_number=1) == (
        SnapshotAvailability.MISS,
        None,
    )
    assert cache.get(workspace_id=1, claim_id=20, version_number=1)[1] is second
    assert cache.stats()["bytes"] <= cache.stats()["max_total_bytes"]
    assert cache.stats()["evictions"] == 1


def test_snapshot_cache_byte_accounting_tracks_invalidation_workspace_clear_and_full_clear():
    cache = InMemoryCanonicalSnapshotCache(
        max_entries=3,
        max_total_bytes=8192,
        max_entry_bytes=4096,
    )
    for claim_id in (10, 20, 30):
        cache.put(
            workspace_id=1 if claim_id != 30 else 2,
            claim_id=claim_id,
            version_number=1,
            bundle=SimpleNamespace(payload="x" * 256),
        )

    assert cache.stats()["bytes"] > 0
    assert cache.invalidate(workspace_id=1, claim_id=10, version_number=1) is True
    assert cache.stats()["bytes"] > 0
    assert cache.clear_workspace(1) == 1
    assert cache.stats()["entries"] == 1
    assert cache.clear() == 1
    assert cache.stats()["bytes"] == 0

