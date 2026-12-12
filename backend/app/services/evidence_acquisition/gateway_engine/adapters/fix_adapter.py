"""Canonical read-only FIX session adapter for the Gateway Engine.

The adapter establishes and authenticates a FIX session. It does not submit,
replace, cancel, or otherwise mutate provider orders.
"""
from __future__ import annotations

import socket
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from ..models import GatewayType
from ..registry import ProviderDescriptor
from .base_adapter import BaseGatewayAdapter

SOH = "\x01"
SOH_BYTES = b"\x01"


class FIXMessageType:
    HEARTBEAT = "0"
    TEST_REQUEST = "1"
    RESEND_REQUEST = "2"
    REJECT = "3"
    SEQUENCE_RESET = "4"
    LOGOUT = "5"
    LOGON = "A"


class FIXApplicationMessageType:
    EXECUTION_REPORT = "8"
    ORDER_CANCEL_REJECT = "9"
    MARKET_DATA_SNAPSHOT = "W"
    MARKET_DATA_INCREMENTAL = "X"
    POSITION_REPORT = "AP"
    COLLATERAL_REPORT = "BA"
    SECURITY_LIST = "y"


class FIXSessionState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    LOGGING_ON = "logging_on"
    ACTIVE = "active"
    RECOVERING = "recovering"
    LOGGING_OUT = "logging_out"
    CLOSED = "closed"


@dataclass(slots=True)
class FIXConfiguration:
    host: str
    port: int
    sender_comp_id: str
    target_comp_id: str
    begin_string: str = "FIX.4.4"
    heartbeat_interval: int = 30
    username: str | None = None
    password: str | None = None
    timeout_seconds: float = 15.0


@dataclass(slots=True)
class FIXSnapshot:
    gateways: list[dict[str, Any]] = field(default_factory=list)
    accounts: list[dict[str, Any]] = field(default_factory=list)
    instruments: list[dict[str, Any]] = field(default_factory=list)
    positions: list[dict[str, Any]] = field(default_factory=list)
    orders: list[dict[str, Any]] = field(default_factory=list)
    executions: list[dict[str, Any]] = field(default_factory=list)
    trades: list[dict[str, Any]] = field(default_factory=list)
    market_data: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


