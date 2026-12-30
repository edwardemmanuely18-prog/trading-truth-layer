"""Durable, workspace-scoped IBKR Gateway HTTPS bridge rendezvous.

The local IBKR bridge owns the loopback TWS API session. The hosted Gateway
Engine sends read-only commands through this database-backed rendezvous; no
customer socket port is exposed and this module never uses TTL Windows Agent.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.rls_context import set_rls_context

from app.models.provider_connection import ProviderConnectionModel


PROTOCOL_VERSION = "1.0"
BRIDGE_VERSION = "1.0"
SESSION_TTL_SECONDS = 60.0
COMMAND_LEASE_SECONDS = 30.0
CLIENT_RESPONSE_TIMEOUT_SECONDS = 90.0
TERMINAL_POLL_TIMEOUT_SECONDS = 12.0
STATE_POLL_INTERVAL_SECONDS = 0.5
MAX_PENDING_COMMANDS = 4
MAX_RETAINED_RESPONSES = 4
MAX_RESPONSE_BYTES = 8_000_000
ALLOWED_COMMANDS = frozenset({"connect", "discover_accounts", "acquire", "health", "disconnect"})


class IBKRBridgeAuthorizationError(RuntimeError):
    """The IBKR bridge pairing credential is invalid, expired or revoked."""


class IBKRBridgeConnectionError(RuntimeError):
    """The paired IBKR local bridge is not currently available."""


def normalize_ibkr_environment(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"demo", "paper", "sandbox", "simulated", "development", "dev"}:
        return "demo"
    if normalized in {"live", "production", "prod"}:
        return "live"
    return normalized


def _error(request_id: str, operation: str, code: str, message: str) -> dict[str, Any]:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": False,
        "data": None,
        "error": {"code": code, "message": message},
    }


def _success(request_id: str, operation: str, data: Any = None) -> dict[str, Any]:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": True,
        "data": data,
        "error": None,
    }


class IBKRBridgeStateStore:
    """Atomic rendezvous state stored under the exact Provider Connection row."""

    def __init__(
        self,
        *,
        db: Session,
        workspace_id: int,
        connection_id: str,
        authorization: str | None,
    ) -> None:
        self.db = db
        self.workspace_id = int(workspace_id)
        self.connection_id = str(connection_id)
        header = str(authorization or "").strip()
        if not header.lower().startswith("bearer "):
            raise IBKRBridgeAuthorizationError("A connection-scoped IBKR bridge bearer credential is required.")
        self.token = header[7:].strip()
        if not 32 <= len(self.token) <= 256:
            raise IBKRBridgeAuthorizationError("The IBKR bridge credential is invalid or revoked.")
        self.token_hash = hashlib.sha256(self.token.encode("utf-8")).hexdigest()

    def mutate(
        self,
        callback: Callable[[dict[str, Any], dict[str, Any], ProviderConnectionModel], tuple[Any, bool]],
    ) -> Any:
        """Lock, authenticate, mutate and commit one workspace connection."""
        try:
            # RLS settings are transaction-local. Polling, enqueue, heartbeat,
            # and response handling each commit independently, so reapply the
            # verified workspace scope before every canonical row operation.
            set_rls_context(self.db, workspace_id=self.workspace_id)
            record = (
                self.db.query(ProviderConnectionModel)
                .filter(
                    ProviderConnectionModel.id == self.connection_id,
                    ProviderConnectionModel.workspace_id == self.workspace_id,
                )
                .with_for_update()
                .first()
            )
            if record is None:
                raise IBKRBridgeAuthorizationError("The IBKR Provider Connection is unavailable.")

            provider = " ".join(str(record.provider or "").strip().lower().split())
            if provider not in {
                "interactive brokers", "interactive_brokers",
                "interactive brokers gateway", "interactive_brokers_gateway",
                "ibkr", "ibkr gateway", "ibkr_gateway", "tws",
                "trader workstation", "trader workstation (tws)",
            } or str(record.engine or "").strip().lower() != "gateway_trading_engine":
                raise IBKRBridgeAuthorizationError("The credential is not valid for an IBKR Gateway connection.")

            configuration = copy.deepcopy(record.configuration if isinstance(record.configuration, dict) else {})
            bridge = configuration.get("ibkr_bridge")
            if not isinstance(bridge, dict):
                raise IBKRBridgeAuthorizationError("The IBKR bridge pairing has been revoked.")

            state = str(bridge.get("pairing_state") or "").strip().lower()
            if state in {"expired", "revoked", "not_applicable"}:
                raise IBKRBridgeAuthorizationError("The IBKR bridge pairing has been revoked.")

            expected_hash = str(bridge.get("pairing_token_sha256") or "").strip().lower()
            if not expected_hash or not hmac.compare_digest(expected_hash, self.token_hash):
                raise IBKRBridgeAuthorizationError("The IBKR bridge credential is invalid or revoked.")

            runtime_state = bridge.get("runtime_state")
            runtime_state = copy.deepcopy(runtime_state) if isinstance(runtime_state, dict) else {}
            result, changed = callback(runtime_state, configuration, record)
            if changed:
                bridge["runtime_state"] = runtime_state
                configuration["ibkr_bridge"] = bridge
                record.configuration = configuration
                record.updated_at = datetime.utcnow()
                self.db.flush()
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise


def _active_session(state: dict[str, Any], session_id: Any = None) -> dict[str, Any] | None:
    session = state.get("session")
    if not isinstance(session, dict):
        return None
    if session_id and str(session.get("session_id") or "") != str(session_id):
        return None
    last_seen = float(session.get("last_seen") or 0)
    if not session.get("connected") or time.time() - last_seen > SESSION_TTL_SECONDS:
        return None
    return session


def _bridge_heartbeat(
    message: dict[str, Any],
    store: IBKRBridgeStateStore,
    request_id: str,
) -> dict[str, Any]:
    payload = message.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    account_ids = payload.get("account_ids")
    account_ids = [str(item).strip() for item in account_ids if str(item).strip()] if isinstance(account_ids, list) else []
    def apply(state: dict[str, Any], configuration: dict[str, Any], record: ProviderConnectionModel):
        expected_environment = normalize_ibkr_environment(record.environment)
        reported_environment = normalize_ibkr_environment(payload.get("environment"))
        if reported_environment != expected_environment:
            return (_error(request_id, "heartbeat", "IBKR_ENVIRONMENT_MISMATCH", "The local IBKR Gateway environment does not match the saved Provider Connection."), False)

        bridge_configuration = configuration.get("ibkr_bridge") or {}
        expected_port = int(bridge_configuration.get("local_port") or 4002)
        reported_port = int(payload.get("local_port") or 0)
        if reported_port != expected_port:
            return (_error(request_id, "heartbeat", "IBKR_LOCAL_PORT_MISMATCH", "The local bridge is using a different IBKR API port from the saved connection."), False)
        expected_client_id = int(bridge_configuration.get("client_id") or 1)
        reported_client_id = int(payload.get("client_id") or 1)
        if reported_client_id != expected_client_id:
            return (_error(request_id, "heartbeat", "IBKR_CLIENT_ID_MISMATCH", "The local bridge is using a different IBKR API client ID from the saved connection."), False)
        gateway_connected = bool(payload.get("gateway_connected"))

        supplied_session_id = str(message.get("session_id") or "").strip()
        if not supplied_session_id:
            return (_error(
                request_id,
                "heartbeat",
                "IBKR_SESSION_ID_MISSING",
                "The paired IBKR bridge heartbeat must identify its local session.",
            ), False)

        now = time.time()
        existing = state.get("session")
        if not isinstance(existing, dict):
            existing = {}
        existing_session_id = str(existing.get("session_id") or "").strip()
        if existing_session_id and existing_session_id != supplied_session_id:
            last_seen = float(existing.get("last_seen") or 0)
            existing_session_active = bool(existing.get("connected")) and (
                now - last_seen <= SESSION_TTL_SECONDS
            )
            if existing_session_active:
                return (_error(
                    request_id,
                    "heartbeat",
                    "IBKR_BRIDGE_SESSION_ALREADY_ACTIVE",
                    "Another local IBKR bridge session is still active for this connection.",
                ), False)

            # A stale session can be replaced, but keep its durable command
            # and response state. Release old command leases so the new
            # session can safely resume work after the previous heartbeat TTL.
            existing = copy.deepcopy(existing)
            recovered_pending = existing.get("pending")
            recovered_pending = recovered_pending if isinstance(recovered_pending, list) else []
            for pending_item in recovered_pending:
                if isinstance(pending_item, dict):
                    pending_item["claimed_at"] = None
            existing["pending"] = recovered_pending

        session_id = supplied_session_id

        bridge = configuration.get("ibkr_bridge")
        if isinstance(bridge, dict) and bridge.get("pairing_state") != "paired":
            bridge["pairing_state"] = "paired"
            configuration["ibkr_bridge"] = bridge

        pending = list(existing.get("pending") or [])
        # Renew the lease for a command currently executing on this bridge.
        # Without this heartbeat update, a long evidence snapshot could exceed
        # COMMAND_LEASE_SECONDS and be dispatched to a second local process.
        active_request_id = str(payload.get("active_request_id") or "").strip()
        if active_request_id:
            active_claim_time = time.time()
            for pending_item in pending:
                if (
                    isinstance(pending_item, dict)
                    and str((pending_item.get("request") or {}).get("request_id") or "") == active_request_id
                ):
                    pending_item["claimed_at"] = active_claim_time
                    break

        state["session"] = {
            "session_id": session_id,
            "environment": expected_environment,
            "account_ids": account_ids,
            "local_port": reported_port,
            "client_id": int(payload.get("client_id") or 1),
            "bridge_version": str(payload.get("bridge_version") or BRIDGE_VERSION),
            "gateway_api_version": str(payload.get("gateway_api_version") or ""),
            "connected": True,
            "gateway_connected": gateway_connected,
            "last_seen": time.time(),
            "pending": pending,
            "responses": dict(existing.get("responses") or {}),
        }
        record.connected = gateway_connected
        record.status = "connected" if gateway_connected else "connecting"
        record.health = "healthy" if gateway_connected else "warning"
        record.updated_at = datetime.utcnow()
        return (_success(request_id, "heartbeat", {
            "session_id": session_id,
            "environment": expected_environment,
            "account_ids": account_ids,
            "gateway_connected": gateway_connected,
            "bridge_version": BRIDGE_VERSION,
        }), True)

    return store.mutate(apply)


def _bridge_poll(
    message: dict[str, Any],
    store: IBKRBridgeStateStore,
    request_id: str,
) -> dict[str, Any]:
    session_id = message.get("session_id")
    deadline = time.monotonic() + TERMINAL_POLL_TIMEOUT_SECONDS
    while True:
        def apply(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
            session = _active_session(state, session_id)
            if session is None:
                return (_error(request_id, "poll", "IBKR_BRIDGE_SESSION_NOT_FOUND", "The paired IBKR bridge session is not active."), False)
            now = time.time()
            pending = session.get("pending")
            pending = pending if isinstance(pending, list) else []
            for item in pending:
                if not isinstance(item, dict):
                    continue
                claimed_at = item.get("claimed_at")
                if claimed_at is None or now - float(claimed_at) >= COMMAND_LEASE_SECONDS:
                    item["claimed_at"] = now
                    item["attempts"] = int(item.get("attempts") or 0) + 1
                    session["last_seen"] = now
                    return (_success(request_id, "poll", item.get("request")), True)
            return (_success(request_id, "poll", None), False)

        result = store.mutate(apply)
        if not result.get("ok") or result.get("data") is not None or time.monotonic() >= deadline:
            return result
        time.sleep(STATE_POLL_INTERVAL_SECONDS)


def _bridge_response(
    message: dict[str, Any],
    store: IBKRBridgeStateStore,
    request_id: str,
) -> dict[str, Any]:
    session_id = message.get("session_id")
    payload = message.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    response_request_id = str(payload.get("request_id") or "").strip()
    response_operation = str(payload.get("operation") or "").strip()
    if not response_request_id:
        return _error(request_id, "response", "IBKR_REQUEST_ID_MISSING", "The IBKR bridge response is missing its command request ID.")

    encoded_size = len(json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"))
    if encoded_size > MAX_RESPONSE_BYTES:
        return _error(request_id, "response", "IBKR_RESPONSE_TOO_LARGE", "The IBKR evidence response exceeds the configured bridge transport limit.")

    def apply(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
        session = _active_session(state, session_id)
        if session is None:
            return (_error(request_id, "response", "IBKR_BRIDGE_SESSION_NOT_FOUND", "The paired IBKR bridge session is not active."), False)
        pending = session.get("pending")
        pending = pending if isinstance(pending, list) else []
        match = next(
            (item for item in pending if isinstance(item, dict) and str((item.get("request") or {}).get("request_id") or "") == response_request_id),
            None,
        )
        if match is None:
            return (_error(request_id, "response", "IBKR_PENDING_REQUEST_NOT_FOUND", "No active IBKR command matches this response."), False)
        expected_operation = str((match.get("request") or {}).get("operation") or "")
        if response_operation != expected_operation:
            return (_error(request_id, "response", "IBKR_OPERATION_MISMATCH", "The IBKR response operation does not match the queued command."), False)
        responses = session.get("responses")
        responses = responses if isinstance(responses, dict) else {}
        responses[response_request_id] = copy.deepcopy(payload)
        while len(responses) > MAX_RETAINED_RESPONSES:
            responses.pop(next(iter(responses)), None)
        session["responses"] = responses
        session["pending"] = [item for item in pending if item is not match]
        session["last_seen"] = time.time()
        return (_success(request_id, "response", {"accepted": True, "request_id": response_request_id}), True)

    return store.mutate(apply)


def handle_ibkr_persistent_bridge_message(
    message: dict[str, Any],
    *,
    authorization: str | None,
    db: Session,
    workspace_id: int,
    connection_id: str,
) -> dict[str, Any]:
    """Dispatch one authenticated local-bridge heartbeat, poll or response."""
    request_id = str(message.get("request_id") or "")
    operation = str(message.get("operation") or "").strip().lower()
    store = IBKRBridgeStateStore(
        db=db, workspace_id=workspace_id, connection_id=connection_id,
        authorization=authorization,
    )
    try:
        if operation == "heartbeat":
            return _bridge_heartbeat(message, store, request_id)
        if operation == "poll":
            return _bridge_poll(message, store, request_id)
        if operation == "response":
            return _bridge_response(message, store, request_id)
        return _error(request_id, operation or "unknown", "IBKR_OPERATION_UNSUPPORTED", "The IBKR bridge operation is not supported.")
    except IBKRBridgeAuthorizationError:
        raise
    except Exception as exc:
        return _error(request_id, operation or "unknown", "IBKR_BRIDGE_ERROR", f"The IBKR bridge could not complete the request ({type(exc).__name__}).")


def request_ibkr_bridge_operation(
    *,
    workspace_id: int,
    connection_id: str,
    pairing_token: str,
    operation: str,
    payload: dict[str, Any] | None = None,
    timeout_seconds: float = CLIENT_RESPONSE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Queue one Gateway Engine operation and wait for its paired local bridge response.

    The fresh SQLAlchemy sessions inherit the verified user/workspace RLS scope
    installed by the authenticated Provider Connection action route.
    """
    from app.core.db import SessionLocal

    normalized_operation = str(operation or "").strip().lower()
    if normalized_operation not in ALLOWED_COMMANDS:
        raise ValueError("Unsupported IBKR bridge command.")
    request_id = str(uuid4())
    token = str(pairing_token or "").strip()
    if len(token) < 32:
        raise IBKRBridgeAuthorizationError("The IBKR bridge pairing credential is unavailable.")

    def mutate(callback):
        with SessionLocal() as db:
            # SessionLocal opens a new transaction with no request middleware
            # context. Establish the verified workspace scope explicitly
            # before reading or mutating the canonical Provider Connection row.
            set_rls_context(db, workspace_id=int(workspace_id))
            store = IBKRBridgeStateStore(
                db=db,
                workspace_id=workspace_id,
                connection_id=connection_id,
                authorization=f"Bearer {token}",
            )
            return store.mutate(callback)

    def enqueue(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
        session = _active_session(state)
        if session is None:
            raise IBKRBridgeConnectionError("The TTL IBKR Bridge is offline. Open the paired bridge beside the authenticated IB Gateway and retry.")
        pending = session.get("pending")
        pending = pending if isinstance(pending, list) else []
        if len(pending) >= MAX_PENDING_COMMANDS:
            raise IBKRBridgeConnectionError("The IBKR bridge already has pending operations. Retry after the active operation finishes.")
        command = {
            "request_id": request_id,
            "operation": normalized_operation,
            "payload": copy.deepcopy(payload or {}),
        }
        pending.append({"request": command, "claimed_at": None, "attempts": 0, "queued_at": time.time()})
        session["pending"] = pending
        return ({"queued": True, "request_id": request_id}, True)

    mutate(enqueue)
    deadline = time.monotonic() + max(1.0, float(timeout_seconds))
    while time.monotonic() < deadline:
        def take_response(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
            session = _active_session(state)
            if session is None:
                return (None, False)
            responses = session.get("responses")
            if not isinstance(responses, dict):
                return (None, False)
            response = responses.pop(request_id, None)
            return (copy.deepcopy(response), response is not None)

        result = mutate(take_response)
        if result is not None:
            # The rendezvous stores the complete client response envelope
            # ({request_id, operation, ok, data, error}), not the nested
            # operation payload. Unwrap it here so Gateway adapters consume
            # the same provider-native contract as the direct IBKR adapter.
            if str(result.get("request_id") or "") != request_id:
                raise IBKRBridgeConnectionError(
                    "The IBKR bridge returned a response for a different command."
                )
            if str(result.get("operation") or "") != normalized_operation:
                raise IBKRBridgeConnectionError(
                    "The IBKR bridge response operation does not match the queued command."
                )
            if not result.get("ok"):
                error = result.get("error")
                error = error if isinstance(error, dict) else {}
                message = str(error.get("message") or "The local IBKR operation failed.")
                raise IBKRBridgeConnectionError(message[:1000])
            data = result.get("data")
            if not isinstance(data, dict):
                raise IBKRBridgeConnectionError(
                    "The IBKR bridge returned an invalid command response payload."
                )
            return data
        time.sleep(STATE_POLL_INTERVAL_SECONDS)

    def expire_command(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
        session = state.get("session")
        if not isinstance(session, dict):
            return (None, False)
        pending = session.get("pending")
        pending = pending if isinstance(pending, list) else []
        filtered = [item for item in pending if str((item.get("request") or {}).get("request_id") or "") != request_id]
        changed = len(filtered) != len(pending)
        session["pending"] = filtered
        return (None, changed)

    try:
        mutate(expire_command)
    except Exception:
        pass
    raise TimeoutError(f"The local IBKR bridge did not complete '{normalized_operation}' within {timeout_seconds:.0f} seconds.")
