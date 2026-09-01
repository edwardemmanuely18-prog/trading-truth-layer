"""
Trading Truth Layer
MultiCharts Desktop Bridge

Thin transport/session client.

This client intentionally does NOT:
    - normalize evidence
    - canonicalize evidence
    - verify evidence
    - synchronize evidence
    - implement business logic

Those responsibilities remain in MultiChartsAdapter
and the shared Desktop Trading Engine.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


# ============================================================================
# Backend rendezvous compatibility handler
# ============================================================================

MULTICHARTS_PROTOCOL_VERSION = "1.0"


def _multicharts_success(
    *,
    request_id: str,
    operation: str,
    data: Any = None,
) -> dict[str, Any]:
    return {
        "protocol_version": MULTICHARTS_PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": True,
        "data": data,
        "error": None,
    }


def _multicharts_error(
    *,
    request_id: str,
    operation: str,
    code: str,
    message: str,
) -> dict[str, Any]:
    return {
        "protocol_version": MULTICHARTS_PROTOCOL_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": False,
        "data": None,
        "error": {
            "code": code,
            "message": message,
        },
    }


def handle_multicharts_bridge_message(
    message: dict[str, Any],
    *,
    authorization: str | None = None,
) -> dict[str, Any]:
    """
    Transport/session compatibility endpoint for the backend.

    The active MultiCharts integration is a local pull bridge: the native
    MultiCharts study exposes evidence on http://127.0.0.1:17842 and the
    Python client consumes it directly. The backend endpoint remains available
    because the canonical Evidence Acquisition router imports this handler.

    No evidence normalization, canonicalization, verification, or
    synchronization is performed here.
    """
    if not isinstance(message, dict):
        return _multicharts_error(
            request_id="",
            operation="unknown",
            code="MULTICHARTS_REQUEST_INVALID",
            message="MultiCharts bridge request must be a JSON object.",
        )

    request_id = str(message.get("request_id") or "")
    operation = str(message.get("operation") or "unknown")
    role = str(message.get("role") or "client").lower()
    protocol_version = message.get("protocol_version")

    if protocol_version != MULTICHARTS_PROTOCOL_VERSION:
        return _multicharts_error(
            request_id=request_id,
            operation=operation,
            code="MULTICHARTS_PROTOCOL_VERSION_UNSUPPORTED",
            message=(
                "Unsupported MultiCharts bridge protocol version: "
                f"{protocol_version!r}"
            ),
        )

    # Optional bearer-token enforcement matches the other desktop bridge
    # transport handlers without coupling the local client to authentication.
    configured_token = os.getenv("MULTICHARTS_BRIDGE_TOKEN", "").strip()
    if configured_token:
        expected = f"Bearer {configured_token}"
        if authorization != expected:
            return _multicharts_error(
                request_id=request_id,
                operation=operation,
                code="MULTICHARTS_BRIDGE_UNAUTHORIZED",
                message="Invalid MultiCharts bridge authorization.",
            )

    if operation == "debug_state":
        return _multicharts_success(
            request_id=request_id,
            operation=operation,
            data={
                "mode": "local_pull",
                "native_endpoint": MultiChartsBridge.DEFAULT_LOCAL_ENDPOINT,
                "connected_sessions": 0,
                "active": True,
            },
        )

    if role == "terminal":
        if operation in {"heartbeat", "handshake"}:
            return _multicharts_success(
                request_id=request_id,
                operation=operation,
                data={
                    "state": "active",
                    "mode": "local_pull",
                    "native_endpoint": MultiChartsBridge.DEFAULT_LOCAL_ENDPOINT,
                },
            )

        return _multicharts_error(
            request_id=request_id,
            operation=operation,
            code="MULTICHARTS_TERMINAL_OPERATION_UNSUPPORTED",
            message=(
                "The MultiCharts native bridge is pull-based and does not "
                "use backend terminal rendezvous operations for evidence. "
                f"Operation {operation!r} is therefore unsupported here."
            ),
        )

    return _multicharts_error(
        request_id=request_id,
        operation=operation,
        code="MULTICHARTS_BRIDGE_OPERATION_UNSUPPORTED",
        message=(
            "MultiCharts bridge transport is provided by the local native "
            "endpoint at http://127.0.0.1:17842. "
            f"Backend rendezvous operation {operation!r} is unsupported."
        ),
    )


class MultiChartsBridgeError(RuntimeError):
    """Base MultiCharts bridge error."""


class MultiChartsBridgeConnectionError(
    MultiChartsBridgeError
):
    """Raised when the MultiCharts bridge cannot be reached."""


class MultiChartsBridgeProtocolError(
    MultiChartsBridgeError
):
    """Raised when the MultiCharts bridge violates the protocol."""


class MultiChartsBridge:
    PROTOCOL_VERSION = "1.0"
    BRIDGE_VERSION = "5.0"

    DEFAULT_LOCAL_ENDPOINT = (
        "http://127.0.0.1:17842"
    )

    OPERATIONS = frozenset(
        {
            "health",
            "handshake",
            "bridge",
            "heartbeat",
            "terminal",
            "user",
            "broker",
            "server",
            "profiles",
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
            "snapshot",
            "diagnostics",
        }
    )

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        timeout: float = 15.0,
        account_id: str | None = None,
        account_name: str | None = None,
        environment: str = "development",
        verify_tls: bool = True,
    ) -> None:
        self.endpoint = (
            endpoint
            or os.getenv(
                "MULTICHARTS_BRIDGE_ENDPOINT",
                self.DEFAULT_LOCAL_ENDPOINT,
            )
        ).rstrip("/")

        self.timeout = float(timeout)
        self.account_id = (
            str(account_id)
            if account_id not in (None, "")
            else None
        )
        self.account_name = (
            str(account_name)
            if account_name not in (None, "")
            else None
        )
        self.environment = (
            environment or "development"
        ).strip().lower()

        self.verify_tls = bool(verify_tls)

        self.session_id: str | None = None
        self._connected = False
        self._terminal_identity: dict[str, Any] = {}
        self._last_heartbeat: datetime | None = None

    @property
    def version(self) -> str:
        return str(
            self._terminal_identity.get(
                "bridge_version"
            )
            or self.BRIDGE_VERSION
        )

    def connect(self) -> None:
        data = self.request("handshake")

        if not isinstance(data, dict):
            raise MultiChartsBridgeProtocolError(
                "MultiCharts handshake data must be an object."
            )

        session_id = data.get("session_id")

        if not session_id:
            raise MultiChartsBridgeProtocolError(
                "MultiCharts bridge handshake did not "
                "return a session_id."
            )

        self.session_id = str(session_id)
        self._terminal_identity = dict(data)
        self._connected = True
        self._last_heartbeat = datetime.now(UTC)

    def disconnect(self) -> None:
        self.session_id = None
        self._connected = False
        self._terminal_identity = {}
        self._last_heartbeat = None

    def is_connected(self) -> bool:
        if not self._connected:
            return False

        try:
            data = self.request("heartbeat")
            return (
                isinstance(data, dict)
                and data.get("state") == "active"
            )
        except MultiChartsBridgeError:
            self._connected = False
            return False

    def heartbeat(self) -> dict[str, Any]:
        if not self._connected:
            raise MultiChartsBridgeConnectionError(
                "MultiCharts bridge is not connected."
            )

        data = self.request("heartbeat")

        self._last_heartbeat = datetime.now(UTC)

        return (
            data
            if isinstance(data, dict)
            else {}
        )

    def health(self) -> Any:
        return self.request("health")

    def bridge_info(self) -> Any:
        return self.request("bridge")

    def terminal(self) -> Any:
        return self.request("terminal")

    def user(self) -> Any:
        return self.request("user")

    def broker(self) -> Any:
        return self.request("broker")

    def server(self) -> Any:
        return self.request("server")

    def profiles(self) -> Any:
        return self.request("profiles")

    def account(self) -> Any:
        return self.request("account")

    def account_identity(self) -> dict[str, Any]:
        """
        Resolve provider-native account identity.

        The MultiCharts adapter remains authoritative only when the
        terminal exposes the identity. This method does not substitute
        configured TTL account values as evidence.
        """
        data = self.account()

        if not isinstance(data, dict):
            return {
                "account_id": None,
                "account_identity_source": None,
                "account_identity_confidence": "unavailable",
            }

        account_id = data.get(
            "broker_account_id"
        )

        return {
            "account_id": account_id,
            "account_identity_source": data.get(
                "account_identity_source"
            ),
            "account_identity_confidence": data.get(
                "account_identity_confidence"
            ),
        }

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

    def snapshot(self) -> Any:
        return self.request("snapshot")

    def diagnostics(self) -> Any:
        return self.request("diagnostics")

    def acquire(self) -> dict[str, Any]:
        """
        Acquire the complete native MultiCharts evidence snapshot.

        The bridge remains transport-only: normalization, canonicalization,
        verification, and synchronization remain in the adapter/shared engine.
        """
        data = self.snapshot()

        if not isinstance(data, dict):
            raise MultiChartsBridgeProtocolError(
                "MultiCharts snapshot must be a JSON object."
            )

        return data

    def fetch_evidence_snapshot(
        self,
    ) -> dict[str, Any]:
        """
        Explicit provider-native snapshot acquisition boundary.
        """
        return self.acquire()

    def request(
        self,
        operation: str,
    ) -> Any:
        """
        Execute one provider operation.

        All acquisition remains inside the MultiCharts native bridge.
        This client only transports the response.
        """
        operation = str(operation).strip().lower()

        if operation not in self.OPERATIONS:
            raise MultiChartsBridgeProtocolError(
                f"Unsupported MultiCharts bridge operation: "
                f"{operation}"
            )

        request_id = str(uuid4())

        params = {
            "request_id": request_id,
        }

        if self.session_id:
            params["session_id"] = self.session_id

        query = urllib.parse.urlencode(params)

        url = (
            f"{self.endpoint}/v1/"
            f"{operation}?{query}"
        )

        request = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Accept": "application/json",
                "User-Agent":
                    "TTL-MultiCharts-Bridge/5.0",
            },
        )

        try:
            context = None

            if url.lower().startswith("https://"):
                context = ssl.create_default_context()

                if not self.verify_tls:
                    context.check_hostname = False
                    context.verify_mode = (
                        ssl.CERT_NONE
                    )

            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
                context=context,
            ) as response:
                raw = response.read().decode(
                    "utf-8"
                )

        except urllib.error.HTTPError as exc:
            try:
                body = exc.read().decode(
                    "utf-8",
                    errors="replace",
                )
            except Exception:
                body = ""

            raise MultiChartsBridgeConnectionError(
                "MultiCharts bridge returned HTTP "
                f"{exc.code}: {body}"
            ) from exc

        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
        ) as exc:
            raise MultiChartsBridgeConnectionError(
                "Unable to reach MultiCharts bridge "
                f"at {self.endpoint}: {exc}"
            ) from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MultiChartsBridgeProtocolError(
                "MultiCharts bridge returned invalid JSON."
            ) from exc

        if not isinstance(payload, dict):
            raise MultiChartsBridgeProtocolError(
                "MultiCharts bridge response must be an object."
            )

        response_request_id = payload.get(
            "request_id"
        )

        if response_request_id != request_id:
            raise MultiChartsBridgeProtocolError(
                "MultiCharts bridge response request_id "
                "does not match the request."
            )

        response_operation = payload.get(
            "operation"
        )

        if response_operation != operation:
            raise MultiChartsBridgeProtocolError(
                "MultiCharts bridge response operation "
                "does not match the requested operation."
            )

        if not payload.get("ok", False):
            error = payload.get("error") or {}
            raise MultiChartsBridgeProtocolError(
                str(
                    error.get(
                        "message",
                        "MultiCharts bridge operation failed.",
                    )
                )
            )

        return payload.get("data")

    def fetch_evidence_snapshot(
        self,
    ) -> dict[str, Any]:
        """
        Convenience method for the shared Desktop Trading Engine.

        No normalization is performed here.
        """
        data = self.snapshot()

        if not isinstance(data, dict):
            raise MultiChartsBridgeProtocolError(
                "MultiCharts snapshot must be an object."
            )

        return data
