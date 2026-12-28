"""Durable, workspace-scoped MT5 bridge transport.

The MQL5 Expert Advisor opens an outbound HTTPS connection to this API.  Its
pairing credential is scoped to one persisted Provider Connection, and the
small rendezvous state is kept in that connection's JSON configuration under
a database row lock.  No TTL Windows Agent, broker password, public DTC socket,
or process-local queue is involved.
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import time
from datetime import datetime
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.provider_connection import ProviderConnectionModel


PROTOCOL_VERSION = "1.0"
BRIDGE_VERSION = "1.0"
CLIENT_OPERATIONS = frozenset({
    "terminal", "user", "broker", "server", "account", "financial",
    "symbols", "prices", "orders", "executions", "deals", "trades",
    "positions", "history", "activity",
})
SESSION_TTL_SECONDS = 45.0
# A successful authenticated terminal poll is also proof of liveness. Persist
# it at a bounded cadence so the long-poll channel survives scheduler jitter
# without writing the connection JSON for every idle poll.
SESSION_POLL_TOUCH_INTERVAL_SECONDS = 15.0
COMMAND_LEASE_SECONDS = 12.0
CLIENT_RESPONSE_TIMEOUT_SECONDS = 18.0
TERMINAL_POLL_TIMEOUT_SECONDS = 8.0
STATE_POLL_INTERVAL_SECONDS = 1.0
MAX_PENDING_COMMANDS = 8
MAX_RETAINED_RESPONSES = 16


class MT5BridgeAuthorizationError(RuntimeError):
    """The MT5 pairing credential is invalid, expired, or revoked."""


class MT5BridgeConnectionError(RuntimeError):
    """A Provider Connection does not have a usable MT5 terminal session."""


def normalize_mt5_environment(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in {"demo", "sandbox", "paper", "development", "dev", "local"}:
        return "development"
    if normalized in {"live", "production", "prod"}:
        return "production"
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


def _expected_account(configuration: dict[str, Any]) -> str | None:
    credentials = configuration.get("credentials")
    credentials = credentials if isinstance(credentials, dict) else {}
    for key in ("account_id", "account", "login", "account_number", "user"):
        value = credentials.get(key)
        if value not in (None, ""):
            return str(value).strip()
    for key in ("account_id", "broker_account_id"):
        value = configuration.get(key)
        if value not in (None, ""):
            return str(value).strip()
    binding = configuration.get("mt5_terminal_binding")
    if isinstance(binding, dict) and binding.get("account"):
        return str(binding["account"]).strip()
    return None


def _expected_server(configuration: dict[str, Any]) -> str | None:
    credentials = configuration.get("credentials")
    credentials = credentials if isinstance(credentials, dict) else {}
    for key in ("server", "broker_server"):
        value = credentials.get(key)
        if value not in (None, ""):
            return str(value).strip()
    binding = configuration.get("mt5_terminal_binding")
    if isinstance(binding, dict) and binding.get("server"):
        return str(binding["server"]).strip()
    return None


class MT5BridgeStateStore:
    """Atomic state mutations against one persisted Provider Connection."""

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
            raise MT5BridgeAuthorizationError("A connection-scoped MT5 bearer credential is required.")
        self.token = header[7:].strip()
        if not 32 <= len(self.token) <= 256:
            raise MT5BridgeAuthorizationError("The MT5 bridge credential is invalid or revoked.")
        self.token_hash = hashlib.sha256(self.token.encode("utf-8")).hexdigest()

    def mutate(
        self,
        callback: Callable[[dict[str, Any], dict[str, Any], ProviderConnectionModel], tuple[Any, bool]],
    ) -> Any:
        """Lock the exact workspace connection, authenticate, mutate, and commit."""
        try:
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
                raise MT5BridgeAuthorizationError("The MT5 Provider Connection is unavailable.")

            provider = " ".join(str(record.provider or "").strip().lower().split())
            if provider not in {"metatrader 5", "metatrader5", "mt5"}:
                raise MT5BridgeAuthorizationError("The credential is not valid for an MT5 connection.")

            configuration = record.configuration if isinstance(record.configuration, dict) else {}
            configuration = copy.deepcopy(configuration)
            bridge = configuration.get("bridge")
            if not isinstance(bridge, dict):
                raise MT5BridgeAuthorizationError("The MT5 bridge pairing has been revoked.")

            pairing_state = str(bridge.get("pairing_state") or "").strip().lower()
            if pairing_state in {"expired", "revoked", "not_applicable"}:
                raise MT5BridgeAuthorizationError("The MT5 bridge pairing has been revoked.")

            expected_hash = str(bridge.get("pairing_token_sha256") or "").strip().lower()
            if not expected_hash:
                # Backward compatibility for already-created MT5 connections.
                legacy_token = str(bridge.get("pairing_token") or "")
                if legacy_token:
                    expected_hash = hashlib.sha256(legacy_token.encode("utf-8")).hexdigest()
            if not expected_hash or not hmac.compare_digest(expected_hash, self.token_hash):
                raise MT5BridgeAuthorizationError("The MT5 bridge credential is invalid or revoked.")

            runtime_state = bridge.get("runtime_state")
            if not isinstance(runtime_state, dict):
                runtime_state = {}
            else:
                runtime_state = copy.deepcopy(runtime_state)

            result, changed = callback(runtime_state, configuration, record)
            if changed:
                bridge["runtime_state"] = runtime_state
                configuration["bridge"] = bridge
                record.configuration = configuration
                self.db.flush()
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise


def _active_session(state: dict[str, Any], session_id: Any) -> dict[str, Any] | None:
    session = state.get("session")
    if not isinstance(session, dict):
        return None
    if session_id and str(session.get("session_id") or "") != str(session_id):
        return None
    last_seen = float(session.get("last_seen") or 0)
    if not session.get("connected") or time.time() - last_seen > SESSION_TTL_SECONDS:
        return None
    return session


def _validate_terminal_identity(
    payload: dict[str, Any],
    configuration: dict[str, Any],
    environment: str,
) -> tuple[str | None, str | None, str | None]:
    account = str(payload.get("account") or "").strip()
    server = str(payload.get("server") or "").strip()
    terminal_environment = normalize_mt5_environment(payload.get("environment"))
    expected_account = _expected_account(configuration)
    expected_server = _expected_server(configuration)

    # The first valid terminal heartbeat claims the connection. This avoids
    # asking customers to type broker credentials/account numbers into TTL,
    # while the connection-scoped secret and immutable binding prevent another
    # terminal/account from silently taking over later.
    if not account or not server:
        return account, server, "MT5_TERMINAL_IDENTITY_MISSING: the terminal did not report its account and broker server."
    if expected_account and not hmac.compare_digest(account, expected_account):
        return account, server, "MT5_ACCOUNT_MISMATCH: the running terminal account does not match this Provider Connection."
    if expected_server and server.casefold() != expected_server.casefold():
        return account, server, "MT5_SERVER_MISMATCH: the running terminal server does not match this Provider Connection."
    if terminal_environment != environment:
        return account, server, "MT5_ENVIRONMENT_MISMATCH: the terminal Demo/Live environment does not match this Provider Connection."
    return account, server, None


def _terminal_heartbeat(
    message: dict[str, Any],
    store: MT5BridgeStateStore,
    request_id: str,
) -> dict[str, Any]:
    payload = message.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    supplied_session_id = message.get("session_id")

    def apply(state: dict[str, Any], configuration: dict[str, Any], record: ProviderConnectionModel):
        expected_environment = normalize_mt5_environment(getattr(record.environment, "value", record.environment))
        account, server, error = _validate_terminal_identity(payload, configuration, expected_environment)
        if error:
            return (_error(request_id, "heartbeat", error.split(":", 1)[0], error.split(":", 1)[1].strip()), False)

        binding = configuration.get("mt5_terminal_binding")
        if not isinstance(binding, dict):
            # Bind the selected terminal account/server on the first successful
            # heartbeat. Subsequent requests must match this immutable identity.
            configuration["mt5_terminal_binding"] = {
                "account": account,
                "server": server,
                "environment": expected_environment,
                "bound_at": time.time(),
            }

        existing = state.get("session")
        if not isinstance(existing, dict):
            existing = {}
        bridge = configuration.get("bridge")
        if isinstance(bridge, dict) and bridge.get("pairing_state") != "paired":
            bridge["pairing_state"] = "paired"
            configuration["bridge"] = bridge
        # The authenticated terminal heartbeat is the real pairing event.
        # Mark reachability separately from TTL's later evidence verification.
        record.status = "connected"
        record.health = "healthy"
        record.connected = True
        record.updated_at = datetime.utcnow()
        session_id = str(supplied_session_id or existing.get("session_id") or uuid4())
        if supplied_session_id and existing.get("session_id") not in (None, session_id):
            existing = {}

        session = {
            "session_id": session_id,
            "account": account,
            "server": server,
            "environment": expected_environment,
            "terminal": {
                "terminal": payload.get("terminal"),
                "terminal_build": payload.get("terminal_build"),
                "terminal_path": payload.get("terminal_path"),
            },
            "connected": True,
            "last_seen": time.time(),
            "pending": list(existing.get("pending") or []),
            "responses": dict(existing.get("responses") or {}),
        }
        state["session"] = session
        return (_success(request_id, "heartbeat", {
            "session_id": session_id,
            "account": account,
            "server": server,
            "environment": expected_environment,
            "terminal": session["terminal"],
        }), True)

    return store.mutate(apply)


def _terminal_poll(
    message: dict[str, Any],
    store: MT5BridgeStateStore,
    request_id: str,
) -> dict[str, Any]:
    session_id = message.get("session_id")
    deadline = time.monotonic() + TERMINAL_POLL_TIMEOUT_SECONDS
    while True:
        def apply(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
            session = _active_session(state, session_id)
            if session is None:
                return (_error(request_id, "poll", "MT5_SESSION_NOT_FOUND", "The paired MT5 terminal session is not active."), False)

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

            # The EA long-polls continuously. Treat an authenticated poll
            # as liveness evidence too, but persist it only at a bounded
            # cadence. Heartbeat delivery can be delayed by a busy terminal
            # event loop or a long-running WebRequest.
            last_seen = float(session.get("last_seen") or 0)
            if now - last_seen >= SESSION_POLL_TOUCH_INTERVAL_SECONDS:
                session["last_seen"] = now
                return (_success(request_id, "poll", None), True)
            return (_success(request_id, "poll", None), False)

        result = store.mutate(apply)
        if not result.get("ok") or result.get("data") is not None:
            return result
        if time.monotonic() >= deadline:
            return result
        time.sleep(STATE_POLL_INTERVAL_SECONDS)


def _terminal_response(
    message: dict[str, Any],
    store: MT5BridgeStateStore,
    request_id: str,
) -> dict[str, Any]:
    session_id = message.get("session_id")
    payload = message.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    response_request_id = str(payload.get("request_id") or "").strip()
    if not response_request_id:
        return _error(request_id, "response", "MT5_REQUEST_ID_MISSING", "The MT5 response request_id is missing.")

    def apply(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
        session = _active_session(state, session_id)
        if session is None:
            return (_error(request_id, "response", "MT5_SESSION_NOT_FOUND", "The paired MT5 terminal session is not active."), False)

        pending = session.get("pending")
        pending = pending if isinstance(pending, list) else []
        match = next(
            (item for item in pending if isinstance(item, dict) and str((item.get("request") or {}).get("request_id") or "") == response_request_id),
            None,
        )
        if match is None:
            return (_error(request_id, "response", "MT5_PENDING_REQUEST_NOT_FOUND", "No active MT5 command matches this response."), False)

        expected_operation = str((match.get("request") or {}).get("operation") or "")
        if str(payload.get("operation") or "") != expected_operation:
            return (_error(request_id, "response", "MT5_OPERATION_MISMATCH", "The MT5 response operation does not match the command."), False)

        responses = session.get("responses")
        responses = responses if isinstance(responses, dict) else {}
        responses[response_request_id] = copy.deepcopy(payload)
        if len(responses) > MAX_RETAINED_RESPONSES:
            oldest = next(iter(responses))
            responses.pop(oldest, None)
        session["responses"] = responses
        session["pending"] = [item for item in pending if item is not match]
        session["last_seen"] = time.time()
        return (_success(request_id, "response", {"accepted": True, "request_id": response_request_id}), True)

    return store.mutate(apply)


def _client_request(
    message: dict[str, Any],
    store: MT5BridgeStateStore,
    request_id: str,
    operation: str,
) -> dict[str, Any]:
    payload = message.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    requested_session_id = message.get("session_id")

    if operation not in CLIENT_OPERATIONS and operation not in {"handshake", "heartbeat"}:
        return _error(request_id, operation, "MT5_CLIENT_OPERATION_UNSUPPORTED", f"Unsupported MT5 client operation: {operation}")

    def enqueue(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
        session = _active_session(state, requested_session_id)
        if session is None:
            return (_error(request_id, operation, "MT5_TERMINAL_NOT_CONNECTED", "No active MT5 terminal matches this Provider Connection."), False)

        requested_account = str(payload.get("account") or "").strip()
        requested_server = str(payload.get("server") or "").strip()
        if requested_account and requested_account != str(session.get("account") or ""):
            return (_error(request_id, operation, "MT5_ACCOUNT_MISMATCH", "The active MT5 terminal account does not match the requested account."), False)
        if requested_server and requested_server.casefold() != str(session.get("server") or "").casefold():
            return (_error(request_id, operation, "MT5_SERVER_MISMATCH", "The active MT5 terminal server does not match the requested server."), False)

        if operation in {"handshake", "heartbeat"}:
            return (_success(request_id, operation, {
                "session_id": session.get("session_id"),
                "account": session.get("account"),
                "server": session.get("server"),
                "environment": session.get("environment"),
                "terminal": session.get("terminal") or {},
            }), False)

        pending = session.get("pending")
        pending = pending if isinstance(pending, list) else []
        if len(pending) >= MAX_PENDING_COMMANDS:
            return (_error(request_id, operation, "MT5_COMMAND_QUEUE_FULL", "The MT5 terminal already has pending commands. Retry after the current synchronization step completes."), False)

        request = copy.deepcopy(message)
        if any(isinstance(item, dict) and (item.get("request") or {}).get("request_id") == request_id for item in pending):
            return (_success(request_id, operation, {"queued": True, "request_id": request_id}), False)

        pending.append({"request": request, "claimed_at": None, "attempts": 0, "queued_at": time.time()})
        session["pending"] = pending
        return (_success(request_id, operation, {"queued": True, "request_id": request_id}), True)

    queued = store.mutate(enqueue)
    if not queued.get("ok"):
        return queued
    if operation in {"handshake", "heartbeat"}:
        return queued

    deadline = time.monotonic() + CLIENT_RESPONSE_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        def take_response(state: dict[str, Any], _configuration: dict[str, Any], _record: ProviderConnectionModel):
            session = _active_session(state, requested_session_id)
            if session is None:
                return (None, False)
            responses = session.get("responses")
            if not isinstance(responses, dict):
                return (None, False)
            response = responses.pop(request_id, None)
            if response is None:
                # Drop commands that can no longer be delivered after the caller
                # timed out. This also keeps stale queue entries bounded.
                now = time.time()
                pending = session.get("pending")
                pending = pending if isinstance(pending, list) else []
                kept = [item for item in pending if now - float(item.get("queued_at") or now) <= CLIENT_RESPONSE_TIMEOUT_SECONDS * 2]
                if len(kept) != len(pending):
                    session["pending"] = kept
                    return (None, True)
                return (None, False)
            session["responses"] = responses
            return (response, True)

        response = store.mutate(take_response)
        if response is not None:
            response_operation = str(response.get("operation") or "")
            if response_operation != operation:
                return _error(request_id, operation, "MT5_OPERATION_MISMATCH", "The MT5 terminal response operation does not match the request.")
            return {
                "protocol_version": PROTOCOL_VERSION,
                "request_id": request_id,
                "operation": operation,
                "ok": bool(response.get("ok") is True),
                "data": response.get("data"),
                "error": response.get("error"),
            }
        time.sleep(STATE_POLL_INTERVAL_SECONDS)

    return _error(request_id, operation, "MT5_TERMINAL_RESPONSE_TIMEOUT", "The paired MT5 terminal did not complete the requested operation before the bridge timeout.")


def handle_mt5_persistent_bridge_message(
    message: dict[str, Any],
    *,
    authorization: str | None,
    db: Session,
    workspace_id: int,
    connection_id: str,
) -> dict[str, Any]:
    """Route one MT5 message through durable, per-connection state."""
    if not isinstance(message, dict):
        return _error("", "unknown", "MT5_REQUEST_INVALID", "MT5 bridge request must be a JSON object.")

    request_id = str(message.get("request_id") or "")
    operation = str(message.get("operation") or "")
    role = str(message.get("role") or "").strip().lower()
    session_id = message.get("session_id")

    if message.get("protocol_version") != PROTOCOL_VERSION:
        return _error(request_id, operation, "MT5_PROTOCOL_VERSION_UNSUPPORTED", "Unsupported MT5 bridge protocol version.")

    try:
        store = MT5BridgeStateStore(
            db=db,
            workspace_id=workspace_id,
            connection_id=connection_id,
            authorization=authorization,
        )
        if role == "terminal":
            if operation == "heartbeat":
                return _terminal_heartbeat(message, store, request_id)
            if operation == "poll":
                return _terminal_poll(message, store, request_id)
            if operation == "response":
                return _terminal_response(message, store, request_id)
            return _error(request_id, operation, "MT5_TERMINAL_OPERATION_UNSUPPORTED", "Unsupported MT5 terminal operation.")

        if role == "client":
            return _client_request(message, store, request_id, operation)

        return _error(request_id, operation, "MT5_BRIDGE_ROLE_INVALID", "Bridge message role must be 'client' or 'terminal'.")
    except MT5BridgeAuthorizationError:
        # Keep the error deliberately opaque: do not disclose whether the
        # connection, workspace, or pairing record exists.
        return _error(request_id, operation, "MT5_BRIDGE_UNAUTHORIZED", "The MT5 bridge credential is invalid or revoked.")
    except Exception as exc:
        # Do not expose DB details, provider account IDs, or credentials.
        return _error(request_id, operation, "MT5_BRIDGE_INTERNAL_ERROR", "MT5 bridge transport is temporarily unavailable.")
