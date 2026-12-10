"""Durable preparation for generic outbound provider dispatches (TTL B2-07.1).

This module creates an idempotent generic-provider outbox row, its first
prepared attempt, and the immutable ``prepared`` attempt event.  It deliberately
does not reserve quota, start a provider request, commit a transaction, retry,
or reconcile an uncertain transport outcome.  Those operations remain behind
subsequent B2-07 acceptance gates.

Callers must supply the already-validated workspace identity and operate inside
the transaction-local TTL workspace RLS context.  Only a payload digest and
non-secret operational metadata are persisted; provider payloads and credentials
are never accepted by this API.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import context_values

_DISPATCH_FAMILY = "generic_provider"
_SOURCE_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,79}$")
_OPERATION_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_PROVIDER_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,79}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_JSON_BYTES = 65_536


class ProviderDispatchError(RuntimeError):
    """Base exception exposing a stable, non-sensitive error code."""

    def __init__(self, code: str) -> None:
        self.code = str(code)
        super().__init__(self.code)


class ProviderDispatchContextError(ProviderDispatchError):
    """The active transaction is not scoped to the requested workspace."""


class ProviderDispatchIdentityConflict(ProviderDispatchError):
    """An idempotency key was reused for a different dispatch identity."""


class ProviderDispatchIntegrityError(ProviderDispatchError):
    """Existing dispatch history is incomplete or internally inconsistent."""


class ProviderDispatchPersistenceError(ProviderDispatchError):
    """A required insert did not return its persisted identity."""


@dataclass(frozen=True, slots=True)
class PreparedProviderDispatch:
    workspace_id: int
    outbox_event_id: str
    dispatch_status: str
    dispatch_idempotent_replay: bool
    dispatch_attempt_id: str
    attempt_number: int
    attempt_status: str
    metering_status: str
    attempt_idempotent_replay: bool


_LOCK_DISPATCH_IDENTITY_SQL = text(
    "/* b2_07_external_dispatch:lock_identity */ "
    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
)

_LOAD_DISPATCH_SQL = text(
    "/* b2_07_external_dispatch:load_dispatch */ "
    "SELECT outbox_event_id::text AS outbox_event_id, workspace_id, "
    "dispatch_family, source_domain, operation_key, provider_key, "
    "provider_operation_key, source_reference, payload_sha256, idempotency_key, "
    "dispatch_status, dispatch_metadata "
    "FROM public.ttl_external_dispatch_outbox_v2 "
    "WHERE workspace_id = :workspace_id AND provider_key = :provider_key "
    "AND idempotency_key = :idempotency_key FOR UPDATE"
)

_INSERT_DISPATCH_SQL = text(
    "/* b2_07_external_dispatch:insert_dispatch */ "
    "INSERT INTO public.ttl_external_dispatch_outbox_v2 ("
    "outbox_event_id, workspace_id, dispatch_family, source_domain, "
    "operation_key, provider_key, provider_operation_key, source_reference, "
    "payload_sha256, idempotency_key, dispatch_status, dispatch_metadata, "
    "created_at, updated_at) VALUES ("
    "CAST(:outbox_event_id AS uuid), :workspace_id, :dispatch_family, "
    ":source_domain, :operation_key, :provider_key, :provider_operation_key, "
    ":source_reference, :payload_sha256, :idempotency_key, 'pending', "
    "CAST(:dispatch_metadata AS jsonb), :now, :now) "
    "RETURNING outbox_event_id::text AS outbox_event_id, workspace_id, dispatch_status"
)

_LOAD_LATEST_ATTEMPT_SQL = text(
    "/* b2_07_external_dispatch:load_latest_attempt */ "
    "SELECT dispatch_attempt_id::text AS dispatch_attempt_id, workspace_id, "
    "outbox_event_id::text AS outbox_event_id, attempt_number, attempt_status, "
    "metering_status "
    "FROM public.ttl_external_dispatch_attempts_v2 "
    "WHERE workspace_id = :workspace_id AND outbox_event_id = CAST(:outbox_event_id AS uuid) "
    "ORDER BY attempt_number DESC LIMIT 1 FOR UPDATE"
)

_INSERT_ATTEMPT_SQL = text(
    "/* b2_07_external_dispatch:insert_attempt */ "
    "INSERT INTO public.ttl_external_dispatch_attempts_v2 ("
    "dispatch_attempt_id, workspace_id, outbox_event_id, attempt_number, "
    "attempt_identity_key, attempt_status, metering_status, attempt_metadata, "
    "created_at, updated_at) VALUES ("
    "CAST(:dispatch_attempt_id AS uuid), :workspace_id, "
    "CAST(:outbox_event_id AS uuid), 1, :attempt_identity_key, 'prepared', "
    "'pending_catalogue', CAST(:attempt_metadata AS jsonb), :now, :now) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id, workspace_id, "
    "outbox_event_id::text AS outbox_event_id, attempt_number, attempt_status, metering_status"
)

_LOAD_PREPARED_EVENT_SQL = text(
    "/* b2_07_external_dispatch:load_prepared_event */ "
    "SELECT dispatch_attempt_event_id::text AS dispatch_attempt_event_id, "
    "event_type, event_identity "
    "FROM public.ttl_external_dispatch_attempt_events_v2 "
    "WHERE workspace_id = :workspace_id "
    "AND dispatch_attempt_id = CAST(:dispatch_attempt_id AS uuid) "
    "AND event_identity = :event_identity"
)

_INSERT_ATTEMPT_EVENT_SQL = text(
    "/* b2_07_external_dispatch:insert_attempt_event */ "
    "INSERT INTO public.ttl_external_dispatch_attempt_events_v2 ("
    "dispatch_attempt_event_id, workspace_id, dispatch_attempt_id, event_type, "
    "event_identity, actor_type, actor_reference, event_metadata, occurred_at) "
    "VALUES (CAST(:dispatch_attempt_event_id AS uuid), :workspace_id, "
    "CAST(:dispatch_attempt_id AS uuid), 'prepared', :event_identity, "
    ":actor_type, :actor_reference, CAST(:event_metadata AS jsonb), :occurred_at) "
    "RETURNING dispatch_attempt_event_id::text AS dispatch_attempt_event_id"
)


def _first_mapping(result: Any) -> Mapping[str, Any] | None:
    return result.mappings().first()


def _require_returned_uuid(row: Mapping[str, Any], *, field_name: str, expected: str, error_code: str) -> None:
    try:
        actual = str(UUID(str(row.get(field_name) or "")))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ProviderDispatchIntegrityError(error_code) from exc
    if actual != expected:
        raise ProviderDispatchIntegrityError(error_code)


def _canonical_object(value: Mapping[str, Any] | None, *, field_name: str) -> tuple[dict[str, Any], str]:
    if value is None:
        normalized: dict[str, Any] = {}
    elif isinstance(value, Mapping):
        normalized = dict(value)
    else:
        raise ValueError(f"{field_name} must be a JSON object")
    if any(not isinstance(key, str) for key in normalized):
        raise ValueError(f"{field_name} keys must be strings")
    try:
        serialized = json.dumps(
            normalized, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must contain JSON-compatible values") from exc
    if len(serialized.encode("utf-8")) > _MAX_JSON_BYTES:
        raise ValueError(f"{field_name} exceeds the supported metadata size")
    return normalized, serialized


def _stored_object_json(value: Any, *, field_name: str) -> str:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ProviderDispatchIntegrityError(f"stored_{field_name}_invalid_json") from exc
    if not isinstance(value, Mapping):
        raise ProviderDispatchIntegrityError(f"stored_{field_name}_not_object")
    try:
        return json.dumps(dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ProviderDispatchIntegrityError(f"stored_{field_name}_not_canonicalizable") from exc


def _require_workspace_actor(db: Session, *, workspace_id: int) -> tuple[str, str | None]:
    """Require a matching TTL workspace context and derive the event actor."""
    try:
        context = context_values(db)
    except Exception as exc:
        raise ProviderDispatchContextError("provider_dispatch_workspace_context_unavailable") from exc

    if str(context.get("workspace_id") or "") != str(workspace_id):
        raise ProviderDispatchContextError("provider_dispatch_workspace_context_mismatch")

    api_client_id = str(context.get("api_client_id") or "").strip()
    user_id = str(context.get("user_id") or "").strip()
    if api_client_id and user_id:
        raise ProviderDispatchContextError("provider_dispatch_actor_context_ambiguous")
    if api_client_id:
        return "client", api_client_id
    if user_id:
        return "user", user_id
    # Worker/system operations must still run inside the exact workspace RLS
    # transaction context; absence of a human/API-client actor is not unscoped.
    return "worker", None


def _validate_identity(
    *,
    workspace_id: int,
    source_domain: str,
    operation_key: str,
    provider_key: str,
    provider_operation_key: str,
    idempotency_key: str,
    payload_sha256: str | None,
    source_reference: str | None,
) -> tuple[int, str, str, str, str, str, str | None, str | None]:
    if isinstance(workspace_id, bool) or int(workspace_id) < 1:
        raise ValueError("workspace_id must be a positive integer")
    workspace = int(workspace_id)
    source = str(source_domain or "").strip()
    operation = str(operation_key or "").strip()
    provider = str(provider_key or "").strip()
    provider_operation = str(provider_operation_key or "").strip()
    idempotency = str(idempotency_key or "").strip()
    reference = str(source_reference).strip() if source_reference is not None else None
    digest = str(payload_sha256).strip() if payload_sha256 is not None else None

    if not _SOURCE_DOMAIN_RE.fullmatch(source):
        raise ValueError("source_domain is not canonical")
    if not _OPERATION_KEY_RE.fullmatch(operation):
        raise ValueError("operation_key is not canonical")
    if not _PROVIDER_KEY_RE.fullmatch(provider):
        raise ValueError("provider_key is not canonical")
    if not 1 <= len(provider_operation) <= 200:
        raise ValueError("provider_operation_key must contain 1-200 characters")
    if not 1 <= len(idempotency) <= 200:
        raise ValueError("idempotency_key must contain 1-200 characters")
    if digest is not None and not _SHA256_RE.fullmatch(digest):
        raise ValueError("payload_sha256 must be a lowercase SHA-256 digest")
    if reference == "":
        raise ValueError("source_reference must be non-empty when supplied")
    return workspace, source, operation, provider, provider_operation, idempotency, digest, reference


def _assert_replay_identity(
    existing: Mapping[str, Any],
    *,
    workspace_id: int,
    source_domain: str,
    operation_key: str,
    provider_key: str,
    provider_operation_key: str,
    payload_sha256: str | None,
    source_reference: str | None,
    dispatch_metadata_json: str,
) -> None:
    expected = {
        "workspace_id": workspace_id,
        "dispatch_family": _DISPATCH_FAMILY,
        "source_domain": source_domain,
        "operation_key": operation_key,
        "provider_key": provider_key,
        "provider_operation_key": provider_operation_key,
        "source_reference": source_reference,
        "payload_sha256": payload_sha256,
    }
    for field, value in expected.items():
        if existing.get(field) != value:
            raise ProviderDispatchIdentityConflict("provider_dispatch_idempotency_identity_conflict")
    if _stored_object_json(existing.get("dispatch_metadata"), field_name="dispatch_metadata") != dispatch_metadata_json:
        raise ProviderDispatchIdentityConflict("provider_dispatch_idempotency_metadata_conflict")


def prepare_provider_dispatch(
    db: Session,
    *,
    workspace_id: int,
    source_domain: str,
    operation_key: str,
    provider_key: str,
    provider_operation_key: str,
    idempotency_key: str,
    source_reference: str | None = None,
    payload_sha256: str | None = None,
    dispatch_metadata: Mapping[str, Any] | None = None,
    attempt_metadata: Mapping[str, Any] | None = None,
    occurred_at: datetime | None = None,
) -> PreparedProviderDispatch:
    """Create or replay one prepared generic-provider dispatch.

    The caller owns the SQLAlchemy transaction and must commit the returned
    prepared ledger/event set before any subsequent provider work.  A replay
    returns the existing latest attempt and never creates another attempt.
    """
    (
        workspace, source, operation, provider, provider_operation,
        idempotency, digest, reference,
    ) = _validate_identity(
        workspace_id=workspace_id,
        source_domain=source_domain,
        operation_key=operation_key,
        provider_key=provider_key,
        provider_operation_key=provider_operation_key,
        idempotency_key=idempotency_key,
        payload_sha256=payload_sha256,
        source_reference=source_reference,
    )
    normalized_dispatch_metadata, dispatch_metadata_json = _canonical_object(
        dispatch_metadata, field_name="dispatch_metadata"
    )
    normalized_attempt_metadata, attempt_metadata_json = _canonical_object(
        attempt_metadata, field_name="attempt_metadata"
    )
    actor_type, actor_reference = _require_workspace_actor(db, workspace_id=workspace)
    now = occurred_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("occurred_at must be timezone-aware")
    now = now.astimezone(timezone.utc)

    # The transaction-scoped advisory lock closes the read-then-insert race for
    # the composite workspace/provider/idempotency identity.
    lock_key = f"ttl-external-dispatch-v2:{workspace}:{provider}:{idempotency}"
    db.execute(_LOCK_DISPATCH_IDENTITY_SQL, {"lock_key": lock_key})

    existing = _first_mapping(db.execute(
        _LOAD_DISPATCH_SQL,
        {
            "workspace_id": workspace,
            "provider_key": provider,
            "idempotency_key": idempotency,
        },
    ))

    if existing is not None:
        _assert_replay_identity(
            existing,
            workspace_id=workspace,
            source_domain=source,
            operation_key=operation,
            provider_key=provider,
            provider_operation_key=provider_operation,
            payload_sha256=digest,
            source_reference=reference,
            dispatch_metadata_json=dispatch_metadata_json,
        )
        outbox_event_id = str(UUID(str(existing["outbox_event_id"])))
        latest_attempt = _first_mapping(db.execute(
            _LOAD_LATEST_ATTEMPT_SQL,
            {"workspace_id": workspace, "outbox_event_id": outbox_event_id},
        ))
        if latest_attempt is None:
            raise ProviderDispatchIntegrityError("provider_dispatch_outbox_missing_attempt")
        dispatch_attempt_id = str(UUID(str(latest_attempt["dispatch_attempt_id"])))
        event_identity = f"{dispatch_attempt_id}:prepared"
        prepared_event = _first_mapping(db.execute(
            _LOAD_PREPARED_EVENT_SQL,
            {
                "workspace_id": workspace,
                "dispatch_attempt_id": dispatch_attempt_id,
                "event_identity": event_identity,
            },
        ))
        if prepared_event is None or prepared_event.get("event_type") != "prepared":
            raise ProviderDispatchIntegrityError("provider_dispatch_prepared_event_missing")
        return PreparedProviderDispatch(
            workspace_id=workspace,
            outbox_event_id=outbox_event_id,
            dispatch_status=str(existing["dispatch_status"]),
            dispatch_idempotent_replay=True,
            dispatch_attempt_id=dispatch_attempt_id,
            attempt_number=int(latest_attempt["attempt_number"]),
            attempt_status=str(latest_attempt["attempt_status"]),
            metering_status=str(latest_attempt["metering_status"]),
            attempt_idempotent_replay=True,
        )

    outbox_event_id = str(uuid4())
    inserted_dispatch = _first_mapping(db.execute(
        _INSERT_DISPATCH_SQL,
        {
            "outbox_event_id": outbox_event_id,
            "workspace_id": workspace,
            "dispatch_family": _DISPATCH_FAMILY,
            "source_domain": source,
            "operation_key": operation,
            "provider_key": provider,
            "provider_operation_key": provider_operation,
            "source_reference": reference,
            "payload_sha256": digest,
            "idempotency_key": idempotency,
            "dispatch_metadata": dispatch_metadata_json,
            "now": now,
        },
    ))
    if inserted_dispatch is None:
        raise ProviderDispatchPersistenceError("provider_dispatch_outbox_insert_missing_identity")
    _require_returned_uuid(
        inserted_dispatch, field_name="outbox_event_id", expected=outbox_event_id,
        error_code="provider_dispatch_outbox_insert_identity_mismatch",
    )

    dispatch_attempt_id = str(uuid4())
    inserted_attempt = _first_mapping(db.execute(
        _INSERT_ATTEMPT_SQL,
        {
            "dispatch_attempt_id": dispatch_attempt_id,
            "workspace_id": workspace,
            "outbox_event_id": outbox_event_id,
            "attempt_identity_key": f"ttl-external-provider-attempt-v2:{dispatch_attempt_id}",
            "attempt_metadata": attempt_metadata_json,
            "now": now,
        },
    ))
    if inserted_attempt is None:
        raise ProviderDispatchPersistenceError("provider_dispatch_attempt_insert_missing_identity")
    _require_returned_uuid(
        inserted_attempt, field_name="dispatch_attempt_id", expected=dispatch_attempt_id,
        error_code="provider_dispatch_attempt_insert_identity_mismatch",
    )

    event_identity = f"{dispatch_attempt_id}:prepared"
    dispatch_attempt_event_id = str(uuid4())
    event_metadata = json.dumps(
        {
            "outbox_event_id": outbox_event_id,
            "attempt_number": 1,
            "dispatch_family": _DISPATCH_FAMILY,
            "source_domain": source,
            "operation_key": operation,
            "provider_key": provider,
            "provider_operation_key": provider_operation,
        },
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    inserted_event = _first_mapping(db.execute(
        _INSERT_ATTEMPT_EVENT_SQL,
        {
            "dispatch_attempt_event_id": dispatch_attempt_event_id,
            "workspace_id": workspace,
            "dispatch_attempt_id": dispatch_attempt_id,
            "event_identity": event_identity,
            "actor_type": actor_type,
            "actor_reference": actor_reference,
            "event_metadata": event_metadata,
            "occurred_at": now,
        },
    ))
    if inserted_event is None:
        raise ProviderDispatchPersistenceError("provider_dispatch_prepared_event_insert_missing_identity")
    _require_returned_uuid(
        inserted_event, field_name="dispatch_attempt_event_id", expected=dispatch_attempt_event_id,
        error_code="provider_dispatch_prepared_event_insert_identity_mismatch",
    )

    return PreparedProviderDispatch(
        workspace_id=workspace,
        outbox_event_id=outbox_event_id,
        dispatch_status=str(inserted_dispatch.get("dispatch_status") or "pending"),
        dispatch_idempotent_replay=False,
        dispatch_attempt_id=dispatch_attempt_id,
        attempt_number=int(inserted_attempt.get("attempt_number") or 1),
        attempt_status=str(inserted_attempt.get("attempt_status") or "prepared"),
        metering_status=str(inserted_attempt.get("metering_status") or "pending_catalogue"),
        attempt_idempotent_replay=False,
    )


__all__ = [
    "PreparedProviderDispatch",
    "ProviderDispatchContextError",
    "ProviderDispatchError",
    "ProviderDispatchIdentityConflict",
    "ProviderDispatchIntegrityError",
    "ProviderDispatchPersistenceError",
    "prepare_provider_dispatch",
]
