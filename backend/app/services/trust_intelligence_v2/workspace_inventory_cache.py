from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from threading import RLock
from time import monotonic
from typing import Any, Callable, TypeVar
import sys

T = TypeVar("T")


def _deep_size(value: Any, seen: set[int] | None = None) -> int:
    """Conservative size estimate for the plain dict/list inventory DTO graph."""
    if seen is None:
        seen = set()
    identity = id(value)
    if identity in seen:
        return 0
    seen.add(identity)
    size = sys.getsizeof(value)
    if isinstance(value, dict):
        size += sum(_deep_size(key, seen) + _deep_size(item, seen) for key, item in value.items())
    elif isinstance(value, (list, tuple, set, frozenset)):
        size += sum(_deep_size(item, seen) for item in value)
    return size


class WorkspaceClaimInventoryCache:
    """Small per-process cache for workspace-scoped canonical claim inventory.

    Keys retain the SQLAlchemy Engine object itself (never a rendered URL), so
    database-target routing cannot alias inventories from different databases.
    Values are copied on both ingress and egress to keep callers from mutating
    a cached canonical read model. Entry and total-byte budgets prevent a large
    workspace from consuming an unbounded share of a 512 MiB application worker.
    A generation token prevents a load started before a committed write from
    repopulating the cache after invalidation.
    """

    def __init__(
        self,
        *,
        max_entries: int = 16,
        ttl_seconds: float = 30.0,
        max_total_bytes: int = 4 * 1024 * 1024,
        max_entry_bytes: int = 2 * 1024 * 1024,
    ) -> None:
        if min(max_entries, max_total_bytes, max_entry_bytes) < 1 or ttl_seconds <= 0:
            raise ValueError("Inventory cache limits must be positive.")
        self.max_entries = int(max_entries)
        self.ttl_seconds = float(ttl_seconds)
        self.max_total_bytes = int(max_total_bytes)
        self.max_entry_bytes = min(int(max_entry_bytes), self.max_total_bytes)
        self._lock = RLock()
        self._items: OrderedDict[tuple[Any, int], tuple[Any, float, int]] = OrderedDict()
        self._key_locks: dict[tuple[Any, int], tuple[RLock, int]] = {}
        self._generations: dict[tuple[Any, int], int] = {}
        self._bytes = 0

    @staticmethod
    def database_engine(db: Any) -> Any | None:
        if db is None:
            return None
        getter = getattr(db, "get_bind", None)
        bind = getter() if callable(getter) else getattr(db, "bind", None)
        if bind is None:
            return None
        return getattr(bind, "engine", bind)

    def get_or_load(
        self,
        *,
        database_engine: Any,
        workspace_id: int,
        loader: Callable[[], T],
    ) -> T:
        if database_engine is None:
            return deepcopy(loader())
        if workspace_id < 1:
            raise ValueError("workspace_id must be positive.")
        key = (database_engine, int(workspace_id))

        with self._lock:
            entry = self._key_locks.get(key)
            if entry is None:
                key_lock = RLock()
                users = 1
            else:
                key_lock, users = entry
                users += 1
            self._key_locks[key] = (key_lock, users)

        try:
            with key_lock:
                cached = self._get(key)
                if cached is not None:
                    return cached

                with self._lock:
                    generation = self._generations.get(key, 0)

                for attempt in range(2):
                    loaded = deepcopy(loader())
                    entry_bytes = _deep_size(loaded)
                    with self._lock:
                        current_generation = self._generations.get(key, 0)
                        if current_generation == generation:
                            if entry_bytes <= self.max_entry_bytes:
                                previous = self._items.pop(key, None)
                                if previous is not None:
                                    self._bytes -= previous[2]
                                while self._items and (
                                    len(self._items) >= self.max_entries
                                    or self._bytes + entry_bytes > self.max_total_bytes
                                ):
                                    _, (_, _, evicted_bytes) = self._items.popitem(last=False)
                                    self._bytes -= evicted_bytes
                                if self._bytes + entry_bytes <= self.max_total_bytes:
                                    self._items[key] = (
                                        loaded,
                                        monotonic() + self.ttl_seconds,
                                        entry_bytes,
                                    )
                                    self._bytes += entry_bytes
                                    self._items.move_to_end(key)
                            return deepcopy(loaded)
                        generation = current_generation

                    # A committed write invalidated the inventory while this
                    # query was running. Retry once under the same key lock;
                    # never cache a value from the invalidated generation.
                    if attempt == 1:
                        raise RuntimeError(
                            "Workspace claim inventory changed repeatedly during the read; retry the request."
                        )
                raise RuntimeError("Workspace claim inventory cache load did not complete.")
        finally:
            with self._lock:
                current = self._key_locks.get(key)
                if current is not None and current[0] is key_lock:
                    if current[1] <= 1:
                        self._key_locks.pop(key, None)
                        self._generations.pop(key, None)
                    else:
                        self._key_locks[key] = (key_lock, current[1] - 1)

    def _get(self, key: tuple[Any, int]) -> Any | None:
        now = monotonic()
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            value, expires_at, entry_bytes = item
            if expires_at <= now:
                self._items.pop(key, None)
                self._bytes -= entry_bytes
                return None
            self._items.move_to_end(key)
            return deepcopy(value)

    def invalidate(self, *, database_engine: Any, workspace_id: int) -> None:
        if workspace_id < 1:
            return
        key = (database_engine, int(workspace_id))
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._bytes -= previous[2]
            if key in self._key_locks:
                self._generations[key] = self._generations.get(key, 0) + 1
            else:
                self._generations.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0
            # Keep generation counters for active loaders so they cannot
            # repopulate an invalidated value after this clear.
            for key in tuple(self._key_locks):
                self._generations[key] = self._generations.get(key, 0) + 1
            for key in tuple(self._generations):
                if key not in self._key_locks:
                    self._generations.pop(key, None)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._items),
                "bytes": self._bytes,
                "inflight_keys": len(self._key_locks),
                "generation_keys": len(self._generations),
            }


WORKSPACE_CLAIM_INVENTORY_CACHE = WorkspaceClaimInventoryCache(
    max_entries=16,
    ttl_seconds=30.0,
    max_total_bytes=4 * 1024 * 1024,
    max_entry_bytes=2 * 1024 * 1024,
)
WORKSPACE_CLAIM_DIRECTORY_CACHE = WorkspaceClaimInventoryCache(
    max_entries=16,
    ttl_seconds=30.0,
    max_total_bytes=4 * 1024 * 1024,
    max_entry_bytes=2 * 1024 * 1024,
)


def invalidate_workspace_claim_inventory(db: Any, workspace_id: int) -> None:
    database_engine = WORKSPACE_CLAIM_INVENTORY_CACHE.database_engine(db)
    if database_engine is not None:
        WORKSPACE_CLAIM_INVENTORY_CACHE.invalidate(
            database_engine=database_engine,
            workspace_id=int(workspace_id),
        )
        WORKSPACE_CLAIM_DIRECTORY_CACHE.invalidate(
            database_engine=database_engine,
            workspace_id=int(workspace_id),
        )
