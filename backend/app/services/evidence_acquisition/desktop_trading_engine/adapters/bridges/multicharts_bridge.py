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
import hmac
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

    # Fail closed: this compatibility transport has no per-connection
    # pairing lookup. It must have an explicit server-side bearer secret.
    configured_token = os.getenv("MULTICHARTS_BRIDGE_TOKEN", "").strip()
    if not configured_token:
        return _multicharts_error(
            request_id=request_id,
            operation=operation,
            code="MULTICHARTS_BRIDGE_NOT_CONFIGURED",
            message="MultiCharts bridge transport is disabled until its server token is configured.",
        )
    expected = f"Bearer {configured_token}"
    if not isinstance(authorization, str) or not hmac.compare_digest(authorization, expected):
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

    @staticmethod
    def _record_account_identity(item: Any) -> tuple[Any, Any]:
        if not isinstance(item, dict):
            return None, None
        account_id = (
            item.get("broker_account_id")
            or item.get("account_id")
            or item.get("account_number")
            or item.get("AccountId")
            or item.get("login")
            or item.get("account")
            or item.get("Account")
        )
        account_name = (
            item.get("account_name")
            or item.get("name")
        )
        return account_id, account_name

    @staticmethod
    def _accounts_from_snapshot(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        accounts = snapshot.get("accounts")
        if isinstance(accounts, list):
            return [dict(item) for item in accounts if isinstance(item, dict)]
        account = snapshot.get("account")
        return [dict(account)] if isinstance(account, dict) else []

    def resolve_account(
        self,
        snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        snapshot = snapshot or self.snapshot()
        accounts = self._accounts_from_snapshot(snapshot)

        if self.account_id:
            target = self.account_id.strip()
            for item in accounts:
                account_id, _ = self._record_account_identity(item)
                if account_id is not None and str(account_id).strip() == target:
                    return item

        if self.account_name:
            target = self.account_name.strip().casefold()
            for item in accounts:
                _, account_name = self._record_account_identity(item)
                if isinstance(account_name, str) and account_name.strip().casefold() == target:
                    return item

        if len(accounts) == 1:
            return accounts[0]

        if len(accounts) > 1:
            raise MultiChartsBridgeProtocolError(
                "MultiCharts exposes multiple native trading accounts but this "
                "TTL connection has no explicit account_id/account_name. "
                "Configure the exact native MultiCharts account before acquiring evidence."
            )

        fallback = snapshot.get("account")
        return dict(fallback) if isinstance(fallback, dict) else None

    def account(self) -> Any:
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)
        if selected is None:
            return snapshot.get("account")
        return selected

    def accounts(self) -> list[dict[str, Any]]:
        return self._accounts_from_snapshot(self.snapshot())

    def account_identity(self) -> dict[str, Any]:
        selected = self.account()
        account_id, account_name = self._record_account_identity(selected)
        return {
            "account_id": account_id,
            "account_name": account_name,
            "account_identity_source": (
                selected.get("account_identity_source")
                if isinstance(selected, dict)
                else None
            ),
            "account_identity_confidence": (
                selected.get("account_identity_confidence")
                if isinstance(selected, dict)
                else "unavailable"
            ),
        }

    def _scope_account_collection(
        self,
        items: Any,
        selected: dict[str, Any],
    ) -> Any:
        if not isinstance(items, list):
            return items
        accounts = self.accounts()
        if len(accounts) <= 1:
            return list(items)

        selected_id, selected_name = self._record_account_identity(selected)
        selected_id = str(selected_id).strip() if selected_id is not None else None
        selected_name = str(selected_name).strip().casefold() if selected_name is not None else None

        scoped: list[Any] = []
        for item in items:
            item_id, item_name = self._record_account_identity(item)
            if item_id is not None and selected_id is not None:
                if str(item_id).strip() == selected_id:
                    scoped.append(item)
                continue
            if item_name is not None and selected_name is not None:
                if str(item_name).strip().casefold() == selected_name:
                    scoped.append(item)
                continue
        return scoped

    def financial(self) -> Any:
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)

        if selected is not None:
            # Build the canonical singular financial surface from the selected
            # provider-native account record whenever those fields are present.
            financial: dict[str, Any] = dict(snapshot.get("financial") or {}) if isinstance(snapshot.get("financial"), dict) else {}
            for key in (
                "broker_account_id", "account_id", "account_name",
                "balance", "equity", "open_pl", "margin",
                "available_to_trade", "currency",
            ):
                if key in selected and selected.get(key) is not None:
                    financial[key] = selected.get(key)
            selected_id, selected_name = self._record_account_identity(selected)
            if selected_id is not None:
                financial["account_id"] = selected_id
            if selected_name is not None:
                financial["account_name"] = selected_name
            financial.setdefault("source", "MULTICHARTS.NATIVE_ACCOUNT")
            return financial

        return snapshot.get("financial")

    def symbols(self) -> Any:
        return self.snapshot().get("symbols", [])

    def prices(self) -> Any:
        return self.snapshot().get("prices", [])

    def orders(self) -> Any:
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)
        return self._scope_account_collection(snapshot.get("orders", []), selected or {}) if selected else snapshot.get("orders", [])

    def executions(self) -> Any:
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)
        return self._scope_account_collection(snapshot.get("executions", []), selected or {}) if selected else snapshot.get("executions", [])

    def deals(self) -> Any:
        snapshot = self.snapshot()
        value = snapshot.get("deals", [])
        if isinstance(value, dict) and value.get("supported") is False:
            return value
        selected = self.resolve_account(snapshot)
        return self._scope_account_collection(value, selected or {}) if selected else value

    def trades(self) -> Any:
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)
        return self._scope_account_collection(snapshot.get("trades", []), selected or {}) if selected else snapshot.get("trades", [])

    def positions(self) -> Any:
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)
        return self._scope_account_collection(snapshot.get("positions", []), selected or {}) if selected else snapshot.get("positions", [])

    def history(self) -> Any:
        snapshot = self.snapshot()
        value = snapshot.get("history", [])
        if isinstance(value, dict) and value.get("supported") is False:
            return value
        selected = self.resolve_account(snapshot)
        return self._scope_account_collection(value, selected or {}) if selected else value

    def activity(self) -> Any:
        # Activity currently represents bridge/runtime state rather than a
        # provider trade ledger. Preserve it as provider-native runtime evidence.
        return self.snapshot().get("activity", [])

    def snapshot_scoped(self) -> dict[str, Any]:
        """Return one internally consistent, account-scoped native snapshot."""
        snapshot = self.snapshot()
        selected = self.resolve_account(snapshot)
        if selected is None:
            raise MultiChartsBridgeProtocolError(
                "MultiCharts did not expose a native trading account for this TTL connection."
            )

        scoped = dict(snapshot)
        scoped["accounts"] = [dict(selected)]
        scoped["account"] = dict(selected)
        scoped["financial"] = self.financial()
        scoped["orders"] = self._scope_account_collection(snapshot.get("orders", []), selected)
        scoped["executions"] = self._scope_account_collection(snapshot.get("executions", []), selected)
        scoped["trades"] = self._scope_account_collection(snapshot.get("trades", []), selected)
        scoped["positions"] = self._scope_account_collection(snapshot.get("positions", []), selected)
        history = snapshot.get("history", [])
        scoped["history"] = (
            history
            if isinstance(history, dict) and history.get("supported") is False
            else self._scope_account_collection(history, selected)
        )

        # Rebuild symbol evidence from the scoped trading records because the
        # native bridge derives symbols from orders/positions. Prices remain
        # provider-native market observations and are therefore not account keyed.
        symbols: dict[str, dict[str, Any]] = {}
        for record in (
            scoped.get("orders", []),
            scoped.get("positions", []),
            scoped.get("executions", []),
            scoped.get("trades", []),
            scoped.get("history", []) if isinstance(scoped.get("history"), list) else [],
        ):
            for item in record:
                if not isinstance(item, dict):
                    continue
                symbol = item.get("symbol") or item.get("Symbol") or item.get("SymbolStr")
                if symbol and str(symbol) not in symbols:
                    symbols[str(symbol)] = {
                        "symbol": str(symbol),
                        "evidence_origin": "provider_native",
                        "source": "MultiCharts scoped native evidence",
                    }
        if symbols:
            scoped["symbols"] = list(symbols.values())
            price_items = []
            for price in snapshot.get("prices", []) if isinstance(snapshot.get("prices"), list) else []:
                if not isinstance(price, dict):
                    continue
                ps = price.get("symbol") or price.get("Symbol") or price.get("name")
                if ps and str(ps) in symbols:
                    price_items.append(price)
            scoped["prices"] = price_items

        scoped["_ttl_scope"] = {
            "provider": "MultiCharts",
            "account_id": self._record_account_identity(selected)[0],
            "account_name": self._record_account_identity(selected)[1],
            "native_account_count": len(self.accounts()),
        }
        return scoped

    def acquire(self) -> dict[str, Any]:
        return self.snapshot_scoped()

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
