from __future__ import annotations

from datetime import datetime, timezone

import pytest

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
from app.services.universal_evidence_adapter.synchronization.evidence_buffer import EvidenceBuffer
from app.services.universal_evidence_adapter.synchronization.provenance_builder import EvidenceProvenanceBuilder
from app.services.universal_evidence_adapter.synchronization.canonicalizer import EvidenceCanonicalizer
from app.services.universal_evidence_adapter.synchronization.publisher import EvidencePublisher
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    EvidenceSynchronizer,
    SynchronizationStatus,
)
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistry,
    ProviderIdentity,
)
from app.services.evidence_registry_v2.persistence.database import DatabaseEvidenceRegistryPersistence
from app.services.evidence_registry_v2.persistence.base import EvidenceRegistryPersistenceItem
from app.services.universal_evidence_adapter.synchronization.evidence_registry import EvidenceRegistryRecord


def raw_evidence(*, workspace_id: int, evidence_hash: str) -> RawEvidence:
    metadata = RawMetadata(
        synchronization=SynchronizationInformation(
            synchronization_id=f"sync-{workspace_id}",
            synchronization_session="session-test",
            synchronization_batch="batch-test",
            synchronization_sequence=1,
            synchronization_method="test",
        ),
        provider=ProviderInformation(
            provider_name="Test Provider",
            provider_platform="test-platform",
        ),
        account=BrokerAccountInformation(broker_account_id=f"account-{workspace_id}"),
        workspace=WorkspaceInformation(workspace_id=workspace_id),
        transport=TransportInformation(evidence_hash=evidence_hash, payload_hash=evidence_hash),
    )
    return RawEvidence(evidence_type=EvidenceType.DEAL, metadata=metadata, raw_payload={"payload": "same"})


def test_same_content_hash_is_independent_across_workspaces() -> None:
    persistent: set[tuple[int | None, str]] = set()
    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda evidence_hash, workspace_id: (workspace_id, evidence_hash) in persistent,
    )
    first_workspace = raw_evidence(workspace_id=1, evidence_hash="same-content-hash")
    second_workspace = raw_evidence(workspace_id=2, evidence_hash="same-content-hash")

    assert deduplicator.process(first_workspace) is True
    deduplicator.register_success(first_workspace)
    assert deduplicator.process(first_workspace) is False

    # An identical payload in a second workspace is not a duplicate of the
    # first workspace's record.
    assert deduplicator.process(second_workspace) is True
    deduplicator.register_success(second_workspace)

    assert deduplicator.exists("same-content-hash", workspace_id=1)
    assert deduplicator.exists("same-content-hash", workspace_id=2)
    assert deduplicator.get("same-content-hash", workspace_id=1).workspace_id == 1
    assert deduplicator.get("same-content-hash", workspace_id=2).workspace_id == 2
    assert deduplicator.get("same-content-hash") is None  # ambiguous, fail closed


def test_durable_lookup_receives_workspace_id() -> None:
    calls: list[tuple[str, int | None]] = []

    def persistent_exists(evidence_hash: str, workspace_id: int | None) -> bool:
        calls.append((evidence_hash, workspace_id))
        return workspace_id == 7 and evidence_hash == "persisted"

    deduplicator = EvidenceDeduplicator(persistent_exists=persistent_exists)
    incoming = raw_evidence(workspace_id=7, evidence_hash="persisted")

    assert deduplicator.process(incoming) is False
    assert calls == [("persisted", 7)]


def test_legacy_global_lookup_is_not_used_for_known_workspace() -> None:
    deduplicator = EvidenceDeduplicator(persistent_exists=lambda _evidence_hash: True)
    incoming = raw_evidence(workspace_id=8, evidence_hash="legacy-global-hash")

    with pytest.raises(RuntimeError, match="workspace-scoped evidence deduplication"):
        deduplicator.process(incoming)


