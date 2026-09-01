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
from typing import Any, Callable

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
        persistent_exists: Callable[[str], bool] | None = None,
    ) -> None:
        self._records: dict[str, DuplicateRecord] = {}
        self._metrics = DeduplicationMetrics()
        self._persistent_exists = persistent_exists

    # ------------------------------------------------------------------

    @property
    def metrics(self) -> DeduplicationMetrics:
        return self._metrics

    # ------------------------------------------------------------------

    def set_persistent_lookup(
        self,
        persistent_exists: Callable[[str], bool] | None,
    ) -> None:
        """
        Configure the durable fingerprint lookup.

        The durable lookup belongs to the persistence boundary; the
        deduplicator only consumes its boolean result.
        """
        self._persistent_exists = persistent_exists

    # ------------------------------------------------------------------

    def exists(
        self,
        evidence_hash: str,
    ) -> bool:
        """
        Return True when the fingerprint is known locally.
        """
        return evidence_hash in self._records

    # ------------------------------------------------------------------

    def durable_exists(
        self,
        evidence_hash: str,
    ) -> bool:
        """
        Return True when the fingerprint exists in durable registry state.
        """
        if self._persistent_exists is None:
            return False

        return bool(
            self._persistent_exists(evidence_hash)
        )

    # ------------------------------------------------------------------

    def register(
        self,
        *,
        evidence_hash: str,
        provider_name: str,
        provider_platform: str,
        broker_account_id: str | None = None,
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

        existing = self._records.get(evidence_hash)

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
        )

        self._records[evidence_hash] = record
        self._metrics.unique += 1

        return record

    # ------------------------------------------------------------------

    def should_process(
        self,
        evidence_hash: str,
    ) -> bool:
        """
        Determine whether this fingerprint is new to the synchronization
        pipeline.

        Local cache is checked first. On a cache miss the durable Registry is
        consulted so a fresh application process can continue incrementally.
        """
        normalized = str(evidence_hash).strip()

        if not normalized:
            raise ValueError(
                "Evidence hash is required."
            )

        if normalized in self._records:
            return False

        if self.durable_exists(normalized):
            return False

        return True

    # ------------------------------------------------------------------

    def get(
        self,
        evidence_hash: str,
    ) -> DuplicateRecord | None:
        return self._records.get(evidence_hash)

    # ------------------------------------------------------------------

    def remove(
        self,
        evidence_hash: str,
    ) -> bool:
        if evidence_hash not in self._records:
            return False

        del self._records[evidence_hash]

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

        return self.should_process(evidence_hash)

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
        if evidence_hash not in self._records:
            self._records[evidence_hash] = DuplicateRecord(
                evidence_hash=evidence_hash,
                provider_name=evidence.provider_name,
                provider_platform=evidence.provider_platform,
                broker_account_id=evidence.broker_account_id,
                first_seen=datetime.now(timezone.utc),
                last_seen=datetime.now(timezone.utc),
            )
            self._metrics.unique += 1

    # ------------------------------------------------------------------

    def process(
        self,
        evidence: RawEvidence,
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

        if evidence_hash in self._records:
            self._metrics.duplicates += 1
            return False

        if self.durable_exists(evidence_hash):
            self._metrics.duplicates += 1
            self._metrics.persistent_duplicates += 1
            self._records[evidence_hash] = DuplicateRecord(
                evidence_hash=evidence_hash,
                provider_name=evidence.provider_name,
                provider_platform=evidence.provider_platform,
                broker_account_id=evidence.broker_account_id,
                first_seen=datetime.now(timezone.utc),
                last_seen=datetime.now(timezone.utc),
            )
            self._metrics.unique += 1
            return False

        return True


__all__ = [
    "DuplicateRecord",
    "DeduplicationMetrics",
    "EvidenceDeduplicator",
]
