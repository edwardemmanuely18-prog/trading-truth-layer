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
        account_scope_filter: dict[str, Any] | None = None,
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

        if account_scope_filter is not None:
            if str(account_scope_filter.get("status") or "").strip().upper() != "RESOLVED":
                records = []
            else:
                account_source_filters = tuple(account_scope_filter.get("account_source_filters") or ())
                if not account_source_filters:
                    records = []
                else:
                    def _matches_account_source_pair(record: EvidenceRegistryRecord) -> bool:
                        metadata = record.metadata or {}
                        native_id = str(getattr(record.provider, "broker_account_id", "") or "").strip()
                        for account_filter in account_source_filters:
                            if not isinstance(account_filter, dict):
                                continue
                            if native_id != str(account_filter.get("broker_account_id") or "").strip():
                                continue
                            allowed_psc_ids = {
                                str(value).strip()
                                for value in (account_filter.get("provider_source_context_ids") or ())
                                if str(value).strip()
                            }
                            allowed_connection_ids = {
                                str(value).strip()
                                for value in (account_filter.get("provider_connection_ids") or ())
                                if str(value).strip()
                            }
                            source_holders: list[dict[str, Any]] = [metadata]
                            for payload_key in ("__ttl_canonical_payload", "__ttl_provenance_payload"):
                                payload = metadata.get(payload_key)
                                if isinstance(payload, dict):
                                    source_holders.append(payload)
                                    for nested_key in ("metadata", "custom_fields"):
                                        nested = payload.get(nested_key)
                                        if isinstance(nested, dict):
                                            source_holders.append(nested)
                            for holder in tuple(source_holders):
                                for nested_key in ("metadata", "custom_fields"):
                                    nested = holder.get(nested_key)
                                    if isinstance(nested, dict):
                                        source_holders.append(nested)
                            observed_psc_ids = {
                                str(holder.get(key) or "").strip()
                                for holder in source_holders
                                for key in ("provider_source_context_id", "psc_id", "source_context_id")
                                if str(holder.get(key) or "").strip()
                            }
                            observed_connection_ids = {
                                str(holder.get(key) or "").strip()
                                for holder in source_holders
                                for key in ("provider_connection_id", "source_connection_id", "connection_id")
                                if str(holder.get(key) or "").strip()
                            }
                            if (
                                allowed_psc_ids.intersection(observed_psc_ids)
                                or allowed_connection_ids.intersection(observed_connection_ids)
                            ):
                                return True
                        return False

                    records = [record for record in records if _matches_account_source_pair(record)]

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

    @staticmethod
    def _matches_workspace_registry_filters(
        record: EvidenceRegistryRecord,
        *,
        evidence_type: str | None = None,
        evidence_types: list[str] | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ) -> bool:
        stored_type = (
            record.evidence_type.value
            if hasattr(record.evidence_type, "value")
            else str(record.evidence_type)
        ).strip().upper()
        normalized_types = {str(value).strip().upper() for value in (evidence_types or ()) if str(value).strip()}
        if normalized_types and stored_type not in normalized_types:
            return False
        if not normalized_types and evidence_type and stored_type != str(evidence_type).strip().upper():
            return False
        if provider_name and (record.provider.provider_name or "").strip().lower() != str(provider_name).strip().lower():
            return False
        stored_lifecycle = (
            record.lifecycle.value if hasattr(record.lifecycle, "value") else str(record.lifecycle)
        ).strip().upper()
        if lifecycle and stored_lifecycle != str(lifecycle).strip().upper():
            return False
        if evidence_class:
            metadata_class = (record.metadata or {}).get("evidence_class")
            normalized_class = (str(metadata_class or "").strip().upper() or "UNCLASSIFIED")
            if normalized_class != str(evidence_class).strip().upper():
                return False
        return True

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
        records = self.workspace_records(workspace_id)
        records = [
            record for record in records
            if self._matches_workspace_registry_filters(
                record, evidence_type=evidence_type, evidence_types=evidence_types,
                provider_name=provider_name, lifecycle=lifecycle, evidence_class=evidence_class,
            )
        ]
        records.sort(
            key=lambda record: (
                _as_utc_registry_timestamp(record.registered_at)
                or datetime.min.replace(tzinfo=timezone.utc),
                record.canonical_evidence_id,
            ),
            reverse=True,
        )
        return records[offset: offset + limit]

    def workspace_search_candidates(
        self,
        workspace_id: int,
        query: str,
        *,
        evidence_type: str | None = None,
        provider_name: str | None = None,
        lifecycle: str | None = None,
        evidence_class: str | None = None,
    ):
        """Yield bounded-by-caller workspace search candidates in Registry order."""
        normalized = str(query or "").strip().lower()
        if not normalized:
            return
        matches = []
        for item in self._records.values():
            if item.record.workspace_id != workspace_id:
                continue
            record = self._item_record(item)
            if not self._matches_workspace_registry_filters(
                record, evidence_type=evidence_type, provider_name=provider_name,
                lifecycle=lifecycle, evidence_class=evidence_class,
            ):
                continue
            metadata = dict(record.metadata or {})
            metadata.pop("__ttl_canonical_payload", None)
            metadata.pop("__ttl_provenance_payload", None)
            values = [
                record.canonical_evidence_id,
                record.evidence_type.value if hasattr(record.evidence_type, "value") else str(record.evidence_type),
                record.evidence_hash, record.provider_id, record.synchronization_batch,
                record.synchronization_session, record.provider.provider_name,
                record.provider.provider_platform, record.provider.broker_server,
                record.provider.broker_account_id, record.provider.broker_account_name,
                record.provider.account_state, record.provider.account_currency,
                record.provider.original_ticket_id, record.provider.original_deal_id,
                record.provider.original_order_id, record.provider.original_position_id,
                record.provider.original_execution_id,
            ]
            values.extend(str(value) for value in metadata.values() if value is not None)
            if any(normalized in str(value).lower() for value in values if value is not None):
                matches.append(record)
        matches.sort(
            key=lambda record: (
                _as_utc_registry_timestamp(record.registered_at) or datetime.min.replace(tzinfo=timezone.utc),
                record.canonical_evidence_id,
            ),
            reverse=True,
        )
        yield from matches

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
        return sum(
            1
            for item in self._records.values()
            if item.record.workspace_id == workspace_id
            and self._matches_workspace_registry_filters(
                self._item_record(item), evidence_type=evidence_type, evidence_types=evidence_types,
                provider_name=provider_name, lifecycle=lifecycle, evidence_class=evidence_class,
            )
        )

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
