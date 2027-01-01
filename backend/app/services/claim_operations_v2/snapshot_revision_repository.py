from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import orjson
from psycopg.types.json import Jsonb
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, defer

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot import UCSClaimSnapshot
from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection
from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection
from app.services.trust_intelligence_v2.history_projection import build_ti_history_projection_values
from app.services.trust_intelligence_v2.materialized_state_projection import (
    build_ti_materialized_state_projection_values,
)
from app.models.ucs_claim_snapshot_revision import (
    UCSClaimSnapshotRequest,
    UCSClaimSnapshotRequestEvent,
    UCSClaimSnapshotRevision,
)


_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")




_SNAPSHOT_REVISION_INSERT_SQL = text(
    """
    INSERT INTO public.ucs_claim_snapshot_revisions (
        snapshot_revision_id,
        workspace_id,
        claim_id,
        version_number,
        revision_number,
        request_id,
        operation_id,
        composite_snapshot_id,
        source_claim_hash,
        supersedes_snapshot_revision_id,
        supersedes_composite_snapshot_id,
        evidence_snapshot_id,
        performance_snapshot_id,
        verification_snapshot_id,
        generated_at,
        bundle_json,
        trust_projection_json,
        public_claim_directory_projection_json,
        data_governance_context_json
    ) VALUES (
        :snapshot_revision_id,
        :workspace_id,
        :claim_id,
        :version_number,
        :revision_number,
        :request_id,
        :operation_id,
        :composite_snapshot_id,
        :source_claim_hash,
        :supersedes_snapshot_revision_id,
        :supersedes_composite_snapshot_id,
        :evidence_snapshot_id,
        :performance_snapshot_id,
        :verification_snapshot_id,
        :generated_at,
        :bundle_json,
        :trust_projection_json,
        :public_claim_directory_projection_json,
        :data_governance_context_json
    )
    RETURNING recorded_at
    """
)


def _assert_finite_json_numbers(value: Any) -> None:
    """Reject non-finite values that orjson would otherwise silently turn into null."""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Snapshot revision JSONB values must contain finite numbers.")
        return
    if isinstance(value, Mapping):
        for child in value.values():
            _assert_finite_json_numbers(child)
        return
    if isinstance(value, (list, tuple)):
        for child in value:
            _assert_finite_json_numbers(child)


def _orjson_jsonb_dumps(value: Any) -> bytes:
    """Serialize one revision JSON document without an intermediate JSON string.

    Psycopg accepts bytes from a per-value JSONB dumper. This optimization is
    scoped to immutable revision writes and does not change SQLAlchemy's global
    JSON serializer. Non-finite floats are rejected (rather than being silently
    rewritten as null), and Python integers outside orjson's range fall back to
    stdlib JSON encoding so existing JSON-number support is preserved.
    """
    _assert_finite_json_numbers(value)
    try:
        return orjson.dumps(value, option=orjson.OPT_NON_STR_KEYS)
    except orjson.JSONEncodeError:
        # Python's stdlib encoder supports arbitrary-size integers. Keep this
        # uncommon compatibility path correct; ordinary snapshots stay on the
        # low-allocation orjson fast path.
        try:
            return json.dumps(
                value,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError, OverflowError) as exc:
            raise TypeError("Snapshot revision JSONB value is not JSON serializable.") from exc


def _jsonb_insert_parameter(value: Any) -> Jsonb:
    """Wrap a document with the revision serializer, including JSON literal null.

    SQLAlchemy's JSON type defaults to none_as_null=False, so Python None is
    persisted as JSON null rather than SQL NULL. Always use Jsonb to preserve it.
    """
    return Jsonb(value, dumps=_orjson_jsonb_dumps)


def _insert_snapshot_revision_postgresql(db: Session, revision: Any) -> None:
    """Insert a complete revision without SQLAlchemy's large JSONB bind copies.

    This is deliberately a single-row INSERT in the caller's existing
    transaction. The database still applies the same constraints, defaults,
    and triggers; the full JSON documents are sent as ordinary PostgreSQL
    JSONB parameters. The returned database timestamp is copied onto the
    lightweight resolution object used by the existing return contract.
    """
    # Preserve the previous ORM flush boundary for all other pending work.
    db.flush()
    result = db.execute(
        _SNAPSHOT_REVISION_INSERT_SQL,
        {
            "snapshot_revision_id": revision.snapshot_revision_id,
            "workspace_id": revision.workspace_id,
            "claim_id": revision.claim_id,
            "version_number": revision.version_number,
            "revision_number": revision.revision_number,
            "request_id": revision.request_id,
            "operation_id": revision.operation_id,
            "composite_snapshot_id": revision.composite_snapshot_id,
            "source_claim_hash": revision.source_claim_hash,
            "supersedes_snapshot_revision_id": revision.supersedes_snapshot_revision_id,
            "supersedes_composite_snapshot_id": revision.supersedes_composite_snapshot_id,
            "evidence_snapshot_id": revision.evidence_snapshot_id,
            "performance_snapshot_id": revision.performance_snapshot_id,
            "verification_snapshot_id": revision.verification_snapshot_id,
            "generated_at": revision.generated_at,
            "bundle_json": _jsonb_insert_parameter(revision.bundle_json),
            "trust_projection_json": _jsonb_insert_parameter(revision.trust_projection_json),
            "public_claim_directory_projection_json": _jsonb_insert_parameter(
                revision.public_claim_directory_projection_json
            ),
            "data_governance_context_json": _jsonb_insert_parameter(
                revision.data_governance_context_json
            ),
        },
    )
    revision.recorded_at = result.scalar_one()


class SnapshotRevisionResolutionError(RuntimeError):
    """Base error for exact/current immutable snapshot resolution."""


class SnapshotRevisionIdentityConflict(SnapshotRevisionResolutionError):
    """Raised when one exact identity resolves to multiple physical records."""


@dataclass(frozen=True, slots=True)
class SnapshotResolution:
    workspace_id: int
    claim_id: int
    version_number: int
    source_relation: str
    snapshot_revision_id: str | None
    materialization_revision: int
    composite_snapshot_id: str
    source_claim_hash: str | None
    provenance_status: str
    is_current: bool
    generated_at: Any | None
    recorded_at: Any | None
    bundle_json: Mapping[str, Any]
    trust_projection_json: Mapping[str, Any] | None
    public_claim_directory_projection_json: Mapping[str, Any] | None
    data_governance_context_json: Mapping[str, Any] | None


