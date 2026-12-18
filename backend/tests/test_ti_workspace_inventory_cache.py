from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from time import sleep

import pytest

from app.services.trust_intelligence_v2.workspace_inventory_cache import (
    WorkspaceClaimInventoryCache,
)


def test_inventory_cache_is_scoped_to_database_engine_and_workspace():
    cache = WorkspaceClaimInventoryCache(max_entries=8, ttl_seconds=30)
    engine_a = object()
    engine_b = object()
    loads = []

    def loader(label):
        def load():
            loads.append(label)
            return ({"claim_id": label},)
        return load

    a = cache.get_or_load(database_engine=engine_a, workspace_id=1, loader=loader("a-w1"))
    b = cache.get_or_load(database_engine=engine_a, workspace_id=2, loader=loader("a-w2"))
    c = cache.get_or_load(database_engine=engine_b, workspace_id=1, loader=loader("b-w1"))
    a_again = cache.get_or_load(database_engine=engine_a, workspace_id=1, loader=loader("unexpected"))

    assert a == a_again == ({"claim_id": "a-w1"},)
    assert b == ({"claim_id": "a-w2"},)
    assert c == ({"claim_id": "b-w1"},)
    assert loads == ["a-w1", "a-w2", "b-w1"]
    assert cache.stats()["entries"] == 3


def test_inventory_cache_returns_defensive_copies():
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=30)
    engine = object()
    loaded = [{"identity": {"claim_id": 61}, "lifecycle": {"state": "LOCKED"}}]

    first = cache.get_or_load(
        database_engine=engine, workspace_id=1, loader=lambda: loaded
    )
    first[0]["identity"]["claim_id"] = 999
    first[0]["lifecycle"]["state"] = "MUTATED"

    second = cache.get_or_load(
        database_engine=engine,
        workspace_id=1,
        loader=lambda: pytest.fail("the cached entry should be reused"),
    )
    assert second == [{"identity": {"claim_id": 61}, "lifecycle": {"state": "LOCKED"}}]


def test_inventory_cache_expires_entries(monkeypatch):
    import app.services.trust_intelligence_v2.workspace_inventory_cache as module

    now = [100.0]
    monkeypatch.setattr(module, "monotonic", lambda: now[0])
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=5)
    engine = object()
    count = [0]

    def loader():
        count[0] += 1
        return ({"version": count[0]},)

    assert cache.get_or_load(database_engine=engine, workspace_id=1, loader=loader) == ({"version": 1},)
    now[0] += 6
    assert cache.get_or_load(database_engine=engine, workspace_id=1, loader=loader) == ({"version": 2},)
    assert count[0] == 2


def test_inventory_cache_invalidation_during_load_does_not_cache_stale_value():
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=30)
    engine = object()
    entered = Event()
    release = Event()
    count = [0]
    count_lock = Lock()

    def loader():
        with count_lock:
            count[0] += 1
            current = count[0]
        if current == 1:
            entered.set()
            assert release.wait(timeout=5)
            return ({"claim_version": "pre-commit"},)
        return ({"claim_version": "post-commit"},)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            cache.get_or_load,
            database_engine=engine,
            workspace_id=1,
            loader=loader,
        )
        assert entered.wait(timeout=5)
        cache.invalidate(database_engine=engine, workspace_id=1)
        release.set()
        result = future.result(timeout=5)

    assert result == ({"claim_version": "post-commit"},)
    assert count[0] == 2
    assert cache.get_or_load(
        database_engine=engine,
        workspace_id=1,
        loader=lambda: pytest.fail("fresh post-commit cache entry should be reused"),
    ) == ({"claim_version": "post-commit"},)


def test_inventory_cache_coalesces_concurrent_loads_for_one_workspace():
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=30)
    engine = object()
    calls = [0]
    calls_lock = Lock()

    def loader():
        with calls_lock:
            calls[0] += 1
        sleep(0.03)
        return ({"claim_id": 61},)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(
            lambda _: cache.get_or_load(
                database_engine=engine, workspace_id=1, loader=loader
            ),
            range(8),
        ))

    assert all(result == ({"claim_id": 61},) for result in results)
    assert calls[0] == 1


def test_inventory_cache_is_bounded_and_clear_drops_entries():
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=30)
    engine = object()
    for workspace_id in (1, 2, 3):
        cache.get_or_load(
            database_engine=engine,
            workspace_id=workspace_id,
            loader=lambda workspace_id=workspace_id: ({"workspace_id": workspace_id},),
        )
    assert cache.stats()["entries"] == 2
    cache.clear()
    stats = cache.stats()
    assert stats["entries"] == 0
    assert stats["bytes"] == 0
    assert stats["inflight_keys"] == 0
    assert stats["generation_keys"] == 0


def test_inventory_cache_enforces_per_entry_and_total_byte_budgets():
    from app.services.trust_intelligence_v2.workspace_inventory_cache import _deep_size

    engine = object()
    small = ({"value": "x" * 64},)
    entry_bytes = _deep_size(small)
    cache = WorkspaceClaimInventoryCache(
        max_entries=8,
        ttl_seconds=30,
        max_total_bytes=entry_bytes + 8,
        max_entry_bytes=entry_bytes,
    )

    first = cache.get_or_load(database_engine=engine, workspace_id=1, loader=lambda: small)
    assert first == small
    assert cache.stats()["bytes"] <= cache.max_total_bytes

    oversized = ({"value": "y" * (entry_bytes * 4)},)
    result = cache.get_or_load(
        database_engine=engine,
        workspace_id=2,
        loader=lambda: oversized,
    )
    assert result == oversized
    assert cache.stats()["entries"] == 1
    assert cache.stats()["bytes"] <= cache.max_total_bytes


def test_inventory_cache_cleans_generation_metadata_after_invalidation():
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=30)
    engine = object()
    cache.get_or_load(
        database_engine=engine,
        workspace_id=1,
        loader=lambda: ({"workspace_id": 1},),
    )
    cache.invalidate(database_engine=engine, workspace_id=1)
    assert cache.stats()["generation_keys"] == 0


def test_invalid_database_scope_does_not_store_cache_entries():
    cache = WorkspaceClaimInventoryCache(max_entries=2, ttl_seconds=30)
    result = cache.get_or_load(
        database_engine=None,
        workspace_id=1,
        loader=lambda: ({"workspace_id": 1},),
    )
    assert result == ({"workspace_id": 1},)
    assert cache.stats()["entries"] == 0
