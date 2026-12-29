from __future__ import annotations

"""
Institutional Evidence Synchronizer

Coordinates synchronization of broker-neutral RawEvidence through the
Universal Evidence Adapter (UEA).

Responsibilities
----------------
- Receive RawEvidence from the Desktop Trading Engine
- Buffer evidence
- Eliminate duplicates
- Register evidence
- Build provenance
- Canonicalize evidence
- Publish canonical evidence
- Collect synchronization metrics
- Produce synchronization reports

The synchronizer performs orchestration only.

Business logic remains inside the synchronization stages.
"""

import hashlib
import logging
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Mapping
from uuid import uuid4

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceType,
    RawEvidence,
)
from app.services.universal_evidence_adapter.synchronization.canonicalizer import (
    CanonicalEvidence,
    EvidenceCanonicalizer,
)
from app.services.universal_evidence_adapter.synchronization.evidence_buffer import (
    BufferEntry,
    EvidenceBuffer,
)
from app.services.universal_evidence_adapter.synchronization.deduplicator import (
    EvidenceDeduplicator,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistry,
    EvidenceRegistryRecord,
)
from app.services.universal_evidence_adapter.synchronization.provenance_builder import (
    EvidenceProvenanceBuilder,
    ProvenanceRecord,
)
from app.services.universal_evidence_adapter.synchronization.publisher import (
    EvidencePublisher,
    PublishResult,
)
from app.services.institutional_evidence_connectivity.performance_diagnostics import get_performance_logger


logger = logging.getLogger(__name__)
perf_logger = get_performance_logger(__name__)


# ============================================================================
# Synchronization Status
# ============================================================================


class SynchronizationStatus(str, Enum):

    SUCCESS = "SUCCESS"

    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"

    FAILED = "FAILED"

    CANCELLED = "CANCELLED"


# ============================================================================
# Synchronization Error
# ============================================================================


@dataclass(slots=True)
class SynchronizationError:
    """
    Represents one synchronization failure.
    """

    evidence_hash: str | None

    provider_name: str | None

    broker_account_id: str | None

    stage: str

    error: str

    traceback: str | None = None

    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# ============================================================================
# Synchronization Metrics
# ============================================================================


@dataclass(slots=True)
class SynchronizationMetrics:

    received: int = 0

    buffered: int = 0

    processed: int = 0

    duplicates: int = 0

    registered: int = 0

    canonicalized: int = 0

    published: int = 0

    failed: int = 0

    started_at: datetime | None = None

    completed_at: datetime | None = None

    duration_seconds: float = 0.0

    @property
    def successful(self) -> int:
        return self.processed - self.failed

    @property
    def success_rate(self) -> float:

        if self.processed == 0:
            return 0.0

        return (self.successful / self.processed) * 100.0


# ============================================================================
# Synchronization Result
# ============================================================================


@dataclass(slots=True)
class SynchronizationResult:

    synchronization_id: str

    status: SynchronizationStatus

    metrics: SynchronizationMetrics

    published: list[CanonicalEvidence] = field(
        default_factory=list
    )

    publish_results: list[PublishResult] = field(
        default_factory=list
    )

    registry_records: list[EvidenceRegistryRecord] = field(
        default_factory=list
    )

    provenance_records: list[ProvenanceRecord] = field(
        default_factory=list
    )

    buffered_entries: list[BufferEntry] = field(
        default_factory=list
    )

    errors: list[SynchronizationError] = field(
        default_factory=list
    )

    # Narrow durable Registry receipt projections returned only after the
    # persistence transaction commits. Acquisition ports may use these directly
    # and read back only hashes not covered by the commit result.
    durable_registry_receipts: dict[str, dict[str, Any]] = field(
        default_factory=dict, repr=False
    )

    @property
    def succeeded(self) -> bool:
        return self.status == SynchronizationStatus.SUCCESS

    @property
    def has_errors(self) -> bool:
        return len(self.errors) > 0

    def add_error(
        self,
        *,
        evidence: RawEvidence | None,
        stage: str,
        error: Exception,
        traceback_text: str | None = None,
    ) -> None:

        self.errors.append(
            SynchronizationError(
                evidence_hash=(
                    evidence.evidence_hash
                    if evidence else None
                ),
                provider_name=(
                    evidence.provider_name
                    if evidence else None
                ),
                broker_account_id=(
                    evidence.broker_account_id
                    if evidence else None
                ),
                stage=stage,
                error=str(error),
                traceback=traceback_text,
            )
        )

        self.metrics.failed += 1


# ============================================================================
# Internal Synchronization Context
# ============================================================================