def hash_idempotency_key(value: str) -> str:
    """Hash a caller-supplied Idempotency-Key without persisting the raw value."""
    if not isinstance(value, str):
        raise ValueError("Idempotency-Key is required.")
    key = value.strip()
    if len(key) < 16 or len(key) > 255:
        raise ValueError("Idempotency-Key must contain 16 to 255 characters.")
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def canonical_request_sha256(payload: Mapping[str, Any]) -> str:
    """Digest a bounded semantic request envelope, never a snapshot bundle.

    The caller must include operation, workspace, claim/version and all
    user-controlled semantic inputs in this mapping. Large materialized
    ``bundle_json`` objects must never be passed to this helper.
    """
    if not isinstance(payload, Mapping):
        raise TypeError("Semantic request payload must be a mapping.")
    canonical = json.dumps(
        dict(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()



class SnapshotRevisionRequestConflict(SnapshotRevisionResolutionError):
    """Raised when an Idempotency-Key is reused for a different request."""


class SnapshotRevisionSourceChanged(SnapshotRevisionResolutionError):
    """Raised when the canonical claim changes during materialization."""


@dataclass(frozen=True, slots=True)
class SnapshotRequestReservation:
    request_id: str
    operation_id: str
    workspace_id: int
    claim_id: int
    version_number: int
    operation_code: str
    request_sha256: str
    source_claim_hash: str | None
    status: str
    attempt_count: int
    snapshot_revision_id: str | None
    created: bool
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None

    @property
    def deterministic_revision_id(self) -> str:
        return derive_snapshot_revision_id(self.request_id)


def derive_snapshot_revision_id(request_id: str) -> str:
    """Derive the immutable revision UUID from its durable request identity."""
    try:
        normalized = str(UUID(str(request_id)))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("request_id must be a UUID.") from exc
    return str(uuid5(NAMESPACE_URL, f"ttl:ucs-claim-snapshot-request:{normalized}"))


def _dialect_name(db: Session) -> str:
    getter = getattr(db, "get_bind", None)
    bind = getter() if callable(getter) else getattr(db, "bind", None)
    return str(getattr(getattr(bind, "dialect", None), "name", "")).lower()


def _validate_operation_code(operation_code: str) -> str:
    value = str(operation_code or "").strip().upper()
    allowed = {"MATERIALIZE", "LIFECYCLE_VERIFY", "LIFECYCLE_PUBLISH", "LIFECYCLE_LOCK"}
    if value not in allowed:
        raise ValueError("Unsupported snapshot request operation_code.")
    return value


def _captured_request_source_hash(db: Session, request_id: str) -> str | None:
    """Resolve the hash bound to the durable request's current operation stage.

    MATERIALIZE requests remain bound to the immutable REQUEST_QUEUED source
    hash. Lifecycle requests begin with the pre-transition hash and may advance
    exactly once to an explicitly audited post-transition hash. The request
    semantic digest remains based on the original pre-transition intent.
    """
    rows = (
        db.query(
            UCSClaimSnapshotRequestEvent.event_type,
            UCSClaimSnapshotRequestEvent.event_payload_json,
        )
        .filter(UCSClaimSnapshotRequestEvent.request_id == str(request_id))
        .order_by(UCSClaimSnapshotRequestEvent.sequence_number.asc())
        .all()
    )
    queued_hash = None
    lifecycle_hash = None
    for row in rows:
        event_type = str(row[0] or "").strip().upper()
        payload = row[1]
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception:
                continue
        if not isinstance(payload, Mapping):
            continue
        if event_type == "REQUEST_QUEUED":
            value = str(payload.get("source_claim_hash") or "").strip()
            queued_hash = value.casefold() if _SHA256_RE.fullmatch(value) else None
        elif event_type == "LIFECYCLE_TRANSITION_APPLIED":
            value = str(payload.get("post_transition_source_claim_hash") or "").strip()
            if _SHA256_RE.fullmatch(value):
                lifecycle_hash = value.casefold()
    return lifecycle_hash or queued_hash


def _request_reservation(db: Session, row: UCSClaimSnapshotRequest, *, created: bool) -> SnapshotRequestReservation:
    return SnapshotRequestReservation(
        request_id=str(row.id),
        operation_id=str(row.operation_id),
        workspace_id=int(row.workspace_id),
        claim_id=int(row.claim_id),
        version_number=int(row.version_number),
        operation_code=str(row.operation_code),
        request_sha256=str(row.request_sha256),
        source_claim_hash=_captured_request_source_hash(db, str(row.id)),
        status=str(row.status),
        attempt_count=int(row.attempt_count or 0),
        snapshot_revision_id=(str(row.snapshot_revision_id) if row.snapshot_revision_id else None),
        created=bool(created),
        lease_owner=(str(row.lease_owner) if row.lease_owner else None),
        lease_expires_at=_coerce_datetime(row.lease_expires_at),
    )


def _append_request_event(
    db: Session,
    *,
    request: UCSClaimSnapshotRequest,
    event_type: str,
    actor_user_id: int | None,
    event_payload: Mapping[str, Any],
) -> UCSClaimSnapshotRequestEvent:
    token = str(event_type or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_]{1,48}", token):
        raise ValueError("event_type must be a 1-48 character uppercase event token.")
    if not isinstance(event_payload, Mapping):
        raise TypeError("event_payload must be a mapping.")
    # Validate serializability before adding the event to the caller's transaction.
    payload = json.loads(json.dumps(dict(event_payload), sort_keys=True, ensure_ascii=False, allow_nan=False))
    current_max = (
        db.query(func.max(UCSClaimSnapshotRequestEvent.sequence_number))
        .filter(UCSClaimSnapshotRequestEvent.request_id == request.id)
        .scalar()
    )
    event = UCSClaimSnapshotRequestEvent(
        event_id=str(uuid4()),
        request_id=str(request.id),
        workspace_id=int(request.workspace_id),
        claim_id=int(request.claim_id),
        version_number=int(request.version_number),
        operation_id=str(request.operation_id),
        sequence_number=int(current_max or 0) + 1,
        event_type=token,
        actor_user_id=(int(actor_user_id) if actor_user_id is not None else None),
        event_payload_json=payload,
    )
    db.add(event)
    return event


def reserve_snapshot_request(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    operation_code: str,
    idempotency_key: str,
    semantic_request: Mapping[str, Any],
    requested_by_user_id: int | None,
) -> SnapshotRequestReservation:
    """Durably reserve one caller intent without committing the caller's transaction.

    ``semantic_request`` must be a bounded, JSON-safe envelope containing the
    source claim hash and every user-controlled input that changes the intended
    operation. It must never contain a materialized bundle or secret material.
    PostgreSQL and SQLite use native ON CONFLICT DO NOTHING so concurrent retries
    converge on the same durable reservation without aborting the surrounding
    transaction. Other dialects fail closed.
    """
    _validate_scope(workspace_id, claim_id, version_number)
    operation = _validate_operation_code(operation_code)
    if not isinstance(semantic_request, Mapping):
        raise TypeError("semantic_request must be a mapping.")
    captured_source_hash = str(semantic_request.get("source_claim_hash") or "").strip()
    if not _SHA256_RE.fullmatch(captured_source_hash):
        raise ValueError("semantic_request must include the captured 64-character source_claim_hash.")
    actor_id = int(requested_by_user_id) if requested_by_user_id is not None else None
    if actor_id is not None and actor_id <= 0:
        raise ValueError("requested_by_user_id must be positive when supplied.")

    key_hash = hash_idempotency_key(idempotency_key)
    normalized_semantic_request = dict(semantic_request)
    normalized_semantic_request["source_claim_hash"] = captured_source_hash.casefold()
    semantic_intent = {
        key: value for key, value in normalized_semantic_request.items()
        if key != "source_claim_hash"
    }
    request_payload = {
        "operation_code": operation,
        "workspace_id": int(workspace_id),
        "claim_id": int(claim_id),
        "version_number": int(version_number),
        "requested_by_user_id": actor_id,
        "semantic_request": semantic_intent,
    }
    request_hash = canonical_request_sha256(request_payload)

    def existing_request_matches(row: UCSClaimSnapshotRequest) -> bool:
        if (
            int(row.claim_id) != int(claim_id)
            or int(row.version_number) != int(version_number)
            or (int(row.requested_by_user_id) if row.requested_by_user_id is not None else None) != actor_id
        ):
            return False
        events = (
            db.query(UCSClaimSnapshotRequestEvent)
            .filter(UCSClaimSnapshotRequestEvent.request_id == str(row.id))
            .order_by(UCSClaimSnapshotRequestEvent.sequence_number.asc())
            .all()
        )
        queued_payload = None
        for event in events:
            if str(event.event_type or "").upper() != "REQUEST_QUEUED":
                continue
            payload = event.event_payload_json
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except Exception:
                    payload = None
            if isinstance(payload, Mapping):
                queued_payload = payload
                break
        if queued_payload is None:
            return False
        stored_semantic = queued_payload.get("semantic_request")
        if isinstance(stored_semantic, Mapping):
            stored_intent = {
                key: value for key, value in stored_semantic.items()
                if key != "source_claim_hash"
            }
            stored_payload = {
                "operation_code": operation,
                "workspace_id": int(workspace_id),
                "claim_id": int(claim_id),
                "version_number": int(version_number),
                "requested_by_user_id": actor_id,
                "semantic_request": stored_intent,
            }
            return canonical_request_sha256(stored_payload) == request_hash
        # Compatibility for requests created before the source-hash-independent
        # semantic digest. Recompute the previous digest using its queued hash.
        original_hash = str(queued_payload.get("source_claim_hash") or "").strip()
        if not _SHA256_RE.fullmatch(original_hash):
            return False
        legacy_semantic = dict(normalized_semantic_request)
        legacy_semantic["source_claim_hash"] = original_hash.casefold()
        legacy_payload = {
            "operation_code": operation,
            "workspace_id": int(workspace_id),
            "claim_id": int(claim_id),
            "version_number": int(version_number),
            "requested_by_user_id": actor_id,
            "semantic_request": legacy_semantic,
        }
        return canonical_request_sha256(legacy_payload) == str(row.request_sha256)

    # Resolve an existing durable intent before checking the live claim hash.
    # The semantic digest is intentionally independent of source_claim_hash;
    # the captured hash remains immutable in the queued event and is enforced
    # by append_snapshot_revision. This permits safe retries after transitions
    # without permitting a stale revision to be appended.
    existing_query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
        UCSClaimSnapshotRequest.operation_code == operation,
        UCSClaimSnapshotRequest.idempotency_key_sha256 == key_hash,
    )
    existing_lock = getattr(existing_query, "with_for_update", None)
    existing_request = (existing_lock() if callable(existing_lock) else existing_query).one_or_none()
    if existing_request is not None:
        if not existing_request_matches(existing_request):
            raise SnapshotRevisionRequestConflict(
                "Idempotency-Key already belongs to a different workspace-scoped snapshot request."
            )
        return _request_reservation(db, existing_request, created=False)

    # Only a genuinely new idempotency key must match the live canonical claim.
    # This check remains before INSERT so a stale new request is never reserved.
    current_source_hash = _current_claim_hash(
        db,
        workspace_id=int(workspace_id),
        claim_id=int(claim_id),
        version_number=int(version_number),
    )
    if current_source_hash is None or current_source_hash.casefold() != captured_source_hash.casefold():
        raise SnapshotRevisionSourceChanged(
            "Canonical claim hash changed or is unavailable before snapshot request reservation."
        )

    request_id = str(uuid4())
    operation_id = str(uuid4())
    values = {
        "id": request_id,
        "workspace_id": int(workspace_id),
        "claim_id": int(claim_id),
        "version_number": int(version_number),
        "operation_code": operation,
        "idempotency_key_sha256": key_hash,
        "request_sha256": request_hash,
        "operation_id": operation_id,
        "requested_by_user_id": actor_id,
        "status": "QUEUED",
        "attempt_count": 0,
    }

    dialect = _dialect_name(db)
    table = UCSClaimSnapshotRequest.__table__
    if dialect == "postgresql":
        statement = (
            postgresql_insert(UCSClaimSnapshotRequest)
            .values(**values)
            .on_conflict_do_nothing(constraint="uq_ucs_snapshot_request_workspace_operation_key")
            .returning(UCSClaimSnapshotRequest.id)
        )
    elif dialect == "sqlite":
        statement = (
            sqlite_insert(UCSClaimSnapshotRequest)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=[
                    table.c.workspace_id,
                    table.c.operation_code,
                    table.c.idempotency_key_sha256,
                ]
            )
            .returning(UCSClaimSnapshotRequest.id)
        )
    else:
        raise SnapshotRevisionResolutionError(
            f"Durable snapshot requests are unsupported for SQL dialect {dialect or 'unknown'}."
        )

    inserted_id = db.execute(statement).scalar_one_or_none()
    created = inserted_id is not None
    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
        UCSClaimSnapshotRequest.operation_code == operation,
        UCSClaimSnapshotRequest.idempotency_key_sha256 == key_hash,
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        raise SnapshotRevisionResolutionError("Snapshot request reservation could not be read after insert/conflict.")

    # A newly inserted request has no REQUEST_QUEUED event until the next
    # block. Validate the prior durable intent only when the unique-key insert
    # lost a race and resolved an existing row.
    if not created and not existing_request_matches(request):
        raise SnapshotRevisionRequestConflict(
            "Idempotency-Key already belongs to a different workspace-scoped snapshot request."
        )

    if created:
        _append_request_event(
            db,
            request=request,
            event_type="REQUEST_QUEUED",
            actor_user_id=actor_id,
            event_payload={
                "status": "QUEUED",
                "request_sha256": request_hash,
                "source_claim_hash": captured_source_hash,
                "semantic_request": normalized_semantic_request,
            },
        )
    db.flush()
    return _request_reservation(db, request, created=created)


