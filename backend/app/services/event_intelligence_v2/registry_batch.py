"""Canonical Event Intelligence projection for newly committed UEA Registry batches.

One event/observation pair is emitted per source synchronization batch, not per
trade, deal, or other individual evidence row. The caller supplies only records
that the Evidence Registry has newly inserted in the current transaction.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable

from .service import create_event_with_observation, utc_now


def _text(value: Any) -> str:
    return str(value or "").strip()


def _aware_utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        return utc_now()
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _digest(value: Any) -> str:
    canonical = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def record_evidence_registry_batch_events(
    db: Any,
    *,
    workspace_id: int,
    records: Iterable[Any],
) -> tuple[dict[str, Any], ...]:
    """Append batch-level events for records newly inserted in this transaction."""
    workspace_id = int(workspace_id)
    if workspace_id <= 0:
        raise ValueError("workspace_id must be positive")

    materialized = tuple(records)
    if not materialized:
        return ()

    grouped: dict[tuple[str, str, str, str, str, str, str], list[Any]] = defaultdict(list)
    for item in materialized:
        record = getattr(item, "record", item)
        record_workspace_id = getattr(record, "workspace_id", None)
        if record_workspace_id is None or int(record_workspace_id) != workspace_id:
            raise ValueError("Registry batch event cannot cross workspace boundaries")

        provider = getattr(record, "provider", None)
        provider_name = _text(getattr(provider, "provider_name", None))
        provider_platform = _text(getattr(provider, "provider_platform", None))
        if not provider_name or not provider_platform:
            raise ValueError("Registry batch event requires provider name and platform")

        metadata = getattr(record, "metadata", None)
        metadata = metadata if isinstance(metadata, dict) else {}
        grouped[(
            provider_name,
            provider_platform,
            _text(getattr(record, "provider_id", None)),
            _text(metadata.get("provider_source_context_id") or metadata.get("psc_id")),
            _text(metadata.get("institutional_source_connection_id")),
            _text(getattr(record, "synchronization_session", None)),
            _text(getattr(record, "synchronization_batch", None)),
        )].append(record)

    output: list[dict[str, Any]] = []
    for key in sorted(grouped):
        (
            provider_name,
            provider_platform,
            provider_id,
            source_context_id,
            connection_id,
            session_id,
            batch_id,
        ) = key
        batch_records = grouped[key]
        evidence_hashes = sorted({
            _text(getattr(record, "evidence_hash", None))
            for record in batch_records
            if _text(getattr(record, "evidence_hash", None))
        })
        canonical_ids = sorted({
            _text(getattr(record, "canonical_evidence_id", None))
            for record in batch_records
            if _text(getattr(record, "canonical_evidence_id", None))
        })
        if not evidence_hashes or not canonical_ids:
            raise ValueError("Registry batch event requires canonical IDs and evidence hashes")
        if not batch_id:
            raise ValueError("Registry batch event requires the source-native synchronization_batch ID")

        source_identity = {
            "workspace_id": workspace_id,
            "provider_name": provider_name,
            "provider_platform": provider_platform,
            "provider_id": provider_id,
            "provider_source_context_id": source_context_id,
            "provider_connection_id": connection_id,
            "synchronization_session": session_id,
            "synchronization_batch": batch_id,
        }
        # Event identity is tied to the source-native batch identity rather than
        # this transaction's subset of rows. Replays and separately committed
        # portions of the same source batch therefore cannot create new events.
        batch_identity_digest = _digest(source_identity)
        source_payload_hash = _digest({
            "canonical_evidence_ids": canonical_ids,
            "evidence_hashes": evidence_hashes,
        })

        source_canonical_id = (
            f"workspace:{workspace_id}:provider:{provider_platform}:"
            f"{provider_name}:provider_id:{provider_id or 'unspecified'}:"
            f"source_context:{source_context_id or 'unspecified'}:"
            f"connection:{connection_id or 'unspecified'}:"
            f"session:{session_id or 'unspecified'}"
        )
        if len(source_canonical_id) > 512:
            source_canonical_id = (
                f"workspace:{workspace_id}:provider:sha256:"
                + _digest({
                    "provider_platform": provider_platform,
                    "provider_name": provider_name,
                    "provider_id": provider_id,
                    "source_context_id": source_context_id,
                    "connection_id": connection_id,
                    "session_id": session_id,
                })
            )

        source_event_id = f"{batch_id}:sha256:{batch_identity_digest}"
        if len(source_event_id) > 512:
            source_event_id = f"batch-sha256:{_digest(batch_id)}:{batch_identity_digest}"

        event_time = max(
            (_aware_utc(getattr(record, "registered_at", None)) for record in batch_records),
            default=utc_now(),
        )
        source_snapshot_id = session_id or None
        if source_snapshot_id and len(source_snapshot_id) > 256:
            source_snapshot_id = "session-sha256:" + _digest(source_snapshot_id)

        payload = {
            "event_type": "EVIDENCE_REGISTRY_BATCH_REGISTERED",
            "title": "Evidence Registry batch registered",
            "description": (
                f"A provider synchronization batch from {provider_name} "
                f"({provider_platform}) committed {len(canonical_ids)} new "
                "canonical evidence records to the workspace Evidence Registry."
            ),
            "occurrence_status": "OBSERVED",
            "identity_state": "RESOLVED",
            "source_owner_domain": "UEA",
            "source_object_type": "EVIDENCE_REGISTRY_BATCH",
            "source_canonical_id": source_canonical_id,
            "source_event_id": source_event_id,
            "source_version": "UEA_REGISTRY_V2",
            "source_snapshot_id": source_snapshot_id,
            "time_precision": "INSTANT",
            "occurred_at": event_time,
            "source_timezone": "UTC",
            "epistemic_status": "OBSERVED_IN_SOURCE",
            "observation_time_precision": "INSTANT",
            "source_event_time": event_time,
            "source_observed_at": event_time,
            "source_hash": source_payload_hash,
            "limitations": [],
        }
        output.append(create_event_with_observation(
            db,
            workspace_id=workspace_id,
            payload=payload,
            idempotency_key="uea-registry-batch:" + batch_identity_digest,
        ))
    return tuple(output)
