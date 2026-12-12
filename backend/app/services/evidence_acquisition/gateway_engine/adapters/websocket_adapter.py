"""
Trading Truth Layer (TTL)

Gateway Engine

Generic WebSocket Adapter

Canonical provider-agnostic WebSocket transport adapter.
"""

from __future__ import annotations

import json
import threading
import time

from dataclasses import dataclass
from dataclasses import field
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Callable
from typing import Dict
from typing import List
from typing import Optional

import websocket

from ..models import (
    GatewayType,
)

from ..registry import (
    ProviderDescriptor,
)

from .base_adapter import (
    BaseGatewayAdapter,
)


# ============================================================================
# Canonical Snapshot
# ============================================================================


@dataclass(slots=True)
class WebSocketSnapshot:

    gateways: List[Dict[str, Any]]

    messages: List[Any]

    errors: List[Any]


# ============================================================================
# Configuration
# ============================================================================


@dataclass(slots=True)
class WebSocketConfiguration:

    url: str

    headers: Dict[str, str] = field(
        default_factory=dict,
    )

    subscriptions: List[Dict[str, Any]] = field(
        default_factory=list,
    )

    heartbeat_interval: int = 30

    reconnect: bool = True

    reconnect_delay: int = 5

    connect_timeout_seconds: float = 15.0

    provider_name: str = "websocket"

    environment: str = "stream"


# ============================================================================
# Runtime State
# ============================================================================


class WebSocketState(str, Enum):

    DISCONNECTED = "disconnected"

    CONNECTING = "connecting"

    ACTIVE = "active"

    CLOSED = "closed"


# ============================================================================
# Adapter
# ============================================================================


class WebSocketAdapter(BaseGatewayAdapter):

    def __init__(

        self,

        configuration: WebSocketConfiguration,

    ):

        super().__init__(

            provider_name=configuration.provider_name,

            gateway_type=GatewayType.WEBSOCKET,

        )

        self.provider = ProviderDescriptor(

            provider_name=configuration.provider_name,

            gateway_type=GatewayType.WEBSOCKET,

            display_name="Generic WebSocket",

            vendor="Trading Truth Layer",

            version="1.0",

        )

        self.configuration = configuration

        # Keep the BaseGatewayAdapter lifecycle state separate from the
        # WebSocket transport state; mark_connected() owns self.state.
        self.connection_state = WebSocketState.DISCONNECTED

        self.ws: Optional[websocket.WebSocketApp] = None

        self.messages: List[Any] = []

        self.errors: List[Any] = []

        self.callbacks: List[Callable] = []

        self._running = False
        self._open_event = threading.Event()
        self._heartbeat_stop = threading.Event()
        self._connection_error: str | None = None
        self._reconnect_thread: Optional[threading.Thread] = None
        self._heartbeat_thread: Optional[threading.Thread] = None

        self.connected_at: Optional[datetime] = None


# ============================================================================
# Lifecycle
# ============================================================================


    def initialize(
        self,
    ) -> None:

        self.mark_initialized()


    def connect(self) -> None:
        if self.is_connected:
            return

        self.connection_state = WebSocketState.CONNECTING
        self._connection_error = None
        self._open_event.clear()
        self._heartbeat_stop.clear()
        self._running = True

        ws = websocket.WebSocketApp(
            self.configuration.url,
            header=self.configuration.headers,
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )
        self.ws = ws

        runner = threading.Thread(
            target=ws.run_forever,
            name=f"ttl-websocket-{self.provider_name}",
            daemon=True,
        )
        runner.start()

        timeout = max(1.0, float(self.configuration.connect_timeout_seconds))
        if not self._open_event.wait(timeout=timeout) or not self.is_connected:
            reason = self._connection_error or (
                f"WebSocket handshake did not open within {timeout:g} seconds."
            )
            self._running = False
            self._heartbeat_stop.set()
            try:
                ws.close()
            except Exception:
                pass
            self.connection_state = WebSocketState.DISCONNECTED
            self.mark_failed(reason)
            raise ConnectionError(reason)

        self._start_heartbeat()

    def disconnect(self) -> None:
        self._running = False
        self._heartbeat_stop.set()
        self._open_event.set()

        ws, self.ws = self.ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception as exc:
                self.errors.append(f"WebSocket close failed: {str(exc)[:300]}")

        self.connection_state = WebSocketState.DISCONNECTED
        self.mark_disconnected()