def load_snapshot_request(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
) -> SnapshotRequestReservation | None:
    """Load one durable request by exact workspace and request identity."""
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    request_token = str(request_id or "").strip()
    try:
        request_token = str(UUID(request_token))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("request_id must be a UUID.") from exc
    row = (
        db.query(UCSClaimSnapshotRequest)
        .filter(
            UCSClaimSnapshotRequest.id == request_token,
            UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
        )
        .one_or_none()
    )
    return _request_reservation(db, row, created=False) if row is not None else None


def transition_snapshot_request(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
    target_status: str,
    actor_user_id: int | None = None,
    lease_owner: str | None = None,
    lease_expires_at: datetime | None = None,
    failure_code: str | None = None,
    event_payload: Mapping[str, Any] | None = None,
) -> SnapshotRequestReservation:
    """Apply one legal operational request transition and append its event.

    Completion is intentionally reserved for ``append_snapshot_revision`` so
    the immutable revision INSERT, request result and completion event remain in
    one transaction with the caller's metering operation.
    """
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    target = str(target_status or "").strip().upper()
    if target not in {"QUEUED", "RUNNING", "FAILED"}:
        raise ValueError("Use append_snapshot_revision to complete a snapshot request.")
    request_token = str(UUID(str(request_id)))
    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.id == request_token,
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        raise SnapshotRevisionResolutionError("Snapshot request was not found in the authorized workspace.")

    current = str(request.status or "").upper()
    allowed = {
        "QUEUED": {"RUNNING", "FAILED"},
        "RUNNING": {"RUNNING", "FAILED"},
        "FAILED": {"QUEUED", "RUNNING"},
        "COMPLETED": set(),
    }
    if target not in allowed.get(current, set()):
        raise SnapshotRevisionResolutionError(f"Illegal snapshot request transition: {current} -> {target}.")

    now = datetime.now(timezone.utc)
    if target == "RUNNING":
        requested_owner = str(lease_owner or "").strip() or None
        existing_owner = str(request.lease_owner or "").strip() or None
        existing_expiry = _coerce_datetime(request.lease_expires_at)
        if (
            current == "RUNNING"
            and existing_expiry is not None
            and existing_expiry > now
            and existing_owner != requested_owner
        ):
            raise SnapshotRevisionResolutionError(
                "Snapshot request is already owned by another active worker lease."
            )
        if current != "RUNNING" or existing_expiry is None or existing_expiry <= now:
            request.attempt_count = int(request.attempt_count or 0) + 1
        request.started_at = request.started_at or now
        request.lease_owner = str(lease_owner or "").strip() or None
        request.lease_expires_at = lease_expires_at
        request.failure_code = None
        event_type = "REQUEST_RUNNING"
    elif target == "FAILED":
        code = str(failure_code or "SNAPSHOT_MATERIALIZATION_FAILED").strip().upper()
        if not re.fullmatch(r"[A-Z0-9_.-]{1,96}", code):
            raise ValueError("failure_code must be a bounded uppercase code.")
        request.failure_code = code
        request.lease_owner = None
        request.lease_expires_at = None
        event_type = "REQUEST_FAILED"
    else:
        request.lease_owner = None
        request.lease_expires_at = None
        request.failure_code = None
        event_type = "REQUEST_REQUEUED"

    request.status = target
    request.updated_at = now
    payload = dict(event_payload or {})
    payload.update({"from_status": current, "to_status": target, "attempt_count": int(request.attempt_count or 0)})
    if target == "RUNNING":
        payload["lease_owner"] = str(request.lease_owner or "") or None
    _append_request_event(
        db,
        request=request,
        event_type=event_type,
        actor_user_id=actor_user_id,
        event_payload=payload,
    )
    db.flush()
    return _request_reservation(db, request, created=False)


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    raise TypeError("generated_at must be datetime, ISO-8601 string or None.")


