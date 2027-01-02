"""
Trading Truth Layer (TTL)

V2 Evidence Registry Persistence Contract.

Defines the canonical persistence interface for durable V2 evidence
registry records and synchronization-package summaries.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterator

from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistryRecord,
)


@dataclass(slots=True)
class EvidenceRegistryPersistenceItem:
    """Complete persistence envelope for one canonical evidence record."""

    record: EvidenceRegistryRecord
    canonical_payload: dict[str, Any] | None = None
    provenance_payload: dict[str, Any] | None = None
    payload_hash: str | None = None
    evidence_payload_size: int | None = None


class BaseEvidenceRegistryPersistence(ABC):
    """Canonical persistence contract for V2 Evidence Registry records."""

    @abstractmethod
    def save(
        self,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> None:
        """Persist one V2 evidence registry record."""
        raise NotImplementedError

    @abstractmethod
    def save_many(self, items: list[EvidenceRegistryPersistenceItem]) -> None:
        """Persist multiple V2 evidence registry records atomically."""
        raise NotImplementedError

    @abstractmethod
    def update(
        self,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> None:
        """Update one persisted V2 evidence registry record."""
        raise NotImplementedError

    @abstractmethod
    def get(self, canonical_evidence_id: str) -> EvidenceRegistryRecord | None:
        """Retrieve one V2 evidence registry record."""
        raise NotImplementedError

    @abstractmethod
    def exists(self, canonical_evidence_id: str) -> bool:
        """Determine whether a durable record exists."""
        raise NotImplementedError

    @abstractmethod
    def all(self) -> list[EvidenceRegistryRecord]:
        """Return all durable V2 evidence registry records."""
        raise NotImplementedError

    @abstractmethod
    def workspace_records(
        self,
        workspace_id: int,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | tuple[str, ...] | None = None,
        include_payload: bool = False,
        preserve_order: bool = True,
        registered_at_start: datetime | None = None,
        registered_at_end: datetime | None = None,
        account_scope_filter: dict[str, Any] | None = None,
    ) -> list[EvidenceRegistryRecord]:
        """Return durable records belonging to a workspace."""
        raise NotImplementedError

    @abstractmethod
    def workspace_records_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> list[EvidenceRegistryRecord]:
        """Return one paginated, workspace-filtered registry slice."""
        raise NotImplementedError

    @abstractmethod
    def workspace_search_candidates(
        self,
        workspace_id: int,
        query: str,
        *,
        evidence_type: str | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> Iterator[EvidenceRegistryRecord]:
        """Stream workspace-scoped text-search candidates without payload columns."""
        raise NotImplementedError

    @abstractmethod
    def workspace_count(
        self,
        workspace_id: int,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> int:
        """Return the count for a workspace and the supplied registry filters."""
        raise NotImplementedError

    @abstractmethod
    def workspace_package_count(self, workspace_id: int) -> int:
        """Return number of synchronization batches represented in workspace."""
        raise NotImplementedError

    @abstractmethod
    def workspace_packages_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Return one page of synchronization-package summaries."""
        raise NotImplementedError

    @abstractmethod
    def workspace_summary(self, workspace_id: int) -> dict[str, Any]:
        """Return aggregate summary statistics for a workspace."""
        raise NotImplementedError

    @abstractmethod
    def search(self, workspace_id: int, query: str) -> list[EvidenceRegistryRecord]:
        """Search durable V2 evidence records."""
        raise NotImplementedError

    @abstractmethod
    def delete(self, canonical_evidence_id: str) -> None:
        """Delete one V2 evidence registry record."""
        raise NotImplementedError

    @abstractmethod
    def clear(self) -> None:
        """Remove all durable V2 evidence registry records."""
        raise NotImplementedError


__all__ = [
    "EvidenceRegistryPersistenceItem",
    "BaseEvidenceRegistryPersistence",
]
