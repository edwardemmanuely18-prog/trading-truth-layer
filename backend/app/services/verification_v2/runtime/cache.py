from __future__ import annotations

from threading import RLock
from time import time
from typing import Any

from .models import VerificationSnapshot


# Reserved metadata key used to carry the already-computed TPS result from the
# claim materialization boundary into TVS without changing the existing
# VerificationSnapshot constructor contract.
TPS_PERFORMANCE_METADATA_KEY = "tps_performance"


class VerificationSnapshotCache:
    """
    Small process-local cache for already-materialized Evidence Registry
    snapshots.

    The cache is not the Evidence Registry and never acquires provider
    evidence. It only retains request-ready snapshots so TVS verification
    can reuse a bounded claim-scoped snapshot.

    TPS output is carried as already-computed state under a reserved snapshot
    metadata key. The cache never computes or mutates the TPS result.
    """

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: float = 30.0,
    ) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive.")

        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")

        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._entries: dict[
            tuple[int, int],
            VerificationSnapshot,
        ] = {}
        self._lock = RLock()

    def get(
        self,
        *,
        workspace_id: int,
        claim_schema_id: int,
    ) -> VerificationSnapshot | None:
        key = (
            int(workspace_id),
            int(claim_schema_id),
        )

        now = time()

        with self._lock:
            snapshot = self._entries.get(key)

            if snapshot is None:
                return None

            if now - snapshot.created_at > self.ttl_seconds:
                self._entries.pop(
                    key,
                    None,
                )
                return None

            return snapshot

    def set(
        self,
        snapshot: VerificationSnapshot,
    ) -> VerificationSnapshot:
        key = (
            int(snapshot.workspace_id),
            int(snapshot.claim_schema_id),
        )

        with self._lock:
            self._entries[key] = snapshot

            while len(self._entries) > self.max_entries:
                oldest_key = min(
                    self._entries,
                    key=lambda item: self._entries[item].created_at,
                )
                self._entries.pop(
                    oldest_key,
                    None,
                )

        return snapshot

    def put(
        self,
        *,
        workspace_id: int,
        claim_schema_id: int,
        claim: Any,
        workspace: Any,
        registry_context: dict[str, Any],
        source_snapshot_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        tps_performance: Any | None = None,
    ) -> VerificationSnapshot:
        """
        Create and cache a request-ready VerificationSnapshot.

        `tps_performance` is already-computed upstream TPS output. It is stored
        in snapshot metadata solely so the existing VerificationSnapshot
        constructor remains backward-compatible. TVS reads it as an input and
        never recalculates it.
        """
        snapshot_metadata = dict(metadata or {})

        if tps_performance is not None:
            snapshot_metadata[TPS_PERFORMANCE_METADATA_KEY] = (
                tps_performance
            )

        snapshot = VerificationSnapshot(
            claim_schema_id=int(
                claim_schema_id
            ),
            workspace_id=int(
                workspace_id
            ),
            claim=claim,
            workspace=workspace,
            registry_context=dict(
                registry_context
            ),
            created_at=time(),
            source_snapshot_id=source_snapshot_id,
            metadata=snapshot_metadata,
        )

        return self.set(snapshot)

    def invalidate(
        self,
        *,
        workspace_id: int,
        claim_schema_id: int | None = None,
    ) -> None:
        with self._lock:
            if claim_schema_id is not None:
                self._entries.pop(
                    (
                        int(workspace_id),
                        int(claim_schema_id),
                    ),
                    None,
                )
                return

            workspace = int(workspace_id)

            keys = tuple(
                key
                for key in self._entries
                if key[0] == workspace
            )

            for key in keys:
                self._entries.pop(
                    key,
                    None,
                )

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(
                self._entries
            )


__all__ = [
    "TPS_PERFORMANCE_METADATA_KEY",
    "VerificationSnapshotCache",
]