def _assert_snapshot_request_lease_owner(
    request: UCSClaimSnapshotRequest,
    *,
    lease_owner: str | None,
    now: datetime | None = None,
) -> None:
    """Fence a writer unless it still owns the unexpired RUNNING lease."""
    current_time = now or datetime.now(timezone.utc)
    requested_owner = str(lease_owner or "").strip()
    stored_owner = str(request.lease_owner or "").strip()
    expiry = _coerce_datetime(request.lease_expires_at)
    if (
        str(request.status or "").upper() != "RUNNING"
        or not requested_owner
        or not stored_owner
        or requested_owner != stored_owner
        or expiry is None
        or expiry <= current_time
    ):
        raise SnapshotRevisionResolutionError(
            "Snapshot request worker lease is missing, expired, or no longer owned by this worker attempt."
        )


def assert_snapshot_request_lease(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
    lease_owner: str,
) -> SnapshotRequestReservation:
    """Verify and row-lock the active lease in the caller's transaction."""
    request_token = str(UUID(str(request_id)))
    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.id == request_token,
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        raise SnapshotRevisionResolutionError("Snapshot request was not found in the authorized workspace.")
    _assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)
    return _request_reservation(db, request, created=False)


def record_snapshot_request_progress(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
    lease_owner: str,
    progress: Mapping[str, Any],
    actor_user_id: int | None = None,
) -> Mapping[str, Any]:
    """Append bounded, lease-fenced progress without changing canonical truth."""
    request_token = str(UUID(str(request_id)))
    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.id == request_token,
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
        UCSClaimSnapshotRequest.operation_code == "MATERIALIZE",
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        raise SnapshotRevisionResolutionError(
            "Materialization request was not found in the authorized workspace."
        )
    _assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)

    allowed_fields = (
        "status", "phase", "progress_percent", "stage", "stage_index",
        "stage_count", "message", "snapshot_id", "elapsed_seconds",
    )
    payload = {
        key: progress[key]
        for key in allowed_fields
        if key in progress and progress[key] is not None
    }
    memory = progress.get("memory")
    if isinstance(memory, Mapping):
        payload["memory"] = {
            key: float(memory[key])
            for key in ("rss_mib", "peak_rss_mib")
            if isinstance(memory.get(key), (int, float))
        }
    now = datetime.now(timezone.utc)
    payload["updated_at"] = now.isoformat()
    request.updated_at = now
    _append_request_event(
        db,
        request=request,
        event_type="REQUEST_PROGRESS",
        actor_user_id=actor_user_id,
        event_payload=payload,
    )
    db.flush()
    return payload


def renew_snapshot_request_lease(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
    lease_owner: str,
    actor_user_id: int | None = None,
    lease_duration: Any = None,
) -> bool:
    """Renew an unexpired lease and append an auditable heartbeat event.

    The update is conditional on the same worker attempt still owning the
    unexpired lease. An expired or superseded worker cannot resurrect itself.
    This function never commits.
    """
    request_token = str(UUID(str(request_id)))
    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.id == request_token,
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        return False
    now = datetime.now(timezone.utc)
    try:
        _assert_snapshot_request_lease_owner(request, lease_owner=lease_owner, now=now)
    except SnapshotRevisionResolutionError:
        return False
    from datetime import timedelta
    duration = lease_duration if isinstance(lease_duration, timedelta) else timedelta(minutes=15)
    if duration.total_seconds() <= 0:
        raise ValueError("lease_duration must be positive.")
    new_expiry = now + duration
    request.lease_expires_at = new_expiry
    request.updated_at = now
    _append_request_event(
        db,
        request=request,
        event_type="REQUEST_LEASE_RENEWED",
        actor_user_id=actor_user_id,
        event_payload={
            "lease_owner": str(lease_owner),
            "lease_expires_at": new_expiry.isoformat(),
            "attempt_count": int(request.attempt_count or 0),
        },
    )
    db.flush()
    return True