class FIXSession:
    """Own one FIX TCP session, including a validated logon handshake."""

    def __init__(self, configuration: FIXConfiguration) -> None:
        self.configuration = configuration
        self.state = FIXSessionState.DISCONNECTED
        self.socket: socket.socket | None = None
        self.inbound_sequence = 1
        self.outbound_sequence = 1
        self.logged_on = False
        self.connected_at: datetime | None = None
        self.accounts: list[dict[str, Any]] = []
        self.positions: list[dict[str, Any]] = []
        self.orders: list[dict[str, Any]] = []
        self.executions: list[dict[str, Any]] = []
        self.trades: list[dict[str, Any]] = []
        self.instruments: list[dict[str, Any]] = []
        self.market_data: dict[str, dict[str, Any]] = {}
        self.errors: list[dict[str, Any]] = []
        self.status_messages: list[dict[str, Any]] = []
        self._buffer = bytearray()
        self._send_lock = threading.Lock()
        self._running = False
        self._receiver: threading.Thread | None = None

    @property
    def is_connected(self) -> bool:
        return self.logged_on and self.socket is not None

    @staticmethod
    def parse(raw_message: str) -> dict[str, str]:
        fields: dict[str, str] = {}
        for item in raw_message.split(SOH):
            if "=" in item:
                key, value = item.split("=", 1)
                fields[key] = value
        return fields

    def _encode(self, message_type: str, fields: dict[str, Any]) -> bytes:
        body_fields = {
            "35": message_type,
            "34": self.outbound_sequence,
            "49": self.configuration.sender_comp_id,
            "56": self.configuration.target_comp_id,
            "52": datetime.now(timezone.utc).strftime("%Y%m%d-%H:%M:%S.%f")[:-3],
        }
        body_fields.update(fields)
        body = SOH.join(f"{tag}={value}" for tag, value in body_fields.items()) + SOH
        body_bytes = body.encode("ascii", errors="strict")
        prefix = (
            f"8={self.configuration.begin_string}{SOH}"
            f"9={len(body_bytes)}{SOH}"
        ).encode("ascii")
        checksum = sum(prefix + body_bytes) % 256
        message = prefix + body_bytes + f"10={checksum:03d}{SOH}".encode("ascii")
        self.outbound_sequence += 1
        return message

    def send(self, message_type: str, fields: dict[str, Any] | None = None) -> None:
        sock = self.socket
        if sock is None:
            raise ConnectionError("FIX session is not connected.")
        payload = self._encode(message_type, fields or {})
        with self._send_lock:
            sock.sendall(payload)

    def _read_message(self, timeout: float) -> dict[str, str]:
        sock = self.socket
        if sock is None:
            raise ConnectionError("FIX socket is closed.")
        sock.settimeout(timeout)
        while True:
            begin = self._buffer.find(b"8=")
            if begin < 0:
                self._buffer.clear()
            elif begin:
                del self._buffer[:begin]

            body_length_start = self._buffer.find(SOH_BYTES + b"9=")
            if body_length_start >= 0:
                # Skip the SOH delimiter and both bytes in the "9=" tag.
                body_length_start += 3
                body_length_end = self._buffer.find(SOH_BYTES, body_length_start)
                if body_length_end >= 0:
                    try:
                        body_length = int(
                            self._buffer[body_length_start:body_length_end].decode("ascii")
                        )
                    except ValueError as exc:
                        raise ValueError("FIX BodyLength header is invalid.") from exc
                    body_start = body_length_end + 1
                    checksum_start = body_start + body_length
                    frame_end = checksum_start + 7
                    if len(self._buffer) >= frame_end:
                        frame = bytes(self._buffer[:frame_end])
                        del self._buffer[:frame_end]
                        if not frame[checksum_start:].startswith(b"10="):
                            raise ValueError("FIX frame checksum field is missing.")
                        actual = sum(frame[:checksum_start]) % 256
                        supplied = int(frame[checksum_start + 3:checksum_start + 6])
                        if actual != supplied:
                            raise ValueError("FIX message checksum did not match.")
                        return self.parse(frame.decode("ascii"))
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("FIX peer closed the session.")
            self._buffer.extend(chunk)

    def connect(self) -> None:
        if self.state == FIXSessionState.CLOSED:
            raise RuntimeError("A closed FIX session cannot be reconnected.")
        self.state = FIXSessionState.CONNECTING
        try:
            self.socket = socket.create_connection(
                (self.configuration.host, self.configuration.port),
                timeout=self.configuration.timeout_seconds,
            )
            self.socket.settimeout(self.configuration.timeout_seconds)
        except Exception:
            self.state = FIXSessionState.DISCONNECTED
            self.socket = None
            raise

    def logon(self) -> None:
        if self.socket is None:
            raise ConnectionError("FIX socket must be connected before logon.")
        self.state = FIXSessionState.LOGGING_ON
        fields: dict[str, Any] = {
            "98": 0,
            "108": self.configuration.heartbeat_interval,
        }
        if self.configuration.username:
            fields["553"] = self.configuration.username
            fields["554"] = self.configuration.password or ""
        self.send(FIXMessageType.LOGON, fields)
        response = self._read_message(self.configuration.timeout_seconds)
        if response.get("35") != FIXMessageType.LOGON:
            message = response.get("58") or response.get("35") or "unknown response"
            raise PermissionError(f"FIX logon was not accepted: {message}")
        if response.get("49") != self.configuration.target_comp_id:
            raise PermissionError("FIX logon response TargetCompID did not match.")
        if response.get("56") != self.configuration.sender_comp_id:
            raise PermissionError("FIX logon response SenderCompID did not match.")
        self.inbound_sequence = max(1, int(response.get("34", "1")) + 1)
        self.logged_on = True
        self.state = FIXSessionState.ACTIVE
        self.connected_at = datetime.now(timezone.utc)
        self._running = True
        self._receiver = threading.Thread(
            target=self._receive_loop,
            name="ttl-fix-receiver",
            daemon=True,
        )
        self._receiver.start()

    def heartbeat(self) -> None:
        self.send(FIXMessageType.HEARTBEAT)

    def logout(self) -> None:
        if self.socket is not None and self.logged_on:
            self.state = FIXSessionState.LOGGING_OUT
            try:
                self.send(FIXMessageType.LOGOUT)
            except OSError:
                pass
        self.logged_on = False
        self._running = False

    def disconnect(self) -> None:
        self.logout()
        sock, self.socket = self.socket, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        receiver = self._receiver
        if receiver is not None and receiver is not threading.current_thread():
            receiver.join(timeout=2)
        self._receiver = None
        self.state = FIXSessionState.DISCONNECTED

    def close(self) -> None:
        self.disconnect()
        self.state = FIXSessionState.CLOSED

    def _receive_loop(self) -> None:
        while self._running:
            try:
                fields = self._read_message(timeout=1.0)
                self.inbound_sequence = max(
                    self.inbound_sequence,
                    int(fields.get("34", "0")) + 1,
                )
                message_type = fields.get("35")
                if message_type == FIXMessageType.HEARTBEAT:
                    continue
                if message_type == FIXMessageType.TEST_REQUEST:
                    self.send(
                        FIXMessageType.HEARTBEAT,
                        {"112": fields.get("112", "")},
                    )
                elif message_type == FIXMessageType.LOGOUT:
                    self.errors.append({"code": "FIX_LOGOUT", "message": fields.get("58", "")})
                    self.logged_on = False
                    self._running = False
                elif message_type == FIXMessageType.REJECT:
                    self.errors.append({"code": "FIX_REJECT", "message": fields.get("58", "")})
                elif message_type == FIXApplicationMessageType.EXECUTION_REPORT:
                    self.executions.append(fields)
                elif message_type == FIXApplicationMessageType.POSITION_REPORT:
                    self.positions.append(fields)
                elif message_type in {
                    FIXApplicationMessageType.MARKET_DATA_SNAPSHOT,
                    FIXApplicationMessageType.MARKET_DATA_INCREMENTAL,
                }:
                    symbol = fields.get("55")
                    if symbol:
                        self.market_data[symbol] = fields
                elif message_type == FIXApplicationMessageType.SECURITY_LIST:
                    self.instruments.append(fields)
                elif message_type:
                    self.orders.append(fields)
            except socket.timeout:
                continue
            except Exception as exc:
                if self._running:
                    self.errors.append({"code": "FIX_RECEIVE_ERROR", "message": str(exc)[:300]})
                self.logged_on = False
                self._running = False
                self.state = FIXSessionState.DISCONNECTED
                break


