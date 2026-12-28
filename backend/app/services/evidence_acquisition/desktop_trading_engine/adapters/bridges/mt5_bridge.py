"""
Trading Truth Layer (TTL)
Universal Evidence Adapter (UEA)

MetaTrader 5 Bridge

Responsibilities
----------------
The MT5 bridge is intentionally thin.

It owns only:

    • endpoint configuration
    • session identity
    • HTTP transport
    • request/response correlation
    • handshake
    • heartbeat
    • connection state
    • provider-operation wrappers

It does NOT own:

    • evidence normalization
    • canonical Desktop models
    • verification decisions
    • translation
    • synchronization
    • business logic

Those responsibilities remain in MT5Adapter and the shared
Desktop Trading Engine.
"""

from __future__ import annotations

import json
import os
import ssl
import hmac
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


class MT5BridgeError(RuntimeError):
    """Base MT5 bridge error."""


class MT5BridgeConnectionError(MT5BridgeError):
    """Raised when the bridge endpoint cannot be reached."""


class MT5BridgeProtocolError(MT5BridgeError):
    """Raised when the bridge response violates the protocol."""


@dataclass
class _PendingBridgeRequest:
    request: dict[str, Any]
    event: threading.Event = field(
        default_factory=threading.Event,
    )
    response: dict[str, Any] | None = None


@dataclass
class _MT5BridgeSession:
    session_id: str
    account: str | None
    server: str | None
    environment: str
    connection_id: str | None = None
    terminal: dict[str, Any] = field(
        default_factory=dict,
    )
    connected: bool = True
    last_seen: float = field(
        default_factory=time.time,
    )
    pending: dict[
        str,
        _PendingBridgeRequest,
    ] = field(
        default_factory=dict,
    )
    poll_event: threading.Event = field(
        default_factory=threading.Event,
    )


_MT5_SESSIONS: dict[
    str,
    _MT5BridgeSession,
] = {}

_MT5_SESSIONS_LOCK = threading.RLock()

_MT5_PAIRINGS: dict[str, dict[str, str]] = {}

_MT5_BRIDGE_WAIT_SECONDS = 12.0
# Terminal-side poll is long-polled so idle MT5 terminals do not hammer the API.
# Must remain below the MT5 WebRequest timeout (10s in TTLBridge.mq4).
_MT5_TERMINAL_POLL_WAIT_SECONDS = 8.0


def register_mt4_pairing(*, pairing_token: str, connection_id: str, workspace_id: int, environment: str) -> None:
    token = str(pairing_token or "").strip()
    if not token:
        return
    normalized = str(environment or "development").strip().lower()
    normalized = {"demo": "development", "sandbox": "development", "paper": "development", "live": "production", "prod": "production"}.get(normalized, normalized)
    with _MT5_SESSIONS_LOCK:
        _MT5_PAIRINGS[token] = {"connection_id": str(connection_id), "workspace_id": str(workspace_id), "environment": normalized}


def unregister_mt4_pairing(
    *,
    pairing_token: str | None = None,
    connection_id: str | None = None,
    workspace_id: int | None = None,
) -> None:
    """Unregister an MT5 pairing, optionally constrained to its owning workspace."""
    expected_workspace_id = None if workspace_id is None else str(int(workspace_id))
    with _MT5_SESSIONS_LOCK:
        if pairing_token:
            token = str(pairing_token).strip()
            context = _MT5_PAIRINGS.get(token)
            if context is not None and (
                expected_workspace_id is None
                or context.get("workspace_id") == expected_workspace_id
            ):
                _MT5_PAIRINGS.pop(token, None)
        if connection_id:
            target = str(connection_id)
            for token, context in list(_MT5_PAIRINGS.items()):
                if (
                    context.get("connection_id") == target
                    and (
                        expected_workspace_id is None
                        or context.get("workspace_id") == expected_workspace_id
                    )
                ):
                    _MT5_PAIRINGS.pop(token, None)


