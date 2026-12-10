from __future__ import annotations

from threading import RLock
from time import time
from typing import Any, Mapping

from .models import VerificationSnapshot


# Reserved metadata key used to carry the already-computed TPS result from the
# claim materialization boundary into TVS without changing the existing
# VerificationSnapshot constructor contract.
TPS_PERFORMANCE_METADATA_KEY = "tps_performance"
DAS_RESULT_METADATA_KEY = "das_result"
CNS_CONTEXT_METADATA_KEY = "normalized_calculation_context"
REASONING_CONTEXT_METADATA_KEY = "evidence_reasoning_context"
CACHE_IDENTITY_VERSION = "2.0"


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
            tuple[int, int, int | None, str | None, str | None, str | None],
            VerificationSnapshot,
        ] = {}
        self._lock = RLock()

    @staticmethod
    def _claim_version(snapshot: VerificationSnapshot) -> int | None:
        metadata = snapshot.metadata if isinstance(snapshot.metadata, Mapping) else {}

        for value in (
            metadata.get("version_number"),
            metadata.get("claim_version"),
        ):
            if value is None:
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                pass

        claim = snapshot.claim
        specification = getattr(claim, "specification", None)
        identity = getattr(specification, "identity", None)
        value = getattr(identity, "version_number", None)
        if value is None:
            value = getattr(claim, "version_number", None)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _metadata_value(snapshot: VerificationSnapshot, *names: str) -> str | None:
        metadata = snapshot.metadata if isinstance(snapshot.metadata, Mapping) else {}
        for name in names:
            value = metadata.get(name)
            if value is not None and str(value).strip():
                return str(value)
        return None

    @classmethod
    def _identity_from_snapshot(
        cls,
        snapshot: VerificationSnapshot,
    ) -> tuple[int, int, int | None, str | None, str | None, str | None]:
        metadata = snapshot.metadata if isinstance(snapshot.metadata, Mapping) else {}
        source_snapshot_id = snapshot.source_snapshot_id or cls._metadata_value(
            snapshot,
            "source_snapshot_id",
            "registry_snapshot_id",
            "materialization_snapshot_id",
        )
        calculation_run_id = cls._metadata_value(
            snapshot,
            "calculation_run_id",
            "tps_calculation_run_id",
            "run_id",
        )
        scope_fingerprint = cls._metadata_value(
            snapshot,
            "scope_fingerprint",
            "claim_scope_fingerprint",
        )
        return (
            int(snapshot.workspace_id),
            int(snapshot.claim_schema_id),
            cls._claim_version(snapshot),
            source_snapshot_id,
            calculation_run_id,
            scope_fingerprint,
        )

    @classmethod
    def _identity_matches(
        cls,
        snapshot: VerificationSnapshot,
        *,
        version_number: int | None,
        source_snapshot_id: str | None,
        calculation_run_id: str | None,
        scope_fingerprint: str | None,
    ) -> bool:
        identity = cls._identity_from_snapshot(snapshot)
        _, _, cached_version, cached_source_snapshot_id, cached_run_id, cached_scope_fingerprint = identity

        constraints = (
            version_number is not None,
            source_snapshot_id is not None,
            calculation_run_id is not None,
            scope_fingerprint is not None,
        )
        # A cache hit must carry enough request identity to prove that the
        # snapshot belongs to the requested canonical state. Workspace+claim
        # alone is deliberately insufficient.
        if not any(constraints):
            return False

        if version_number is not None and cached_version != int(version_number):
            return False
        if source_snapshot_id is not None and cached_source_snapshot_id != str(source_snapshot_id):
            return False
        if calculation_run_id is not None and cached_run_id != str(calculation_run_id):
            return False
        if scope_fingerprint is not None and cached_scope_fingerprint != str(scope_fingerprint):
            return False

        # Version by itself is not a freshness boundary. Require at least one
        # materialization/calculation/scope discriminator whenever version is
        # the only supplied identity signal.
        if version_number is not None and not any(
            (source_snapshot_id, calculation_run_id, scope_fingerprint)
        ):
            return False

        return True

    def get(
        self,
        *,
        workspace_id: int,
        claim_schema_id: int,
        version_number: int | None = None,
        source_snapshot_id: str | None = None,
        calculation_run_id: str | None = None,
        scope_fingerprint: str | None = None,
    ) -> VerificationSnapshot | None:
        base = (
            int(workspace_id),
            int(claim_schema_id),
        )

        now = time()

        with self._lock:
            if not any((
                version_number is not None,
                source_snapshot_id is not None,
                calculation_run_id is not None,
                scope_fingerprint is not None,
            )):
                return None

            candidates = [
                (key, snapshot)
                for key, snapshot in self._entries.items()
                if key[:2] == base
            ]

            for key, snapshot in candidates:
                if now - snapshot.created_at > self.ttl_seconds:
                    self._entries.pop(key, None)
                    continue

                if self._identity_matches(
                    snapshot,
                    version_number=version_number,
                    source_snapshot_id=source_snapshot_id,
                    calculation_run_id=calculation_run_id,
                    scope_fingerprint=scope_fingerprint,
                ):
                    return snapshot

            return None

    def set(
        self,
        snapshot: VerificationSnapshot,
    ) -> VerificationSnapshot:
        key = self._identity_from_snapshot(snapshot)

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
        das_result: Any | None = None,
        normalized_calculation_context: Any | None = None,
        evidence_reasoning_context: Any | None = None,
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
            snapshot_metadata[TPS_PERFORMANCE_METADATA_KEY] = tps_performance
        if das_result is not None:
            snapshot_metadata[DAS_RESULT_METADATA_KEY] = das_result
        if normalized_calculation_context is not None:
            snapshot_metadata[CNS_CONTEXT_METADATA_KEY] = normalized_calculation_context
        if evidence_reasoning_context is not None:
            snapshot_metadata[REASONING_CONTEXT_METADATA_KEY] = evidence_reasoning_context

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
            workspace = int(workspace_id)

            if claim_schema_id is not None:
                claim = int(claim_schema_id)
                keys = tuple(
                    key
                    for key in self._entries
                    if key[0] == workspace and key[1] == claim
                )
            else:
                keys = tuple(
                    key
                    for key in self._entries
                    if key[0] == workspace
                )

            for key in keys:
                self._entries.pop(key, None)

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
    "DAS_RESULT_METADATA_KEY",
    "CNS_CONTEXT_METADATA_KEY",
    "REASONING_CONTEXT_METADATA_KEY",
    "CACHE_IDENTITY_VERSION",
    "VerificationSnapshotCache",
]