@dataclass(slots=True)
class SynchronizationContext:

    raw: RawEvidence

    canonical_evidence_id: str

    buffer_entry: BufferEntry | None = None

    registry_record: EvidenceRegistryRecord | None = None

    provenance: ProvenanceRecord | None = None

    canonical: CanonicalEvidence | None = None


# ============================================================================
# Evidence Synchronizer
# ============================================================================


class EvidenceSynchronizer:
    """
    Institutional synchronization orchestrator.

    Coordinates RawEvidence through the complete
    Universal Evidence Adapter synchronization pipeline.

    The synchronizer owns orchestration only.

    Business logic remains inside the individual
    synchronization stages.
    """

    def __init__(
        self,
        *,
        buffer: EvidenceBuffer,
        deduplicator: EvidenceDeduplicator,
        registry: EvidenceRegistry,
        provenance_builder: EvidenceProvenanceBuilder,
        canonicalizer: EvidenceCanonicalizer,
        publisher: EvidencePublisher,
    ) -> None:

        self._buffer = buffer
        self._deduplicator = deduplicator
        self._registry = registry
        self._provenance_builder = provenance_builder
        self._canonicalizer = canonicalizer
        self._publisher = publisher

    # ------------------------------------------------------------------

    @property
    def buffer(self) -> EvidenceBuffer:
        return self._buffer

    @property
    def deduplicator(self) -> EvidenceDeduplicator:
        return self._deduplicator

    @property
    def registry(self) -> EvidenceRegistry:
        return self._registry

    @property
    def provenance_builder(
        self,
    ) -> EvidenceProvenanceBuilder:
        return self._provenance_builder

    @property
    def canonicalizer(
        self,
    ) -> EvidenceCanonicalizer:
        return self._canonicalizer

    @property
    def publisher(
        self,
    ) -> EvidencePublisher:
        return self._publisher

    # ------------------------------------------------------------------

    def validate_dependencies(self) -> list[str]:
        """
        Validate that all synchronization stages
        are available.
        """

        issues: list[str] = []

        if self._buffer is None:
            issues.append("EvidenceBuffer is missing.")

        if self._deduplicator is None:
            issues.append("EvidenceDeduplicator is missing.")

        if self._registry is None:
            issues.append("EvidenceRegistry is missing.")

        if self._provenance_builder is None:
            issues.append("ProvenanceBuilder is missing.")

        if self._canonicalizer is None:
            issues.append("EvidenceCanonicalizer is missing.")

        if self._publisher is None:
            issues.append("EvidencePublisher is missing.")

        return issues

    # ------------------------------------------------------------------

    def _new_synchronization_id(self) -> str:
        """
        Generate a synchronization execution ID.
        """

        return str(uuid4())

    # ------------------------------------------------------------------

    def _new_canonical_evidence_id(self) -> str:
        """
        Generate a canonical evidence identifier.
        """

        return str(uuid4())

    # ------------------------------------------------------------------

    def _new_context(
        self,
        evidence: RawEvidence,
    ) -> SynchronizationContext:
        """
        Create synchronization context.
        """

        return SynchronizationContext(
            raw=evidence,
            canonical_evidence_id=self._new_canonical_evidence_id(),
        )

    # ------------------------------------------------------------------

    def _start_metrics(
        self,
        metrics: SynchronizationMetrics,
    ) -> None:

        metrics.started_at = datetime.now(timezone.utc)

    # ------------------------------------------------------------------

    def _finish_metrics(
        self,
        metrics: SynchronizationMetrics,
        *,
        started: float,
    ) -> None:

        metrics.completed_at = datetime.now(timezone.utc)

        metrics.duration_seconds = (
            time.perf_counter() - started
        )

    # ------------------------------------------------------------------

    def _determine_status(
        self,
        metrics: SynchronizationMetrics,
    ) -> SynchronizationStatus:

        if metrics.processed == 0:
            return SynchronizationStatus.FAILED

        if metrics.failed == 0:
            return SynchronizationStatus.SUCCESS

        if metrics.successful == 0:
            return SynchronizationStatus.FAILED

        return SynchronizationStatus.PARTIAL_SUCCESS

    # ------------------------------------------------------------------

    # Only current-state and point-in-time snapshot classes receive a
    # provider-neutral observation capture time. Event records (TRADE, DEAL,
    # ORDER, EXECUTION, POSITION, ACTIVITY), HISTORY coverage records and
    # period-based source metrics must retain their own source timestamps or
    # explicit coverage bounds; synchronization time is not a substitute.
    _POINT_IN_TIME_SNAPSHOT_TYPES = frozenset({
        EvidenceType.USER,
        EvidenceType.ACCOUNT,
        EvidenceType.BALANCE,
        EvidenceType.EQUITY,
        EvidenceType.MARGIN,
        EvidenceType.BUYING_POWER,
        EvidenceType.COLLATERAL,
        EvidenceType.SYMBOL,
        EvidenceType.INSTRUMENT,
        EvidenceType.PRICE,
        EvidenceType.QUOTE,
        EvidenceType.MARKET_DATA,
        EvidenceType.GATEWAY,
        EvidenceType.SESSION,
        EvidenceType.AUTHENTICATION,
        EvidenceType.ENDPOINT,
        EvidenceType.CONNECTION,
    })
    _UEA_OBSERVATION_CAPTURE_BASIS = "UEA_INGESTION_RESULT_CAPTURE"
    _UEA_OBSERVATION_CAPTURE_VERSION = "UEA_POINT_IN_TIME_CAPTURE_V1"

    @classmethod
    def _capture_point_in_time_observation(
        cls,
        evidence: RawEvidence,
        *,
        captured_at: datetime,
    ) -> bool:
        """Ensure point-in-time snapshot evidence has a truthful observation time.

        Provider-supplied observed_at always wins. When a provider omits it,
        the common UEA ingestion boundary records the time the acquired result
        entered the canonical pipeline and marks that basis explicitly. This
        fallback is intentionally not applied to event or HISTORY evidence.

        Snapshot identity includes the observation instant while payload_hash
        remains the hash of the untouched provider payload. Repeated identical
        account-state payloads observed at different times are distinct snapshots,
        rather than silently deduplicated against an older observation.
        """
        raw_type = getattr(evidence, "evidence_type", None)
        try:
            evidence_type = EvidenceType(getattr(raw_type, "value", raw_type))
        except (TypeError, ValueError):
            return False

        if evidence_type not in cls._POINT_IN_TIME_SNAPSHOT_TYPES:
            return False

        timing = getattr(evidence, "timing", None)
        if timing is None:
            return False

        observed_at = getattr(timing, "observed_at", None)
        custom_fields = getattr(evidence, "custom_fields", None)
        if not isinstance(custom_fields, dict):
            custom_fields = {}
            evidence.custom_fields = custom_fields

        if observed_at is None:
            observed_at = captured_at
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            else:
                observed_at = observed_at.astimezone(timezone.utc)
            timing.observed_at = observed_at
            custom_fields.setdefault(
                "source_observation_basis",
                cls._UEA_OBSERVATION_CAPTURE_BASIS,
            )
        elif isinstance(observed_at, datetime):
            if observed_at.tzinfo is None:
                observed_at = observed_at.replace(tzinfo=timezone.utc)
            else:
                observed_at = observed_at.astimezone(timezone.utc)
            timing.observed_at = observed_at
            custom_fields.setdefault(
                "source_observation_basis",
                "ADAPTER_SUPPLIED_OBSERVATION_TIMESTAMP",
            )
        else:
            # Do not silently coerce arbitrary strings or provider values into
            # timestamps. Their adapter must normalize them before UEA intake.
            return False

        custom_fields.setdefault(
            "observation_capture_version",
            cls._UEA_OBSERVATION_CAPTURE_VERSION,
        )

        transport = getattr(getattr(evidence, "metadata", None), "transport", None)
        if transport is not None:
            payload_hash = (
                getattr(transport, "payload_hash", None)
                or getattr(evidence, "evidence_hash", None)
            )
            if payload_hash:
                fingerprint_material = (
                    "UEA_POINT_IN_TIME_SNAPSHOT_V1|"
                    f"{evidence_type.value}|{str(payload_hash).strip()}|"
                    f"{observed_at.isoformat(timespec='microseconds')}"
                )
                transport.evidence_hash = hashlib.sha256(
                    fingerprint_material.encode("utf-8")
                ).hexdigest()

        return True

    def _validate_raw_evidence(
        self,
        evidence: RawEvidence,
    ) -> None:
        """
        Validate transport object before entering
        the synchronization pipeline.
        """

        issues = evidence.validate()

        if issues:
            raise ValueError(
                "; ".join(issues)
            )

    # ------------------------------------------------------------------

    def _buffer_evidence(
        self,
        context: SynchronizationContext,
        metrics: SynchronizationMetrics,
    ) -> None:
        """
        Buffer incoming evidence.
        """

        context.buffer_entry = self.buffer.process(
            context.raw
        )

        metrics.buffered += 1

    # ------------------------------------------------------------------

    def _is_duplicate(
        self,
        context: SynchronizationContext,
        metrics: SynchronizationMetrics,
        *,
        persistence_prefetched: bool = False,
        persisted_exists: bool | None = None,
    ) -> bool:
        """
        Determine whether the supplied evidence is already synchronized.

        The deduplicator is incremental: it checks both its local cache and
        the durable V2 Evidence Registry. Existing evidence is skipped
        entirely and never enters Registry/Provenance/Canonicalization/
        Publication again.
        """

        return not self.deduplicator.process(
            context.raw,
            persistence_prefetched=persistence_prefetched,
            persisted_exists=persisted_exists,
        )

    # ------------------------------------------------------------------

    def _mark_synchronized(
        self,
        evidence: RawEvidence,
    ) -> None:
        """
        Commit the fingerprint to the local deduplication cache only after
        the complete synchronization path has succeeded.
        """
        self.deduplicator.register_success(evidence)

    # ------------------------------------------------------------------

    def _register(
        self,
        context: SynchronizationContext,
        metrics: SynchronizationMetrics,
    ) -> None:

        context.registry_record = (
            self.registry.process(
                context.raw
            )
        )

        # ----------------------------------------------------------
        # Canonical identity authority
        # ----------------------------------------------------------
        #
        # The V2 Evidence Registry is the authoritative issuer
        # of canonical evidence identity.
        #
        # All downstream stages MUST consume the registry-issued
        # CE-... identifier rather than the provisional identifier
        # created when the synchronization context was initialized.
        # ----------------------------------------------------------

        context.canonical_evidence_id = (
            context.registry_record.canonical_evidence_id
        )

        metrics.registered += 1

    # ------------------------------------------------------------------

    def _build_provenance(
        self,
        context: SynchronizationContext,
    ) -> None:

        context.provenance = (
            self.provenance_builder.process(
                canonical_evidence_id=(
                    context.canonical_evidence_id
                ),
                evidence=context.raw,
            )
        )

    # ------------------------------------------------------------------

    def _canonicalize(
        self,
        context: SynchronizationContext,
        metrics: SynchronizationMetrics,
    ) -> None:

        context.canonical = (
            self.canonicalizer.process(
                evidence=context.raw,
                canonical_evidence_id=(
                    context.canonical_evidence_id
                ),
                provenance=context.provenance,
            )
        )

        metrics.canonicalized += 1

    # ------------------------------------------------------------------

    def _validate_canonical(
        self,
        context: SynchronizationContext,
    ) -> None:
        """
        Enforce the canonical evidence contract before publication.

        The canonicalizer owns semantic validation policy; the synchronizer
        owns the stage boundary and prevents invalid evidence from publishing
        or being durably persisted.
        """
        if context.canonical is None:
            raise ValueError(
                "Canonical evidence was not produced."
            )

        issues = self._canonicalizer.validate(
            context.canonical
        )

        if issues:
            raise ValueError(
                "Canonical evidence validation failed: "
                + "; ".join(issues)
            )

    def _publish(
        self,
        context: SynchronizationContext,
        result: SynchronizationResult,
        metrics: SynchronizationMetrics,
    ) -> None:

        publish_results = (
            self.publisher.process(
                context.canonical
            )
        )

        result.publish_results.extend(
            publish_results
        )

        result.published.append(
            context.canonical
        )

        successful_publications = sum(
            1
            for result in publish_results
            if result.success
        )

        metrics.published += successful_publications

    # ------------------------------------------------------------------

    def _build_persistence_item(
        self,
        *,
        evidence: RawEvidence,
        result: SynchronizationResult,
    ):
        """
        Build the durable V2 registry persistence item for one
        synchronization result.

        Runtime registry identity remains authoritative for the
        registry stage; canonical and provenance payloads are
        persisted when those stages have completed.
        """

        if result.has_errors:
            # Never persist a Registry-only shell when canonicalization,
            # validation or publication failed. This prevents durable records
            # with canonical_payload=None / partial downstream state.
            return None

        if not result.registry_records:
            return None

        from app.services.evidence_registry_v2.persistence.base import (
            EvidenceRegistryPersistenceItem,
        )

        record = result.registry_records[0]

        canonical_payload = None

        if result.published:
            canonical_payload = asdict(
                result.published[0]
            )

        provenance_payload = None

        if result.provenance_records:
            provenance_payload = asdict(
                result.provenance_records[0]
            )

        return EvidenceRegistryPersistenceItem(
            record=record,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
            payload_hash=(
                evidence.metadata.transport.payload_hash
            ),
            evidence_payload_size=(
                evidence.metadata.transport.payload_size
            ),
        )

    # ------------------------------------------------------------------

    def _persist_result(
        self,
        *,
        evidence: RawEvidence,
        result: SynchronizationResult,
    ) -> None:
        """
        Persist one synchronization result durably.
        """

        item = self._build_persistence_item(
            evidence=evidence,
            result=result,
        )

        if item is None:
            return

        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )

        database_evidence_registry_persistence.save(
            item.record,
            canonical_payload=item.canonical_payload,
            provenance_payload=item.provenance_payload,
            payload_hash=item.payload_hash,
            evidence_payload_size=item.evidence_payload_size,
        )

    # ------------------------------------------------------------------

    def _enrich_existing_provider_account_metadata(
        self,
        evidences: Iterable[RawEvidence],
    ) -> int:
        """Backfill missing account metadata after a provider refresh.

        Duplicate evidence is not re-registered. Instead, a current
        authenticated account snapshot can fill missing currency/name metadata
        on already registered rows for the same workspace and broker account.
        The persistence method is metadata-only and never changes evidence
        hashes or lifecycle state. Enrichment failure does not invalidate a
        successfully committed evidence batch.
        """
        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )

        enricher = getattr(
            database_evidence_registry_persistence,
            "enrich_provider_account_metadata",
            None,
        )
        if not callable(enricher):
            return 0

        account_contexts: dict[tuple[int, str, str], dict[str, Any]] = {}
        for evidence in evidences:
            metadata = getattr(evidence, "metadata", None)
            workspace = getattr(metadata, "workspace", None)
            provider = getattr(metadata, "provider", None)
            account = getattr(metadata, "account", None)

            workspace_id = getattr(workspace, "workspace_id", None)
            provider_name = str(
                getattr(provider, "provider_name", "") or ""
            ).strip()
            broker_account_id = str(
                getattr(account, "broker_account_id", "") or ""
            ).strip()
            account_currency = str(
                getattr(account, "account_currency", "") or ""
            ).strip() or None
            broker_account_name = str(
                getattr(account, "broker_account_name", "") or ""
            ).strip() or None

            if (
                isinstance(workspace_id, bool)
                or not isinstance(workspace_id, int)
                or workspace_id <= 0
                or not provider_name
                or not broker_account_id
                or (account_currency is None and broker_account_name is None)
            ):
                continue

            key = (workspace_id, provider_name.lower(), broker_account_id)
            context = account_contexts.setdefault(
                key,
                {
                    "workspace_id": workspace_id,
                    "provider_name": provider_name,
                    "broker_account_id": broker_account_id,
                    "account_currency": None,
                    "broker_account_name": None,
                },
            )
            # Preserve the first explicit account-level values observed in
            # this batch; missing/blank values never overwrite supplied data.
            if context["account_currency"] is None and account_currency:
                context["account_currency"] = account_currency
            if context["broker_account_name"] is None and broker_account_name:
                context["broker_account_name"] = broker_account_name

        updated = 0
        for context in account_contexts.values():
            try:
                updated += int(enricher(**context) or 0)
            except Exception:
                logger.warning(
                    "Provider account metadata enrichment failed for "
                    "workspace=%s provider=%s account=%s; the committed "
                    "evidence batch remains valid.",
                    context["workspace_id"],
                    context["provider_name"],
                    context["broker_account_id"],
                    exc_info=True,
                )
        return updated

    # ------------------------------------------------------------------

    def _persist_batch_results(
        self,
        results: list[tuple[RawEvidence, SynchronizationResult]],
    ) -> dict[str, dict[str, Any]]:
        """
        Persist all registered evidence from a synchronization batch
        using one database transaction.
        """

        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )

        from app.services.evidence_registry_v2.persistence.base import (
            EvidenceRegistryPersistenceItem,
        )

        items: list[EvidenceRegistryPersistenceItem] = []

        for evidence, result in results:

            item = self._build_persistence_item(
                evidence=evidence,
                result=result,
            )

            if item is not None:
                items.append(item)

        if not items:
            return {}

        receipt_writer = getattr(
            database_evidence_registry_persistence,
            "save_many_with_receipts",
            None,
        )
        if callable(receipt_writer):
            receipts = receipt_writer(items)
            if isinstance(receipts, Mapping):
                return {
                    str(evidence_hash): dict(receipt)
                    for evidence_hash, receipt in receipts.items()
                    if isinstance(evidence_hash, str) and isinstance(receipt, Mapping)
                }
            # A production receipt writer that returns an unsupported payload is
            # not treated as proof; normal receipt fallback remains fail-closed.
            return {}

        # Compatibility for alternate persistence adapters implementing only the
        # existing abstract save_many contract. Their callers do a readback.
        database_evidence_registry_persistence.save_many(items)
        return {}

    # ------------------------------------------------------------------

    def synchronize_one(
        self,
        evidence: RawEvidence,
        *,
        persist: bool = True,
        _persistent_prefetch_performed: bool = False,
        _prefetched_persistent_hashes: set[str] | None = None,
    ) -> SynchronizationResult:
        """
        Synchronize a single RawEvidence object through the
        complete Universal Evidence Adapter pipeline.

        Debug behavior:
        - records the exact failing stage;
        - emits the full Python traceback to the backend logger;
        - preserves the traceback on SynchronizationError;
        - treats durable persistence as an explicit pipeline stage.
        """

        dependency_issues = self.validate_dependencies()

        if dependency_issues:
            raise RuntimeError(
                "Synchronization dependencies are invalid: "
                + "; ".join(dependency_issues)
            )

        started = time.perf_counter()

        metrics = SynchronizationMetrics()

        self._start_metrics(metrics)

        metrics.received = 1

        result = SynchronizationResult(
            synchronization_id=self._new_synchronization_id(),
            status=SynchronizationStatus.SUCCESS,
            metrics=metrics,
        )

        context = self._new_context(evidence)
        current_stage = "Initialization"

        try:
            current_stage = "Validate transport"
            self._validate_raw_evidence(context.raw)
            self._capture_point_in_time_observation(
                context.raw,
                captured_at=datetime.now(timezone.utc),
            )

            current_stage = "Buffer"
            self._buffer_evidence(
                context,
                metrics,
            )

            result.buffered_entries.append(
                context.buffer_entry
            )

            current_stage = "Duplicate Detection"
            persisted_hash = str(getattr(context.raw, "evidence_hash", "") or "").strip()
            if _persistent_prefetch_performed:
                if _prefetched_persistent_hashes is None:
                    raise RuntimeError("persistent prefetch was marked complete without a hash set")
                persisted_exists = persisted_hash in _prefetched_persistent_hashes
            else:
                persisted_exists = None
            if self._is_duplicate(
                context,
                metrics,
                persistence_prefetched=_persistent_prefetch_performed,
                persisted_exists=persisted_exists,
            ):
                # A confirmed duplicate is a successfully processed input,
                # not a missing registry record. Keep the batch-level metrics
                # aligned with the provider lifecycle completeness check:
                # received == registered + duplicates + failed.
                metrics.duplicates += 1
                metrics.processed += 1

                self._finish_metrics(
                    metrics,
                    started=started,
                )

                result.status = (
                    self._determine_status(metrics)
                )

                return result

            current_stage = "Registry"
            self._register(
                context,
                metrics,
            )

            result.registry_records.append(
                context.registry_record
            )

            current_stage = "Provenance"
            self._build_provenance(context)

            result.provenance_records.append(
                context.provenance
            )

            current_stage = "Canonicalization"
            self._canonicalize(
                context,
                metrics,
            )

            current_stage = "Canonical Semantic Validation"
            self._validate_canonical(context)

            current_stage = "Publication"
            self._publish(
                context,
                result,
                metrics,
            )

            metrics.processed += 1

        except Exception as exc:
            traceback_text = traceback.format_exc()

            logger.exception(
                "UEA synchronization failed | stage=%s | "
                "sync_id=%s | evidence_type=%s | evidence_hash=%s | "
                "provider=%s | account=%s",
                current_stage,
                result.synchronization_id,
                getattr(evidence.evidence_type, "value", evidence.evidence_type),
                evidence.evidence_hash,
                evidence.provider_name,
                evidence.broker_account_id,
            )

            result.add_error(
                evidence=evidence,
                stage=current_stage,
                error=exc,
                traceback_text=traceback_text,
            )

        finally:
            self._finish_metrics(
                metrics,
                started=started,
            )

            result.status = (
                self._determine_status(metrics)
            )

        if persist and not result.has_errors and result.registry_records:
            current_stage = "Persistence"

            try:
                self._persist_result(
                    evidence=evidence,
                    result=result,
                )

                self._mark_synchronized(evidence)

            except Exception as exc:
                traceback_text = traceback.format_exc()

                logger.exception(
                    "UEA synchronization persistence failed | stage=Persistence | "
                    "sync_id=%s | evidence_type=%s | evidence_hash=%s | "
                    "provider=%s | account=%s",
                    result.synchronization_id,
                    getattr(evidence.evidence_type, "value", evidence.evidence_type),
                    evidence.evidence_hash,
                    evidence.provider_name,
                    evidence.broker_account_id,
                )

                result.add_error(
                    evidence=evidence,
                    stage="Persistence",
                    error=exc,
                    traceback_text=traceback_text,
                )

                result.status = SynchronizationStatus.FAILED

        return result

    # ------------------------------------------------------------------

    def synchronize_batch(
        self,
        evidences: Iterable[RawEvidence],
    ) -> SynchronizationResult:
        """Run a batch with one request-scoped Registry Session when supported."""
        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )

        batch_scope = getattr(
            database_evidence_registry_persistence,
            "batch_session_scope",
            None,
        )
        if callable(batch_scope):
            with batch_scope():
                return self._synchronize_batch_scoped(evidences)
        # Compatibility with tests or alternate persistence adapters that do
        # not expose the optimized batch-session context.
        return self._synchronize_batch_scoped(evidences)

    def _synchronize_batch_scoped(
        self,
        evidences: Iterable[RawEvidence],
    ) -> SynchronizationResult:
        """Synchronize items inside the wrapper's optional persistence scope.

        Each evidence item is processed independently. Failures do not interrupt
        the remaining batch.
        """

        dependency_issues = self.validate_dependencies()

        if dependency_issues:
            raise RuntimeError(
                "Synchronization dependencies are invalid: "
                + "; ".join(dependency_issues)
            )

        started = time.perf_counter()
        batch_perf_started = started

        metrics = SynchronizationMetrics()

        self._start_metrics(metrics)

        synchronization_id = self._new_synchronization_id()

        result = SynchronizationResult(
            synchronization_id=synchronization_id,
            status=SynchronizationStatus.SUCCESS,
            metrics=metrics,
        )

        item_results: list[
            tuple[RawEvidence, SynchronizationResult]
        ] = []

        # General Acquisition already operates on bounded source pages. Materialize
        # this finite batch once so durable duplicate detection can be prefetched
        # per workspace instead of opening one database session/query per item.
        evidence_batch = tuple(evidences)
        # Apply the same observation policy before duplicate prefetch so the
        # exact timestamp-aware fingerprints used by synchronization are also
        # the fingerprints checked against durable Registry state.
        batch_observed_at = datetime.now(timezone.utc)
        for evidence in evidence_batch:
            try:
                self._validate_raw_evidence(evidence)
            except Exception:
                # The per-item synchronizer records the precise validation
                # failure. Do not mask one bad item or abort its batch peers.
                continue
            self._capture_point_in_time_observation(
                evidence,
                captured_at=batch_observed_at,
            )

        duplicate_prefetch_perf_started = time.perf_counter()
        persistent_prefetch_performed = False
        prefetched_persistent_hashes: set[str] | None = None
        batch_hash_count = 0
        duplicate_prefetch_status = "SKIPPED"
        workspace_ids = {
            self.deduplicator._workspace_id(item)
            for item in evidence_batch
        }
        if len(workspace_ids) == 1:
            batch_workspace_id = next(iter(workspace_ids))
            batch_hashes = self.deduplicator.uncached_hashes(evidence_batch)
            batch_hash_count = len(batch_hashes)
            if batch_workspace_id is not None and batch_hashes:
                try:
                    batch_lookup = self.deduplicator.durable_existing_hashes(
                        batch_hashes,
                        workspace_id=batch_workspace_id,
                    )
                    if batch_lookup is not None:
                        prefetched_persistent_hashes = batch_lookup
                        persistent_prefetch_performed = True
                        duplicate_prefetch_status = "BULK_LOOKUP"
                except Exception:
                    duplicate_prefetch_status = "FALLBACK_SCALAR"
                    # Preserve the legacy behavior on a failed optional bulk lookup.
                    # Correctness still relies on the existing workspace-scoped
                    # scalar lookup, while normal operation takes the batch path.
                    logger.warning(
                        "UEA batch duplicate prefetch failed; falling back to scalar lookups",
                        exc_info=True,
                    )
        perf_logger.info(
            "TTL_PERF event=uea_duplicate_prefetch_complete sync_id=%s elapsed_ms=%.3f batch_count=%d lookup_hash_count=%d existing_hash_count=%d status=%s",
            synchronization_id, (time.perf_counter() - duplicate_prefetch_perf_started) * 1000.0,
            len(evidence_batch), batch_hash_count,
            len(prefetched_persistent_hashes or ()), duplicate_prefetch_status,
        )

        item_processing_perf_started = time.perf_counter()
        for evidence in evidence_batch:

            metrics.received += 1

            if persistent_prefetch_performed:
                item_result = self.synchronize_one(
                    evidence,
                    persist=False,
                    _persistent_prefetch_performed=True,
                    _prefetched_persistent_hashes=prefetched_persistent_hashes,
                )
            else:
                item_result = self.synchronize_one(
                    evidence,
                    persist=False,
                )

            item_results.append(
                (
                    evidence,
                    item_result,
                )
            )

            metrics.buffered += (
                item_result.metrics.buffered
            )

            metrics.processed += (
                item_result.metrics.processed
            )

            metrics.duplicates += (
                item_result.metrics.duplicates
            )

            metrics.registered += (
                item_result.metrics.registered
            )

            metrics.canonicalized += (
                item_result.metrics.canonicalized
            )

            metrics.published += (
                item_result.metrics.published
            )

            metrics.failed += (
                item_result.metrics.failed
            )

            result.publish_results.extend(
                item_result.publish_results
            )

            result.registry_records.extend(
                item_result.registry_records
            )

            result.provenance_records.extend(
                item_result.provenance_records
            )

            result.buffered_entries.extend(
                item_result.buffered_entries
            )

            result.published.extend(
                item_result.published
            )

            result.errors.extend(
                item_result.errors
            )

        perf_logger.info(
            "TTL_PERF event=uea_item_processing_complete sync_id=%s elapsed_ms=%.3f batch_count=%d processed_count=%d duplicate_count=%d registered_count=%d failed_count=%d",
            synchronization_id, (time.perf_counter() - item_processing_perf_started) * 1000.0,
            len(evidence_batch), metrics.processed, metrics.duplicates, metrics.registered, metrics.failed,
        )
        persistence_perf_started = time.perf_counter()
        try:
            result.durable_registry_receipts = self._persist_batch_results(
                item_results
            )

            # The batch may contain only duplicate fingerprints on an
            # incremental sync. Refreshing account identity metadata is a
            # separate, metadata-only operation and must still run after the
            # current broker account snapshot has been validated.
            self._enrich_existing_provider_account_metadata(evidence_batch)
        except Exception:
            logger.exception(
                "UEA batch persistence failed | sync_id=%s",
                synchronization_id,
            )
            perf_logger.warning(
                "TTL_PERF event=uea_batch_persistence_failed sync_id=%s elapsed_ms=%.3f batch_count=%d",
                synchronization_id, (time.perf_counter() - persistence_perf_started) * 1000.0, len(evidence_batch),
            )
            raise
        perf_logger.info(
            "TTL_PERF event=uea_batch_persistence_complete sync_id=%s elapsed_ms=%.3f batch_count=%d persisted_registry_count=%d",
            synchronization_id, (time.perf_counter() - persistence_perf_started) * 1000.0,
            len(evidence_batch), len(result.registry_records),
        )

        # Mark fingerprints only after the durable batch transaction has
        # completed successfully. Duplicate items have no registry records
        # and therefore are never added to the local unique cache.
        for evidence, item_result in item_results:
            if (
                not item_result.has_errors
                and item_result.registry_records
            ):
                self._mark_synchronized(evidence)

        self._finish_metrics(
            metrics,
            started=started,
        )

        result.status = (
            self._determine_status(
                metrics
            )
        )
        perf_logger.info(
            "TTL_PERF event=uea_batch_complete sync_id=%s elapsed_ms=%.3f batch_count=%d processed_count=%d duplicate_count=%d registered_count=%d canonicalized_count=%d published_count=%d failed_count=%d",
            synchronization_id, (time.perf_counter() - batch_perf_started) * 1000.0,
            len(evidence_batch), metrics.processed, metrics.duplicates, metrics.registered,
            metrics.canonicalized, metrics.published, metrics.failed,
        )

        return result

    # ------------------------------------------------------------------

    def synchronize_stream(
        self,
        stream: Iterable[RawEvidence],
    ) -> SynchronizationResult:
        """
        Synchronize an evidence stream.

        The default implementation simply consumes the
        stream sequentially.

        Future versions may introduce asynchronous,
        event-driven or parallel synchronization without
        changing this public interface.
        """

        return self.synchronize_batch(stream)