def test_runtime_registry_keeps_same_hash_per_workspace() -> None:
    registry = EvidenceRegistry()
    provider = ProviderIdentity(provider_name="test", provider_platform="test-platform")

    workspace_one = registry.register(
        provider=provider,
        evidence_hash="same-hash",
        evidence_type="DEAL",
        workspace_id=1,
    )
    workspace_two = registry.register(
        provider=provider,
        evidence_hash="same-hash",
        evidence_type="DEAL",
        workspace_id=2,
    )

    assert workspace_one.canonical_evidence_id != workspace_two.canonical_evidence_id
    assert registry.get_by_hash("same-hash", workspace_id=1).canonical_evidence_id == workspace_one.canonical_evidence_id
    assert registry.get_by_hash("same-hash", workspace_id=2).canonical_evidence_id == workspace_two.canonical_evidence_id
    assert registry.get_by_hash("same-hash") is None
    assert registry.exists("same-hash", workspace_id=1)
    assert registry.exists("same-hash", workspace_id=2)


def test_registry_batch_rejects_mixed_or_missing_workspace_before_db_access() -> None:
    def record(workspace_id: int | None, suffix: str) -> EvidenceRegistryRecord:
        return EvidenceRegistryRecord(
            canonical_evidence_id=f"CE-{suffix}",
            provider=ProviderIdentity(provider_name="test", provider_platform="test"),
            workspace_id=workspace_id,
            provider_id=None,
            evidence_hash=f"hash-{suffix}",
            evidence_type="DEAL",
        )

    persistence = DatabaseEvidenceRegistryPersistence(
        session_factory=lambda: pytest.fail("Database session must not be opened for an invalid batch")
    )
    with pytest.raises(ValueError, match="one non-null workspace_id"):
        persistence.save_many([
            EvidenceRegistryPersistenceItem(record=record(1, "one")),
            EvidenceRegistryPersistenceItem(record=record(2, "two")),
        ])

    with pytest.raises(ValueError, match="one non-null workspace_id"):
        persistence.save_many([
            EvidenceRegistryPersistenceItem(record=record(None, "none")),
        ])


def test_uea_batch_counts_durable_duplicates_as_successfully_processed(monkeypatch) -> None:
    from app.services.evidence_registry_v2.persistence.database import (
        database_evidence_registry_persistence,
    )

    # Keep this deterministic test independent from a live database. The
    # injected deduplicator below models the durable V2 lookup, and a
    # duplicate-only batch has no evidence rows to persist.
    monkeypatch.setattr(
        database_evidence_registry_persistence,
        "batch_session_scope",
        None,
    )

    deduplicator = EvidenceDeduplicator(
        persistent_exists=lambda _evidence_hash, _workspace_id: True,
        persistent_exists_many=lambda hashes, _workspace_id: set(hashes),
    )
    synchronizer = EvidenceSynchronizer(
        buffer=EvidenceBuffer(),
        deduplicator=deduplicator,
        registry=EvidenceRegistry(),
        provenance_builder=EvidenceProvenanceBuilder(),
        canonicalizer=EvidenceCanonicalizer(),
        publisher=EvidencePublisher(),
    )

    batch = [
        raw_evidence(workspace_id=41, evidence_hash="existing-symbol-eur-usd"),
        raw_evidence(workspace_id=41, evidence_hash="existing-symbol-gbp-jpy"),
    ]
    result = synchronizer.synchronize_batch(batch)

    assert result.status == SynchronizationStatus.SUCCESS
    assert result.succeeded is True
    assert result.has_errors is False
    assert result.metrics.received == 2
    assert result.metrics.processed == 2
    assert result.metrics.registered == 0
    assert result.metrics.duplicates == 2
    assert result.metrics.failed == 0
    # This is the invariant consumed by ProviderConnectionsService.
    assert (
        result.metrics.registered + result.metrics.duplicates
        == result.metrics.received
    )
