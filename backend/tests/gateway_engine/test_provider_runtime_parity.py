from __future__ import annotations

import socket
import time
from unittest.mock import Mock

import pytest

from app.services.evidence_acquisition.gateway_engine.adapters.base_adapter import (
    AdapterState,
)
from app.services.evidence_acquisition.gateway_engine.adapters.fix_adapter import (
    FIXAdapter,
    FIXConfiguration,
    FIXSession,
    FIXSessionState,
)
from app.services.evidence_acquisition.gateway_engine.adapters.rest_adapter import (
    RESTAdapter,
    RESTConfiguration,
)
from app.services.evidence_acquisition.gateway_engine.adapters.websocket_adapter import (
    WebSocketAdapter,
    WebSocketConfiguration,
    WebSocketState,
)


def _fix_frame(message_type: str, fields: dict[str, object]) -> bytes:
    body_fields = {"35": message_type, **fields}
    body = "".join(f"{tag}={value}\x01" for tag, value in body_fields.items()).encode("ascii")
    prefix = f"8=FIX.4.4\x019={len(body)}\x01".encode("ascii")
    checksum = sum(prefix + body) % 256
    return prefix + body + f"10={checksum:03d}\x01".encode("ascii")


def test_fix_session_performs_real_logon_and_tracks_session_state(monkeypatch: pytest.MonkeyPatch) -> None:
    server_logon = _fix_frame(
        "A",
        {
            "34": 1,
            "49": "BROKER",
            "56": "TTL",
            "52": "20261212-09:00:00.000",
            "98": 0,
            "108": 30,
        },
    )

    class FakeSocket:
        def __init__(self) -> None:
            self.inbound = [server_logon]
            self.sent: list[bytes] = []
            self.closed = False

        def settimeout(self, _timeout: float) -> None:
            return None

        def sendall(self, payload: bytes) -> None:
            self.sent.append(payload)

        def recv(self, _size: int) -> bytes:
            if self.inbound:
                return self.inbound.pop(0)
            time.sleep(0.02)
            raise socket.timeout()

        def shutdown(self, _how: int) -> None:
            return None

        def close(self) -> None:
            self.closed = True

    fake_socket = FakeSocket()
    monkeypatch.setattr(
        "app.services.evidence_acquisition.gateway_engine.adapters.fix_adapter.socket.create_connection",
        lambda *_args, **_kwargs: fake_socket,
    )

    adapter = FIXAdapter(
        FIXConfiguration(
            host="fix.example.test",
            port=5001,
            sender_comp_id="TTL",
            target_comp_id="BROKER",
            timeout_seconds=1,
        )
    )
    adapter.initialize()
    adapter.connect()

    assert adapter.is_connected is True
    assert adapter.state == AdapterState.CONNECTED
    assert adapter.session.state == FIXSessionState.ACTIVE
    assert len(fake_socket.sent) == 1
    assert b"35=A\x01" in fake_socket.sent[0]
    assert b"49=TTL\x01" in fake_socket.sent[0]
    assert b"56=BROKER\x01" in fake_socket.sent[0]

    adapter.disconnect()
    assert adapter.is_connected is False
    assert adapter.state == AdapterState.DISCONNECTED
    assert fake_socket.closed is True


def test_fix_session_rejects_non_logon_handshake(monkeypatch: pytest.MonkeyPatch) -> None:
    reject = _fix_frame(
        "5",
        {
            "34": 1,
            "49": "BROKER",
            "56": "TTL",
            "58": "Invalid credentials",
        },
    )

    class FakeSocket:
        def __init__(self) -> None:
            self.inbound = [reject]

        def settimeout(self, _timeout: float) -> None:
            return None

        def sendall(self, _payload: bytes) -> None:
            return None

        def recv(self, _size: int) -> bytes:
            if self.inbound:
                return self.inbound.pop(0)
            raise socket.timeout()

        def shutdown(self, _how: int) -> None:
            return None

        def close(self) -> None:
            return None

    fake_socket = FakeSocket()
    monkeypatch.setattr(
        "app.services.evidence_acquisition.gateway_engine.adapters.fix_adapter.socket.create_connection",
        lambda *_args, **_kwargs: fake_socket,
    )
    session = FIXSession(
        FIXConfiguration(
            host="fix.example.test",
            port=5001,
            sender_comp_id="TTL",
            target_comp_id="BROKER",
            timeout_seconds=1,
        )
    )
    session.connect()
    with pytest.raises(PermissionError, match="logon was not accepted"):
        session.logon()
    session.disconnect()


