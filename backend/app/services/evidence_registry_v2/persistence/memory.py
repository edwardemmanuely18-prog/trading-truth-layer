"""
Trading Truth Layer (TTL)

V2 Evidence Registry

In-memory persistence implementation.

Used for development and controlled testing.
"""

from __future__ import annotations

from dataclasses import replace, is_dataclass
from datetime import datetime, timezone

from typing import Any

from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistryRecord,
)

from .base import (
    BaseEvidenceRegistryPersistence,
    EvidenceRegistryPersistenceItem,
)


def _as_utc_registry_timestamp(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class MemoryEvidenceRegistryPersistence(
    BaseEvidenceRegistryPersistence
):
    """
    In-memory implementation of the V2 persistence contract.
    """

    def __init__(self) -> None:
        self._records: dict[str, EvidenceRegistryPersistenceItem] = {}

    @staticmethod
    def _item_record(
        item: EvidenceRegistryPersistenceItem,
    ) -> EvidenceRegistryRecord:
        metadata = dict(item.record.metadata or {})
        if item.canonical_payload is not None:
            metadata["__ttl_canonical_payload"] = dict(item.canonical_payload)
        if item.provenance_payload is not None:
            metadata["__ttl_provenance_payload"] = dict(item.provenance_payload)

        if metadata == dict(item.record.metadata or {}):
            return item.record

        # EvidenceRegistryRecord is a dataclass in the V2 domain contract.
        # Keep a defensive fallback for controlled tests with compatible
        # record doubles.
        if is_dataclass(item.record):
            return replace(item.record, metadata=metadata)

        record = item.record
        setattr(record, "metadata", metadata)
        return record

    @classmethod
    def _make_item(
        cls,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> EvidenceRegistryPersistenceItem:
        return EvidenceRegistryPersistenceItem(
            record=record,
            canonical_payload=(
                dict(canonical_payload)
                if canonical_payload is not None
                else None
            ),
            provenance_payload=(
                dict(provenance_payload)
                if provenance_payload is not None
                else None
            ),
            payload_hash=payload_hash,
            evidence_payload_size=evidence_payload_size,
        )

    def save(
        self,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> None:
        self._records[
            record.canonical_evidence_id
        ] = self._make_item(
            record,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
            payload_hash=payload_hash,
            evidence_payload_size=evidence_payload_size,
        )

    def save_many(
        self,
        items: list[EvidenceRegistryPersistenceItem],
    ) -> None:

        for item in items:
            self._records[
                item.record.canonical_evidence_id
            ] = self._make_item(
                item.record,
                canonical_payload=item.canonical_payload,
                provenance_payload=item.provenance_payload,
                payload_hash=item.payload_hash,
                evidence_payload_size=item.evidence_payload_size,
            )

    def update(
        self,
        record: EvidenceRegistryRecord,
        *,
        canonical_payload: dict[str, Any] | None = None,
        provenance_payload: dict[str, Any] | None = None,
        payload_hash: str | None = None,
        evidence_payload_size: int | None = None,
    ) -> None:
        self._records[
            record.canonical_evidence_id
        ] = self._make_item(
            record,
            canonical_payload=canonical_payload,
            provenance_payload=provenance_payload,
            payload_hash=payload_hash,
            evidence_payload_size=evidence_payload_size,
        )

    def get(
        self,
        canonical_evidence_id: str,
    ) -> EvidenceRegistryRecord | None:

        item = self._records.get(
            canonical_evidence_id
        )
        return self._item_record(item) if item is not None else None

    def exists(
        self,
        canonical_evidence_id: str,
    ) -> bool:

        return canonical_evidence_id in self._records

    def all(
        self,
    ) -> list[EvidenceRegistryRecord]:

        return [
            self._item_record(item)
            for item in self._records.values()
        ]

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
    ) -> list[EvidenceRegistryRecord]:

        records = [
            self._item_record(item)
            for item in self._records.values()
            if item.record.workspace_id == workspace_id
        ]

        normalized_types = {
            str(value).strip().upper()
            for value in (evidence_types or ())
            if str(value).strip()
        }

        if normalized_types:
            records = [
                record
                for record in records
                if (
                    record.evidence_type.value
                    if hasattr(record.evidence_type, "value")
                    else str(record.evidence_type)
                ).upper() in normalized_types
            ]
        elif evidence_type:
            normalized_type = str(evidence_type).strip().upper()
            records = [
                record
                for record in records
                if (
                    record.evidence_type.value
                    if hasattr(record.evidence_type, "value")
                    else str(record.evidence_type)
                ).upper() == normalized_type
            ]

        registered_at_start = _as_utc_registry_timestamp(registered_at_start)
        registered_at_end = _as_utc_registry_timestamp(registered_at_end)
        if (
            registered_at_start is not None
            and registered_at_end is not None
            and registered_at_start > registered_at_end
        ):
            raise ValueError("registered_at_start must not be later than registered_at_end.")

        if registered_at_start is not None or registered_at_end is not None:
            bounded_records: list[EvidenceRegistryRecord] = []
            for record in records:
                registered_at = _as_utc_registry_timestamp(record.registered_at)
                # A record with no registration timestamp cannot be proven to
                # fall inside a bounded claim period, so fail closed for it.
                if registered_at is None:
                    continue
                if registered_at_start is not None and registered_at < registered_at_start:
                    continue
                if registered_at_end is not None and registered_at > registered_at_end:
                    continue
                bounded_records.append(record)
            records = bounded_records

        # ``include_payload`` is already represented in the record metadata by
        # _item_record(). Keep the argument for parity with durable persistence.
        return records

    def workspace_records_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
    ) -> list[EvidenceRegistryRecord]:

        records = self.workspace_records(
            workspace_id
        )

        if evidence_types:
            records = [
                record
                for record in records
                if (
                    record.evidence_type.value
                    if hasattr(
                        record.evidence_type,
                        "value",
                    )
                    else str(record.evidence_type)
                ) in evidence_types
            ]

        elif evidence_type:
            records = [
                record
                for record in records
                if (
                    record.evidence_type.value
                    if hasattr(
                        record.evidence_type,
                        "value",
                    )
                    else str(record.evidence_type)
                ) == evidence_type
            ]

        return records[
            offset: offset + limit
        ]

    def workspace_count(
        self,
        workspace_id: int,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
    ) -> int:

        records = [
            self._item_record(item)
            for item in self._records.values()
            if item.record.workspace_id == workspace_id
        ]
        if evidence_types:
            return sum(
                1
                for record in records
                if (
                    record.evidence_type.value
                    if hasattr(
                        record.evidence_type,
                        "value",
                    )
                    else str(record.evidence_type)
                ) in evidence_types
            )

        if evidence_type:
            return sum(
                1
                for record in records
                if (
                    record.evidence_type.value
                    if hasattr(
                        record.evidence_type,
                        "value",
                    )
                    else str(record.evidence_type)
                ) == evidence_type
            )

        return len(records)

    def workspace_package_count(
        self,
        workspace_id: int,
    ) -> int:

        batches = {
            item.record.synchronization_batch
            for item in self._records.values()
            if (
                item.record.workspace_id == workspace_id
                and item.record.synchronization_batch
            )
        }

        return len(batches)

    def workspace_packages_page(
        self,
        workspace_id: int,
        *,
        offset: int,
        limit: int,
    ) -> list[dict[str, Any]]:

        grouped: dict[str, list[EvidenceRegistryRecord]] = {}

        for item in self._records.values():
            record = self._item_record(item)
            if (
                record.workspace_id != workspace_id
                or not record.synchronization_batch
            ):
                continue

            grouped.setdefault(
                record.synchronization_batch,
                [],
            ).append(record)

        packages: list[dict[str, Any]] = []

        for batch, records in grouped.items():
            records.sort(
                key=lambda record: record.registered_at
                or datetime.min,
            )

            first = records[0]
            last = records[-1]

            packages.append(
                {
                    "synchronization_batch": batch,
                    "record_count": len(records),
                    "synchronization_session": (
                        first.synchronization_session
                    ),
                    "provider_name": (
                        first.provider.provider_name
                    ),
                    "provider_platform": (
                        first.provider.provider_platform
                    ),
                    "broker_account_id": (
                        first.provider.broker_account_id
                    ),
                    "first_registered_at": (
                        first.registered_at
                    ),
                    "last_registered_at": (
                        last.registered_at
                    ),
                }
            )

        packages.sort(
            key=lambda item:
                item["last_registered_at"]
                or datetime.min,
            reverse=True,
        )

        return packages[
            offset: offset + limit
        ]

    def workspace_summary(
        self,
        workspace_id: int,
    ) -> dict[str, Any]:

        records = self.workspace_records(
            workspace_id
        )

        lifecycle_counts: dict[str, int] = {}
        provider_counts: dict[str, int] = {}
        evidence_type_counts: dict[str, int] = {}

        for record in records:
            lifecycle = (
                record.lifecycle.value
                if hasattr(record.lifecycle, "value")
                else str(record.lifecycle)
            )

            lifecycle_counts[lifecycle] = (
                lifecycle_counts.get(lifecycle, 0) + 1
            )

            provider_name = record.provider.provider_name

            provider_counts[provider_name] = (
                provider_counts.get(provider_name, 0) + 1
            )

            evidence_type = (
                record.evidence_type.value
                if hasattr(record.evidence_type, "value")
                else str(record.evidence_type)
            )

            evidence_type_counts[evidence_type] = (
                evidence_type_counts.get(evidence_type, 0) + 1
            )

        return {
            "total_records": len(records),
            "lifecycle_counts": lifecycle_counts,
            "provider_counts": provider_counts,
            "evidence_type_counts": evidence_type_counts,
        }

    def search(
        self,
        workspace_id: int,
        query: str,
    ) -> list[EvidenceRegistryRecord]:

        normalized = query.strip().lower()

        records = self.workspace_records(
            workspace_id
        )

        if not normalized:
            return records

        matches: list[
            EvidenceRegistryRecord
        ] = []

        for record in records:
            provider = record.provider

            values = [
                record.canonical_evidence_id,
                record.evidence_type.value
                if hasattr(record.evidence_type, "value")
                else str(record.evidence_type),
                record.evidence_hash,
                record.provider_id,
                record.synchronization_batch,
                record.synchronization_session,
                provider.provider_name,
                provider.provider_platform,
                provider.broker_server,
                provider.broker_account_id,
                provider.broker_account_name,
                provider.account_state,
                provider.account_currency,
                provider.original_ticket_id,
                provider.original_deal_id,
                provider.original_order_id,
                provider.original_position_id,
                provider.original_execution_id,
            ]

            if any(
                normalized in str(value).lower()
                for value in values
                if value is not None
            ):
                matches.append(record)

        return matches

    def delete(
        self,
        canonical_evidence_id: str,
    ) -> None:

        self._records.pop(
            canonical_evidence_id,
            None
        )

    def clear(
        self,
    ) -> None:

        self._records.clear()


memory_evidence_registry_persistence = (
    MemoryEvidenceRegistryPersistence()
)


__all__ = [
    "MemoryEvidenceRegistryPersistence",
    "memory_evidence_registry_persistence",
]