def lock_and_assert_claim_source_hash(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    expected_source_claim_hash: str,
) -> str:
    """Lock the exact canonical claim row and verify the reserved source hash.

    The caller must keep this transaction open through the lifecycle mutation,
    the audited post-transition hash event, and immutable revision append. The
    row lock prevents an authoring edit from racing the lifecycle transition.
    This helper never commits or changes the claim.
    """
    _validate_scope(workspace_id, claim_id, version_number)
    expected = str(expected_source_claim_hash or "").strip().casefold()
    if not _SHA256_RE.fullmatch(expected):
        raise ValueError("expected_source_claim_hash must be a 64-character SHA-256 value.")
    current = _current_claim_hash(
        db,
        workspace_id=int(workspace_id),
        claim_id=int(claim_id),
        version_number=int(version_number),
        lock_for_write=True,
    )
    if current is None or current.casefold() != expected:
        raise SnapshotRevisionSourceChanged(
            "Canonical claim hash changed after lifecycle reservation; no lifecycle transition was applied."
        )
    return current.casefold()


def record_lifecycle_transition(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
    pre_transition_source_claim_hash: str,
    post_transition_source_claim_hash: str,
    action: str,
    actor_user_id: int | None,
    audit_source_event_id: str | None = None,
    reason: str | None = None,
    lease_owner: str | None = None,
) -> str:
    """Append the audited post-transition hash used by a lifecycle revision.

    The claim row must already be updated in this caller-owned transaction. The
    function verifies the queued pre-hash, current persisted post-hash, allowed
    request operation, and idempotent replay payload before appending the event.
    It never commits and never relaxes append_snapshot_revision's hash guard.
    """
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    pre_hash = str(pre_transition_source_claim_hash or "").strip().casefold()
    post_hash = str(post_transition_source_claim_hash or "").strip().casefold()
    if not _SHA256_RE.fullmatch(pre_hash) or not _SHA256_RE.fullmatch(post_hash):
        raise ValueError("Lifecycle transition source hashes must be 64-character SHA-256 values.")
    action_token = str(action or "").strip().lower()
    operation_by_action = {"verify": "LIFECYCLE_VERIFY", "publish": "LIFECYCLE_PUBLISH", "lock": "LIFECYCLE_LOCK"}
    if action_token not in operation_by_action:
        raise ValueError("Unsupported lifecycle transition action.")
    request_token = str(UUID(str(request_id)))
    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.id == request_token,
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        raise SnapshotRevisionResolutionError("Lifecycle snapshot request was not found in the authorized workspace.")
    if request.lease_owner is not None or lease_owner is not None:
        _assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)
    if str(request.operation_code).upper() != operation_by_action[action_token]:
        raise SnapshotRevisionRequestConflict("Lifecycle action does not match the durable request operation code.")
    queued_hash = None
    existing_events = (
        db.query(UCSClaimSnapshotRequestEvent)
        .filter(UCSClaimSnapshotRequestEvent.request_id == request_token)
        .order_by(UCSClaimSnapshotRequestEvent.sequence_number.asc())
        .all()
    )
    for event in existing_events:
        payload = event.event_payload_json
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except Exception:
                payload = {}
        if str(event.event_type).upper() == "REQUEST_QUEUED" and isinstance(payload, Mapping):
            queued_hash = str(payload.get("source_claim_hash") or "").strip().casefold()
        if str(event.event_type).upper() == "LIFECYCLE_TRANSITION_APPLIED":
            if not isinstance(payload, Mapping):
                raise SnapshotRevisionIdentityConflict("Lifecycle transition event payload is malformed.")
            if (
                str(payload.get("pre_transition_source_claim_hash") or "").strip().casefold() != pre_hash
                or str(payload.get("post_transition_source_claim_hash") or "").strip().casefold() != post_hash
                or str(payload.get("action") or "").strip().lower() != action_token
                or str(payload.get("reason") or "") != str(reason or "")[:500]
            ):
                raise SnapshotRevisionRequestConflict("Lifecycle request was already bound to a different transition.")
            current = _current_claim_hash(
                db, workspace_id=int(workspace_id), claim_id=int(request.claim_id),
                version_number=int(request.version_number), lock_for_write=True,
            )
            if current is None or current.casefold() != post_hash:
                raise SnapshotRevisionSourceChanged("Canonical claim hash no longer matches the recorded lifecycle transition.")
            return post_hash
    if queued_hash != pre_hash:
        raise SnapshotRevisionRequestConflict("Lifecycle pre-transition hash does not match the durable request reservation.")
    current = _current_claim_hash(
        db, workspace_id=int(workspace_id), claim_id=int(request.claim_id),
        version_number=int(request.version_number), lock_for_write=True,
    )
    if current is None or current.casefold() != post_hash:
        raise SnapshotRevisionSourceChanged("Persisted canonical claim hash does not match the lifecycle transition result.")
    _append_request_event(
        db,
        request=request,
        event_type="LIFECYCLE_TRANSITION_APPLIED",
        actor_user_id=actor_user_id,
        event_payload={
            "action": action_token,
            "pre_transition_source_claim_hash": pre_hash,
            "post_transition_source_claim_hash": post_hash,
            "audit_source_event_id": str(audit_source_event_id or "")[:255] or None,
            "reason": str(reason or "")[:500],
        },
    )
    db.flush()
    return post_hash


def _latest_snapshot_request_lease_owner(db: Session, request_id: str) -> str | None:
    """Return the owner recorded by the latest durable REQUEST_RUNNING event."""
    event = (
        db.query(UCSClaimSnapshotRequestEvent)
        .filter(
            UCSClaimSnapshotRequestEvent.request_id == str(request_id),
            UCSClaimSnapshotRequestEvent.event_type == "REQUEST_RUNNING",
        )
        .order_by(UCSClaimSnapshotRequestEvent.sequence_number.desc())
        .limit(1)
        .one_or_none()
    )
    if event is None:
        return None
    payload = event.event_payload_json
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            return None
    if not isinstance(payload, Mapping):
        return None
    owner = str(payload.get("lease_owner") or "").strip()
    return owner or None


def _latest_snapshot_revision_identity(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
):
    """Read only fields required to allocate and supersede a revision.

    Do not hydrate the previous revision ORM entity here: it contains the full
    JSONB bundle and consumer projections. The current materialization already
    holds the next bundle in memory, so loading the previous snapshot just to
    retrieve its identity needlessly raises peak RSS at the append boundary.
    """
    return (
        db.query(
            UCSClaimSnapshotRevision.revision_number,
            UCSClaimSnapshotRevision.snapshot_revision_id,
            UCSClaimSnapshotRevision.composite_snapshot_id,
        )
        .filter(
            UCSClaimSnapshotRevision.workspace_id == int(workspace_id),
            UCSClaimSnapshotRevision.claim_id == int(claim_id),
            UCSClaimSnapshotRevision.version_number == int(version_number),
        )
        .order_by(UCSClaimSnapshotRevision.revision_number.desc())
        .limit(1)
        .first()
    )


