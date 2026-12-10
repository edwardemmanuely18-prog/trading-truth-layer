from __future__ import annotations

"""
Institutional Evidence Deduplicator

The Evidence Deduplicator prevents duplicate evidence from entering the
Trading Truth Layer (TTL) while supporting incremental synchronization.

Responsibilities
----------------
- Detect duplicates using the in-memory cache.
- Consult the durable Evidence Registry when the cache is cold.
- Record fingerprints only after successful synchronization.
- Prevent duplicate synchronization across repeated adapter runs.
- Export duplicate metrics.
- Validate deduplication state.

The deduplicator does NOT:
- Canonicalize evidence
- Verify evidence
- Publish evidence
- Modify evidence

Incremental synchronization invariant
-------------------------------------
A fingerprint becomes locally "processed" only after the synchronization
pipeline confirms successful registration/persistence. Therefore a failed
synchronization can be retried safely.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import inspect
from typing import Any, Callable, Iterable, Sequence

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    RawEvidence,
)


# ============================================================================
# Duplicate Record
# ============================================================================

@dataclass(slots=True)
class DuplicateRecord:
    """
    Stores information about successfully synchronized evidence.
    """

    evidence_hash: str
    provider_name: str
    provider_platform: str
    broker_account_id: str | None
    first_seen: datetime
    last_seen: datetime
    occurrences: int = 1
    workspace_id: int | None = None


# ============================================================================
# Deduplication Metrics
# ============================================================================

@dataclass(slots=True)
class DeduplicationMetrics:
    processed: int = 0
    unique: int = 0
    duplicates: int = 0
    persistent_duplicates: int = 0


# ============================================================================
# Evidence Deduplicator
# ============================================================================

class EvidenceDeduplicator:
    """
    Incremental evidence deduplication service.

    The in-memory cache is an optimization only. Durable Evidence Registry
    state is authoritative when the cache does not contain the fingerprint.
    """

    def __init__(
        self,
        *,
        persistent_exists: Callable[..., bool] | None = None,
        persistent_exists_many: Callable[[Sequence[str], int], Iterable[str]] | None = None,
    ) -> None:
        # Evidence payload hashes are content-integrity fingerprints. They are
        # not globally unique registration identities: equal payloads in two
        # workspaces must remain independently registrable. Scope the runtime
        # cache by (workspace_id, payload hash) and keep the payload hash itself
        # unchanged for integrity/provenance purposes.
        self._records: dict[tuple[int | None, str], DuplicateRecord] = {}
        self._metrics = DeduplicationMetrics()
        self._persistent_exists = persistent_exists
        self._persistent_lookup_accepts_workspace = self._accepts_workspace_arg(
            persistent_exists
        )
        self._persistent_exists_many = persistent_exists_many

    @staticmethod
    def _accepts_workspace_arg(lookup: Callable[..., bool] | None) -> bool:
        if lookup is None:
            return False
        try:
            parameters = inspect.signature(lookup).parameters.values()
        except (TypeError, ValueError):
            return False
        positional = [
            item for item in parameters
            if item.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        return (
            len(positional) >= 2
            or any(item.kind == inspect.Parameter.VAR_POSITIONAL for item in parameters)
        )

    @staticmethod
    def _key(evidence_hash: str, workspace_id: int | None) -> tuple[int | None, str]:
        normalized = str(evidence_hash).strip()
        if not normalized:
            raise ValueError("Evidence hash is required.")
        return workspace_id, normalized

    @staticmethod
    def _workspace_id(evidence: RawEvidence) -> int | None:
        metadata = getattr(evidence, "metadata", None)
        workspace = getattr(metadata, "workspace", None)
        value = getattr(workspace, "workspace_id", None)
        return int(value) if value is not None else None

    # ------------------------------------------------------------------

    @property
    def metrics(self) -> DeduplicationMetrics:
        return self._metrics

    # ------------------------------------------------------------------

    def set_persistent_lookup(
        self,
        persistent_exists: Callable[..., bool] | None,
    ) -> None:
        """
        Configure the durable fingerprint lookup.

        The durable lookup belongs to the persistence boundary; the
        deduplicator only consumes its boolean result.
        """
        self._persistent_exists = persistent_exists
        self._persistent_lookup_accepts_workspace = self._accepts_workspace_arg(
            persistent_exists
        )

    # ------------------------------------------------------------------

    def exists(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> bool:
        """
        Return True when the fingerprint is known locally in this workspace.

        When workspace_id is omitted, preserve the legacy query shape only if
        the fingerprint is unambiguous across cached workspaces. Ambiguous
        cross-workspace lookups return False rather than selecting one tenant.
        """
        if workspace_id is not None:
            return self._key(evidence_hash, workspace_id) in self._records
        matches = [key for key in self._records if key[1] == str(evidence_hash).strip()]
        return len(matches) == 1

    # ------------------------------------------------------------------

    def durable_exists(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> bool:
        """
        Return True when the fingerprint exists in durable registry state for
        the specified workspace. A legacy one-argument callback is accepted
        only for workspace-less calls; it is never used as a global fallback
        for a known workspace.
        """
        if self._persistent_exists is None:
            return False
        if self._persistent_lookup_accepts_workspace:
            return bool(self._persistent_exists(evidence_hash, workspace_id))
        if workspace_id is not None:
            raise RuntimeError(
                "workspace-scoped evidence deduplication requires a persistent lookup "
                "that accepts (evidence_hash, workspace_id)"
            )
        return bool(self._persistent_exists(evidence_hash))

    # ------------------------------------------------------------------

    def durable_existing_hashes(
        self,
        evidence_hashes: Sequence[str],
        *,
        workspace_id: int,
    ) -> set[str] | None:
        """Batch-check durable hashes; None means batch lookup is unavailable.

        Errors deliberately propagate to the caller, which may fall back to the
        legacy scalar lookup. The bulk callback must always receive an explicit
        workspace ID to preserve tenant isolation.
        """
        if self._persistent_exists_many is None:
            return None
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer for batch duplicate detection")
        normalized = tuple(sorted({str(value).strip() for value in evidence_hashes if str(value).strip()}))
        if not normalized:
            return set()
        found = self._persistent_exists_many(normalized, workspace_id)
        return {str(value).strip() for value in found if str(value).strip()}

    def uncached_hashes(self, evidences: Iterable[RawEvidence]) -> tuple[str, ...]:
        """Return unique workspace-scoped hashes that still need durable lookup.

        Local-cache hits are omitted because successful registrations are cached
        only after durable persistence. This preserves the zero-query warm-cache
        path while allowing cold-cache batches to use one bounded database read.
        """
        pending: set[str] = set()
        for evidence in evidences:
            evidence_hash = getattr(evidence, "evidence_hash", None)
            if evidence_hash is None:
                continue
            key = self._key(evidence_hash, self._workspace_id(evidence))
            if key not in self._records and key[1]:
                pending.add(key[1])
        return tuple(sorted(pending))

    # ------------------------------------------------------------------

    def register(
        self,
        *,
        evidence_hash: str,
        provider_name: str,
        provider_platform: str,
        broker_account_id: str | None = None,
        workspace_id: int | None = None,
    ) -> DuplicateRecord:
        """
        Mark evidence as successfully synchronized.

        Calling register does not perform duplicate decisioning. The caller
        must invoke process() first.
        """
        if not evidence_hash:
            raise ValueError(
                "Evidence hash is required."
            )

        now = datetime.now(timezone.utc)

        key = self._key(evidence_hash, workspace_id)
        existing = self._records.get(key)

        if existing is not None:
            existing.last_seen = now
            existing.occurrences += 1
            return existing

        record = DuplicateRecord(
            evidence_hash=evidence_hash,
            provider_name=provider_name,
            provider_platform=provider_platform,
            broker_account_id=broker_account_id,
            first_seen=now,
            last_seen=now,
            workspace_id=workspace_id,
        )

        self._records[key] = record
        self._metrics.unique += 1

        return record

    # ------------------------------------------------------------------

    def should_process(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> bool:
        """
        Determine whether this fingerprint is new to the synchronization
        pipeline.

        Local cache is checked first. On a cache miss the durable Registry is
        consulted so a fresh application process can continue incrementally.
        """
        key = self._key(evidence_hash, workspace_id)
        normalized = key[1]
        if key in self._records:
            return False

        if self.durable_exists(normalized, workspace_id=workspace_id):
            return False

        return True

    # ------------------------------------------------------------------

    def get(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> DuplicateRecord | None:
        if workspace_id is not None:
            return self._records.get(self._key(evidence_hash, workspace_id))
        matches = [
            record for (record_workspace, record_hash), record in self._records.items()
            if record_hash == str(evidence_hash).strip()
        ]
        return matches[0] if len(matches) == 1 else None

    # ------------------------------------------------------------------

    def remove(
        self,
        evidence_hash: str,
        *,
        workspace_id: int | None = None,
    ) -> bool:
        if workspace_id is None:
            matches = [key for key in self._records if key[1] == str(evidence_hash).strip()]
            if len(matches) != 1:
                return False
            key = matches[0]
        else:
            key = self._key(evidence_hash, workspace_id)
        if key not in self._records:
            return False

        del self._records[key]

        self._metrics.unique -= 1

        return True

    # ------------------------------------------------------------------

    def clear(self) -> None:
        self._records.clear()
        self._metrics = DeduplicationMetrics()

    # ------------------------------------------------------------------

    def records(self) -> list[DuplicateRecord]:
        return list(self._records.values())

    # ------------------------------------------------------------------

    def statistics(self) -> dict[str, Any]:
        duplicate_rate = 0.0

        if self._metrics.processed > 0:
            duplicate_rate = (
                self._metrics.duplicates
                / self._metrics.processed
            )

        return {
            "processed": self._metrics.processed,
            "unique": self._metrics.unique,
            "duplicates": self._metrics.duplicates,
            "persistent_duplicates": self._metrics.persistent_duplicates,
            "duplicate_rate": duplicate_rate,
            "stored_hashes": len(self._records),
            "incremental_mode": self._persistent_exists is not None,
        }

    # ------------------------------------------------------------------

    def validate(self) -> list[str]:
        issues: list[str] = []

        if self._metrics.processed < 0:
            issues.append(
                "Processed count cannot be negative."
            )

        if self._metrics.unique < 0:
            issues.append(
                "Unique count cannot be negative."
            )

        if self._metrics.duplicates < 0:
            issues.append(
                "Duplicate count cannot be negative."
            )

        if self._metrics.persistent_duplicates < 0:
            issues.append(
                "Persistent duplicate count cannot be negative."
            )

        if len(self._records) != self._metrics.unique:
            issues.append(
                "Stored record count does not match unique metric."
            )

        return issues

    # ------------------------------------------------------------------

    def should_process_evidence(
        self,
        evidence: RawEvidence,
    ) -> bool:
        """
        Determine whether RawEvidence is new.

        This method only decides. It does not mutate the deduplication cache.
        The successful synchronization path must call register_success().
        """
        evidence_hash = evidence.evidence_hash

        if evidence_hash is None:
            raise ValueError(
                "RawEvidence does not contain an evidence hash."
            )

        return self.should_process(
            evidence_hash,
            workspace_id=self._workspace_id(evidence),
        )

    # ------------------------------------------------------------------

    def register_success(
        self,
        evidence: RawEvidence,
    ) -> DuplicateRecord:
        """
        Record RawEvidence after successful synchronization.

        This is deliberately separate from process() so a failed pipeline
        execution remains retryable.
        """
        evidence_hash = evidence.evidence_hash

        if evidence_hash is None:
            raise ValueError(
                "RawEvidence does not contain an evidence hash."
            )

        return self.register(
            evidence_hash=evidence_hash,
            provider_name=evidence.provider_name,
            provider_platform=evidence.provider_platform,
            broker_account_id=evidence.broker_account_id,
            workspace_id=self._workspace_id(evidence),
        )

    # ------------------------------------------------------------------

    def note_duplicate(
        self,
        evidence: RawEvidence,
        *,
        persistent: bool = False,
    ) -> None:
        """
        Record that an incoming fingerprint was skipped as an existing item.
        """
        evidence_hash = evidence.evidence_hash

        if evidence_hash is None:
            raise ValueError(
                "RawEvidence does not contain an evidence hash."
            )

        self._metrics.processed += 1
        self._metrics.duplicates += 1

        if persistent:
            self._metrics.persistent_duplicates += 1

        # Warm the local cache when the durable registry already knows it.
        workspace_id = self._workspace_id(evidence)
        key = self._key(evidence_hash, workspace_id)
        if key not in self._records:
            self._records[key] = DuplicateRecord(
                evidence_hash=evidence_hash,
                provider_name=evidence.provider_name,
                provider_platform=evidence.provider_platform,
                broker_account_id=evidence.broker_account_id,
                first_seen=datetime.now(timezone.utc),
                last_seen=datetime.now(timezone.utc),
                workspace_id=workspace_id,
            )
            self._metrics.unique += 1

    # ------------------------------------------------------------------

    def process(
        self,
        evidence: RawEvidence,
        *,
        persistence_prefetched: bool = False,
        persisted_exists: bool | None = None,
    ) -> bool:
        """
        Pipeline decision entry point.

        Returns:
            True  -> new evidence; continue through synchronization.
            False -> already synchronized; skip it.

        This method does not mark unique evidence as processed. The caller
        must invoke register_success() only after the complete pipeline has
        succeeded.
        """
        evidence_hash = evidence.evidence_hash

        if evidence_hash is None:
            raise ValueError(
                "RawEvidence does not contain an evidence hash."
            )

        self._metrics.processed += 1

        workspace_id = self._workspace_id(evidence)
        key = self._key(evidence_hash, workspace_id)
        if key in self._records:
            self._metrics.duplicates += 1
            return False

        if persistence_prefetched:
            if persisted_exists not in (True, False):
                raise ValueError("persisted_exists must be supplied when persistence_prefetched=True")
            durable_duplicate = persisted_exists
        else:
            durable_duplicate = self.durable_exists(evidence_hash, workspace_id=workspace_id)

        if durable_duplicate:
            self._metrics.duplicates += 1
            self._metrics.persistent_duplicates += 1
            self._records[key] = DuplicateRecord(
                evidence_hash=evidence_hash,
                provider_name=evidence.provider_name,
                provider_platform=evidence.provider_platform,
                broker_account_id=evidence.broker_account_id,
                first_seen=datetime.now(timezone.utc),
                last_seen=datetime.now(timezone.utc),
                workspace_id=workspace_id,
            )
            self._metrics.unique += 1
            return False

        return True


__all__ = [
    "DuplicateRecord",
    "DeduplicationMetrics",
    "EvidenceDeduplicator",
]
