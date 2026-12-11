from __future__ import annotations

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import RawEvidence, EvidenceType
from app.services.universal_evidence_adapter.domain.transport.raw_metadata import (
    BrokerAccountInformation,
    ProviderInformation,
    RawMetadata,
    SynchronizationInformation,
    TransportInformation,
    WorkspaceInformation,
)
from app.services.universal_evidence_adapter.synchronization.deduplicator import EvidenceDeduplicator
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    EvidenceSynchronizer,
    SynchronizationMetrics,
    SynchronizationResult,
    SynchronizationStatus,
)


def raw_evidence(workspace_id: int, evidence_hash: str) -> RawEvidence:
    metadata = RawMetadata(
        synchronization=SynchronizationInformation(
            synchronization_id="sync-perf", synchronization_session="session-perf",
            synchronization_batch="batch-perf", synchronization_sequence=1,
            synchronization_method="test",
        ),
        provider=ProviderInformation(provider_name="Perf Test", provider_platform="test"),
        account=BrokerAccountInformation(broker_account_id=None),
        workspace=WorkspaceInformation(workspace_id=workspace_id),
        transport=TransportInformation(evidence_hash=evidence_hash, payload_hash=evidence_hash),
    )
    return RawEvidence(evidence_type=EvidenceType.DEAL, metadata=metadata, raw_payload={"x": 1})


def test_prefetched_persisted_duplicate_does_not_repeat_scalar_lookup():
    scalar_calls = []
    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda evidence_hash, workspace_id: scalar_calls.append((evidence_hash, workspace_id)) or True,
    )
    evidence = raw_evidence(7, "persisted-hash")

    assert deduplicator.process(evidence, persistence_prefetched=True, persisted_exists=True) is False
    assert scalar_calls == []
    assert deduplicator.metrics.persistent_duplicates == 1
    assert deduplicator.metrics.duplicates == 1


def test_prefetched_persisted_absence_does_not_repeat_scalar_lookup():
    scalar_calls = []
    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda evidence_hash, workspace_id: scalar_calls.append((evidence_hash, workspace_id)) or True,
    )
    evidence = raw_evidence(7, "new-hash")

    assert deduplicator.process(evidence, persistence_prefetched=True, persisted_exists=False) is True
    assert scalar_calls == []


def test_batch_hash_lookup_is_workspace_scoped_and_deduplicates_hash_inputs():
    batch_calls = []

    def existing_many(hashes, workspace_id):
        batch_calls.append((tuple(hashes), workspace_id))
        return {"known-hash"}

    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda _hash, _workspace: False,
        persistent_exists_many=existing_many,
    )
    result = deduplicator.durable_existing_hashes(
        ("known-hash", "new-hash", "known-hash", ""), workspace_id=7,
    )

    assert result == {"known-hash"}
    assert batch_calls == [(('known-hash', 'new-hash'), 7)]


class RecordingBatchSynchronizer(EvidenceSynchronizer):
    """Exercise batch-prefetch wiring without DB writes or pipeline side effects."""

    def __init__(self, deduplicator):
        super().__init__(
            buffer=object(),
            deduplicator=deduplicator,
            registry=object(),
            provenance_builder=object(),
            canonicalizer=object(),
            publisher=object(),
        )
        self.item_calls = []

    def synchronize_one(
        self,
        evidence,
        *,
        persist=True,
        _persistent_prefetch_performed=False,
        _prefetched_persistent_hashes=None,
    ):
        self.item_calls.append((
            evidence.evidence_hash,
            _persistent_prefetch_performed,
            _prefetched_persistent_hashes,
        ))
        return SynchronizationResult(
            synchronization_id="sync-test",
            status=SynchronizationStatus.SUCCESS,
            metrics=SynchronizationMetrics(processed=1),
        )

    def _persist_batch_results(self, results):
        # Intentionally no-op: this test covers lookup orchestration, not persistence.
        return None


def test_synchronize_batch_prefetches_durable_hashes_once_for_the_workspace():
    batch_calls = []
    scalar_calls = []

    def existing_many(hashes, workspace_id):
        batch_calls.append((tuple(hashes), workspace_id))
        return {"already-persisted"}

    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda evidence_hash, workspace_id: scalar_calls.append((evidence_hash, workspace_id)) or False,
        persistent_exists_many=existing_many,
    )
    synchronizer = RecordingBatchSynchronizer(deduplicator)
    evidences = (
        raw_evidence(7, "already-persisted"),
        raw_evidence(7, "new-a"),
        raw_evidence(7, "new-b"),
    )

    result = synchronizer.synchronize_batch(evidences)

    assert result.status is SynchronizationStatus.SUCCESS
    assert len(batch_calls) == 1
    assert batch_calls[0][1] == 7
    assert set(batch_calls[0][0]) == {"already-persisted", "new-a", "new-b"}
    assert scalar_calls == []
    assert len(synchronizer.item_calls) == 3
    assert all(prefetched for _, prefetched, _ in synchronizer.item_calls)
    assert synchronizer.item_calls[0][2] == {"already-persisted"}


def test_warm_workspace_cache_skips_durable_batch_lookup():
    batch_calls = []
    scalar_calls = []
    evidence = raw_evidence(7, "cached-hash")
    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda evidence_hash, workspace_id: scalar_calls.append((evidence_hash, workspace_id)) or False,
        persistent_exists_many=lambda hashes, workspace_id: batch_calls.append((tuple(hashes), workspace_id)) or set(),
    )
    deduplicator.register_success(evidence)
    synchronizer = RecordingBatchSynchronizer(deduplicator)

    result = synchronizer.synchronize_batch((evidence,))

    assert result.status is SynchronizationStatus.SUCCESS
    assert batch_calls == []
    assert scalar_calls == []
    assert synchronizer.item_calls == [("cached-hash", False, None)]
