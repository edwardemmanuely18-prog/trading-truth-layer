from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from threading import RLock
from time import monotonic
from typing import Any, Callable, TypeVar

T = TypeVar("T")


class WorkspaceClaimInventoryCache:
    """Small per-process cache for workspace-scoped canonical claim inventory.

    Keys retain the SQLAlchemy Engine object itself (never a rendered URL), so
    database-target routing cannot alias inventories from different databases.
    Values are copied on both ingress and egress to keep callers from mutating
    a cached canonical read model. A generation token prevents a load started
    before a committed write from repopulating the cache after invalidation.
    """

    def __init__(self, *, max_entries: int = 16, ttl_seconds: float = 30.0) -> None:
        if max_entries < 1 or ttl_seconds <= 0:
            raise ValueError("Inventory cache limits must be positive.")
        self.max_entries = int(max_entries)
        self.ttl_seconds = float(ttl_seconds)
        self._lock = RLock()
        self._items: OrderedDict[tuple[Any, int], tuple[Any, float]] = OrderedDict()
        self._key_locks: dict[tuple[Any, int], tuple[RLock, int]] = {}
        self._generations: dict[tuple[Any, int], int] = {}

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
                    with self._lock:
                        current_generation = self._generations.get(key, 0)
                        if current_generation == generation:
                            self._items[key] = (loaded, monotonic() + self.ttl_seconds)
                            self._items.move_to_end(key)
                            while len(self._items) > self.max_entries:
                                self._items.popitem(last=False)
                            return deepcopy(loaded)
                        generation = current_generation

                    # A committed write invalidated the inventory while this
                    # query was running. Retry once under the same key lock;
                    # never cache a value from the invalidated generation.
                    if attempt == 1:
                        return deepcopy(loaded)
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
            value, expires_at = item
            if expires_at <= now:
                self._items.pop(key, None)
                return None
            self._items.move_to_end(key)
            return deepcopy(value)

    def invalidate(self, *, database_engine: Any, workspace_id: int) -> None:
        if workspace_id < 1:
            return
        key = (database_engine, int(workspace_id))
        with self._lock:
            self._items.pop(key, None)
            self._generations[key] = self._generations.get(key, 0) + 1

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            # Keep generation counters for active loaders so they cannot
            # repopulate an invalidated value after this clear.
            for key in tuple(self._key_locks):
                self._generations[key] = self._generations.get(key, 0) + 1

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._items),
                "inflight_keys": len(self._key_locks),
            }


WORKSPACE_CLAIM_INVENTORY_CACHE = WorkspaceClaimInventoryCache(
    max_entries=16,
    ttl_seconds=30.0,
)
WORKSPACE_CLAIM_DIRECTORY_CACHE = WorkspaceClaimInventoryCache(
    max_entries=16,
    ttl_seconds=30.0,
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
