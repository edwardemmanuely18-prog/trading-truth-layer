"""Provider-native, read-only integrations owned by the TTL Windows Agent.

The plugin catalogue is deliberately separate from TTL's engine registry.
Plugins may inspect already-running customer applications and the existing
TTL-owned local bridge contracts, but may not submit orders, execute commands,
collect provider secrets, or create TTL Provider Connections.
"""

from __future__ import annotations

import importlib
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import psutil

from .catalogue import DESKTOP_PROVIDER_SPECS
from .models import RunningProcess
from .ninjatrader_bridge import bridge_port_for_installation, normalize_installation_path, load_bridge_token

_MT5_LOCAL_SESSION_DISCOVERY_ENABLED = False


def configure_mt5_local_session_discovery(enabled: bool) -> None:
    """Apply explicit per-user consent before attaching to an MT5 terminal."""
    global _MT5_LOCAL_SESSION_DISCOVERY_ENABLED
    _MT5_LOCAL_SESSION_DISCOVERY_ENABLED = enabled is True




@dataclass(frozen=True, slots=True)
class ProviderAccountSnapshot:
    """Minimal provider-native account identity; raw ID stays local/in-memory."""

    account_id: str = field(repr=False)
    account_label: str
    broker_name: str | None = None
    server_name: str | None = None
    environment: str = "unknown"
    currency: str | None = None
    connection_state: str = "unknown"
    source: str = "provider_native"
    installation_identity: str | None = field(default=None, repr=False)

    def to_safe_dict(self) -> dict[str, str | None]:
        """Return only masked, bounded metadata for Agent/cloud inventory."""
        return {
            "account_label": self.account_label[:32],
            "broker_name": self.broker_name,
            "server_name": self.server_name,
            "environment": self.environment,
            "currency": self.currency,
            "connection_state": self.connection_state,
            "source": self.source[:64],
        }

    def __post_init__(self) -> None:
        if not self.account_id or not self.account_id.strip():
            raise ValueError("Provider account identity cannot be empty.")
        if not self.account_label.startswith("Account ••••"):
            raise ValueError("Provider account labels must mask the native account ID.")
        if self.environment not in {"demo", "live", "contest", "unknown"}:
            raise ValueError("Provider account environment is invalid.")
        if self.connection_state not in {"connected", "disconnected", "unknown"}:
            raise ValueError("Provider account connection state is invalid.")


@dataclass(frozen=True, slots=True)
class ProviderProbeResult:
    status: str
    reason_code: str
    accounts: tuple[ProviderAccountSnapshot, ...] = ()

    def to_readiness(self) -> dict[str, str]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }


def _masked_account(account_id: Any) -> str:
    value = str(account_id or "").strip()
    suffix = "".join(ch for ch in value if ch.isalnum())[-4:]
    return "Account ••••" + suffix


def _normal_mt5_environment(trade_mode: Any) -> str:
    # MetaTrader5 ACCOUNT_TRADE_MODE_* values:
    # DEMO=0, CONTEST=1, REAL=2. Do not use another platform's enum.
    try:
        mode = int(trade_mode)
    except (TypeError, ValueError):
        return "unknown"
    return {0: "demo", 1: "contest", 2: "live"}.get(mode, "unknown")


def _normal_environment(value: Any = None, *, is_live: Any = None, trade_mode: Any = None) -> str:
    text = str(value or "").strip().casefold()
    if text in {"live", "real", "production", "prod"} or is_live is True:
        return "live"
    if text in {"demo", "paper", "sandbox", "development", "practice"} or is_live is False:
        return "demo"
    try:
        mode = int(trade_mode)
    except (TypeError, ValueError):
        mode = -1
    if mode == 0:
        return "live"
    if mode == 1:
        return "demo"
    if mode == 2:
        return "contest"
    return "unknown"