class UniversalEvidenceSynchronizer(EvidenceSynchronizer):
    """
    Canonical composition root for the Universal Evidence Adapter.

    DesktopTradingEngine should instantiate only this class.
    """

    def __init__(self) -> None:

        from .evidence_buffer import EvidenceBuffer
        from .deduplicator import EvidenceDeduplicator
        from .evidence_registry import EvidenceRegistry
        from .provenance_builder import EvidenceProvenanceBuilder
        from .canonicalizer import EvidenceCanonicalizer
        from .publisher import EvidencePublisher
        from app.services.evidence_registry_v2.persistence.database import (
            database_evidence_registry_persistence,
        )

        super().__init__(
            buffer=EvidenceBuffer(),
            deduplicator=EvidenceDeduplicator(
                persistent_exists=lambda evidence_hash, workspace_id: (
                    database_evidence_registry_persistence.exists_by_evidence_hash(
                        evidence_hash,
                        workspace_id=workspace_id,
                    )
                ),
                persistent_exists_many=lambda evidence_hashes, workspace_id: (
                    database_evidence_registry_persistence.existing_hashes(
                        evidence_hashes,
                        workspace_id=workspace_id,
                    )
                ),
            ),
            registry=EvidenceRegistry(),
            provenance_builder=EvidenceProvenanceBuilder(),
            canonicalizer=EvidenceCanonicalizer(),
            publisher=EvidencePublisher(),
        )


__all__ = [
    "SynchronizationStatus",
    "SynchronizationError",
    "SynchronizationMetrics",
    "SynchronizationResult",
    "SynchronizationContext",
    "EvidenceSynchronizer",
    "UniversalEvidenceSynchronizer",
]