def _pairing_context(authorization: str | None) -> dict[str, str] | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[7:].strip()
    if not token:
        return None
    with _MT5_SESSIONS_LOCK:
        ctx = _MT5_PAIRINGS.get(token)
        return dict(ctx) if ctx else None


def _global_bridge_authorized(authorization: str | None) -> bool:
    configured = os.getenv("MT5_BRIDGE_TOKEN", "").strip()
    if not configured or not authorization:
        return False
    return hmac.compare_digest(authorization, f"Bearer {configured}")


def _bridge_error(
    *,
    request_id: str,
    operation: str,
    code: str,
    message: str,
) -> dict[str, Any]:
    return {
        "protocol_version": MT5Bridge.PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
        },
    }


def _bridge_success(
    *,
    request_id: str,
    operation: str,
    data: Any = None,
) -> dict[str, Any]:
    return {
        "protocol_version": MT5Bridge.PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": True,
        "data": data,
        "error": None,
    }


def _find_mt4_session(
    *,
    session_id: str | None = None,
    account: str | None = None,
    server: str | None = None,
    environment: str | None = None,
    connection_id: str | None = None,
) -> _MT5BridgeSession | None:

    now = time.time()

    with _MT5_SESSIONS_LOCK:

        if session_id:
            session = _MT5_SESSIONS.get(
                session_id
            )

            if session is not None:
                if (
                    now - session.last_seen
                    <= 30.0
                    and (
                        not connection_id
                        or not session.connection_id
                        or session.connection_id == str(connection_id)
                    )
                ):
                    return session

                session.connected = False

        candidates = []

        for session in _MT5_SESSIONS.values():

            if not session.connected:
                continue

            if (
                now - session.last_seen
                > 30.0
            ):
                session.connected = False
                continue

            if (
                account
                and session.account
                and str(session.account)
                != str(account)
            ):
                continue

            if (
                server
                and session.server
                and session.server.lower()
                != str(server).lower()
            ):
                continue

            if (
                environment
                and session.environment
                != environment
            ):
                continue

            if connection_id and session.connection_id and session.connection_id != str(connection_id):
                continue

            candidates.append(session)

        if not candidates:
            return None

        return max(
            candidates,
            key=lambda item: item.last_seen,
        )


