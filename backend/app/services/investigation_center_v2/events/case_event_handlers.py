from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.contracts.referral import canonical_json, json_safe


def append_event(
    db,
    *,
    workspace_id: int,
    aggregate_type: str,
    aggregate_id: str,
    event_type: str,
    payload: Mapping[str, Any],
    actor_id: str | None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
    actor_kind: str = "INTERNAL_USER",
    idempotency_key: str | None = None,
    investigation_id: str | None = None,
) -> dict[str, Any]:
    """Append an ordered, hash-linked event in the caller's current transaction."""
    aggregate_type = str(aggregate_type).upper().strip()
    aggregate_id = str(aggregate_id).strip()
    event_type = str(event_type).upper().strip()
    if aggregate_type not in {"CASE", "REFERRAL", "INTAKE"}:
        raise ValueError("Unsupported IIS event aggregate type")
    if not aggregate_id or not event_type:
        raise ValueError("IIS event aggregate_id and event_type are required")

    lock_key = f"iis-event:{workspace_id}:{aggregate_type}:{aggregate_id}"
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )
    previous = db.execute(
        text("""
            SELECT event_id, event_sequence, event_hash
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:workspace_id
              AND aggregate_type=:aggregate_type
              AND aggregate_id=:aggregate_id
            ORDER BY event_sequence DESC
            LIMIT 1
        """),
        {
            "workspace_id": workspace_id,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
        },
    ).mappings().first()
    sequence = int(previous["event_sequence"]) + 1 if previous else 1
    previous_event_id = previous["event_id"] if previous else None
    previous_hash = previous["event_hash"] if previous else None
    occurred_at = datetime.now(timezone.utc)
    normalized_payload = json_safe(payload)
    hash_body = {
        "workspace_id": workspace_id,
        "aggregate_type": aggregate_type,
        "aggregate_id": aggregate_id,
        "event_sequence": sequence,
        "event_type": event_type,
        "actor_kind": str(actor_kind).upper(),
        "actor_id": str(actor_id) if actor_id is not None else None,
        "correlation_id": correlation_id,
        "causation_id": causation_id,
        "payload": normalized_payload,
        "occurred_at": occurred_at.isoformat(),
        "previous_event_id": previous_event_id,
        "previous_event_hash": previous_hash,
    }
    event_hash = hashlib.sha256(canonical_json(hash_body).encode("utf-8")).hexdigest()
    event_id = f"iis-event:{uuid4()}"
    db.execute(
        text("""
            INSERT INTO ttl_investigation_events_v2
                (event_id, workspace_id, investigation_id, event_type, actor_id,
                 payload_json, occurred_at, aggregate_type, aggregate_id,
                 event_sequence, correlation_id, causation_id, actor_kind,
                 idempotency_key, previous_event_id, event_hash, previous_event_hash, recorded_at)
            VALUES
                (:event_id, :workspace_id, :investigation_id, :event_type, :actor_id,
                 CAST(:payload AS JSONB), :occurred_at, :aggregate_type, :aggregate_id,
                 :event_sequence, :correlation_id, :causation_id, :actor_kind,
                 :idempotency_key, :previous_event_id, :event_hash, :previous_event_hash, :recorded_at)
        """),
        {
            "event_id": event_id,
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "event_type": event_type,
            "actor_id": str(actor_id) if actor_id is not None else None,
            "payload": json.dumps(normalized_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            "occurred_at": occurred_at,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
            "event_sequence": sequence,
            "correlation_id": correlation_id,
            "causation_id": causation_id,
            "actor_kind": str(actor_kind).upper(),
            "idempotency_key": idempotency_key,
            "previous_event_id": previous_event_id,
            "event_hash": event_hash,
            "previous_event_hash": previous_hash,
            "recorded_at": occurred_at,
        },
    )
    return {
        "event_id": event_id,
        "event_sequence": sequence,
        "event_hash": event_hash,
        "previous_event_id": previous_event_id,
        "previous_event_hash": previous_hash,
        "occurred_at": occurred_at.isoformat(),
    }
