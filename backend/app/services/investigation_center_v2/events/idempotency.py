from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import text

from app.services.investigation_center_v2.contracts.referral import json_safe, payload_hash


class IdempotencyConflict(ValueError):
    """An idempotency key was reused for a different request payload."""


@dataclass(frozen=True, slots=True)
class IdempotencyReplay:
    response: dict[str, Any]


def begin_idempotent_operation(
    db,
    *,
    workspace_id: int,
    operation: str,
    key: str,
    request_payload: Any,
) -> IdempotencyReplay | None:
    lock_key = f"iis-idempotency:{workspace_id}:{operation}:{key}"
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )
    request_hash = payload_hash(request_payload)
    row = db.execute(
        text("""
            SELECT request_hash, response_json
            FROM ttl_iis_idempotency_v2
            WHERE workspace_id=:workspace_id AND operation=:operation AND idempotency_key=:key
            FOR UPDATE
        """),
        {"workspace_id": workspace_id, "operation": operation, "key": key},
    ).mappings().first()
    if row is None:
        return None
    if str(row["request_hash"]) != request_hash:
        raise IdempotencyConflict("Idempotency key has already been used with a different request payload")
    response = row["response_json"]
    if isinstance(response, str):
        response = json.loads(response)
    return IdempotencyReplay(response=response or {})


def complete_idempotent_operation(
    db,
    *,
    workspace_id: int,
    operation: str,
    key: str,
    request_payload: Any,
    response: dict[str, Any],
) -> None:
    db.execute(
        text("""
            INSERT INTO ttl_iis_idempotency_v2
                (idempotency_id, workspace_id, operation, idempotency_key,
                 request_hash, response_json, created_at)
            VALUES
                (:id, :workspace_id, :operation, :key, :request_hash,
                 CAST(:response_json AS JSONB), NOW())
        """),
        {
            "id": f"iis-idempotency:{uuid4()}",
            "workspace_id": workspace_id,
            "operation": operation,
            "key": key,
            "request_hash": payload_hash(request_payload),
            "response_json": json.dumps(json_safe(response), sort_keys=True, separators=(",", ":"), ensure_ascii=False),
        },
    )