def append_snapshot_revision(
    db: Session,
    *,
    workspace_id: int,
    request_id: str,
    source_claim_hash: str,
    bundle_json: Mapping[str, Any],
    trust_projection_json: Mapping[str, Any] | None = None,
    public_claim_directory_projection_json: Mapping[str, Any] | None = None,
    data_governance_context_json: Mapping[str, Any] | None = None,
    evidence_snapshot_id: str | None = None,
    performance_snapshot_id: str | None = None,
    verification_snapshot_id: str | None = None,
    generated_at: datetime | str | None = None,
    actor_user_id: int | None = None,
    lease_owner: str | None = None,
    include_bundle_json: bool = True,
) -> SnapshotResolution:
    """Append exactly one immutable revision for a RUNNING durable request.

    The function never commits. Revision insertion, request completion and event
    history remain in the caller's existing transaction. On PostgreSQL, a scoped
    transaction advisory lock serializes revision-number allocation. The current
    canonical claim hash is re-read before insert and must equal the hash captured
    by the materialization caller.
    """
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    request_token = str(UUID(str(request_id)))
    if not isinstance(bundle_json, Mapping):
        raise TypeError("bundle_json must be a JSON object mapping.")
    if actor_user_id is not None and (isinstance(actor_user_id, bool) or int(actor_user_id) <= 0):
        raise ValueError("actor_user_id must be positive when supplied.")

    query = db.query(UCSClaimSnapshotRequest).filter(
        UCSClaimSnapshotRequest.id == request_token,
        UCSClaimSnapshotRequest.workspace_id == int(workspace_id),
    )
    lock = getattr(query, "with_for_update", None)
    request = (lock() if callable(lock) else query).one_or_none()
    if request is None:
        raise SnapshotRevisionResolutionError("Snapshot request was not found in the authorized workspace.")

    captured_source_hash = _captured_request_source_hash(db, request_token)
    supplied_source_hash = str(source_claim_hash or "").strip()
    if captured_source_hash is None:
        raise SnapshotRevisionResolutionError("Durable request does not contain a valid captured source claim hash.")
    if not _SHA256_RE.fullmatch(supplied_source_hash):
        raise ValueError("source_claim_hash must be a 64-character SHA-256 value.")
    if supplied_source_hash.casefold() != captured_source_hash.casefold():
        raise SnapshotRevisionRequestConflict("Materialization source hash differs from the durable request reservation.")
    source_hash = captured_source_hash.casefold()

    # A completed idempotent replay returns the exact prior revision and never
    # recalculates revision allocation or emits a second completion event.
    existing_query = (
        db.query(UCSClaimSnapshotRevision)
        .filter(UCSClaimSnapshotRevision.request_id == request_token)
        .limit(2)
    )
    if not include_bundle_json:
        existing_query = existing_query.options(defer(UCSClaimSnapshotRevision.bundle_json))
    existing = existing_query.all()
    if existing:
        if len(existing) != 1 or str(request.status).upper() != "COMPLETED":
            raise SnapshotRevisionIdentityConflict("Durable request/revision completion state is inconsistent.")
        if str(request.snapshot_revision_id or "") != str(existing[0].snapshot_revision_id):
            raise SnapshotRevisionIdentityConflict("Completed request points to a different snapshot revision.")
        if lease_owner is not None:
            completed_by_owner = _latest_snapshot_request_lease_owner(db, request_token)
            if completed_by_owner != str(lease_owner).strip():
                raise SnapshotRevisionResolutionError(
                    "Completed snapshot request belongs to a different worker attempt; stale replay is fenced."
                )
        current_hash = _current_claim_hash(
            db,
            workspace_id=int(request.workspace_id),
            claim_id=int(request.claim_id),
            version_number=int(request.version_number),
        )
        if not include_bundle_json:
            db.expire(existing[0], ["bundle_json"])
        return _revision_resolution(
            existing[0], current_claim_hash=current_hash,
            include_bundle_json=include_bundle_json,
        )

    if request.lease_owner is not None or lease_owner is not None:
        _assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)
    elif str(request.status).upper() != "RUNNING":
        raise SnapshotRevisionResolutionError("A snapshot request must be RUNNING before a revision can be appended.")

    current_hash = _current_claim_hash(
        db,
        workspace_id=int(request.workspace_id),
        claim_id=int(request.claim_id),
        version_number=int(request.version_number),
    )
    if current_hash is None or current_hash.casefold() != source_hash.casefold():
        raise SnapshotRevisionSourceChanged(
            "Canonical claim hash changed or became unavailable during materialization; no revision was appended."
        )

    dialect = _dialect_name(db)
    if dialect == "postgresql":
        scope_key = f"{int(request.workspace_id)}:{int(request.claim_id)}:{int(request.version_number)}"
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('ttl.ucs.claim.snapshot.revision'), hashtext(:scope_key))"),
            {"scope_key": scope_key},
        )
    elif dialect != "sqlite":
        raise SnapshotRevisionResolutionError(
            f"Snapshot revision allocation is unsupported for SQL dialect {dialect or 'unknown'}."
        )

    # Re-read and share-lock the canonical claim after acquiring the allocator
    # lock. The row remains stable until the caller commits the revision.
    current_hash = _current_claim_hash(
        db,
        workspace_id=int(request.workspace_id),
        claim_id=int(request.claim_id),
        version_number=int(request.version_number),
        lock_for_write=True,
    )
    if current_hash is None or current_hash.casefold() != source_hash.casefold():
        raise SnapshotRevisionSourceChanged(
            "Canonical claim hash changed before revision allocation; no revision was appended."
        )

    latest = _latest_snapshot_revision_identity(
        db,
        workspace_id=int(request.workspace_id),
        claim_id=int(request.claim_id),
        version_number=int(request.version_number),
    )
    revision_number = int(latest.revision_number) + 1 if latest is not None else 1
    revision_id = derive_snapshot_revision_id(request_token)
    composite_id = f"ucs-v2r:{int(request.claim_id)}:{int(request.version_number)}:{revision_id}"
    previous_revision_id = str(latest.snapshot_revision_id) if latest is not None else None
    previous_composite_id = str(latest.composite_snapshot_id) if latest is not None else None

    if latest is None:
        legacy = (
            db.query(UCSClaimSnapshot.composite_snapshot_id)
            .filter(
                UCSClaimSnapshot.workspace_id == int(request.workspace_id),
                UCSClaimSnapshot.claim_id == int(request.claim_id),
                UCSClaimSnapshot.version_number == int(request.version_number),
            )
            .first()
        )
        previous_composite_id = str(legacy[0]) if legacy is not None and legacy[0] else None

    # Materialized JSON values are copied as shallow mappings; the caller owns
    # canonical serialization and the existing performance boundary.
    revision = UCSClaimSnapshotRevision(
        snapshot_revision_id=revision_id,
        workspace_id=int(request.workspace_id),
        claim_id=int(request.claim_id),
        version_number=int(request.version_number),
        revision_number=revision_number,
        request_id=str(request.id),
        operation_id=str(request.operation_id),
        composite_snapshot_id=composite_id,
        source_claim_hash=source_hash,
        supersedes_snapshot_revision_id=previous_revision_id,
        supersedes_composite_snapshot_id=previous_composite_id,
        evidence_snapshot_id=(str(evidence_snapshot_id) if evidence_snapshot_id else None),
        performance_snapshot_id=(str(performance_snapshot_id) if performance_snapshot_id else None),
        verification_snapshot_id=(str(verification_snapshot_id) if verification_snapshot_id else None),
        generated_at=_coerce_datetime(generated_at),
        bundle_json=dict(bundle_json),
        trust_projection_json=(dict(trust_projection_json) if trust_projection_json is not None else None),
        public_claim_directory_projection_json=(dict(public_claim_directory_projection_json) if public_claim_directory_projection_json is not None else None),
        data_governance_context_json=(dict(data_governance_context_json) if data_governance_context_json is not None else None),
    )
    from app.services.claim_operations_v2.memory_telemetry import process_memory_snapshot

    print(
        "[UCS DEBUG][PERSISTENCE][MEMORY_BOUNDARY]",
        {"stage": "BEFORE_IMMUTABLE_REVISION_FLUSH", "workspace_id": workspace_id,
         "claim_id": request.claim_id, "version_number": request.version_number,
         "memory": process_memory_snapshot()},
        flush=True,
    )
    if dialect == "postgresql":
        _insert_snapshot_revision_postgresql(db, revision)
    else:
        # Keep the existing SQLAlchemy/SQLite path for test and compatibility
        # dialects. Production PostgreSQL uses per-value Jsonb adapters above.
        db.add(revision)
        db.flush()
        if not include_bundle_json:
            db.expire(revision, ["bundle_json"])
    print(
        "[UCS DEBUG][PERSISTENCE][MEMORY_BOUNDARY]",
        {"stage": "AFTER_IMMUTABLE_REVISION_FLUSH", "workspace_id": workspace_id,
         "claim_id": request.claim_id, "version_number": request.version_number,
         "memory": process_memory_snapshot()},
        flush=True,
    )

    # Every ordinary claim revision receives its v2 TI history sidecar in this
    # same transaction. This is a write-model invariant, not an operator flag.
    # TRUST_INTELLIGENCE claims are deliberately excluded from this history feed.
    claim_type = (
        db.query(UCSClaim.claim_type)
        .filter(
            UCSClaim.workspace_id == int(workspace_id),
            UCSClaim.id == int(request.claim_id),
            UCSClaim.version_number == int(request.version_number),
        )
        .scalar()
    )
    if claim_type is None:
        raise SnapshotRevisionSourceChanged(
            "Canonical claim disappeared before TI history projection; revision transaction must roll back."
        )
    if str(claim_type).strip().upper() == "TRUST_INTELLIGENCE":
        # Materialized TI Overview and Subdomain readers receive a dedicated
        # compressed read model in the same immutable-revision transaction.
        # This avoids repeatedly extracting graph/subdomain JSON from the large
        # canonical bundle while preserving the canonical snapshot as source.
        ti_state_values = build_ti_materialized_state_projection_values(
            workspace_id=int(workspace_id),
            claim_id=int(request.claim_id),
            version_number=int(request.version_number),
            composite_snapshot_id=composite_id,
            snapshot_revision_id=revision_id,
            source_kind="IMMUTABLE_REVISION",
            source_claim_hash=source_hash,
            bundle_json=bundle_json,
            trust_projection_json=trust_projection_json,
            generated_at=_coerce_datetime(generated_at),
        )
        db.add(UCSClaimTIMaterializedStateProjection(**ti_state_values))
        db.flush()
    else:
        ti_values = build_ti_history_projection_values(
            workspace_id=int(workspace_id), claim_id=int(request.claim_id),
            version_number=int(request.version_number), composite_snapshot_id=composite_id,
            snapshot_revision_id=revision_id, source_kind="IMMUTABLE_REVISION",
            source_claim_hash=source_hash, bundle_json=bundle_json,
            trust_projection_json=trust_projection_json, generated_at=_coerce_datetime(generated_at),
        )
        db.add(UCSClaimTIHistoryProjection(**ti_values))
        print(
            "[UCS DEBUG][PERSISTENCE][MEMORY_BOUNDARY]",
            {"stage": "BEFORE_TI_HISTORY_PROJECTION_FLUSH", "workspace_id": workspace_id,
             "claim_id": request.claim_id, "version_number": request.version_number,
             "memory": process_memory_snapshot()},
            flush=True,
        )
        db.flush()

    print(
        "[UCS DEBUG][PERSISTENCE][MEMORY_BOUNDARY]",
        {"stage": "AFTER_TI_HISTORY_PROJECTION_FLUSH", "workspace_id": workspace_id,
         "claim_id": request.claim_id, "version_number": request.version_number,
         "memory": process_memory_snapshot()},
        flush=True,
    )
    now = datetime.now(timezone.utc)
    request.status = "COMPLETED"
    request.snapshot_revision_id = revision_id
    request.completed_at = now
    request.updated_at = now
    request.lease_owner = None
    request.lease_expires_at = None
    request.failure_code = None
    _append_request_event(
        db,
        request=request,
        event_type="REVISION_APPENDED",
        actor_user_id=(int(actor_user_id) if actor_user_id is not None else request.requested_by_user_id),
        event_payload={
            "snapshot_revision_id": revision_id,
            "composite_snapshot_id": composite_id,
            "revision_number": revision_number,
            "source_claim_hash": source_hash,
        },
    )
    db.flush()
    return _revision_resolution(
        revision, current_claim_hash=current_hash,
        include_bundle_json=include_bundle_json,
    )