class FIXAdapter(BaseGatewayAdapter):
    """Canonical read-only FIX adapter."""

    def __init__(self, configuration: FIXConfiguration) -> None:
        super().__init__(provider_name="fix", gateway_type=GatewayType.FIX)
        self.configuration = configuration
        self.provider = ProviderDescriptor(
            provider_name="fix",
            gateway_type=GatewayType.FIX,
            display_name="FIX Protocol",
            vendor="FIX Trading Community",
            version="4.4",
        )
        self.session = FIXSession(configuration)

    @property
    def is_connected(self) -> bool:
        return self.session.is_connected

    def initialize(self) -> None:
        self.mark_initialized()

    def connect(self) -> None:
        self.session.connect()
        try:
            self.session.logon()
        except Exception:
            self.session.disconnect()
            raise
        self.mark_connected()

    def disconnect(self) -> None:
        self.session.disconnect()
        self.mark_disconnected()

    def close(self) -> None:
        self.session.close()
        self.mark_closed()

    @staticmethod
    def _normalize(value: Any) -> Any:
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, dict):
            return {str(k): FIXAdapter._normalize(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [FIXAdapter._normalize(v) for v in value]
        if hasattr(value, "__dict__"):
            return {
                str(k): FIXAdapter._normalize(v)
                for k, v in vars(value).items()
            }
        return str(value)

    def acquire(self) -> FIXSnapshot:
        if not self.is_connected:
            raise ConnectionError("FIX session is not logged on.")
        self.record_acquisition()
        return FIXSnapshot(
            gateways=[{
                "provider": self.provider_name,
                "gateway_type": self.gateway_type.value,
                "connected": self.is_connected,
                "transport": "tcp",
                "protocol": self.configuration.begin_string,
                "sender_comp_id": self.configuration.sender_comp_id,
                "target_comp_id": self.configuration.target_comp_id,
            }],
            accounts=self._normalize(self.session.accounts),
            instruments=self._normalize(self.session.instruments),
            positions=self._normalize(self.session.positions),
            orders=self._normalize(self.session.orders),
            executions=self._normalize(self.session.executions),
            trades=self._normalize(self.session.trades),
            market_data=self._normalize(list(self.session.market_data.values())),
            errors=self._normalize(self.session.errors),
        )

    def diagnostics(self) -> dict[str, Any]:
        return {
            "provider": self.provider_name,
            "state": self.session.state.value,
            "connected": self.is_connected,
            "host": self.configuration.host,
            "port": self.configuration.port,
            "protocol": self.configuration.begin_string,
            "logged_on": self.session.logged_on,
            "inbound_sequence": self.session.inbound_sequence,
            "outbound_sequence": self.session.outbound_sequence,
            "errors": len(self.session.errors),
        }


__all__ = [
    "FIXSnapshot",
    "FIXSessionState",
    "FIXConfiguration",
    "FIXSession",
    "FIXAdapter",
]