# ============================================================================
# Internal Events
# ============================================================================


    def _on_open(self, ws) -> None:
        try:
            for subscription in self.configuration.subscriptions:
                ws.send(json.dumps(subscription))
        except Exception as exc:
            self._connection_error = (
                f"WebSocket subscription initialization failed: {str(exc)[:300]}"
            )
            self.errors.append(self._connection_error)
            self.connection_state = WebSocketState.DISCONNECTED
            self.mark_disconnected()
            self._open_event.set()
            try:
                ws.close()
            except Exception:
                pass
            return

        self.connection_state = WebSocketState.ACTIVE
        self.connected_at = datetime.utcnow()
        self.mark_connected()
        self._open_event.set()

    def _on_message(

        self,

        ws,

        message,

    ):

        try:

            data = json.loads(

                message,

            )

        except Exception:

            data = message

        normalized = self._normalize(

            data,

        )

        self.messages.append(

            normalized,

        )

        for callback in self.callbacks:

            callback(

                normalized,

            )


    def _on_error(self, ws, error) -> None:
        safe_error = str(error)[:500]
        self._connection_error = safe_error
        self.errors.append(safe_error)
        if not self.is_connected:
            self.connection_state = WebSocketState.DISCONNECTED
        self._open_event.set()


    def _on_close(self, ws, status, message) -> None:
        self.connection_state = WebSocketState.DISCONNECTED
        self.mark_disconnected()
        self._open_event.set()

        if self.configuration.reconnect and self._running:
            self._schedule_reconnect()

    def _schedule_reconnect(self) -> None:
        if self._reconnect_thread is not None and self._reconnect_thread.is_alive():
            return

        self._reconnect_thread = threading.Thread(
            target=self._reconnect_loop,
            name=f"ttl-websocket-reconnect-{self.provider_name}",
            daemon=True,
        )
        self._reconnect_thread.start()

    def _reconnect_loop(self) -> None:
        while self._running and self.configuration.reconnect and not self.is_connected:
            if self._heartbeat_stop.wait(
                timeout=max(1, int(self.configuration.reconnect_delay))
            ):
                return
            if not self._running:
                return
            try:
                self.connect()
            except Exception as exc:
                self.errors.append(f"WebSocket reconnect failed: {str(exc)[:300]}")


# ============================================================================
# Public API
# ============================================================================


    def subscribe(

        self,

        payload: Dict[str, Any],

    ) -> None:

        if self.ws:

            self.ws.send(

                json.dumps(

                    payload,

                )

            )


    def send(

        self,

        payload: Dict[str, Any],

    ) -> None:

        if self.ws:

            self.ws.send(

                json.dumps(

                    payload,

                )

            )


    def register_callback(

        self,

        callback: Callable,

    ) -> None:

        self.callbacks.append(

            callback,

        )


# ============================================================================
# Heartbeat
# ============================================================================


    def _heartbeat_loop(self) -> None:
        interval = max(5, int(self.configuration.heartbeat_interval))
        while self._running and self.is_connected:
            if self._heartbeat_stop.wait(timeout=interval):
                return
            if not self._running or not self.is_connected:
                return
            try:
                self.send({"type": "ping"})
            except Exception as exc:
                self.errors.append(f"WebSocket heartbeat failed: {str(exc)[:300]}")
                return


    def _start_heartbeat(

        self,

    ) -> None:

        self._heartbeat_thread = threading.Thread(

            target=self._heartbeat_loop,

            daemon=True,

        )

        self._heartbeat_thread.start()


# ============================================================================
# Normalization
# ============================================================================


    @staticmethod
    def _normalize(

        value,

    ):

        if value is None:

            return None

        if isinstance(

            value,

            dict,

        ):

            return {

                k: WebSocketAdapter._normalize(v)

                for k, v in value.items()

            }

        if isinstance(

            value,

            list,

        ):

            return [

                WebSocketAdapter._normalize(v)

                for v in value

            ]

        if hasattr(

            value,

            "__dict__",

        ):

            return {

                k: WebSocketAdapter._normalize(v)

                for k, v in vars(value).items()

            }

        return value


# ============================================================================
# Canonical Snapshot Acquisition
# ============================================================================


    def _collect_snapshot(

        self,

    ) -> WebSocketSnapshot:

        return WebSocketSnapshot(

            gateways=[

                {

                    "provider": self.provider_name,

                    "gateway_type": self.gateway_type.value,

                    "environment": self.configuration.environment,

                    "connected": self.is_connected,

                    "transport": "websocket",

                    "protocol": "ws",

                }

            ],

            messages=list(

                self.messages,

            ),

            errors=list(

                self.errors,

            ),

        )


# ============================================================================
# Public Acquisition
# ============================================================================


    def acquire(

        self,

    ) -> WebSocketSnapshot:

        try:

            snapshot = self._collect_snapshot()

            self.record_acquisition()

            return snapshot

        except Exception as exc:

            self.record_failure(

                exc,

            )

            raise


# ============================================================================
# Capabilities
# ============================================================================


    def capabilities(
        self,
    ) -> Dict[str, Any]:

        capabilities = super().capabilities()

        capabilities.update(

            {

                "provider_name": self.provider_name,

                "gateway_type": self.gateway_type.value,

                "websocket": True,

                "streaming": True,

                "subscriptions": True,

                "heartbeat": True,

                "reconnect": True,

                "callbacks": True,

                "provider_agnostic": True,

                "gateway": True,

            }

        )

        return capabilities


# ============================================================================
# Diagnostics
# ============================================================================


    def diagnostics(
        self,
    ) -> Dict[str, Any]:

        diagnostics = super().diagnostics()

        diagnostics["websocket"] = {

            "provider": self.provider_name,

            "url": self.configuration.url,

            "environment": self.configuration.environment,

            "connection_state": self.connection_state.value,

            "connected": self.is_connected,

            "heartbeat_interval": self.configuration.heartbeat_interval,

            "reconnect": self.configuration.reconnect,

            "reconnect_delay": self.configuration.reconnect_delay,

            "messages": len(self.messages),

            "callbacks": len(self.callbacks),

            "errors": len(self.errors),

        }

        return diagnostics


# ============================================================================
# Cleanup
# ============================================================================


    def close(
        self,
    ) -> None:

        if self.is_connected:

            self.disconnect()

        self.mark_closed()


# ============================================================================
# Public Exports
# ============================================================================


__all__ = [

    "WebSocketSnapshot",

    "WebSocketConfiguration",

    "WebSocketState",

    "WebSocketAdapter",

]