def _register_mt4_terminal(
    *,
    request_id: str,
    session_id: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:

    account = payload.get(
        "account"
    )

    server = payload.get(
        "server"
    )

    environment = (
        payload.get(
            "environment",
            "development",
        )
        or "development"
    ).strip().lower()

    pairing = _pairing_context(payload.get("_authorization"))

    if pairing is not None and pairing.get("environment") != (
        environment if environment in {"development", "production"} else {
            "demo": "development",
            "sandbox": "development",
            "paper": "development",
            "live": "production",
            "prod": "production",
        }.get(environment, environment)
    ):
        return _bridge_error(
            request_id=request_id,
            operation="heartbeat",
            code="MT5_BRIDGE_ENVIRONMENT_MISMATCH",
            message="MT5 bridge environment does not match the paired provider connection.",
        )

    with _MT5_SESSIONS_LOCK:

        resolved_session_id = (
            session_id
            or str(uuid4())
        )

        session = _MT5_SESSIONS.get(
            resolved_session_id
        )

        if session is None:
            session = _MT5BridgeSession(
                session_id=resolved_session_id,
                account=(
                    str(account)
                    if account is not None
                    else None
                ),
                server=(
                    str(server)
                    if server is not None
                    else None
                ),
                environment=environment,
                connection_id=(pairing.get("connection_id") if pairing else None),
            )

            _MT5_SESSIONS[
                resolved_session_id
            ] = session

        session.connected = True
        session.last_seen = time.time()

        if account is not None:
            session.account = str(account)

        if server:
            session.server = str(server)

        session.environment = environment

        if pairing is not None:
            session.connection_id = pairing.get("connection_id")

        session.terminal = {
            "terminal": payload.get(
                "terminal"
            ),
            "terminal_build": payload.get(
                "terminal_build"
            ),
            "terminal_path": payload.get(
                "terminal_path"
            ),
        }

    return _bridge_success(
        request_id=request_id,
        operation="heartbeat",
        data={
            "session_id": resolved_session_id,
            "account": session.account,
            "server": session.server,
            "environment": session.environment,
            "terminal": session.terminal,
        },
    )


def _poll_mt4_terminal(
    *,
    request_id: str,
    session_id: str | None,
) -> dict[str, Any]:

    session = _find_mt4_session(
        session_id=session_id,
    )

    if session is None:
        return _bridge_error(
            request_id=request_id,
            operation="poll",
            code="MT5_SESSION_NOT_FOUND",
            message=(
                "MT5 bridge session was not found "
                "or is no longer active."
            ),
        )

    # Long-poll the session instead of returning immediately when there is no
    # command.  This preserves the existing pull transport while removing the
    # 3-second idle HTTP request flood. The MT5 EA holds this request open for
    # up to _MT5_TERMINAL_POLL_WAIT_SECONDS and immediately receives a command
    # when Provider Connection verification/synchronization queues one.
    with _MT5_SESSIONS_LOCK:
        session.last_seen = time.time()

        pending = next(
            iter(
                session.pending.values()
            ),
            None,
        )

        if pending is not None:
            return _bridge_success(
                request_id=request_id,
                operation="poll",
                data=pending.request,
            )

        # Clear while holding the lock so a concurrent command enqueue cannot
        # race with the transition into the wait state.
        session.poll_event.clear()
        poll_event = session.poll_event

    poll_event.wait(
        timeout=_MT5_TERMINAL_POLL_WAIT_SECONDS
    )

    with _MT5_SESSIONS_LOCK:
        session.last_seen = time.time()
        pending = next(
            iter(
                session.pending.values()
            ),
            None,
        )

        if pending is None:
            return _bridge_success(
                request_id=request_id,
                operation="poll",
                data=None,
            )

        return _bridge_success(
            request_id=request_id,
            operation="poll",
            data=pending.request,
        )


def _receive_mt4_response(
    *,
    request_id: str,
    session_id: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:

    session = _find_mt4_session(
        session_id=session_id,
    )

    if session is None:
        return _bridge_error(
            request_id=request_id,
            operation="response",
            code="MT5_SESSION_NOT_FOUND",
            message="MT5 bridge session was not found.",
        )

    response_request_id = payload.get(
        "request_id"
    )

    if not response_request_id:
        return _bridge_error(
            request_id=request_id,
            operation="response",
            code="MT5_REQUEST_ID_MISSING",
            message="MT5 response request_id is missing.",
        )

    with _MT5_SESSIONS_LOCK:

        pending = session.pending.get(
            str(response_request_id)
        )

        if pending is None:
            return _bridge_error(
                request_id=request_id,
                operation="response",
                code="MT5_PENDING_REQUEST_NOT_FOUND",
                message=(
                    "No pending MT5 request exists "
                    f"for {response_request_id}."
                ),
            )

        pending.response = payload
        pending.event.set()

    return _bridge_success(
        request_id=request_id,
        operation="response",
        data={
            "accepted": True,
            "request_id": response_request_id,
        },
    )


def handle_mt5_bridge_message(
    message: dict[str, Any],
    *,
    authorization: str | None = None,
) -> dict[str, Any]:
    """
    Server-side bridge rendezvous handler.

    This function contains transport/session mechanics only.
    It does not acquire, normalize, verify, translate or
    synchronize evidence.
    """

    pairing = _pairing_context(authorization)
    globally_authorized = _global_bridge_authorized(authorization)

    if not globally_authorized and pairing is None:
        return _bridge_error(
            request_id=str(message.get("request_id", "")),
            operation=str(message.get("operation", "unknown")),
            code="MT5_BRIDGE_UNAUTHORIZED",
            message="Invalid MT5 bridge authorization or pairing token.",
        )

    protocol_version = message.get(
        "protocol_version"
    )

    request_id = str(
        message.get(
            "request_id",
            "",
        )
    )

    operation = str(
        message.get(
            "operation",
            "",
        )
    )

    role = str(
        message.get(
            "role",
            "",
        )
    ).lower()

    session_id = message.get(
        "session_id"
    )

    payload = message.get(
        "payload"
    ) or {}

    if protocol_version != MT5Bridge.PROTOCOL_VERSION:
        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_PROTOCOL_VERSION_UNSUPPORTED",
            message=(
                f"Unsupported protocol version: "
                f"{protocol_version!r}"
            ),
        )

    if role == "terminal":

        if operation == "heartbeat":
            registration_payload = dict(payload)
            registration_payload["_authorization"] = authorization
            return _register_mt4_terminal(
                request_id=request_id,
                session_id=(
                    str(session_id)
                    if session_id
                    else None
                ),
                payload=registration_payload,
            )

        if operation == "poll":
            return _poll_mt4_terminal(
                request_id=request_id,
                session_id=(
                    str(session_id)
                    if session_id
                    else None
                ),
            )

        if operation == "response":
            return _receive_mt4_response(
                request_id=request_id,
                session_id=(
                    str(session_id)
                    if session_id
                    else None
                ),
                payload=payload,
            )

        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_TERMINAL_OPERATION_UNSUPPORTED",
            message=(
                f"Unsupported terminal operation: "
                f"{operation}"
            ),
        )

    if role != "client":

        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_BRIDGE_ROLE_INVALID",
            message=(
                "Bridge message role must be "
                "'client' or 'terminal'."
            ),
        )

    account = payload.get(
        "account"
    )

    server = payload.get(
        "server"
    )

    environment = (
        payload.get(
            "environment",
        )
        or "development"
    ).strip().lower()

    session = _find_mt4_session(
        session_id=(
            str(session_id)
            if session_id
            else None
        ),
        account=(
            str(account)
            if account is not None
            else None
        ),
        server=server,
        environment=environment,
        connection_id=(pairing.get("connection_id") if pairing else None),
    )

    if session is None:
        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_TERMINAL_NOT_CONNECTED",
            message=(
                "No active MT5 terminal bridge session "
                "matches the configured account/server."
            ),
        )

    pending = _PendingBridgeRequest(
        request=message,
    )

    with _MT5_SESSIONS_LOCK:
        session.pending[
            request_id
        ] = pending
        session.last_seen = time.time()
        session.poll_event.set()

    completed = pending.event.wait(
        timeout=_MT5_BRIDGE_WAIT_SECONDS
    )

    with _MT5_SESSIONS_LOCK:
        session.pending.pop(
            request_id,
            None,
        )

    if not completed:
        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_TERMINAL_RESPONSE_TIMEOUT",
            message=(
                "The MT5 terminal did not respond "
                "within the bridge timeout."
            ),
        )

    response = pending.response

    if not isinstance(
        response,
        dict,
    ):
        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_TERMINAL_RESPONSE_INVALID",
            message=(
                "The MT5 terminal returned an invalid response."
            ),
        )

    response_operation = response.get(
        "operation"
    )

    if response_operation != operation:
        return _bridge_error(
            request_id=request_id,
            operation=operation,
            code="MT5_OPERATION_MISMATCH",
            message=(
                "MT5 terminal response operation does "
                "not match the requested operation."
            ),
        )

    return {
        "protocol_version": MT5Bridge.PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": bool(
            response.get(
                "ok",
                False,
            )
        ),
        "data": response.get(
            "data"
        ),
        "error": response.get(
            "error"
        ),
    }