def _normal_connection_state(value: Any = None, *, connected: Any = None) -> str:
    if connected is True:
        return "connected"
    if connected is False:
        return "disconnected"
    state = str(value or "").strip().casefold()
    if state in {"connected", "active", "online", "ready", "running"}:
        return "connected"
    if state in {"disconnected", "offline", "closed", "stopped"}:
        return "disconnected"
    return "unknown"


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _safe_local_identity(value: Any) -> str | None:
    """Retain a bounded local-only installation hint; callers never serialize it."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or len(text) > 1024 or "\n" in text or "\r" in text:
        return None
    if any(ord(character) < 32 for character in text):
        return None
    return text


def _account_snapshot(
    record: Any,
    *,
    source: str,
    defaults: dict[str, Any] | None = None,
) -> ProviderAccountSnapshot | None:
    if not isinstance(record, dict):
        return None
    values = dict(defaults or {})
    values.update(record)
    account_id = _first(
        values,
        "account_id", "accountId", "account_number", "accountNumber",
        "login", "Login", "TradeAccount", "id", "Id",
    )
    if account_id in (None, ""):
        return None
    return ProviderAccountSnapshot(
        account_id=str(account_id),
        account_label=_masked_account(account_id),
        broker_name=_safe_text(_first(values, "broker", "broker_name", "company", "provider", "Provider")),
        server_name=_safe_text(_first(values, "server", "server_name", "trade_server")),
        environment=_normal_environment(
            _first(values, "environment", "account_environment", "mode"),
            is_live=values.get("is_live"),
            trade_mode=values.get("trade_mode"),
        ),
        currency=_safe_text(_first(values, "currency", "Currency", "account_currency")),
        connection_state=_normal_connection_state(
            _first(values, "connection_status", "status", "state"),
            connected=values.get("connected"),
        ),
        source=source,
        installation_identity=_safe_local_identity(_first(
            values,
            "installation_identity",
            "installation_path",
            "install_location",
            "terminal_path",
            "executable_path",
            "application_path",
        )),
    )


def _safe_text(value: Any, limit: int = 64) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    # Do not forward multi-line values, serialized JSON, or exceptionally long
    # provider fields into the workspace inventory.
    if "\n" in text or "\r" in text or len(text) > limit:
        return None
    return text


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass(frozen=True, slots=True)
class _HttpResult:
    status_code: int
    payload: dict[str, Any] | list[Any] | None
    error: str | None = None


def _http_json(
    url: str,
    *,
    timeout: float = 0.65,
    headers: dict[str, str] | None = None,
    max_bytes: int = 65_536,
) -> _HttpResult:
    """Bounded GET for fixed loopback URLs; redirects and remote hosts are rejected."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return _HttpResult(0, None, "non_loopback_endpoint_rejected")
    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/json",
            "User-Agent": "TTL-Windows-Agent/Provider-Plugin",
            **(headers or {}),
        },
    )
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                return _HttpResult(response.status, None, "response_too_large")
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, (dict, list)):
                return _HttpResult(response.status, None, "response_shape_invalid")
            return _HttpResult(response.status, payload)
    except urllib.error.HTTPError as exc:
        if exc.code in {301, 302, 303, 307, 308}:
            return _HttpResult(exc.code, None, "redirect_rejected")
        return _HttpResult(exc.code, None, f"http_{exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError):
        return _HttpResult(0, None, "endpoint_unreachable")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _HttpResult(0, None, "response_json_invalid")


def _http_auth_or_unavailable(result: _HttpResult) -> ProviderProbeResult:
    if result.status_code in {401, 403}:
        return ProviderProbeResult("local_bridge_auth_required", "bridge_authentication_required")
    return ProviderProbeResult("local_bridge_unavailable", result.error or "bridge_unavailable")


def _envelope_data(
    payload: Any,
    *,
    operation: str,
    request_id: str,
    protocol_version: str | None = None,
) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if payload.get("request_id") != request_id or payload.get("operation") != operation:
        return None
    if protocol_version is not None and str(payload.get("protocol_version")) != protocol_version:
        return None
    if payload.get("ok") is not True:
        return None
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def _probe_mt5(running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
    """Attach read-only to explicitly consented, already-running MT5 processes."""
    candidates: list[tuple[str, int]] = []
    seen: set[str] = set()

    for process in running:
        executable = str(process.executable_path or "").strip()
        if not executable or Path(executable).name.casefold() not in {"terminal64.exe", "terminal.exe"}:
            continue
        normalized_executable = executable.casefold()
        if normalized_executable in seen:
            continue
        try:
            observed_executable = psutil.Process(process.process_id).exe()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
        if str(observed_executable).casefold() != normalized_executable:
            continue
        if not Path(executable).is_file():
            continue
        seen.add(normalized_executable)
        candidates.append((executable, process.process_id))

    if not candidates:
        return ProviderProbeResult("native_session_attachment_required", "mt5_running_process_path_unavailable")

    try:
        mt5 = importlib.import_module("MetaTrader5")
    except (ImportError, OSError):
        return ProviderProbeResult("native_runtime_unavailable", "metatrader5_python_api_unavailable")

    accounts: list[ProviderAccountSnapshot] = []
    attached = False
    terminal_disconnected = False
    for executable, process_id in candidates[:5]:
        # MetaQuotes initialize() can launch the specified terminal if it
        # exits between our process check and SDK initialization. This call
        # is therefore made only after explicit per-user opt-in.
        initialized = False
        try:
            initialized = bool(mt5.initialize(executable, timeout=5_000))
            if not initialized:
                continue
            try:
                observed_after_initialize = psutil.Process(process_id).exe()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
                continue
            if str(observed_after_initialize).casefold() != executable.casefold():
                continue

            terminal = mt5.terminal_info()
            account = mt5.account_info()
            terminal_connected = bool(getattr(terminal, "connected", False)) if terminal is not None else False
            terminal_path = str(getattr(terminal, "path", "") or "").strip() if terminal is not None else ""
            if terminal_path and Path(terminal_path).resolve() != Path(executable).parent.resolve():
                continue
            if not terminal_connected:
                terminal_disconnected = True
                continue
            if account is None:
                continue
            attached = True
            account_id = getattr(account, "login", None)
            if account_id in (None, ""):
                continue
            trade_mode = getattr(account, "trade_mode", None)
            accounts.append(
                ProviderAccountSnapshot(
                    account_id=str(account_id),
                    account_label=_masked_account(account_id),
                    broker_name=_safe_text(getattr(account, "company", None)),
                    server_name=_safe_text(getattr(account, "server", None)),
                    environment=_normal_mt5_environment(trade_mode),
                    currency=_safe_text(getattr(account, "currency", None), 8),
                    connection_state="connected",
                    source="MetaTrader5.account_info",
                    installation_identity=executable,
                )
            )
        except Exception:
            # Vendor exceptions can include local paths or terminal details.
            # Keep only the fail-closed reason code in the Agent projection.
            continue
        finally:
            if initialized:
                try:
                    mt5.shutdown()
                except Exception:
                    pass

    deduplicated = {(item.installation_identity, item.account_id): item for item in accounts}
    if deduplicated:
        return ProviderProbeResult("native_session_attached", "mt5_terminal_attached_read_only", tuple(deduplicated.values()))
    if terminal_disconnected:
        return ProviderProbeResult("native_terminal_disconnected", "mt5_terminal_not_connected")
    if attached:
        return ProviderProbeResult("native_account_not_authorized", "mt5_account_metadata_unavailable")
    return ProviderProbeResult("native_session_attachment_required", "mt5_native_attachment_not_confirmed")


def _probe_motivewave() -> ProviderProbeResult:
    endpoint = "http://127.0.0.1:17841"
    request_id = str(uuid4())
    query = urllib.parse.urlencode({"request_id": request_id})
    result = _http_json(f"{endpoint}/v1/handshake?{query}")
    if result.status_code in {401, 403}:
        return ProviderProbeResult("ttl_bridge_pairing_required", "motivewave_pairing_token_required")
    if not isinstance(result.payload, dict):
        return _http_auth_or_unavailable(result)
    data = _envelope_data(result.payload, operation="handshake", request_id=request_id, protocol_version="1.0")
    if data is None or not data.get("session_id"):
        return ProviderProbeResult("local_bridge_unavailable", "motivewave_handshake_not_confirmed")
    session_id = str(data["session_id"])
    heartbeat_id = str(uuid4())
    heartbeat_query = urllib.parse.urlencode({"request_id": heartbeat_id, "session_id": session_id})
    heartbeat = _http_json(f"{endpoint}/v1/heartbeat?{heartbeat_query}")
    heartbeat_data = _envelope_data(heartbeat.payload, operation="heartbeat", request_id=heartbeat_id, protocol_version="1.0")
    if heartbeat_data is None or heartbeat_data.get("state") != "active":
        if heartbeat.status_code in {401, 403}:
            return ProviderProbeResult("ttl_bridge_pairing_required", "motivewave_pairing_token_required")
        return ProviderProbeResult("local_bridge_unavailable", "motivewave_heartbeat_not_confirmed")

    account_id = str(uuid4())
    account_query = urllib.parse.urlencode({"request_id": account_id, "session_id": session_id})
    account_response = _http_json(f"{endpoint}/v1/account?{account_query}")
    account_data = _envelope_data(
        account_response.payload,
        operation="account",
        request_id=account_id,
        protocol_version="1.0",
    )
    accounts: tuple[ProviderAccountSnapshot, ...] = ()
    if account_data is not None:
        record = account_data.get("account") if isinstance(account_data.get("account"), dict) else account_data
        snapshot = _account_snapshot(record, source="MotiveWave.bridge.account")
        if snapshot is not None:
            accounts = (snapshot,)
    return ProviderProbeResult("local_bridge_healthy", "motivewave_handshake_and_heartbeat_confirmed", accounts)


def _probe_multicharts() -> ProviderProbeResult:
    endpoint = "http://127.0.0.1:17842"
    request_id = str(uuid4())
    query = urllib.parse.urlencode({"request_id": request_id})
    handshake = _http_json(f"{endpoint}/v1/handshake?{query}")
    if not isinstance(handshake.payload, dict):
        return _http_auth_or_unavailable(handshake)
    data = _envelope_data(handshake.payload, operation="handshake", request_id=request_id, protocol_version="1.0")
    if data is None or not data.get("session_id"):
        return ProviderProbeResult("local_bridge_unavailable", "multicharts_handshake_not_confirmed")
    session_id = str(data["session_id"])
    heartbeat_id = str(uuid4())
    heartbeat_query = urllib.parse.urlencode({"request_id": heartbeat_id, "session_id": session_id})
    heartbeat = _http_json(f"{endpoint}/v1/heartbeat?{heartbeat_query}")
    heartbeat_data = _envelope_data(heartbeat.payload, operation="heartbeat", request_id=heartbeat_id, protocol_version="1.0")
    if heartbeat_data is None or heartbeat_data.get("state") != "active":
        return _http_auth_or_unavailable(heartbeat)

    account_id = str(uuid4())
    account_query = urllib.parse.urlencode({"request_id": account_id, "session_id": session_id})
    account_response = _http_json(f"{endpoint}/v1/account?{account_query}")
    account_data = _envelope_data(
        account_response.payload,
        operation="account",
        request_id=account_id,
        protocol_version="1.0",
    )
    accounts: tuple[ProviderAccountSnapshot, ...] = ()
    if account_data is not None:
        raw_accounts = account_data.get("accounts")
        if isinstance(raw_accounts, list):
            normalized = tuple(
                item for item in (
                    _account_snapshot(record, source="MultiCharts.bridge.account")
                    for record in raw_accounts[:20]
                ) if item is not None
            )
            accounts = normalized
        else:
            record = account_data.get("account") if isinstance(account_data.get("account"), dict) else account_data
            snapshot = _account_snapshot(record, source="MultiCharts.bridge.account")
            if snapshot is not None:
                accounts = (snapshot,)
    return ProviderProbeResult("local_bridge_healthy", "multicharts_handshake_and_heartbeat_confirmed", accounts)


def _ninjatrader_installation_root(executable_path: str) -> str:
    executable = Path(executable_path)
    parent = executable.parent
    if parent.name.casefold() == "bin":
        parent = parent.parent
    return str(parent)


def _probe_ninjatrader(
    running: tuple[RunningProcess, ...] | None = None,
) -> ProviderProbeResult:
    try:
        token = load_bridge_token()
    except Exception:
        return ProviderProbeResult(
            "local_bridge_auth_required",
            "ninjatrader_addon_identity_unreadable",
        )
    headers = {"Authorization": f"Bearer {token}"} if token else None

    installation_paths: list[str | None] = []
    if running is None:
        # Keep the no-inventory entry point for diagnostics and focused unit tests.
        installation_paths.append(None)
    else:
        seen: set[str] = set()
        for process in running:
            executable = str(process.executable_path or "").strip()
            if not executable:
                continue
            path = _ninjatrader_installation_root(executable)
            try:
                normalized = normalize_installation_path(path)
            except ValueError:
                continue
            if normalized not in seen:
                seen.add(normalized)
                installation_paths.append(path)

    if not installation_paths:
        return ProviderProbeResult(
            "local_bridge_unavailable",
            "ninjatrader_installation_path_unavailable",
        )

    discovered: list[ProviderAccountSnapshot] = []
    ready_count = 0
    for installation_path in installation_paths:
        if installation_path is None:
            base = "http://127.0.0.1:17843"
        else:
            try:
                base = f"http://127.0.0.1:{bridge_port_for_installation(installation_path)}"
            except ValueError:
                continue

        health = _http_json(f"{base}/health", headers=headers)
        if health.status_code in {401, 403}:
            return ProviderProbeResult(
                "local_bridge_auth_required",
                "ninjatrader_addon_authentication_required",
            )
        if not isinstance(health.payload, dict) or health.payload.get("ok") is not True:
            continue
        if installation_path is not None:
            reported_path = health.payload.get("installation_path")
            try:
                if (
                    not reported_path
                    or normalize_installation_path(str(reported_path))
                    != normalize_installation_path(installation_path)
                ):
                    continue
            except ValueError:
                continue

        accounts_response = _http_json(f"{base}/accounts", headers=headers)
        if accounts_response.status_code in {401, 403}:
            return ProviderProbeResult(
                "local_bridge_auth_required",
                "ninjatrader_account_endpoint_authentication_required",
            )
        if not isinstance(accounts_response.payload, list):
            continue

        ready_count += 1
        for record in accounts_response.payload:
            if not isinstance(record, dict):
                continue
            row = dict(record)
            if installation_path is not None:
                reported_path = row.get("installation_path")
                if reported_path:
                    try:
                        if (
                            normalize_installation_path(str(reported_path))
                            != normalize_installation_path(installation_path)
                        ):
                            continue
                    except ValueError:
                        continue
                row["installation_path"] = installation_path

            snapshot = _account_snapshot(row, source="NinjaTrader.AddOn.accounts")
            if snapshot is not None:
                discovered.append(snapshot)

    if ready_count == 0:
        return ProviderProbeResult(
            "local_bridge_unavailable",
            "ninjatrader_authenticated_addon_not_ready",
        )
    return ProviderProbeResult(
        "local_bridge_healthy",
        "ninjatrader_installation_scoped_addons_confirmed",
        tuple(discovered),
    )


def _probe_quantower() -> ProviderProbeResult:
    base = "http://127.0.0.1:17855/ttl/v1"
    health = _http_json(f"{base}/health")
    if health.status_code in {401, 403}:
        return ProviderProbeResult("local_bridge_auth_required", "quantower_bridge_token_required")
    if not isinstance(health.payload, dict) or not (
        health.payload.get("ok") is True or health.payload.get("runtime_ready") is True
    ):
        return _http_auth_or_unavailable(health)
    snapshot = _http_json(f"{base}/snapshot", timeout=0.85, max_bytes=131_072)
    if snapshot.status_code in {401, 403}:
        return ProviderProbeResult("local_bridge_auth_required", "quantower_snapshot_authentication_required")
    if not isinstance(snapshot.payload, dict):
        return ProviderProbeResult("local_bridge_healthy", "quantower_health_confirmed_account_scope_unavailable")
    payload = snapshot.payload.get("data") if isinstance(snapshot.payload.get("data"), dict) else snapshot.payload
    raw_accounts = payload.get("accounts")
    if not isinstance(raw_accounts, list) and isinstance(payload.get("account"), dict):
        raw_accounts = [payload["account"]]
    accounts = tuple(
        item for item in (
            _account_snapshot(record, source="Quantower.native_snapshot")
            for record in (raw_accounts if isinstance(raw_accounts, list) else [])
        ) if item is not None
    )
    return ProviderProbeResult("local_bridge_healthy", "quantower_health_confirmed", accounts)


def _read_dtc_messages(sock: socket.socket, *, limit: int = 65_536) -> list[dict[str, Any]]:
    buffer = b""
    messages: list[dict[str, Any]] = []
    while len(buffer) < limit:
        try:
            chunk = sock.recv(8192)
        except socket.timeout:
            break
        if not chunk:
            break
        buffer += chunk
        while b"\x00" in buffer:
            raw, buffer = buffer.split(b"\x00", 1)
            if not raw.strip():
                continue
            try:
                value = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(value, dict):
                messages.append(value)
        if len(messages) >= 32:
            break
    return messages


def _probe_sierra_chart() -> ProviderProbeResult:
    """Perform a read-only DTC LOGON_REQUEST and TRADE_ACCOUNTS_REQUEST."""
    try:
        with socket.create_connection(("127.0.0.1", 11099), timeout=0.65) as sock:
            sock.settimeout(0.65)
            logon = {
                "Type": 1,
                "ProtocolVersion": 8,
                "HeartbeatIntervalInSeconds": 20,
                "ClientName": "TTL-Windows-Agent-Readiness",
                "Username": "",
                "Password": "",
                "Integer_1": 0x4 | 0x80 | 0x800 | 0x80000 | 0x100000,
            }
            sock.sendall(json.dumps(logon, separators=(",", ":")).encode("utf-8") + b"\x00")
            responses = _read_dtc_messages(sock)
            response = next((item for item in responses if int(item.get("Type", -1)) == 2), None)
            if response is None:
                return ProviderProbeResult("dtc_listener_available", "sierra_dtc_listener_no_logon_response")
            if int(response.get("Result", 0)) != 1:
                result_text = str(response.get("ResultText", "")).casefold()
                if any(word in result_text for word in ("auth", "password", "username", "login", "credential")):
                    return ProviderProbeResult("local_bridge_auth_required", "sierra_dtc_logon_credentials_required")
                return ProviderProbeResult("dtc_listener_unavailable", "sierra_dtc_logon_rejected")
            sock.sendall(json.dumps({"Type": 400}, separators=(",", ":")).encode("utf-8") + b"\x00")
            account_messages = _read_dtc_messages(sock)
            accounts: list[ProviderAccountSnapshot] = []
            for item in account_messages:
                if int(item.get("Type", -1)) != 401:
                    continue
                account = _account_snapshot(
                    {
                        "account_id": item.get("TradeAccount"),
                        "account_name": item.get("TradeAccount"),
                        "connection_status": "connected",
                        "provider": "Sierra Chart",
                    },
                    source="SierraChart.DTC.TRADE_ACCOUNT_RESPONSE",
                )
                if account:
                    accounts.append(account)
            sock.sendall(json.dumps({"Type": 5}, separators=(",", ":")).encode("utf-8") + b"\x00")
            return ProviderProbeResult("local_bridge_healthy", "sierra_dtc_logon_confirmed", tuple(accounts))
    except OSError:
        return ProviderProbeResult("dtc_listener_unavailable", "sierra_dtc_listener_unreachable")


def _scope_accounts_to_single_running_installation(
    result: ProviderProbeResult,
    running: tuple[RunningProcess, ...],
) -> ProviderProbeResult:
    """Associate previews only when one running process identifies the bridge source."""
    if len(running) != 1:
        return result
    executable = str(running[0].executable_path or "").strip()
    if not executable:
        return result
    accounts = tuple(
        replace(account, installation_identity=executable)
        for account in result.accounts
    )
    return ProviderProbeResult(result.status, result.reason_code, accounts)


class DesktopProviderPlugin:
    """One provider plugin. Each subclass owns only its approved local probe."""

    provider_key: str

    def probe(
        self,
        *,
        installed: bool,
        running: tuple[RunningProcess, ...],
    ) -> ProviderProbeResult:
        if not installed and not running:
            return ProviderProbeResult("application_not_detected", "provider_application_not_detected")
        if not running:
            return ProviderProbeResult("application_not_running", "provider_application_not_running")
        return self.probe_running(running)

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        raise NotImplementedError


class MetaTrader4Plugin(DesktopProviderPlugin):
    provider_key = "mt4"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return ProviderProbeResult("ttl_bridge_pairing_required", "mt4_connection_scoped_pairing_required")


class MetaTrader5Plugin(DesktopProviderPlugin):
    provider_key = "mt5"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        if not _MT5_LOCAL_SESSION_DISCOVERY_ENABLED:
            return ProviderProbeResult("native_session_consent_required", "mt5_local_session_discovery_not_enabled")
        return _probe_mt5(running)


class CTraderPlugin(DesktopProviderPlugin):
    provider_key = "ctrader"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return ProviderProbeResult("oauth_authorization_managed_by_ttl", "ctrader_spotware_oauth_managed_by_ttl")


class MotiveWavePlugin(DesktopProviderPlugin):
    provider_key = "motivewave"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return _scope_accounts_to_single_running_installation(_probe_motivewave(), running)


class MultiChartsPlugin(DesktopProviderPlugin):
    provider_key = "multicharts"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return _scope_accounts_to_single_running_installation(_probe_multicharts(), running)


class NinjaTraderPlugin(DesktopProviderPlugin):
    provider_key = "ninjatrader"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return _probe_ninjatrader(running)


class QuantowerPlugin(DesktopProviderPlugin):
    provider_key = "quantower"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return _scope_accounts_to_single_running_installation(_probe_quantower(), running)


class SierraChartPlugin(DesktopProviderPlugin):
    provider_key = "sierra-chart"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return _scope_accounts_to_single_running_installation(_probe_sierra_chart(), running)


class TradeStationPlugin(DesktopProviderPlugin):
    provider_key = "tradestation"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return ProviderProbeResult("oauth_authorization_managed_by_ttl", "tradestation_oauth_managed_by_ttl")


class TradingTechnologiesPlugin(DesktopProviderPlugin):
    provider_key = "trading-technologies"

    def probe_running(self, running: tuple[RunningProcess, ...]) -> ProviderProbeResult:
        return ProviderProbeResult("sdk_authorization_managed_by_ttl", "trading_technologies_sdk_managed_by_ttl")


def build_desktop_provider_plugins() -> dict[str, DesktopProviderPlugin]:
    plugins: tuple[DesktopProviderPlugin, ...] = (
        MetaTrader4Plugin(),
        MetaTrader5Plugin(),
        CTraderPlugin(),
        MotiveWavePlugin(),
        MultiChartsPlugin(),
        NinjaTraderPlugin(),
        QuantowerPlugin(),
        SierraChartPlugin(),
        TradeStationPlugin(),
        TradingTechnologiesPlugin(),
    )
    result = {plugin.provider_key: plugin for plugin in plugins}
    expected = {spec.key for spec in DESKTOP_PROVIDER_SPECS}
    if set(result) != expected or len(result) != len(plugins):
        raise RuntimeError("Desktop provider plugin catalogue does not match the ten-provider contract.")
    return result


DESKTOP_PROVIDER_PLUGINS = build_desktop_provider_plugins()
