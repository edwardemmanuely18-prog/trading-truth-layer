"""TTL IBKR API Bridge — dedicated local companion for IB Gateway or TWS.

This is NOT TTL Windows Agent. It runs beside the customer's authenticated
IB Gateway or Trader Workstation, uses only the loopback TWS API socket, and
makes outbound HTTPS requests to the connection-scoped TTL bridge endpoint.

The local IBKR API adapter is the same Gateway Engine adapter used by TTL.
No IBKR username, password, or MFA code is collected by this program.
"""
from __future__ import annotations

import argparse
import importlib
import json
import logging
import os
import signal
import sys
import threading
import time
import uuid
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

# Source distributions carry the shared LPC package under vendor/. Repository
# development uses the sibling desktop package; frozen builds collect the
# package through PyInstaller's explicit --paths/hidden-import configuration.
for _candidate in (
    Path(__file__).resolve().parent / "vendor",
    Path(__file__).resolve().parent.parent / "ttl-local-provider-connector" / "src",
):
    if (_candidate / "ttl_local_provider_connector" / "runtime" / "local_ipc.py").is_file():
        _candidate_text = str(_candidate)
        if _candidate_text not in sys.path:
            sys.path.insert(0, _candidate_text)
        break

from ttl_local_provider_connector.runtime.local_ipc import (  # noqa: E402
    IBKRLocalIPCService,
    LocalIPCError,
    load_local_ipc_secret,
    provision_local_ipc_secret,
)
from ttl_ibkr_bridge_paths import find_ibkr_python_client, get_profile_path
from ttl_ibkr_bridge_security import get_secure_keyring


LOG = logging.getLogger("ttl_ibkr_bridge")
PROTOCOL_VERSION = "1.0"
BRIDGE_VERSION = "1.2.0"
BRIDGE_ENDPOINT_HOST = "www.tradingtruthlayer.com"
BRIDGE_ENDPOINT_PATH = "/api/evidence-acquisition/ibkr-bridge"
HEARTBEAT_SECONDS = 15
POLL_RETRY_SECONDS = 2


class BridgeConfigurationError(RuntimeError):
    pass


class BridgeTransportError(RuntimeError):
    pass


class BridgeAuthorizationError(BridgeTransportError):
    """The paired TTL credential is invalid, revoked, or no longer accepted."""