def _json_mapping(value: Any, field_name: str) -> Mapping[str, Any]:
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, Mapping):
        raise SnapshotRevisionResolutionError(
            f"Resolved snapshot {field_name} is not a JSON object."
        )
    return dict(value)


def _optional_json_mapping(value: Any, field_name: str) -> Mapping[str, Any] | None:
    if value is None:
        return None
    return _json_mapping(value, field_name)


def _revision_resolution(
    row: UCSClaimSnapshotRevision,
    *,
    current_claim_hash: str | None,
    include_bundle_json: bool = True,
) -> SnapshotResolution:
    source_hash = str(row.source_claim_hash or "").strip()
    if not _SHA256_RE.fullmatch(source_hash):
        provenance_status = "REVISION_SOURCE_HASH_INVALID"
        is_current = False
    elif current_claim_hash and source_hash.casefold() == current_claim_hash.casefold():
        provenance_status = "CURRENT_HASH_MATCH"
        is_current = True
    else:
        provenance_status = "HISTORICAL_HASH_MISMATCH"
        is_current = False

    return SnapshotResolution(
        workspace_id=int(row.workspace_id),
        claim_id=int(row.claim_id),
        version_number=int(row.version_number),
        source_relation="ucs_claim_snapshot_revisions",
        snapshot_revision_id=str(row.snapshot_revision_id),
        materialization_revision=int(row.revision_number),
        composite_snapshot_id=str(row.composite_snapshot_id),
        source_claim_hash=source_hash or None,
        provenance_status=provenance_status,
        is_current=is_current,
        generated_at=row.generated_at,
        recorded_at=row.recorded_at,
        bundle_json=(
            _json_mapping(row.bundle_json, "bundle_json")
            if include_bundle_json else {}
        ),
        trust_projection_json=_optional_json_mapping(row.trust_projection_json, "trust_projection_json"),
        public_claim_directory_projection_json=_optional_json_mapping(
            row.public_claim_directory_projection_json,
            "public_claim_directory_projection_json",
        ),
        data_governance_context_json=_optional_json_mapping(
            row.data_governance_context_json,
            "data_governance_context_json",
        ),
    )


