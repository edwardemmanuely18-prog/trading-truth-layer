"""Quota-backed lifecycle for one actual outbound provider request attempt.

B2-07.2 composes the existing generic outbox preparation helper with the shared
Entitlements V2 reservation/settlement engine. A provider transport may run only
when a reservation has been committed and the attempt has entered
``dispatch_started``. A response commits exactly one usage event. A transport
failure after dispatch started is held for reconciliation; it is never released
or blindly retried. All database sessions are supplied by the caller so an
already-verified request RLS ContextVar can be inherited by each fresh Session.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.rls_context import context_values
from app.services.entitlements_v2.resource_mappings import (
    PROVIDER_DISPATCH_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    release_quota_reservation,
    reserve_quota,
)
from app.services.api_clients_v2.provider_dispatch import (
    PreparedProviderDispatch,
    ProviderDispatchError,
    ProviderDispatchIntegrityError,
    prepare_provider_dispatch,
)

_EXTERNAL_REQUEST_QUOTA = "quota.external_requests.monthly"
_EXTERNAL_REQUEST_RESOURCE_TYPE, _EXTERNAL_REQUEST_RESOURCE_KEY = (
    PROVIDER_DISPATCH_ENTITLEMENT_RESOURCE_MAPPINGS[_EXTERNAL_REQUEST_QUOTA]
)
_SOURCE_DOMAIN = "institutional_iec"
_OPERATION_KEY = "provider_dispatch.external_request"
_PROVIDER_OPERATION_KEY = "acquire_evidence_page"
_ERROR_CODE_RE = re.compile(r"^[a-z0-9_.-]{1,80}$")
_EVENT_TYPES = frozenset({
    "dispatch_started",
    "sent",
    "sent_provider_error",
    "unknown_after_send",
    "failed_pre_dispatch",
})


class ProviderDispatchReplayBlocked(ProviderDispatchError):
    """An existing attempt is terminal or uncertain and must not be resent."""


class ProviderDispatchTransitionError(ProviderDispatchError):
    """A persisted attempt could not make the requested state transition."""


@dataclass(frozen=True, slots=True)
class ProviderDispatchIdentity:
    workspace_id: int
    outbox_event_id: str
    dispatch_attempt_id: str
    attempt_number: int
    usage_reservation_id: str


def request_scoped_session_factory(source_session: Session) -> Callable[[], Session]:
    """Create fresh DB Sessions bound to the request's Engine.

    This deliberately does not copy or synthesize RLS identifiers. The normal
    authenticated workspace decorator must already have established a verified
    RLS ContextVar; the existing SQLAlchemy after_begin hook propagates only that
    approved scope to these Sessions. A missing scope is rejected by
    ``prepare_provider_dispatch`` before any dispatch record is written.
    """
    if source_session is None or not callable(getattr(source_session, "get_bind", None)):
        raise TypeError("a request-scoped SQLAlchemy Session is required")
    bind = source_session.get_bind()
    # Do not bind a child Session to a Connection owned by the request Session.
    # Use its Engine so each lifecycle transaction owns an independent connection.
    engine = getattr(bind, "engine", bind)
    if engine is None:
        raise RuntimeError("provider_dispatch_database_bind_unavailable")
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _actor(db: Session) -> tuple[str, str | None, int | None]:
    context = context_values(db)
    api_client_id = str(context.get("api_client_id") or "").strip()
    user_id = str(context.get("user_id") or "").strip()
    if api_client_id and user_id:
        raise ProviderDispatchTransitionError("provider_dispatch_actor_context_ambiguous")
    if api_client_id:
        return "client", api_client_id, None
    if user_id:
        try:
            return "user", user_id, int(user_id)
        except ValueError as exc:
            raise ProviderDispatchTransitionError("provider_dispatch_user_context_invalid") from exc
    # The dispatcher already verifies exact workspace context even when this is
    # an approved system/worker operation.
    return "worker", None, None


def _safe_error_code(value: Any) -> str:
    raw = str(value or "transport_error").strip().lower()
    normalized = re.sub(r"[^a-z0-9_.-]+", "_", raw).strip("_.-")
    if not normalized:
        normalized = "transport_error"
    return normalized[:80]


_DISPATCH_METADATA_KEYS = frozenset({
    "adapter_ref", "request_id", "route_id", "profile_id",
    "source_node_id", "psc_id", "page_number",
})
_ATTEMPT_METADATA_KEYS = frozenset({
    "adapter_ref", "transport", "method", "page_number",
})


def _validate_metadata(value: Mapping[str, Any], *, allowed_keys: frozenset[str], field_name: str) -> None:
    """Allow only known operational metadata; never persist source payload or credentials."""
    if not isinstance(value, Mapping):
        raise TypeError(f"{field_name} must be a mapping")
    if set(value) - allowed_keys:
        raise ValueError(f"{field_name} contains fields outside the operational metadata allowlist")
    for key, item in value.items():
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            raise ValueError(f"{field_name}.{key} must be a string or integer")
        if isinstance(item, str) and (not item.strip() or len(item) > 256):
            raise ValueError(f"{field_name}.{key} must be non-empty and bounded")
        if isinstance(item, int) and item < 1:
            raise ValueError(f"{field_name}.{key} must be a positive integer")
    required = {"adapter_ref", "request_id", "route_id", "profile_id", "source_node_id", "psc_id", "page_number"}
    if allowed_keys == _DISPATCH_METADATA_KEYS and set(value) != required:
        raise ValueError("dispatch_metadata must contain the complete IEC identity allowlist")
    required_attempt = {"adapter_ref", "transport", "method", "page_number"}
    if allowed_keys == _ATTEMPT_METADATA_KEYS and set(value) != required_attempt:
        raise ValueError("attempt_metadata must contain the complete IEC transport allowlist")
    if allowed_keys == _ATTEMPT_METADATA_KEYS:
        if value.get("transport") != "https_json" or value.get("method") != "POST":
            raise ValueError("attempt_metadata transport must identify the actual IEC POST")


def _event(
    db: Session,
    *,
    identity: ProviderDispatchIdentity,
    event_type: str,
    metadata: Mapping[str, Any] | None = None,
    occurred_at: datetime,
) -> None:
    if event_type not in _EVENT_TYPES:
        raise ValueError("unsupported_provider_dispatch_event_type")
    actor_type, actor_reference, _actor_user_id = _actor(db)
    event_metadata = json.dumps(
        dict(metadata or {}), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    result = db.execute(
        text(
            "/* b2_07_provider_lifecycle:insert_event */ "
            "INSERT INTO public.ttl_external_dispatch_attempt_events_v2 ("
            "dispatch_attempt_event_id, workspace_id, dispatch_attempt_id, event_type, "
            "event_identity, actor_type, actor_reference, event_metadata, occurred_at) "
            "VALUES (CAST(:event_id AS uuid), :workspace_id, CAST(:attempt_id AS uuid), "
            ":event_type, :event_identity, :actor_type, :actor_reference, "
            "CAST(:event_metadata AS jsonb), :occurred_at) "
            "RETURNING dispatch_attempt_event_id::text AS dispatch_attempt_event_id"
        ),
        {
            "event_id": str(uuid4()),
            "workspace_id": identity.workspace_id,
            "attempt_id": identity.dispatch_attempt_id,
            "event_type": event_type,
            "event_identity": f"{identity.dispatch_attempt_id}:{event_type}",
            "actor_type": actor_type,
            "actor_reference": actor_reference,
            "event_metadata": event_metadata,
            "occurred_at": occurred_at,
        },
    )
    if result.mappings().first() is None:
        raise ProviderDispatchIntegrityError("provider_dispatch_event_insert_missing_identity")


_LOAD_ATTEMPT_FOR_UPDATE_SQL = text(
    "/* b2_07_provider_lifecycle:load_attempt */ "
    "SELECT attempt_status, metering_status, usage_reservation_id::text AS usage_reservation_id, "
    "usage_event_id::text AS usage_event_id, provider_status_code "
    "FROM public.ttl_external_dispatch_attempts_v2 "
    "WHERE workspace_id = :workspace_id AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "FOR UPDATE"
)

_RESERVE_ATTEMPT_SQL = text(
    "/* b2_07_provider_lifecycle:reserve_attempt */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET metering_status = 'reserved', usage_reservation_id = CAST(:reservation_id AS uuid), updated_at = :now "
    "WHERE workspace_id = :workspace_id AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'prepared' AND metering_status = 'pending_catalogue' "
    "AND usage_reservation_id IS NULL "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_READY_OUTBOX_SQL = text(
    "/* b2_07_provider_lifecycle:ready_outbox */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'ready', ready_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'pending' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)

_START_ATTEMPT_SQL = text(
    "/* b2_07_provider_lifecycle:start_attempt */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET attempt_status = 'dispatch_started', dispatch_started_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'prepared' AND metering_status = 'reserved' "
    "AND usage_reservation_id = CAST(:reservation_id AS uuid) "
    "AND EXISTS (SELECT 1 FROM public.ttl_usage_reservations_v2 r "
    "WHERE r.workspace_id = :workspace_id "
    "AND r.usage_reservation_id = CAST(:reservation_id AS uuid) "
    "AND r.reservation_status = 'reserved' AND r.expires_at > :now) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_START_OUTBOX_SQL = text(
    "/* b2_07_provider_lifecycle:start_outbox */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'dispatching', updated_at = :now "
    "WHERE workspace_id = :workspace_id AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'ready' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)

_SENT_ATTEMPT_SQL = text(
    "/* b2_07_provider_lifecycle:sent_attempt */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET attempt_status = :attempt_status, metering_status = 'committed', "
    "usage_event_id = CAST(:usage_event_id AS uuid), provider_sent_at = :now, "
    "response_received_at = :now, provider_status_code = :provider_status_code, "
    "transport_error_code = NULL, completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'dispatch_started' AND metering_status = 'reserved' "
    "AND usage_reservation_id = CAST(:reservation_id AS uuid) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_COMPLETE_OUTBOX_SQL = text(
    "/* b2_07_provider_lifecycle:complete_outbox */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'completed', completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'dispatching' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)

_UNKNOWN_ATTEMPT_SQL = text(
    "/* b2_07_provider_lifecycle:unknown_attempt */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET attempt_status = 'unknown_after_send', metering_status = 'reconciliation_hold', "
    "transport_error_code = :error_code, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'dispatch_started' AND metering_status = 'reserved' "
    "AND usage_reservation_id = CAST(:reservation_id AS uuid) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_RECONCILIATION_OUTBOX_SQL = text(
    "/* b2_07_provider_lifecycle:reconciliation_outbox */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'reconciliation_required', updated_at = :now "
    "WHERE workspace_id = :workspace_id AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'dispatching' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)

_FAILED_ATTEMPT_SQL = text(
    "/* b2_07_provider_lifecycle:failed_attempt */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET attempt_status = 'failed_pre_dispatch', metering_status = 'released', "
    "transport_error_code = :error_code, completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'prepared' AND metering_status = 'reserved' "
    "AND usage_reservation_id = CAST(:reservation_id AS uuid) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_FAILED_OUTBOX_SQL = text(
    "/* b2_07_provider_lifecycle:failed_outbox */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'failed_pre_dispatch', completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'ready' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)


class ProviderDispatchLifecycle:
    """Manages exactly one provider request attempt from reservation to outcome."""

    def __init__(self, session_factory: Callable[[], Session]) -> None:
        if not callable(session_factory):
            raise TypeError("session_factory must be callable")
        self.session_factory = session_factory
        self.identity: ProviderDispatchIdentity | None = None
        self.state = "new"

    @staticmethod
    def _open(session_factory: Callable[[], Session]) -> Session:
        session = session_factory()
        if session is None or not callable(getattr(session, "execute", None)):
            raise TypeError("session_factory must return a SQLAlchemy Session")
        return session

    @staticmethod
    def _close(session: Session) -> None:
        close = getattr(session, "close", None)
        if callable(close):
            close()

    @staticmethod
    def _commit_or_rollback(session: Session, operation: Callable[[], Any]) -> Any:
        try:
            result = operation()
            session.commit()
            return result
        except Exception:
            session.rollback()
            raise

    def prepare(
        self,
        *,
        workspace_id: int,
        provider_key: str,
        idempotency_key: str,
        payload_sha256: str,
        source_reference: str,
        dispatch_metadata: Mapping[str, Any],
        attempt_metadata: Mapping[str, Any],
        operation_key: str,
    ) -> ProviderDispatchIdentity:
        if self.state != "new":
            raise ProviderDispatchTransitionError("provider_dispatch_prepare_called_more_than_once")
        _validate_metadata(
            dispatch_metadata, allowed_keys=_DISPATCH_METADATA_KEYS, field_name="dispatch_metadata"
        )
        _validate_metadata(
            attempt_metadata, allowed_keys=_ATTEMPT_METADATA_KEYS, field_name="attempt_metadata"
        )
        session = self._open(self.session_factory)
        try:
            # Start the SQLAlchemy transaction first. The existing after_begin
            # listener then inherits only the active, verified request RLS scope
            # into this independent Session before prepare_provider_dispatch reads
            # context_values(session).
            session.execute(text("SELECT 1"))

            def operation() -> ProviderDispatchIdentity:
                prepared: PreparedProviderDispatch = prepare_provider_dispatch(
                    session,
                    workspace_id=workspace_id,
                    source_domain=_SOURCE_DOMAIN,
                    operation_key=operation_key,
                    provider_key=provider_key,
                    provider_operation_key=_PROVIDER_OPERATION_KEY,
                    idempotency_key=idempotency_key,
                    source_reference=source_reference,
                    payload_sha256=payload_sha256,
                    dispatch_metadata=dispatch_metadata,
                    attempt_metadata=attempt_metadata,
                )
                if prepared.attempt_status != "prepared":
                    raise ProviderDispatchReplayBlocked("provider_dispatch_attempt_replay_not_sendable")
                if prepared.metering_status not in {"pending_catalogue", "reserved"}:
                    raise ProviderDispatchReplayBlocked("provider_dispatch_attempt_metering_state_not_sendable")

                attempt_row = session.execute(
                    _LOAD_ATTEMPT_FOR_UPDATE_SQL,
                    {"workspace_id": workspace_id, "attempt_id": prepared.dispatch_attempt_id},
                ).mappings().first()
                if attempt_row is None or attempt_row.get("attempt_status") != "prepared":
                    raise ProviderDispatchIntegrityError("provider_dispatch_prepared_attempt_missing")
                existing_reservation_id = str(attempt_row.get("usage_reservation_id") or "")
                if prepared.metering_status == "pending_catalogue" and existing_reservation_id:
                    raise ProviderDispatchIntegrityError("provider_dispatch_pending_attempt_has_reservation")
                if prepared.metering_status == "reserved" and not existing_reservation_id:
                    raise ProviderDispatchIntegrityError("provider_dispatch_reserved_attempt_missing_reservation_id")

                # A code-side resource name is only a proposal. Require the
                # exact catalogue mapping to be validated in the same workspace
                # transaction before reserving usage or allowing dispatch.
                require_validated_resource_mapping(
                    session,
                    entitlement_key=_EXTERNAL_REQUEST_QUOTA,
                    resource_type=_EXTERNAL_REQUEST_RESOURCE_TYPE,
                    resource_key=_EXTERNAL_REQUEST_RESOURCE_KEY,
                )
                _actor_type, _actor_reference, actor_user_id = _actor(session)
                reservation = reserve_quota(
                    session,
                    workspace_id=workspace_id,
                    quota_key=_EXTERNAL_REQUEST_QUOTA,
                    requested_quantity=1,
                    idempotency_key=f"provider-dispatch:{prepared.dispatch_attempt_id}:reserve",
                    operation_key=_OPERATION_KEY,
                    operation_reference=prepared.dispatch_attempt_id,
                    actor_user_id=actor_user_id,
                )
                reservation_id = str(reservation.get("usage_reservation_id") or "")
                if not reservation_id or reservation.get("reservation_status") != "reserved":
                    raise ProviderDispatchIntegrityError("provider_dispatch_quota_reservation_missing")
                if existing_reservation_id and existing_reservation_id != reservation_id:
                    raise ProviderDispatchIntegrityError("provider_dispatch_quota_reservation_identity_mismatch")

                if prepared.metering_status == "pending_catalogue":
                    updated_attempt = session.execute(
                        _RESERVE_ATTEMPT_SQL,
                        {
                            "workspace_id": workspace_id,
                            "attempt_id": prepared.dispatch_attempt_id,
                            "reservation_id": reservation_id,
                            "now": _now(),
                        },
                    ).mappings().first()
                    if updated_attempt is None:
                        raise ProviderDispatchTransitionError("provider_dispatch_attempt_reservation_transition_failed")
                if prepared.dispatch_status == "pending":
                    ready = session.execute(
                        _READY_OUTBOX_SQL,
                        {
                            "workspace_id": workspace_id,
                            "outbox_id": prepared.outbox_event_id,
                            "now": _now(),
                        },
                    ).mappings().first()
                    if ready is None:
                        raise ProviderDispatchTransitionError("provider_dispatch_outbox_ready_transition_failed")
                elif prepared.dispatch_status != "ready":
                    raise ProviderDispatchReplayBlocked("provider_dispatch_outbox_replay_not_ready")

                return ProviderDispatchIdentity(
                    workspace_id=workspace_id,
                    outbox_event_id=prepared.outbox_event_id,
                    dispatch_attempt_id=prepared.dispatch_attempt_id,
                    attempt_number=prepared.attempt_number,
                    usage_reservation_id=reservation_id,
                )

            identity = self._commit_or_rollback(session, operation)
            self.identity = identity
            self.state = "prepared"
            return identity
        finally:
            self._close(session)

    def mark_dispatch_started(self) -> None:
        if self.state == "dispatch_started":
            return
        if self.state != "prepared" or self.identity is None:
            raise ProviderDispatchTransitionError("provider_dispatch_start_without_prepared_attempt")
        identity = self.identity
        session = self._open(self.session_factory)
        try:
            def operation() -> None:
                now = _now()
                attempt = session.execute(
                    _START_ATTEMPT_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "attempt_id": identity.dispatch_attempt_id,
                        "reservation_id": identity.usage_reservation_id,
                        "now": now,
                    },
                ).mappings().first()
                if attempt is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_start_attempt_transition_failed")
                outbox = session.execute(
                    _START_OUTBOX_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "outbox_id": identity.outbox_event_id,
                        "now": now,
                    },
                ).mappings().first()
                if outbox is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_start_outbox_transition_failed")
                _event(
                    session,
                    identity=identity,
                    event_type="dispatch_started",
                    metadata={"attempt_number": identity.attempt_number},
                    occurred_at=now,
                )

            self._commit_or_rollback(session, operation)
            self.state = "dispatch_started"
        finally:
            self._close(session)

    def mark_provider_response(self, http_status: int) -> None:
        if isinstance(http_status, bool) or not 100 <= int(http_status) <= 599:
            raise ValueError("provider HTTP status must be between 100 and 599")
        if self.state in {"sent", "sent_provider_error"}:
            return
        if self.state != "dispatch_started" or self.identity is None:
            raise ProviderDispatchTransitionError("provider_dispatch_response_without_started_attempt")
        identity = self.identity
        status = int(http_status)
        attempt_status = "sent" if 200 <= status < 300 else "sent_provider_error"
        session = self._open(self.session_factory)
        try:
            def operation() -> None:
                row = session.execute(
                    _LOAD_ATTEMPT_FOR_UPDATE_SQL,
                    {"workspace_id": identity.workspace_id, "attempt_id": identity.dispatch_attempt_id},
                ).mappings().first()
                if row is None or row.get("attempt_status") != "dispatch_started":
                    raise ProviderDispatchTransitionError("provider_dispatch_response_attempt_state_invalid")
                reservation_id = str(row.get("usage_reservation_id") or "")
                if reservation_id != identity.usage_reservation_id:
                    raise ProviderDispatchIntegrityError("provider_dispatch_response_reservation_mismatch")
                _actor_type, _actor_reference, actor_user_id = _actor(session)
                committed = commit_quota_reservation(
                    session,
                    workspace_id=identity.workspace_id,
                    reservation_id=identity.usage_reservation_id,
                    actor_user_id=actor_user_id,
                    occurred_at=_now(),
                )
                usage_event_id = str(committed.get("usage_event_id") or "")
                if not usage_event_id:
                    raise ProviderDispatchIntegrityError("provider_dispatch_usage_event_missing")
                now = _now()
                attempt = session.execute(
                    _SENT_ATTEMPT_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "attempt_id": identity.dispatch_attempt_id,
                        "reservation_id": identity.usage_reservation_id,
                        "attempt_status": attempt_status,
                        "usage_event_id": usage_event_id,
                        "provider_status_code": status,
                        "now": now,
                    },
                ).mappings().first()
                if attempt is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_sent_attempt_transition_failed")
                outbox = session.execute(
                    _COMPLETE_OUTBOX_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "outbox_id": identity.outbox_event_id,
                        "now": now,
                    },
                ).mappings().first()
                if outbox is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_sent_outbox_transition_failed")
                _event(
                    session,
                    identity=identity,
                    event_type=attempt_status,
                    metadata={"http_status": status},
                    occurred_at=now,
                )

            self._commit_or_rollback(session, operation)
            self.state = attempt_status
        finally:
            self._close(session)

    def mark_unknown_after_send(self, error_code: Any = "transport_error") -> None:
        if self.state == "unknown_after_send":
            return
        if self.state != "dispatch_started" or self.identity is None:
            return
        identity = self.identity
        safe_code = _safe_error_code(error_code)
        session = self._open(self.session_factory)
        try:
            def operation() -> None:
                now = _now()
                attempt = session.execute(
                    _UNKNOWN_ATTEMPT_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "attempt_id": identity.dispatch_attempt_id,
                        "reservation_id": identity.usage_reservation_id,
                        "error_code": safe_code,
                        "now": now,
                    },
                ).mappings().first()
                if attempt is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_unknown_attempt_transition_failed")
                outbox = session.execute(
                    _RECONCILIATION_OUTBOX_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "outbox_id": identity.outbox_event_id,
                        "now": now,
                    },
                ).mappings().first()
                if outbox is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_unknown_outbox_transition_failed")
                _event(
                    session,
                    identity=identity,
                    event_type="unknown_after_send",
                    metadata={"transport_error_code": safe_code},
                    occurred_at=now,
                )

            self._commit_or_rollback(session, operation)
            self.state = "unknown_after_send"
        finally:
            self._close(session)

    def mark_failed_pre_dispatch(self, error_code: Any = "pre_dispatch_error") -> None:
        if self.state == "failed_pre_dispatch":
            return
        if self.state != "prepared" or self.identity is None:
            return
        identity = self.identity
        safe_code = _safe_error_code(error_code)
        session = self._open(self.session_factory)
        try:
            def operation() -> None:
                _actor_type, _actor_reference, actor_user_id = _actor(session)
                released = release_quota_reservation(
                    session,
                    workspace_id=identity.workspace_id,
                    reservation_id=identity.usage_reservation_id,
                    actor_user_id=actor_user_id,
                    released_at=_now(),
                )
                if released.get("reservation_status") != "released":
                    raise ProviderDispatchIntegrityError("provider_dispatch_pre_dispatch_reservation_not_released")
                now = _now()
                attempt = session.execute(
                    _FAILED_ATTEMPT_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "attempt_id": identity.dispatch_attempt_id,
                        "reservation_id": identity.usage_reservation_id,
                        "error_code": safe_code,
                        "now": now,
                    },
                ).mappings().first()
                if attempt is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_failed_attempt_transition_failed")
                outbox = session.execute(
                    _FAILED_OUTBOX_SQL,
                    {
                        "workspace_id": identity.workspace_id,
                        "outbox_id": identity.outbox_event_id,
                        "now": now,
                    },
                ).mappings().first()
                if outbox is None:
                    raise ProviderDispatchTransitionError("provider_dispatch_failed_outbox_transition_failed")
                _event(
                    session,
                    identity=identity,
                    event_type="failed_pre_dispatch",
                    metadata={"transport_error_code": safe_code},
                    occurred_at=now,
                )

            self._commit_or_rollback(session, operation)
            self.state = "failed_pre_dispatch"
        finally:
            self._close(session)

    def handle_transport_exception(self, exception: BaseException) -> None:
        """Conservatively settle a failed transport without exposing exception text."""
        error_code = _safe_error_code(type(exception).__name__)
        if self.state == "dispatch_started":
            self.mark_unknown_after_send(error_code)
        elif self.state == "prepared":
            self.mark_failed_pre_dispatch(error_code)


__all__ = [
    "ProviderDispatchIdentity",
    "ProviderDispatchLifecycle",
    "ProviderDispatchReplayBlocked",
    "ProviderDispatchTransitionError",
    "request_scoped_session_factory",
    "_validate_metadata",
    "_DISPATCH_METADATA_KEYS",
    "_ATTEMPT_METADATA_KEYS",
]