def test_rest_adapter_requires_successful_http_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = RESTAdapter(
        RESTConfiguration(
            base_url="https://api.example.test",
            health_endpoint="/health",
            snapshot_endpoint="/snapshot",
            timeout=5,
        )
    )
    response = Mock()
    response.raise_for_status.return_value = None
    adapter.session.get = Mock(return_value=response)

    adapter.initialize()
    adapter.connect()

    adapter.session.get.assert_called_once_with(
        "https://api.example.test/health",
        timeout=5,
        verify=True,
    )
    response.close.assert_called_once()
    assert adapter.is_connected is True
    assert adapter.state == AdapterState.CONNECTED

    adapter.disconnect()
    assert adapter.state == AdapterState.DISCONNECTED


def test_rest_adapter_does_not_mark_connected_on_http_failure() -> None:
    adapter = RESTAdapter(
        RESTConfiguration(
            base_url="https://api.example.test",
            health_endpoint="/health",
            timeout=5,
        )
    )
    response = Mock()
    response.raise_for_status.side_effect = RuntimeError("HTTP 401")
    adapter.session.get = Mock(return_value=response)

    with pytest.raises(RuntimeError, match="HTTP 401"):
        adapter.connect()

    assert adapter.is_connected is False
    response.close.assert_called_once()


def test_websocket_adapter_marks_connected_only_after_open_handshake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callbacks: dict[str, object] = {}

    class FakeWebSocketApp:
        def __init__(self, _url: str, **kwargs: object) -> None:
            callbacks.update(kwargs)
            self.sent: list[str] = []
            self.closed = False

        def run_forever(self) -> None:
            on_open = callbacks["on_open"]
            on_open(self)

        def send(self, message: str) -> None:
            self.sent.append(message)

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(
        "app.services.evidence_acquisition.gateway_engine.adapters.websocket_adapter.websocket.WebSocketApp",
        FakeWebSocketApp,
    )
    adapter = WebSocketAdapter(
        WebSocketConfiguration(
            url="wss://stream.example.test",
            subscriptions=[{"op": "subscribe", "channel": "orders"}],
            heartbeat_interval=60,
            connect_timeout_seconds=1,
            reconnect=False,
        )
    )
    adapter.initialize()
    adapter.connect()

    assert adapter.is_connected is True
    assert adapter.connection_state == WebSocketState.ACTIVE
    assert adapter.state == AdapterState.CONNECTED
    assert len(adapter.ws.sent) == 1
    assert '"channel": "orders"' in adapter.ws.sent[0]

    adapter.disconnect()
    assert adapter.is_connected is False
    assert adapter.state == AdapterState.DISCONNECTED


def test_websocket_adapter_fails_closed_when_server_rejects_handshake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeWebSocketApp:
        def __init__(self, _url: str, **kwargs: object) -> None:
            self.callbacks = kwargs

        def run_forever(self) -> None:
            self.callbacks["on_error"](self, RuntimeError("401 unauthorized"))

        def close(self) -> None:
            return None

    monkeypatch.setattr(
        "app.services.evidence_acquisition.gateway_engine.adapters.websocket_adapter.websocket.WebSocketApp",
        FakeWebSocketApp,
    )
    adapter = WebSocketAdapter(
        WebSocketConfiguration(
            url="wss://stream.example.test",
            connect_timeout_seconds=1,
            reconnect=False,
        )
    )

    with pytest.raises(ConnectionError, match="401 unauthorized"):
        adapter.connect()

    assert adapter.is_connected is False
    assert adapter.connection_state == WebSocketState.DISCONNECTED
    assert adapter.state == AdapterState.FAILED


def test_tradestation_close_propagates_session_close_error_and_marks_closed(monkeypatch):
    from app.services.evidence_acquisition.gateway_engine.adapters.tradestation_adapter import (
        TradeStationAdapter,
        TradeStationConfiguration,
        TradeStationState,
    )

    adapter = TradeStationAdapter(
        TradeStationConfiguration(
            client_id="test-client",
            client_secret="test-secret",
            refresh_token="test-refresh",
        )
    )
    close_error = OSError("session close failed")

    def fail_close():
        raise close_error

    monkeypatch.setattr(adapter.session, "close", fail_close)

    with pytest.raises(OSError, match="session close failed") as captured:
        adapter.close()

    assert captured.value is close_error
    assert adapter.state == TradeStationState.CLOSED
    assert adapter.is_connected is False