def _legacy_exact_resolution(
    row: UCSClaimSnapshot,
) -> SnapshotResolution:
    return SnapshotResolution(
        workspace_id=int(row.workspace_id),
        claim_id=int(row.claim_id),
        version_number=int(row.version_number),
        source_relation="ucs_claim_snapshots",
        snapshot_revision_id=None,
        materialization_revision=0,
        composite_snapshot_id=str(row.composite_snapshot_id),
        source_claim_hash=None,
        provenance_status="LEGACY_HASH_UNVERIFIED",
        is_current=False,
        generated_at=row.generated_at,
        recorded_at=None,
        bundle_json=_json_mapping(row.bundle_json, "legacy bundle_json"),
        trust_projection_json=_optional_json_mapping(row.trust_projection_json, "legacy trust_projection_json"),
        public_claim_directory_projection_json=_optional_json_mapping(
            row.public_claim_directory_projection_json,
            "legacy public_claim_directory_projection_json",
        ),
        data_governance_context_json=_optional_json_mapping(
            row.data_governance_context_json,
            "legacy data_governance_context_json",
        ),
    )


def _current_claim_hash(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    lock_for_write: bool = False,
) -> str | None:
    query = db.query(UCSClaim.claim_hash).filter(
        UCSClaim.workspace_id == workspace_id,
        UCSClaim.id == claim_id,
        UCSClaim.version_number == version_number,
    )
    if lock_for_write:
        # Hold the canonical claim stable through the revision transaction so a
        # concurrent authoring edit cannot race the source-hash freshness check.
        query = query.with_for_update(read=True)
    row = query.first()
    if row is None:
        return None
    value = str(row[0] or "").strip()
    return value if _SHA256_RE.fullmatch(value) else None


def resolve_current_snapshot(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> SnapshotResolution | None:
    """Return the latest revision only when its source claim hash is current.

    Legacy rows are deliberately excluded from current-state resolution because
    their historic source-claim-hash provenance cannot be proven. Callers that
    need a legacy record must request it explicitly by exact composite ID.
    """
    _validate_scope(workspace_id, claim_id, version_number)
    current_hash = _current_claim_hash(
        db,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    if current_hash is None:
        return None

    # Resolve the newest revision for the claim/version first, without filtering
    # by source_claim_hash. Filtering first would silently fall back to an older
    # hash-matching revision when a newer revision has become stale or invalid.
    # Currentness is a property of the latest append-only revision, not of any
    # historical row that happens to match the current claim definition.
    rows = (
        db.query(UCSClaimSnapshotRevision)
        .filter(
            UCSClaimSnapshotRevision.workspace_id == workspace_id,
            UCSClaimSnapshotRevision.claim_id == claim_id,
            UCSClaimSnapshotRevision.version_number == version_number,
        )
        .order_by(UCSClaimSnapshotRevision.revision_number.desc())
        .limit(1)
        .all()
    )
    if not rows:
        return None
    result = _revision_resolution(rows[0], current_claim_hash=current_hash)
    if not result.is_current:
        # Defensive case-insensitive comparison above must never be bypassed by
        # a database collation or malformed persisted hash.
        return None
    return result


def resolve_exact_snapshot(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    composite_snapshot_id: str | None = None,
    snapshot_revision_id: str | None = None,
) -> SnapshotResolution | None:
    """Resolve an exact historical identity without redirecting to latest.

    A revision UUID can identify only the new immutable store. An exact
    composite ID can identify a new revision or a legacy baseline. If that
    composite ID unexpectedly exists in both relations, resolution fails closed.
    """
    _validate_scope(workspace_id, claim_id, version_number)
    composite_id = str(composite_snapshot_id or "").strip()
    revision_id = str(snapshot_revision_id or "").strip()
    if bool(composite_id) == bool(revision_id):
        raise ValueError("Supply exactly one of composite_snapshot_id or snapshot_revision_id.")

    current_hash = _current_claim_hash(
        db,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )

    if revision_id:
        rows = (
            db.query(UCSClaimSnapshotRevision)
            .filter(
                UCSClaimSnapshotRevision.snapshot_revision_id == revision_id,
                UCSClaimSnapshotRevision.workspace_id == workspace_id,
                UCSClaimSnapshotRevision.claim_id == claim_id,
                UCSClaimSnapshotRevision.version_number == version_number,
            )
            .limit(2)
            .all()
        )
        if len(rows) > 1:
            raise SnapshotRevisionIdentityConflict("Snapshot revision UUID is not unique in the requested scope.")
        return _revision_resolution(rows[0], current_claim_hash=current_hash) if rows else None

    revision_rows = (
        db.query(UCSClaimSnapshotRevision)
        .filter(
            UCSClaimSnapshotRevision.workspace_id == workspace_id,
            UCSClaimSnapshotRevision.claim_id == claim_id,
            UCSClaimSnapshotRevision.version_number == version_number,
            UCSClaimSnapshotRevision.composite_snapshot_id == composite_id,
        )
        .limit(2)
        .all()
    )
    legacy_rows = (
        db.query(UCSClaimSnapshot)
        .filter(
            UCSClaimSnapshot.workspace_id == workspace_id,
            UCSClaimSnapshot.claim_id == claim_id,
            UCSClaimSnapshot.version_number == version_number,
            UCSClaimSnapshot.composite_snapshot_id == composite_id,
        )
        .limit(2)
        .all()
    )
    if len(revision_rows) > 1 or len(legacy_rows) > 1 or (revision_rows and legacy_rows):
        raise SnapshotRevisionIdentityConflict(
            "Exact composite snapshot identity resolved ambiguously; no latest-row fallback was attempted."
        )
    if revision_rows:
        return _revision_resolution(revision_rows[0], current_claim_hash=current_hash)
    if legacy_rows:
        return _legacy_exact_resolution(legacy_rows[0])
    return None


def _validate_scope(workspace_id: int, claim_id: int, version_number: int) -> None:
    for name, value in (
        ("workspace_id", workspace_id),
        ("claim_id", claim_id),
        ("version_number", version_number),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{name} must be a positive integer.")


__all__ = [
    "SnapshotResolution",
    "SnapshotRevisionResolutionError",
    "SnapshotRevisionIdentityConflict",
    "SnapshotRevisionRequestConflict",
    "SnapshotRevisionSourceChanged",
    "SnapshotRequestReservation",
    "canonical_request_sha256",
    "hash_idempotency_key",
    "derive_snapshot_revision_id",
    "reserve_snapshot_request",
    "load_snapshot_request",
    "transition_snapshot_request",
    "append_snapshot_revision",
    "record_lifecycle_transition",
    "resolve_current_snapshot",
    "resolve_exact_snapshot",
]