def _json_default(value: Any) -> Any:
    """Serialize provider-native IBKR values without losing decimal precision."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


def _config_path() -> Path:
    """Resolve the installed profile first, then the source-pilot adjacent config."""
    installed_profile = get_profile_path()
    if installed_profile.is_file():
        return installed_profile
    executable = Path(sys.argv[0]).resolve()
    candidate = executable.parent / "config.json"
    if candidate.exists():
        return candidate
    return Path(__file__).resolve().with_name("config.json")


def _stored_pairing_token(connection_id: str) -> str:
    """Read a connection credential from the operating-system credential store."""
    try:
        keyring = get_secure_keyring()
        return str(keyring.get_password("com.tradingtruthlayer.ibkrbridge", connection_id) or "").strip()
    except Exception as exc:
        raise BridgeConfigurationError(
            "The saved TTL connection credential could not be read from the operating-system credential store."
        ) from exc


def _load_ibkr_gateway_adapter(config: dict[str, Any]):
    """Load the canonical adapter only after locating the official IBKR Python API SDK."""
    sdk_path = find_ibkr_python_client(config.get("ibkr_python_client_path"))
    if sdk_path is not None and str(sdk_path) not in sys.path:
        sys.path.insert(0, str(sdk_path))
    try:
        module = importlib.import_module(
            "app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter"
        )
        return module.IBKRGatewayAdapter
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("ibapi"):
            raise BridgeConfigurationError(
                "The official IBKR TWS API Python SDK was not found. Install the official IBKR API Python client, "
                "or select its source/pythonclient folder in TTL IBKR Bridge settings."
            ) from exc
        raise BridgeConfigurationError(
            "The bundled canonical IBKR Gateway adapter could not be loaded."
        ) from exc


def load_config(path: Path | dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(path, dict):
        # Profile import callers may sanitize machine-local options before
        # validation. This prevents a profile exported on another machine from
        # enabling IPC or requiring that machine's OS credential.
        data = dict(path)
    else:
        config_path = path or _config_path()
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BridgeConfigurationError(
                "Could not read config.json. Extract the complete TTL IBKR Bridge package and retry."
            ) from exc

    if not isinstance(data, dict):
        raise BridgeConfigurationError("The TTL IBKR Bridge configuration is invalid.")

    required_strings = ("bridge_endpoint", "connection_id")
    for field in required_strings:
        if not isinstance(data.get(field), str) or not data[field].strip():
            raise BridgeConfigurationError(f"The bridge configuration is missing {field}.")

    connection_id = str(data["connection_id"]).strip()
    token = str(data.get("pairing_token") or "").strip()
    if not token:
        token = _stored_pairing_token(connection_id)
    if not token:
        raise BridgeConfigurationError(
            "The connection profile has no saved TTL credential. Import the connection profile again."
        )
    endpoint = data["bridge_endpoint"].strip()
    if len(token) < 32:
        raise BridgeConfigurationError("The bridge pairing credential is invalid.")
    try:
        endpoint_parts = urlsplit(endpoint)
        endpoint_port = endpoint_parts.port
    except ValueError as exc:
        raise BridgeConfigurationError("The TTL bridge endpoint is invalid.") from exc
    if (
        endpoint_parts.scheme != "https"
        or endpoint_parts.hostname != BRIDGE_ENDPOINT_HOST
        or endpoint_parts.path != BRIDGE_ENDPOINT_PATH
        or endpoint_parts.username is not None
        or endpoint_parts.password is not None
        or endpoint_port not in (None, 443)
        or endpoint_parts.query
        or endpoint_parts.fragment
    ):
        raise BridgeConfigurationError(
            "The TTL bridge endpoint must be the official Trading Truth Layer HTTPS bridge URL."
        )

    try:
        workspace_id = int(data["workspace_id"])
        port = int(data.get("local_port", 4002))
        client_id = int(data.get("client_id", 1))
    except (KeyError, TypeError, ValueError) as exc:
        raise BridgeConfigurationError("The workspace, port, or API client ID is invalid.") from exc

    if workspace_id <= 0 or not 1 <= port <= 65535 or client_id < 0:
        raise BridgeConfigurationError("The workspace, port, or API client ID is outside its valid range.")

    environment = str(data.get("environment") or "").strip().lower()
    if environment not in {"demo", "paper", "live"}:
        raise BridgeConfigurationError("The configured IBKR environment must be Demo/Paper or Live.")
    local_ipc_enabled = data.get("local_ipc_enabled", False)
    if not isinstance(local_ipc_enabled, bool):
        raise BridgeConfigurationError("The local provider IPC setting must be a boolean.")
    if local_ipc_enabled:
        try:
            load_local_ipc_secret()
        except LocalIPCError as exc:
            raise BridgeConfigurationError(
                "Authenticated local IPC is enabled but its OS credential is not provisioned. "
                "Open the Bridge desktop settings and provision the local connector credential."
            ) from exc

    return {
        "bridge_endpoint": endpoint,
        "pairing_token": token,
        "workspace_id": workspace_id,
        "connection_id": connection_id,
        "ibkr_python_client_path": str(data.get("ibkr_python_client_path") or "").strip() or None,
        "environment": "live" if environment == "live" else "demo",
        "local_port": port,
        "client_id": client_id,
        "connection_name": str(data.get("connection_name") or "IBKR connection"),
        "local_ipc_enabled": local_ipc_enabled,
        "protocol_version": PROTOCOL_VERSION,
    }


class TTLIBKRBridge:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.session_id = str(uuid.uuid4())
        self.stop_event = threading.Event()
        self.session_lock = threading.Lock()
        self.accounts_lock = threading.Lock()
        self.operation_lock = threading.RLock()
        self.account_ids: list[str] = []
        self.active_request_id: str | None = None
        self.adapter: Any | None = None
        self.local_ipc_service: IBKRLocalIPCService | None = None
        self.http = httpx.Client(
            verify=True,
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False,
            headers={
                "Authorization": f"Bearer {config['pairing_token']}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )

    def _post(self, operation: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.session_lock:
            session_id = self.session_id
        body = {
            "protocol_version": PROTOCOL_VERSION,
            "workspace_id": self.config["workspace_id"],
            "connection_id": self.config["connection_id"],
            "session_id": session_id,
            "request_id": str(uuid.uuid4()),
            "operation": operation,
            "payload": payload or {},
        }
        try:
            encoded_body = json.dumps(
                body,
                default=_json_default,
                separators=(",", ":"),
                ensure_ascii=False,
            )
            response = self.http.post(
                self.config["bridge_endpoint"],
                content=encoded_body.encode("utf-8"),
            )
            response.raise_for_status()
            result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise BridgeTransportError(f"TTL transport request failed ({type(exc).__name__}).") from exc

        if not isinstance(result, dict):
            raise BridgeTransportError("TTL returned an invalid bridge response.")
        if str(result.get("protocol_version") or "") != PROTOCOL_VERSION:
            raise BridgeTransportError("TTL returned an unsupported bridge protocol version.")
        if str(result.get("request_id") or "") != body["request_id"]:
            raise BridgeTransportError("TTL returned a response for a different bridge request.")
        if str(result.get("operation") or "").strip().lower() != operation:
            raise BridgeTransportError("TTL returned a response for a different bridge operation.")
        if not result.get("ok"):
            error = result.get("error") or {}
            code = str(error.get("code") or "").strip().upper()
            message = str(error.get("message") or "TTL rejected the bridge request.")
            if code == "IBKR_BRIDGE_UNAUTHORIZED":
                raise BridgeAuthorizationError(
                    "The TTL pairing credential is invalid or revoked. Import a fresh connection profile."
                )
            raise BridgeTransportError(message)
        data = result.get("data")
        if not isinstance(data, dict) and operation not in {"poll"}:
            raise BridgeTransportError("TTL returned an invalid bridge response payload.")
        if operation == "heartbeat":
            returned_session_id = str(data.get("session_id") or "").strip()
            if returned_session_id:
                with self.session_lock:
                    self.session_id = returned_session_id
        return data if isinstance(data, dict) else {}

    def _gateway_connected(self) -> bool:
        adapter = self.adapter
        if adapter is None:
            return False
        try:
            return bool(adapter.is_connected and adapter.session.isConnected())
        except Exception:
            return False

    def _heartbeat_once(self) -> None:
        with self.accounts_lock:
            accounts = list(self.account_ids)
        with self.session_lock:
            active_request_id = self.active_request_id
        self._post(
            "heartbeat",
            {
                "environment": self.config["environment"],
                "local_port": self.config["local_port"],
                "client_id": self.config["client_id"],
                "gateway_connected": self._gateway_connected(),
                "account_ids": accounts,
                "active_request_id": active_request_id,
                "bridge_version": BRIDGE_VERSION,
                "gateway_api_version": str(getattr(getattr(self.adapter, "session", None), "serverVersion", "")),
            },
        )

    def _heartbeat_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                self._heartbeat_once()
            except BridgeAuthorizationError as exc:
                LOG.error("TTL bridge pairing was rejected: %s", exc)
                self.stop_event.set()
                return
            except Exception as exc:
                LOG.warning("TTL heartbeat unavailable: %s", exc)
            self.stop_event.wait(HEARTBEAT_SECONDS)

    def _execute_unlocked(self, command: dict[str, Any]) -> dict[str, Any]:
        operation = str(command.get("operation") or "").strip().lower()
        payload = command.get("payload")
        payload = payload if isinstance(payload, dict) else {}

        if operation == "connect":
            if self.adapter is None:
                adapter_type = _load_ibkr_gateway_adapter(self.config)
                self.adapter = adapter_type(
                    host="127.0.0.1",
                    port=self.config["local_port"],
                    client_id=self.config["client_id"],
                    environment=self.config["environment"],
                )
                self.adapter.initialize()
            if not self.adapter.is_connected:
                self.adapter.connect()
            return {"connected": self._gateway_connected()}

        if operation == "discover_accounts":
            if not self._gateway_connected() or self.adapter is None:
                raise RuntimeError("IB Gateway or TWS is not connected. Keep the authenticated IBKR application window open.")
            accounts = self.adapter.discover_accounts()
            with self.accounts_lock:
                self.account_ids = list(accounts)
            return {"account_ids": list(accounts)}

        if operation == "acquire":
            if not self._gateway_connected() or self.adapter is None:
                raise RuntimeError("IB Gateway or TWS is not connected.")
            snapshot = self.adapter.acquire()
            if is_dataclass(snapshot):
                snapshot = asdict(snapshot)
            if not isinstance(snapshot, dict):
                raise RuntimeError("The canonical IBKR adapter returned an unsupported snapshot.")
            return {"snapshot": snapshot}

        if operation == "health":
            return {
                "connected": self._gateway_connected(),
                "account_count": len(self.account_ids),
                "local_api_port": self.config["local_port"],
            }

        if operation == "disconnect":
            if self.adapter is not None:
                self.adapter.disconnect()
            with self.accounts_lock:
                self.account_ids = []
            return {"connected": False}

        raise RuntimeError("TTL requested an unsupported IBKR bridge command.")

    def _execute(self, command: dict[str, Any]) -> dict[str, Any]:
        """Serialize all local Gateway operations across the poll and LPC paths."""
        with self.operation_lock:
            return self._execute_unlocked(command)

    def execute_local_operation(
        self,
        operation: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Expose an in-process session-control and sanitized summary port.

        Enrollment and the OS-backed connection credential remain owned by
        this Bridge. Account identifiers and provider-native snapshots are
        reduced to counts before returning to the shared connector runtime.
        """
        allowed = {
            "health",
            "connect",
            "discover_accounts",
            "acquire",
            "disconnect",
        }
        name = str(operation or "").strip().lower()
        if name not in allowed:
            raise RuntimeError("Unsupported local IBKR bridge operation.")
        if payload is not None and (not isinstance(payload, dict) or payload):
            raise RuntimeError("Local IBKR bridge operation payload is not supported.")

        with self.operation_lock:
            if self.stop_event.is_set():
                raise RuntimeError("The local IBKR Bridge is stopping.")
            result = self._execute_unlocked({"operation": name, "payload": {}})
            if not isinstance(result, dict):
                raise RuntimeError("The local IBKR bridge returned an invalid result.")

            if name == "health":
                with self.accounts_lock:
                    account_count = len(self.account_ids)
                return {
                    "connected": self._gateway_connected(),
                    "account_count": account_count,
                }
            if name == "connect":
                if not isinstance(result.get("connected"), bool):
                    raise RuntimeError("The local IBKR connection result is invalid.")
                return {"connected": result["connected"]}
            if name == "discover_accounts":
                account_ids = result.get("account_ids")
                if not isinstance(account_ids, list) or any(
                    not isinstance(value, str) for value in account_ids
                ):
                    raise RuntimeError("The local IBKR account discovery result is invalid.")
                return {"account_count": len(account_ids)}
            if name == "acquire":
                snapshot = result.get("snapshot")
                if not isinstance(snapshot, dict):
                    raise RuntimeError("The local IBKR acquisition snapshot is invalid.")
                collection_names = (
                    "accounts", "balances", "equities", "margins", "positions",
                    "orders", "executions", "trades", "quotes", "market_data",
                )
                counts: dict[str, int] = {}
                for key in collection_names:
                    value = snapshot.get(key)
                    if isinstance(value, list):
                        counts[key] = len(value)
                    elif value is not None:
                        raise RuntimeError("The local IBKR acquisition summary is invalid.")
                return {"collection_counts": counts}
            if name == "disconnect":
                return {"connected": False}
        raise RuntimeError("Unsupported local IBKR bridge operation.")

    def _send_command_response(self, command: dict[str, Any], result: dict[str, Any] | None, error: Exception | None) -> None:
        command_id = str(command.get("request_id") or "")
        operation = str(command.get("operation") or "")
        if error is None:
            payload = {
                "request_id": command_id,
                "operation": operation,
                "ok": True,
                "data": result or {},
                "error": None,
            }
        else:
            payload = {
                "request_id": command_id,
                "operation": operation,
                "ok": False,
                "data": None,
                "error": {
                    "code": "IBKR_LOCAL_OPERATION_FAILED",
                    "message": str(error)[:1000],
                },
            }
        self._post("response", payload)

    def run(self) -> None:
        LOG.info("TTL IBKR Bridge starting for %s (%s)", self.config["connection_name"], self.config["environment"].upper())
        LOG.info("Local IBKR socket endpoint: 127.0.0.1:%s", self.config["local_port"])
        LOG.info("Waiting for TTL pairing and commands.")

        # Establish the durable server-side bridge session before polling.
        # Starting the poll loop first can produce an initial 404-like session
        # error and makes startup appear broken even when the next heartbeat
        # would have created the session.
        while not self.stop_event.is_set():
            try:
                self._heartbeat_once()
                break
            except BridgeAuthorizationError as exc:
                LOG.error("TTL bridge pairing was rejected: %s", exc)
                self.stop_event.set()
                break
            except Exception as exc:
                LOG.warning("Waiting for TTL bridge pairing: %s", exc)
                self.stop_event.wait(POLL_RETRY_SECONDS)

        if self.stop_event.is_set():
            self.http.close()
            return

        if self.config.get("local_ipc_enabled") is True:
            try:
                self.local_ipc_service = IBKRLocalIPCService(self)
                endpoint = self.local_ipc_service.start()
                LOG.info(
                    "Authenticated local provider IPC started on 127.0.0.1:%s",
                    endpoint["port"],
                )
            except Exception as exc:
                LOG.error(
                    "Authenticated local provider IPC could not start; bridge startup aborted; error_type=%s",
                    type(exc).__name__,
                )
                if self.local_ipc_service is not None:
                    try:
                        self.local_ipc_service.close()
                    except Exception:
                        LOG.exception("Failed to clean up local IPC after startup failure")
                    self.local_ipc_service = None
                self.stop_event.set()
                self.http.close()
                return

        heartbeat = threading.Thread(target=self._heartbeat_loop, name="ttl-ibkr-heartbeat", daemon=True)
        heartbeat.start()

        try:
            while not self.stop_event.is_set():
                try:
                    poll_data = self._post("poll")
                    command = poll_data.get("command")
                    # The server's poll payload is the queued command itself.
                    if command is None and "request_id" in poll_data:
                        command = poll_data
                    if not isinstance(command, dict) or not command.get("request_id"):
                        continue
                    command_id = str(command.get("request_id") or "")
                    with self.session_lock:
                        self.active_request_id = command_id
                    try:
                        result = self._execute(command)
                        self._send_command_response(command, result, None)
                        LOG.info("Completed TTL command: %s", command.get("operation"))
                    except Exception as exc:
                        LOG.warning("IBKR command %s failed: %s", command.get("operation"), exc)
                        try:
                            self._send_command_response(command, None, exc)
                        except Exception as response_exc:
                            LOG.warning("Could not return command failure to TTL: %s", response_exc)
                    finally:
                        with self.session_lock:
                            if self.active_request_id == command_id:
                                self.active_request_id = None
                except BridgeAuthorizationError as exc:
                    LOG.error("TTL bridge pairing was rejected: %s", exc)
                    self.stop_event.set()
                except BridgeTransportError as exc:
                    LOG.warning("TTL bridge connection unavailable: %s", exc)
                    self.stop_event.wait(POLL_RETRY_SECONDS)
        finally:
            self.stop_event.set()
            ipc_drained = True
            if self.local_ipc_service is not None:
                while True:
                    try:
                        self.local_ipc_service.close(drain_timeout_seconds=180.0)
                        self.local_ipc_service = None
                        break
                    except LocalIPCError as exc:
                        if exc.code != "ipc_shutdown_active_requests":
                            ipc_drained = False
                            LOG.error(
                                "Authenticated local provider IPC shutdown failed; Gateway adapter remains open; error_code=%s",
                                exc.code,
                            )
                            break
                        LOG.warning(
                            "Waiting for %s active authenticated local IPC request(s) to finish before Gateway shutdown",
                            self.local_ipc_service._server._active_handlers,
                        )
                        time.sleep(1.0)
                    except Exception:
                        ipc_drained = False
                        LOG.exception(
                            "Authenticated local provider IPC shutdown failed; Gateway adapter remains open"
                        )
                        break
            # Never close the native IBKR adapter beneath an IPC handler which
            # failed to drain. The process owner remains alive until a clean
            # drain completes; unexpected failures preserve the adapter.
            if ipc_drained:
                with self.operation_lock:
                    if self.adapter is not None:
                        try:
                            self.adapter.close()
                        except Exception:
                            LOG.exception("IBKR Gateway adapter cleanup failed")
            self.http.close()

    def stop(self) -> None:
        self.stop_event.set()


def main() -> int:
    parser = argparse.ArgumentParser(description="TTL IBKR Gateway Bridge")
    parser.add_argument("--version", action="version", version=f"TTL IBKR Bridge {BRIDGE_VERSION}")
    parser.add_argument("--config", type=Path, default=None, help="Optional path to config.json")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    try:
        config = load_config(args.config)
        bridge = TTLIBKRBridge(config)
    except BridgeConfigurationError as exc:
        LOG.error("Configuration error: %s", exc)
        return 2

    def request_stop(_signum: int, _frame: Any) -> None:
        bridge.stop()

    try:
        signal.signal(signal.SIGINT, request_stop)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, request_stop)
    except (ValueError, OSError):
        pass

    try:
        bridge.run()
    except KeyboardInterrupt:
        bridge.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