class MT5Bridge:

    PROTOCOL_VERSION = "1.0"
    BRIDGE_VERSION = "1.0"

    DEFAULT_LOCAL_ENDPOINT = (
        "http://127.0.0.1:8001/api/evidence-acquisition/mt5-bridge"
    )

    DEFAULT_PRODUCTION_ENDPOINT = os.getenv(
        "MT5_BRIDGE_PRODUCTION_ENDPOINT",
        "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
    )

    OPERATIONS = frozenset(
        {
            "handshake",
            "heartbeat",
            "terminal",
            "user",
            "broker",
            "server",
            "account",
            "financial",
            "symbols",
            "prices",
            "orders",
            "executions",
            "deals",
            "trades",
            "positions",
            "history",
            "activity",
        }
    )

    def __init__(
        self,
        *,
        login: int | str | None = None,
        password: str | None = None,
        server: str | None = None,
        path: str | None = None,
        endpoint: str | None = None,
        environment: str = "development",
        pairing_token: str | None = None,
        workspace_id: int | str | None = None,
        connection_id: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        """
        Construct the MT5 bridge.

        Parameters
        ----------
        login:
            MT5 account/login identifier.

        password:
            Retained for connection-layer compatibility.

            The bridge deliberately does NOT transmit the broker
            password as part of evidence requests.

        server:
            MT5 broker/server identity expected by the connection.

        path:
            MT5 terminal executable/path, where applicable.

        endpoint:
            Optional explicit bridge endpoint.

        environment:
            "development" / "local" or
            "production" / "live".

        pairing_token:
            TTL bridge pairing/session credential.

        timeout:
            HTTP request timeout in seconds.
        """

        self.login_id = (
            str(login)
            if login not in (None, "")
            else None
        )

        self.password = password
        self.server_name = server
        self.path = path

        raw_environment = (
            environment or "development"
        ).strip().lower()

        self.environment = {
            "development": "development",
            "dev": "development",
            "local": "development",
            "demo": "development",
            "sandbox": "development",
            "production": "production",
            "prod": "production",
            "live": "production",
        }.get(
            raw_environment,
            raw_environment,
        )

        self.endpoint = self._resolve_endpoint(
            endpoint
        )

        self.pairing_token = pairing_token
        self.workspace_id = int(workspace_id) if workspace_id not in (None, "") else None
        self.connection_id = str(connection_id).strip() if connection_id else None
        self.timeout = float(timeout)

        self.session_id: str | None = None

        self._connected = False

        self._terminal_identity: dict[str, Any] = {}

        self._last_heartbeat: datetime | None = None

    # ------------------------------------------------------------------
    # Provider / Bridge Identity
    # ------------------------------------------------------------------

    @property
    def version(self) -> str:
        return self.BRIDGE_VERSION

    @property
    def provider(self) -> str:
        return "MetaTrader 5"

    @property
    def connected(self) -> bool:
        return self.is_connected()

    @property
    def terminal_identity(self) -> dict[str, Any]:
        return dict(self._terminal_identity)

    @property
    def last_heartbeat(self) -> datetime | None:
        return self._last_heartbeat

    # ------------------------------------------------------------------
    # Endpoint Configuration
    # ------------------------------------------------------------------

    def _resolve_endpoint(
        self,
        endpoint: str | None,
    ) -> str:
        if endpoint:
            return endpoint.rstrip("/")

        if self.environment in {
            "production",
            "prod",
            "live",
        }:
            production_endpoint = (
                self.DEFAULT_PRODUCTION_ENDPOINT
            )

            if not production_endpoint:
                raise MT5BridgeConnectionError(
                    "MT5 production bridge endpoint is not configured. "
                    "Set MT5_BRIDGE_PRODUCTION_ENDPOINT."
                )

            return production_endpoint.rstrip("/")

        return self.DEFAULT_LOCAL_ENDPOINT.rstrip("/")

    # ------------------------------------------------------------------
    # Protocol Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _utc_now() -> str:
        return datetime.now(UTC).isoformat()

    @staticmethod
    def _request_id() -> str:
        return str(uuid4())

    def _build_request(
        self,
        *,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if operation not in self.OPERATIONS:
            raise MT5BridgeProtocolError(
                f"Unsupported MT5 bridge operation: {operation}"
            )

        return {
            "protocol_version": self.PROTOCOL_VERSION,
            "bridge_version": self.BRIDGE_VERSION,
            "role": "client",
            "request_id": self._request_id(),
            "operation": operation,
            "session_id": self.session_id,
            "timestamp": self._utc_now(),
            "workspace_id": self.workspace_id,
            "connection_id": self.connection_id,
            "payload": payload or {},
        }

    @staticmethod
    def _build_headers(
        *,
        pairing_token: str | None,
    ) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TTL-MT5-Bridge/1.0",
        }

        if pairing_token:
            headers["Authorization"] = (
                f"Bearer {pairing_token}"
            )

        return headers

    # ------------------------------------------------------------------
    # HTTP Transport
    # ------------------------------------------------------------------

    def _post(
        self,
        request_payload: dict[str, Any],
    ) -> dict[str, Any]:
        body = json.dumps(
            request_payload,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

        request = urllib.request.Request(
            self.endpoint,
            data=body,
            headers=self._build_headers(
                pairing_token=self.pairing_token,
            ),
            method="POST",
        )

        context = None

        if self.endpoint.startswith("https://"):
            context = ssl.create_default_context()

        try:
            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
                context=context,
            ) as response:

                raw = response.read()

        except urllib.error.HTTPError as exc:
            try:
                raw_error = exc.read().decode(
                    "utf-8",
                    errors="replace",
                )
            except Exception:
                raw_error = ""

            raise MT5BridgeConnectionError(
                "MT5 bridge HTTP error "
                f"{exc.code}: {raw_error}"
            ) from exc

        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
        ) as exc:

            raise MT5BridgeConnectionError(
                "Unable to reach MT5 bridge endpoint "
                f"{self.endpoint}: {exc}"
            ) from exc

        try:
            response_payload = json.loads(
                raw.decode("utf-8")
            )
        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:

            raise MT5BridgeProtocolError(
                "MT5 bridge returned invalid JSON."
            ) from exc

        if not isinstance(
            response_payload,
            dict,
        ):
            raise MT5BridgeProtocolError(
                "MT5 bridge response must be a JSON object."
            )

        return response_payload

    # ------------------------------------------------------------------
    # Response Validation
    # ------------------------------------------------------------------

    def _validate_response(
        self,
        *,
        request_payload: dict[str, Any],
        response_payload: dict[str, Any],
    ) -> dict[str, Any]:

        request_id = request_payload.get(
            "request_id"
        )

        response_request_id = (
            response_payload.get("request_id")
        )

        if (
            request_id is not None
            and response_request_id != request_id
        ):
            raise MT5BridgeProtocolError(
                "MT5 bridge response request_id does "
                "not match the request."
            )

        protocol_version = (
            response_payload.get(
                "protocol_version"
            )
        )

        if protocol_version != self.PROTOCOL_VERSION:
            raise MT5BridgeProtocolError(
                "Unsupported MT5 bridge protocol version: "
                f"{protocol_version!r}"
            )

        operation = request_payload.get(
            "operation"
        )

        response_operation = (
            response_payload.get("operation")
        )

        if response_operation != operation:
            raise MT5BridgeProtocolError(
                "MT5 bridge response operation does "
                "not match the request."
            )

        ok = response_payload.get("ok")

        if ok is not True:
            error = response_payload.get(
                "error"
            )

            if isinstance(error, dict):
                code = error.get(
                    "code",
                    "MT5_BRIDGE_ERROR",
                )
                message = error.get(
                    "message",
                    "MT5 bridge request failed.",
                )
            else:
                code = "MT5_BRIDGE_ERROR"
                message = (
                    str(error)
                    if error is not None
                    else "MT5 bridge request failed."
                )

            raise MT5BridgeProtocolError(
                f"{code}: {message}"
            )

        return response_payload

    # ------------------------------------------------------------------
    # Generic Request
    # ------------------------------------------------------------------

    def request(
        self,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        """
        Execute one MT5 bridge operation.

        This method performs no canonical evidence mapping.
        It only handles bridge transport and protocol validation.
        """

        request_payload = self._build_request(
            operation=operation,
            payload=payload,
        )

        response_payload = self._post(
            request_payload
        )

        validated = self._validate_response(
            request_payload=request_payload,
            response_payload=response_payload,
        )

        return validated.get("data")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """
        Establish the logical MT5 bridge session.

        The MT5 terminal itself remains responsible for its
        broker authentication.
        """

        handshake_payload = {
            "account": self.login_id,
            "server": self.server_name,
            "terminal_path": self.path,
            "environment": self.environment,
            "bridge_version": self.BRIDGE_VERSION,
        }

        data = self.request(
            "handshake",
            handshake_payload,
        )

        if data is not None and not isinstance(
            data,
            dict,
        ):
            raise MT5BridgeProtocolError(
                "MT5 handshake data must be an object."
            )

        data = data or {}

        session_id = data.get(
            "session_id"
        )

        if not session_id:
            raise MT5BridgeProtocolError(
                "MT5 bridge handshake did not "
                "return a session_id."
            )

        self.session_id = str(
            session_id
        )

        self._terminal_identity = dict(
            data
        )

        self._connected = True

        self._last_heartbeat = (
            datetime.now(UTC)
        )

    def disconnect(self) -> None:
        """
        Terminate the logical bridge session.

        A remote disconnect operation is optional in the
        protocol. Local session state is always cleared.
        """

        if self.session_id:
            try:
                self.request(
                    "heartbeat",
                    {
                        "state": "disconnecting",
                    },
                )
            except MT5BridgeError:
                # Local teardown should not mask the original
                # disconnect request.
                pass

        self.session_id = None
        self._connected = False
        self._terminal_identity = {}
        self._last_heartbeat = None

    def is_connected(self) -> bool:
        """Check the persisted terminal session, not only the cached client flag."""
        if not self._connected or not self.session_id:
            return False
        try:
            self.heartbeat()
            return True
        except MT5BridgeError:
            # The remote session may have expired while this API process kept
            # its adapter in memory. Drop that stale local identity so the
            # Provider Connections lifecycle can re-establish it cleanly.
            self.session_id = None
            self._connected = False
            self._terminal_identity = {}
            self._last_heartbeat = None
            return False

    # ------------------------------------------------------------------
    # Heartbeat
    # ------------------------------------------------------------------

    def heartbeat(self) -> dict[str, Any]:
        if not self._connected:
            raise MT5BridgeConnectionError(
                "MT5 bridge is not connected."
            )

        data = self.request(
            "heartbeat",
            {
                "account": self.login_id,
                "server": self.server_name,
                "environment": self.environment,
            },
        )

        if not isinstance(data, dict):
            raise MT5BridgeProtocolError("MT5 heartbeat response must contain the active session.")

        returned_session_id = str(data.get("session_id") or "")
        if not returned_session_id or returned_session_id != str(self.session_id or ""):
            raise MT5BridgeProtocolError("MT5 heartbeat response does not match the active terminal session.")

        self._last_heartbeat = datetime.now(UTC)
        return data

    # ------------------------------------------------------------------
    # Provider Evidence Operations
    #
    # These methods intentionally return raw bridge data.
    # MT5Adapter owns canonicalization.
    # ------------------------------------------------------------------

    def terminal(self) -> Any:
        return self.request("terminal")

    def user(self) -> Any:
        return self.request("user")

    def broker(self) -> Any:
        return self.request("broker")

    def server(self) -> Any:
        return self.request("server")

    def account(self) -> Any:
        return self.request("account")

    def financial(self) -> Any:
        return self.request("financial")

    def symbols(self) -> Any:
        return self.request("symbols")

    def prices(self) -> Any:
        return self.request("prices")

    def orders(self) -> Any:
        return self.request("orders")

    def executions(self) -> Any:
        return self.request("executions")

    def deals(self) -> Any:
        return self.request("deals")

    def trades(self) -> Any:
        return self.request("trades")

    def positions(self) -> Any:
        return self.request("positions")

    def history(self) -> Any:
        return self.request("history")

    def activity(self) -> Any:
        return self.request("activity")

__all__ = ["MT5Bridge", "MT5BridgeError", "MT5BridgeConnectionError", "MT5BridgeProtocolError", "handle_mt5_bridge_message", "register_mt4_pairing", "unregister_mt4_pairing"]
