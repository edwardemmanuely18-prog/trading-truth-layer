"""Inbound API-client request metering for explicitly billable V2 operations.

This module is deliberately not wired into a mounted router by this package.
It records one immutable usage event for each first accepted logical request,
with a client-scoped idempotency identity. The caller owns the transaction and
must commit the acceptance ledger/reservation/event set before invoking the
protected operation. Later completion/failure transitions use a new transaction.

The quota catalogue and validated resource mapping must exist before acceptance
can succeed. Missing catalogue state fails closed before a request-ledger row is
inserted. This code does not seed or activate any commercial entitlement.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.services.api_clients_v2.operation_registry import get_external_api_operation
from app.services.entitlements_v2.contracts import (
    EntitlementIntegrityError,
    EntitlementNotGranted,
    QuotaExceeded,
    UsageReservationError,
    canonical_json_bytes,
)
from app.services.entitlements_v2.resource_mappings import (
    API_REQUEST_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    reserve_quota,
)

API_REQUEST_QUOTA_KEY = "quota.api_requests.monthly"
API_REQUEST_RESOURCE_TYPE, API_REQUEST_RESOURCE_KEY = (
    API_REQUEST_ENTITLEMENT_RESOURCE_MAPPINGS[API_REQUEST_QUOTA_KEY]
)
REQUEST_IDENTITY_KIND = "client_idempotency_key"
_REQUEST_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class APIRequestMeteringError(RuntimeError):
    """Fail-closed request metering error with a safe HTTP mapping."""

    def __init__(self, code: str, http_status: int = 503) -> None:
        self.code = str(code)
        self.http_status = int(http_status)
        super().__init__(self.code)


@dataclass(frozen=True, slots=True)
class APIRequestAcceptance:
    api_request_id: str
    workspace_id: int
    api_client_id: str
    operation_key: str
    request_status: str
    metering_status: str
    usage_reservation_id: str | None
    usage_event_id: str | None
    accepted_at: datetime | None
    result_reference: str | None
    response_status_code: int | None
    idempotent_replay: bool = False
    conflicting_replay: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "api_request_id": self.api_request_id,
            "workspace_id": self.workspace_id,
            "api_client_id": self.api_client_id,
            "operation_key": self.operation_key,
            "request_status": self.request_status,
            "metering_status": self.metering_status,
            "usage_reservation_id": self.usage_reservation_id,
            "usage_event_id": self.usage_event_id,
            "accepted_at": self.accepted_at.isoformat() if self.accepted_at else None,
            "result_reference": self.result_reference,
            "response_status_code": self.response_status_code,
            "idempotent_replay": self.idempotent_replay,
            "conflicting_replay": self.conflicting_replay,
        }


_LOCK_REQUEST_IDENTITY_SQL = text(
    "/* b2_07_api_request:lock_identity */ "
    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
)

_EXISTING_REQUEST_SQL = text(
    "/* b2_07_api_request:existing */ "
    "SELECT api_request_id::text AS api_request_id, workspace_id, api_client_id::text AS api_client_id, "
    "request_body_sha256, operation_key, route_key, http_method, request_status, metering_status, "
    "usage_reservation_id::text AS usage_reservation_id, usage_event_id::text AS usage_event_id, "
    "accepted_at, result_reference, response_status_code "
    "FROM public.ttl_api_client_request_ledger_v2 "
    "WHERE workspace_id = :workspace_id AND api_client_id = CAST(:api_client_id AS uuid) "
    "AND request_identity_kind = :request_identity_kind AND request_identity = :request_identity "
    "FOR UPDATE"
)

_INSERT_REQUEST_SQL = text(
    "/* b2_07_api_request:insert */ "
    "INSERT INTO public.ttl_api_client_request_ledger_v2 ("
    "api_request_id, workspace_id, api_client_id, request_identity_kind, request_identity, "
    "request_body_sha256, operation_key, route_key, http_method, request_status, metering_status, "
    "usage_reservation_id, request_metadata, created_at, updated_at) "
    "VALUES (CAST(:api_request_id AS uuid), :workspace_id, CAST(:api_client_id AS uuid), "
    ":request_identity_kind, :request_identity, :request_body_sha256, :operation_key, :route_key, "
    ":http_method, 'reserved', 'reserved', CAST(:usage_reservation_id AS uuid), "
    "CAST(:request_metadata AS jsonb), :now, :now) "
    "RETURNING api_request_id::text AS api_request_id"
)

_ACCEPT_REQUEST_SQL = text(
    "/* b2_07_api_request:accept */ "
    "UPDATE public.ttl_api_client_request_ledger_v2 "
    "SET request_status = 'accepted', metering_status = 'committed', "
    "usage_event_id = CAST(:usage_event_id AS uuid), accepted_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND api_request_id = CAST(:api_request_id AS uuid) "
    "AND request_status = 'reserved' AND metering_status = 'reserved' "
    "RETURNING api_request_id::text AS api_request_id"
)

_LOAD_REQUEST_FOR_UPDATE_SQL = text(
    "/* b2_07_api_request:load_for_update */ "
    "SELECT api_request_id::text AS api_request_id, workspace_id, api_client_id::text AS api_client_id, "
    "operation_key, request_status, metering_status, usage_reservation_id::text AS usage_reservation_id, "
    "usage_event_id::text AS usage_event_id, accepted_at, completed_at, response_status_code, result_reference "
    "FROM public.ttl_api_client_request_ledger_v2 "
    "WHERE workspace_id = :workspace_id AND api_request_id = CAST(:api_request_id AS uuid) "
    "AND api_client_id = CAST(:api_client_id AS uuid) FOR UPDATE"
)

_MARK_PROCESSING_SQL = text(
    "/* b2_07_api_request:processing */ "
    "UPDATE public.ttl_api_client_request_ledger_v2 "
    "SET request_status = 'processing', updated_at = :now "
    "WHERE workspace_id = :workspace_id AND api_request_id = CAST(:api_request_id AS uuid) "
    "AND api_client_id = CAST(:api_client_id AS uuid) AND request_status = 'accepted' "
    "RETURNING api_request_id::text AS api_request_id"
)

_FINALIZE_REQUEST_SQL = text(
    "/* b2_07_api_request:finalize */ "
    "UPDATE public.ttl_api_client_request_ledger_v2 "
    "SET request_status = :request_status, completed_at = :now, response_status_code = :response_status_code, "
    "result_reference = :result_reference, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND api_request_id = CAST(:api_request_id AS uuid) "
    "AND api_client_id = CAST(:api_client_id AS uuid) AND request_status IN ('accepted','processing') "
    "RETURNING api_request_id::text AS api_request_id"
)

_INSERT_REQUEST_EVENT_SQL = text(
    "/* b2_07_api_request:event */ "
    "INSERT INTO public.ttl_api_client_request_events_v2 ("
    "workspace_id, api_request_id, event_type, event_identity, actor_type, actor_reference, event_metadata, occurred_at) "
    "VALUES (:workspace_id, CAST(:api_request_id AS uuid), :event_type, :event_identity, 'client', "
    ":actor_reference, CAST(:event_metadata AS jsonb), :occurred_at) "
    "ON CONFLICT (workspace_id, api_request_id, event_identity) DO NOTHING"
)


def canonical_request_body_sha256(request_body: Mapping[str, Any]) -> str:
    """Hash canonical JSON; raw body fields are never stored in the ledger."""
    if not isinstance(request_body, Mapping):
        raise ValueError("request_body must be a mapping")
    return hashlib.sha256(canonical_json_bytes(request_body)).hexdigest()


def _normalize_identity(
    *, workspace_id: int, api_client_id: UUID | str, idempotency_key: str,
    request_body_sha256: str,
) -> tuple[int, str, str, str]:
    if isinstance(workspace_id, bool) or int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive")
    normalized_workspace_id = int(workspace_id)
    normalized_client_id = str(UUID(str(api_client_id)))
    normalized_key = str(idempotency_key or "").strip()
    if not _REQUEST_KEY_RE.fullmatch(normalized_key):
        raise ValueError("idempotency_key must be 8-128 canonical characters")
    normalized_hash = str(request_body_sha256 or "").strip().lower()
    if not _SHA256_RE.fullmatch(normalized_hash):
        raise ValueError("request_body_sha256 must be a SHA-256 hex digest")
    return normalized_workspace_id, normalized_client_id, normalized_key, normalized_hash


def _require_api_client_context(db: Session, *, workspace_id: int, api_client_id: str) -> None:
    """Require exact API_CLIENT-only transaction context; never accept human impersonation."""
    context = context_values(db)
    if (
        str(context.get("workspace_id") or "") != str(int(workspace_id))
        or str(context.get("api_client_id") or "") != str(api_client_id)
        or bool(str(context.get("user_id") or ""))
    ):
        raise APIRequestMeteringError("api_client_request_rls_context_mismatch", 403)


def _append_event(
    db: Session,
    *,
    workspace_id: int,
    api_request_id: str,
    api_client_id: str,
    event_type: str,
    event_identity: str,
    metadata: Mapping[str, Any] | None = None,
    occurred_at: datetime,
) -> None:
    if len(event_identity) > 200 or not event_identity.strip():
        raise ValueError("request event identity must be bounded and non-empty")
    db.execute(
        _INSERT_REQUEST_EVENT_SQL,
        {
            "workspace_id": int(workspace_id),
            "api_request_id": str(UUID(api_request_id)),
            "event_type": event_type,
            "event_identity": event_identity,
            "actor_reference": str(UUID(api_client_id)),
            "event_metadata": json.dumps(dict(metadata or {}), sort_keys=True, separators=(",", ":")),
            "occurred_at": occurred_at,
        },
    )


def _from_row(row: Mapping[str, Any], *, replay: bool = False, conflict: bool = False) -> APIRequestAcceptance:
    return APIRequestAcceptance(
        api_request_id=str(row["api_request_id"]),
        workspace_id=int(row["workspace_id"]),
        api_client_id=str(row["api_client_id"]),
        operation_key=str(row["operation_key"]),
        request_status=str(row["request_status"]),
        metering_status=str(row["metering_status"]),
        usage_reservation_id=str(row["usage_reservation_id"]) if row.get("usage_reservation_id") else None,
        usage_event_id=str(row["usage_event_id"]) if row.get("usage_event_id") else None,
        accepted_at=row.get("accepted_at"),
        result_reference=row.get("result_reference"),
        response_status_code=int(row["response_status_code"]) if row.get("response_status_code") is not None else None,
        idempotent_replay=replay,
        conflicting_replay=conflict,
    )


def accept_api_client_request(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID | str,
    operation_key: str,
    route_key: str,
    http_method: str,
    idempotency_key: str,
    request_body: Mapping[str, Any],
    effective_at: datetime | None = None,
) -> APIRequestAcceptance:
    """Reserve and commit one inbound unit for a first accepted logical request.

    The caller MUST commit the returned new acceptance before executing the
    external/business operation. Replays and conflicts never reserve or commit
    another usage unit. This function never commits or rolls back the Session.
    """
    operation = get_external_api_operation(operation_key)
    if operation.billable_api_request is not True:
        raise APIRequestMeteringError("api_operation_not_billable", 422)
    if str(http_method or "").upper() != operation.http_method or str(route_key or "") != operation.route_path:
        raise APIRequestMeteringError("api_operation_route_contract_mismatch", 404)

    workspace, client_id, request_key, body_hash = _normalize_identity(
        workspace_id=workspace_id,
        api_client_id=api_client_id,
        idempotency_key=idempotency_key,
        request_body_sha256=canonical_request_body_sha256(request_body),
    )
    _require_api_client_context(db, workspace_id=workspace, api_client_id=client_id)
    now = effective_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("effective_at must be timezone-aware")
    now = now.astimezone(timezone.utc)

    # Serialize the complete request-identity decision, including concurrent
    # first requests. The lock is transaction-scoped; the caller commits this
    # transaction before any provider/business execution.
    lock_key = f"ttl-api-client-request-v2:{workspace}:{client_id}:{REQUEST_IDENTITY_KIND}:{request_key}"
    db.execute(_LOCK_REQUEST_IDENTITY_SQL, {"lock_key": lock_key})
    existing = db.execute(
        _EXISTING_REQUEST_SQL,
        {
            "workspace_id": workspace,
            "api_client_id": client_id,
            "request_identity_kind": REQUEST_IDENTITY_KIND,
            "request_identity": request_key,
        },
    ).mappings().first()
    if existing:
        same_request = (
            str(existing["request_body_sha256"]) == body_hash
            and str(existing["operation_key"]) == operation.operation_key
            and str(existing["route_key"]) == operation.route_path
            and str(existing["http_method"]) == operation.http_method
        )
        event_id = f"{'replayed' if same_request else 'conflicting_replay'}:{uuid4()}"
        _append_event(
            db,
            workspace_id=workspace,
            api_request_id=str(existing["api_request_id"]),
            api_client_id=client_id,
            event_type="replayed" if same_request else "conflicting_replay",
            event_identity=event_id,
            metadata={
                "operation_key": operation.operation_key,
                "request_body_sha256": body_hash,
                "stored_request_body_sha256": str(existing["request_body_sha256"]),
                "idempotency_match": bool(same_request),
            },
            occurred_at=now,
        )
        return _from_row(existing, replay=same_request, conflict=not same_request)

    # The code-side mapping is only an expected target. This exact check fails
    # closed until a separately approved catalogue mapping exists in the DB.
    try:
        require_validated_resource_mapping(
            db,
            entitlement_key=API_REQUEST_QUOTA_KEY,
            resource_type=API_REQUEST_RESOURCE_TYPE,
            resource_key=API_REQUEST_RESOURCE_KEY,
        )
    except Exception as exc:
        raise APIRequestMeteringError("api_request_quota_mapping_not_ready", 503) from exc

    api_request_id = str(uuid4())
    reservation_key = f"api-request:{client_id}:{request_key}"
    if len(reservation_key) > 200:
        raise ValueError("derived quota reservation identity exceeds database bound")
    try:
        reservation = reserve_quota(
            db,
            workspace_id=workspace,
            quota_key=API_REQUEST_QUOTA_KEY,
            requested_quantity=1,
            idempotency_key=reservation_key,
            operation_key=operation.operation_key,
            operation_reference=api_request_id,
            actor_user_id=None,
            ttl_seconds=900,
            effective_at=now,
        )
    except Exception as exc:
        # No request-ledger row has been inserted yet. A missing definition,
        # effective workspace grant, subscription period or limit fails closed.
        raise APIRequestMeteringError("api_request_quota_not_ready_or_unavailable", 503) from exc

    if reservation.get("idempotent_replay") is True:
        # A reservation without its corresponding ledger row indicates an
        # orphaned/partial history. Never silently attach or charge it again.
        raise APIRequestMeteringError("api_request_orphaned_usage_reservation", 503)
    if reservation.get("reservation_status") != "reserved":
        raise APIRequestMeteringError("api_request_usage_reservation_not_open", 503)
    reservation_expiry = reservation.get("expires_at")
    if not isinstance(reservation_expiry, datetime) or reservation_expiry.tzinfo is None or reservation_expiry <= now:
        raise APIRequestMeteringError("api_request_usage_reservation_expired_or_invalid", 503)
    reservation_id = str(reservation.get("usage_reservation_id") or "")
    if not reservation_id:
        raise APIRequestMeteringError("api_request_usage_reservation_id_missing", 503)

    metadata = {
        "metering_contract_version": "b2-07-api-requests-v1",
        "operation_key": operation.operation_key,
        "api_client_id": client_id,
        "route_key": operation.route_path,
    }
    inserted = db.execute(
        _INSERT_REQUEST_SQL,
        {
            "api_request_id": api_request_id,
            "workspace_id": workspace,
            "api_client_id": client_id,
            "request_identity_kind": REQUEST_IDENTITY_KIND,
            "request_identity": request_key,
            "request_body_sha256": body_hash,
            "operation_key": operation.operation_key,
            "route_key": operation.route_path,
            "http_method": operation.http_method,
            "usage_reservation_id": reservation_id,
            "request_metadata": json.dumps(metadata, sort_keys=True, separators=(",", ":")),
            "now": now,
        },
    ).mappings().one()
    if str(inserted["api_request_id"]) != api_request_id:
        raise APIRequestMeteringError("api_request_ledger_insert_identity_mismatch", 503)

    _append_event(
        db,
        workspace_id=workspace,
        api_request_id=api_request_id,
        api_client_id=client_id,
        event_type="reserved",
        event_identity=f"{api_request_id}:reserved",
        metadata={"quota_key": API_REQUEST_QUOTA_KEY, "quantity": 1},
        occurred_at=now,
    )

    try:
        committed = commit_quota_reservation(
            db,
            workspace_id=workspace,
            reservation_id=reservation_id,
            committed_quantity=1,
            actor_user_id=None,
            occurred_at=now,
        )
    except Exception as exc:
        raise APIRequestMeteringError("api_request_usage_commit_failed", 503) from exc
    if committed.get("idempotent_replay") is True:
        raise APIRequestMeteringError("api_request_orphaned_usage_commit", 503)
    usage_event_id = str(committed.get("usage_event_id") or "")
    if not usage_event_id:
        raise APIRequestMeteringError("api_request_usage_event_id_missing", 503)

    accepted = db.execute(
        _ACCEPT_REQUEST_SQL,
        {
            "workspace_id": workspace,
            "api_request_id": api_request_id,
            "usage_event_id": usage_event_id,
            "now": now,
        },
    ).mappings().first()
    if not accepted:
        raise APIRequestMeteringError("api_request_acceptance_state_transition_failed", 503)

    _append_event(
        db,
        workspace_id=workspace,
        api_request_id=api_request_id,
        api_client_id=client_id,
        event_type="accepted",
        event_identity=f"{api_request_id}:accepted",
        metadata={"operation_key": operation.operation_key},
        occurred_at=now,
    )
    _append_event(
        db,
        workspace_id=workspace,
        api_request_id=api_request_id,
        api_client_id=client_id,
        event_type="meter_committed",
        event_identity=f"{api_request_id}:meter_committed",
        metadata={"quota_key": API_REQUEST_QUOTA_KEY, "usage_event_id": usage_event_id, "quantity": 1},
        occurred_at=now,
    )

    row = {
        "api_request_id": api_request_id,
        "workspace_id": workspace,
        "api_client_id": client_id,
        "operation_key": operation.operation_key,
        "request_status": "accepted",
        "metering_status": "committed",
        "usage_reservation_id": reservation_id,
        "usage_event_id": usage_event_id,
        "accepted_at": now,
        "result_reference": None,
        "response_status_code": None,
    }
    return _from_row(row)


def mark_api_client_request_processing(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID | str,
    api_request_id: UUID | str,
    occurred_at: datetime | None = None,
) -> APIRequestAcceptance:
    """Move an accepted request to processing; caller owns commit."""
    workspace, client_id, request_id = int(workspace_id), str(UUID(str(api_client_id))), str(UUID(str(api_request_id)))
    _require_api_client_context(db, workspace_id=workspace, api_client_id=client_id)
    now = occurred_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("occurred_at must be timezone-aware")
    now = now.astimezone(timezone.utc)
    row = db.execute(
        _LOAD_REQUEST_FOR_UPDATE_SQL,
        {"workspace_id": workspace, "api_client_id": client_id, "api_request_id": request_id},
    ).mappings().first()
    if not row:
        raise APIRequestMeteringError("api_request_not_found", 404)
    status = str(row["request_status"])
    if status == "processing":
        return _from_row(row, replay=True)
    if status != "accepted":
        raise APIRequestMeteringError("api_request_not_in_accepted_state", 409)
    updated = db.execute(
        _MARK_PROCESSING_SQL,
        {"workspace_id": workspace, "api_client_id": client_id, "api_request_id": request_id, "now": now},
    ).mappings().first()
    if not updated:
        raise APIRequestMeteringError("api_request_processing_transition_failed", 409)
    _append_event(
        db, workspace_id=workspace, api_request_id=request_id, api_client_id=client_id,
        event_type="processing", event_identity=f"{request_id}:processing",
        metadata={}, occurred_at=now,
    )
    return _from_row({**dict(row), "request_status": "processing"})


def finalize_api_client_request(
    db: Session,
    *,
    workspace_id: int,
    api_client_id: UUID | str,
    api_request_id: UUID | str,
    outcome: str,
    response_status_code: int,
    result_reference: str | None = None,
    occurred_at: datetime | None = None,
) -> APIRequestAcceptance:
    """Finalize an accepted request without changing its committed usage.

    ``outcome`` is either ``completed`` or ``failed_after_accept``. An operation
    failure after acceptance never releases the inbound request charge.
    """
    normalized_outcome = str(outcome or "").strip().lower()
    if normalized_outcome not in {"completed", "failed_after_accept"}:
        raise ValueError("outcome must be completed or failed_after_accept")
    code = int(response_status_code)
    if not 100 <= code <= 599:
        raise ValueError("response_status_code must be between 100 and 599")
    reference = str(result_reference).strip() if result_reference is not None else None
    if reference is not None and (not reference or len(reference) > 200):
        raise ValueError("result_reference must be non-empty and at most 200 characters")
    workspace, client_id, request_id = int(workspace_id), str(UUID(str(api_client_id))), str(UUID(str(api_request_id)))
    _require_api_client_context(db, workspace_id=workspace, api_client_id=client_id)
    now = occurred_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("occurred_at must be timezone-aware")
    now = now.astimezone(timezone.utc)
    current = db.execute(
        _LOAD_REQUEST_FOR_UPDATE_SQL,
        {"workspace_id": workspace, "api_client_id": client_id, "api_request_id": request_id},
    ).mappings().first()
    if not current:
        raise APIRequestMeteringError("api_request_not_found", 404)
    if str(current["request_status"]) == normalized_outcome:
        if (
            current.get("response_status_code") is not None
            and int(current["response_status_code"]) != code
        ) or (
            current.get("result_reference") is not None
            and current.get("result_reference") != reference
        ):
            raise APIRequestMeteringError("api_request_finalize_replay_conflict", 409)
        return _from_row(current, replay=True)
    if str(current["request_status"]) not in {"accepted", "processing"}:
        raise APIRequestMeteringError("api_request_not_in_finalizable_state", 409)
    updated = db.execute(
        _FINALIZE_REQUEST_SQL,
        {
            "workspace_id": workspace,
            "api_client_id": client_id,
            "api_request_id": request_id,
            "request_status": normalized_outcome,
            "response_status_code": code,
            "result_reference": reference,
            "now": now,
        },
    ).mappings().first()
    if not updated:
        raise APIRequestMeteringError("api_request_finalize_transition_failed", 409)
    _append_event(
        db, workspace_id=workspace, api_request_id=request_id, api_client_id=client_id,
        event_type=normalized_outcome, event_identity=f"{request_id}:{normalized_outcome}",
        metadata={"response_status_code": code, "result_reference": reference}, occurred_at=now,
    )
    return _from_row({
        **dict(current),
        "request_status": normalized_outcome,
        "response_status_code": code,
        "result_reference": reference,
    })


__all__ = [
    "API_REQUEST_QUOTA_KEY",
    "API_REQUEST_RESOURCE_TYPE",
    "API_REQUEST_RESOURCE_KEY",
    "APIRequestMeteringError",
    "APIRequestAcceptance",
    "canonical_request_body_sha256",
    "accept_api_client_request",
    "mark_api_client_request_processing",
    "finalize_api_client_request",
]
