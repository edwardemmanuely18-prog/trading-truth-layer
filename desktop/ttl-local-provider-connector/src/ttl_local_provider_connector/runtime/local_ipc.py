"""Authenticated, encrypted loopback IPC for the local IBKR Bridge.

The IPC channel is deliberately per-user and read-only. A random shared key is
provisioned explicitly into Windows Credential Manager or macOS Keychain; it is
never written to the endpoint file, environment, command line or logs.
"""

from __future__ import annotations

import base64
import csv
import contextlib
import ctypes
import hashlib
import hmac
import json
import os
import secrets
import socket
import socketserver
import stat
import subprocess
import time
import struct
import threading
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ttl_local_provider_connector.platform.credential_store import (
    CredentialStore,
    CredentialStoreError,
    OSCredentialStore,
)
from ttl_local_provider_connector.platform.paths import application_data_dir


IPC_PROTOCOL_VERSION = 1
IPC_KEYRING_SERVICE = OSCredentialStore.DEFAULT_SERVICE_NAME
IPC_CREDENTIAL_REFERENCE = "local.ipc.bridge.shared.v1"
IPC_MAX_FRAME_BYTES = 64 * 1024
IPC_MAX_HANDSHAKE_BYTES = 4 * 1024
IPC_CONNECT_TIMEOUT_SECONDS = 5.0
IPC_SOCKET_TIMEOUT_SECONDS = 45.0
IPC_MAX_CONCURRENT_CLIENTS = 4
IPC_READ_ONLY_OPERATIONS = frozenset({"health", "discover_accounts", "acquire"})
IPC_COLLECTION_NAMES = frozenset({
    "accounts", "balances", "equities", "margins", "positions",
    "orders", "executions", "trades", "quotes", "market_data",
})
_ENDPOINT_DOMAIN = b"TTL-LPC-IPC-ENDPOINT-V1\x00"
_CLIENT_DOMAIN = b"TTL-LPC-IPC-CLIENT-V1\x00"
_SERVER_DOMAIN = b"TTL-LPC-IPC-SERVER-V1\x00"
_SESSION_INFO = b"TTL-LPC-IPC-AES256GCM-V1\x00"


class LocalIPCError(RuntimeError):
    """A local IPC operation failed with a sanitized, stable error code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Local provider IPC failed ({code}).")


def default_ibkr_endpoint_file() -> Path:
    """Endpoint metadata shared by the Agent and Bridge for the current OS user."""
    # The Bridge profile and listener live under the same IBKR Bridge
    # per-user application-data root. Using the LPC product root here would
    # make the separately packaged Agent unable to discover the endpoint.
    return application_data_dir(app_name="IBKR Bridge") / "ipc" / "ibkr-bridge.endpoint.json"


@contextlib.contextmanager
def _credential_provision_lock(lock_file: Path):
    """Cross-process advisory lock; the OS releases it automatically on crash."""
    _ensure_private_directory(lock_file.parent)
    if lock_file.is_symlink():
        raise LocalIPCError("ipc_credential_lock_symlink_rejected")
    flags = os.O_RDWR | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(lock_file, flags, 0o600)
    except OSError as exc:
        raise LocalIPCError("ipc_credential_lock_unavailable") from exc
    acquired = False
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b"\\x00")
                os.fsync(descriptor)
            os.lseek(descriptor, 0, os.SEEK_SET)
            try:
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                acquired = True
            except OSError as exc:
                raise LocalIPCError("ipc_credential_provision_in_progress") from exc
            _apply_windows_acl(lock_file, directory=False)
        else:
            import fcntl

            os.fchmod(descriptor, 0o600)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except BlockingIOError as exc:
                raise LocalIPCError("ipc_credential_provision_in_progress") from exc
        yield
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(descriptor)


def _resolve_credential_store(credential_store: CredentialStore | None) -> CredentialStore:
    try:
        return credential_store or OSCredentialStore(service_name=IPC_KEYRING_SERVICE)
    except CredentialStoreError as exc:
        raise LocalIPCError("ipc_credential_store_unavailable") from exc
    except Exception as exc:
        raise LocalIPCError("ipc_credential_store_unavailable") from exc


def provision_local_ipc_secret(
    credential_store: CredentialStore | None = None,
    *,
    lock_file: Path | None = None,
) -> None:
    """Create the shared IPC secret once; an existing key is never overwritten."""
    store = _resolve_credential_store(credential_store)
    provision_lock = Path(lock_file or (
        default_ibkr_endpoint_file().parent / "ipc-credential.provision.lock"
    ))
    with _credential_provision_lock(provision_lock):
        existing = store.get_secret(IPC_CREDENTIAL_REFERENCE)
        if existing is not None:
            raise LocalIPCError("ipc_credential_already_provisioned")
        secret = secrets.token_hex(32)
        store.set_secret(IPC_CREDENTIAL_REFERENCE, secret)
        if store.get_secret(IPC_CREDENTIAL_REFERENCE) != secret:
            raise LocalIPCError("ipc_credential_store_verification_failed")


def load_local_ipc_secret(
    credential_store: CredentialStore | None = None,
) -> str:
    """Load and validate the shared key from the current user's OS credential store."""
    store = _resolve_credential_store(credential_store)
    secret = store.get_secret(IPC_CREDENTIAL_REFERENCE)
    if not isinstance(secret, str) or len(secret) != 64:
        raise LocalIPCError("ipc_credential_not_provisioned")
    try:
        decoded = bytes.fromhex(secret)
    except ValueError as exc:
        raise LocalIPCError("ipc_credential_invalid") from exc
    if len(decoded) != 32:
        raise LocalIPCError("ipc_credential_invalid")
    return secret


def _secret_bytes(secret: str | bytes) -> bytes:
    if isinstance(secret, str):
        try:
            value = bytes.fromhex(secret)
        except ValueError as exc:
            raise LocalIPCError("ipc_credential_invalid") from exc
    elif isinstance(secret, bytes):
        value = secret
    else:
        raise LocalIPCError("ipc_credential_invalid")
    if len(value) != 32:
        raise LocalIPCError("ipc_credential_invalid")
    return value


def _canonical_json(value: Mapping[str, Any]) -> bytes:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise LocalIPCError("ipc_message_invalid") from exc


def _read_exact(connection: socket.socket, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        part = connection.recv(count - len(chunks))
        if not part:
            raise LocalIPCError("ipc_connection_closed")
        chunks.extend(part)
    return bytes(chunks)


def _send_packet(connection: socket.socket, payload: bytes, *, limit: int) -> None:
    if not payload or len(payload) > limit:
        raise LocalIPCError("ipc_frame_size_invalid")
    connection.sendall(struct.pack("!I", len(payload)) + payload)


def _receive_packet(connection: socket.socket, *, limit: int) -> bytes:
    length = struct.unpack("!I", _read_exact(connection, 4))[0]
    if length <= 0 or length > limit:
        raise LocalIPCError("ipc_frame_size_invalid")
    return _read_exact(connection, length)


def _json_packet(connection: socket.socket, value: Mapping[str, Any], *, limit: int) -> None:
    _send_packet(connection, _canonical_json(value), limit=limit)


def _receive_json_packet(connection: socket.socket, *, limit: int) -> dict[str, Any]:
    try:
        value = json.loads(_receive_packet(connection, limit=limit).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalIPCError("ipc_message_invalid") from exc
    if not isinstance(value, dict):
        raise LocalIPCError("ipc_message_invalid")
    return value


def _endpoint_payload(record: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key != "mac"}


def _endpoint_mac(secret: bytes, record: Mapping[str, Any]) -> str:
    return hmac.new(
        secret,
        _ENDPOINT_DOMAIN + _canonical_json(_endpoint_payload(record)),
        hashlib.sha256,
    ).hexdigest()


def _apply_windows_acl(path: Path, *, directory: bool) -> None:
    """Restrict endpoint metadata to the current user and LocalSystem."""
    if os.name != "nt":
        return
    try:
        result = subprocess.run(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5.0,
            shell=False,
        )
        rows = list(csv.reader(result.stdout.splitlines()))
        sid = rows[0][-1].strip() if rows and rows[0] else ""
        if not sid.startswith("S-1-"):
            raise ValueError("current user SID unavailable")
        user_right = f"*{sid}:" + ("(OI)(CI)F" if directory else "F")
        system_right = "*S-1-5-18:" + ("(OI)(CI)F" if directory else "F")
        subprocess.run(
            ["icacls.exe", str(path), "/inheritance:r", "/grant:r", user_right, system_right],
            check=True,
            capture_output=True,
            text=True,
            timeout=10.0,
            shell=False,
        )
    except Exception as exc:
        raise LocalIPCError("ipc_windows_acl_unavailable") from exc


def _ensure_private_directory(directory: Path) -> None:
    if directory.is_symlink():
        raise LocalIPCError("ipc_endpoint_directory_symlink_rejected")
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if directory.is_symlink() or not directory.is_dir():
            raise LocalIPCError("ipc_endpoint_directory_invalid")
        if os.name != "nt":
            os.chmod(directory, 0o700)
        else:
            _apply_windows_acl(directory, directory=True)
    except LocalIPCError:
        raise
    except OSError as exc:
        raise LocalIPCError("ipc_endpoint_directory_unavailable") from exc


def _write_endpoint_file(path: Path, payload: Mapping[str, Any]) -> None:
    _ensure_private_directory(path.parent)
    if path.is_symlink():
        raise LocalIPCError("ipc_endpoint_file_symlink_rejected")
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor: int | None = None
    try:
        descriptor = os.open(temporary, flags, 0o600)
        data = _canonical_json(payload)
        with os.fdopen(descriptor, "wb", closefd=True) as handle:
            descriptor = None
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        else:
            _apply_windows_acl(temporary, directory=False)
        os.replace(temporary, path)
        if os.name != "nt":
            os.chmod(path, 0o600)
        else:
            _apply_windows_acl(path, directory=False)
    except LocalIPCError:
        raise
    except OSError as exc:
        raise LocalIPCError("ipc_endpoint_publish_failed") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def read_verified_endpoint(
    endpoint_file: Path | None = None,
    *,
    secret: str | bytes,
) -> dict[str, Any]:
    key = _secret_bytes(secret)
    path = Path(endpoint_file or default_ibkr_endpoint_file())
    if path.is_symlink():
        raise LocalIPCError("ipc_endpoint_file_symlink_rejected")
    descriptor: int | None = None
    try:
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise LocalIPCError("ipc_endpoint_invalid")
        if metadata.st_size <= 0 or metadata.st_size > IPC_MAX_HANDSHAKE_BYTES:
            raise LocalIPCError("ipc_endpoint_invalid")
        if os.name != "nt":
            if metadata.st_uid != os.getuid() or (metadata.st_mode & 0o077):
                raise LocalIPCError("ipc_endpoint_permissions_invalid")
        with os.fdopen(descriptor, "rb", closefd=True) as handle:
            descriptor = None
            raw = handle.read(IPC_MAX_HANDSHAKE_BYTES + 1)
    except LocalIPCError:
        raise
    except OSError as exc:
        raise LocalIPCError("ipc_endpoint_unavailable") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
    if not raw or len(raw) > IPC_MAX_HANDSHAKE_BYTES:
        raise LocalIPCError("ipc_endpoint_invalid")
    try:
        record = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalIPCError("ipc_endpoint_invalid") from exc
    if not isinstance(record, dict) or set(record) != {
        "protocol_version", "endpoint_id", "instance_id", "host",
        "port", "pid", "started_at", "mac",
    }:
        raise LocalIPCError("ipc_endpoint_invalid")
    supplied_mac = record.get("mac")
    if not isinstance(supplied_mac, str) or not hmac.compare_digest(
        supplied_mac,
        _endpoint_mac(key, record),
    ):
        raise LocalIPCError("ipc_endpoint_authentication_failed")
    if (
        isinstance(record.get("protocol_version"), bool)
        or record.get("protocol_version") != IPC_PROTOCOL_VERSION
        or record.get("host") != "127.0.0.1"
        or isinstance(record.get("port"), bool)
        or not isinstance(record.get("port"), int)
        or not 1 <= record["port"] <= 65535
    ):
        raise LocalIPCError("ipc_endpoint_invalid")
    try:
        record["endpoint_id"] = str(uuid.UUID(str(record["endpoint_id"])))
        record["instance_id"] = str(uuid.UUID(str(record["instance_id"])))
        started = datetime.fromisoformat(str(record["started_at"]).replace("Z", "+00:00"))
        age_seconds = (datetime.now(timezone.utc) - started).total_seconds()
        # A Bridge can remain running for days or weeks. Reject implausibly
        # future-dated metadata, but do not expire a live authenticated process
        # solely because its endpoint record is old.
        if started.utcoffset() is None or age_seconds < -60:
            raise ValueError("endpoint age")
        pid = record["pid"]
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise ValueError("pid")
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise LocalIPCError("ipc_endpoint_invalid") from exc
    if not _pid_is_alive(record["pid"]):
        raise LocalIPCError("ipc_server_not_running")
    return record


def _derive_session_key(secret: bytes, server_nonce: bytes, client_nonce: bytes, endpoint_id: str) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=server_nonce + client_nonce,
        info=_SESSION_INFO + endpoint_id.encode("ascii"),
    ).derive(secret)


def _proof(secret: bytes, domain: bytes, endpoint_id: str, server_nonce: bytes, client_nonce: bytes) -> str:
    message = domain + endpoint_id.encode("ascii") + b"\x00" + server_nonce + client_nonce
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _encrypt_packet(key: bytes, endpoint_id: str, direction: str, value: Mapping[str, Any]) -> bytes:
    nonce = secrets.token_bytes(12)
    aad = f"ttl-lpc-local-ipc-v{IPC_PROTOCOL_VERSION}:{endpoint_id}:{direction}".encode("ascii")
    ciphertext = AESGCM(key).encrypt(nonce, _canonical_json(value), aad)
    return nonce + ciphertext


def _decrypt_packet(key: bytes, endpoint_id: str, direction: str, packet: bytes) -> dict[str, Any]:
    if len(packet) < 12 + 16 or len(packet) > IPC_MAX_FRAME_BYTES:
        raise LocalIPCError("ipc_encrypted_frame_invalid")
    nonce, ciphertext = packet[:12], packet[12:]
    aad = f"ttl-lpc-local-ipc-v{IPC_PROTOCOL_VERSION}:{endpoint_id}:{direction}".encode("ascii")
    try:
        clear = AESGCM(key).decrypt(nonce, ciphertext, aad)
        value = json.loads(clear.decode("utf-8"))
    except Exception as exc:
        raise LocalIPCError("ipc_frame_authentication_failed") from exc
    if not isinstance(value, dict):
        raise LocalIPCError("ipc_message_invalid")
    return value


def _validate_summary(operation: str, value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise LocalIPCError("ipc_bridge_summary_invalid")
    result = dict(value)
    if operation == "health":
        connected = result.get("connected")
        count = result.get("account_count")
        if (
            not isinstance(connected, bool)
            or isinstance(count, bool)
            or not isinstance(count, int)
            or not 0 <= count <= 10_000_000
            or set(result) != {"connected", "account_count"}
        ):
            raise LocalIPCError("ipc_bridge_summary_invalid")
        return {"connected": connected, "account_count": count}
    if operation == "discover_accounts":
        count = result.get("account_count")
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or not 0 <= count <= 10_000_000
            or set(result) != {"account_count"}
        ):
            raise LocalIPCError("ipc_bridge_summary_invalid")
        return {"account_count": count}
    if operation == "acquire":
        counts = result.get("collection_counts")
        if not isinstance(counts, Mapping) or set(result) != {"collection_counts"}:
            raise LocalIPCError("ipc_bridge_summary_invalid")
        normalized: dict[str, int] = {}
        for name, count in counts.items():
            if (
                name not in IPC_COLLECTION_NAMES
                or isinstance(count, bool)
                or not isinstance(count, int)
                or not 0 <= count <= 10_000_000
            ):
                raise LocalIPCError("ipc_bridge_summary_invalid")
            normalized[str(name)] = count
        return {"collection_counts": normalized}
    raise LocalIPCError("ipc_operation_not_allowed")


def _validate_request(value: Mapping[str, Any]) -> tuple[str, str]:
    if set(value) != {"schema_version", "message_type", "request_id", "operation", "payload"}:
        raise LocalIPCError("ipc_request_invalid")
    if (
        isinstance(value.get("schema_version"), bool)
        or value.get("schema_version") != IPC_PROTOCOL_VERSION
        or value.get("message_type") != "request"
    ):
        raise LocalIPCError("ipc_request_invalid")
    try:
        request_id = str(uuid.UUID(str(value.get("request_id"))))
    except (ValueError, TypeError, AttributeError) as exc:
        raise LocalIPCError("ipc_request_invalid") from exc
    operation = value.get("operation")
    if not isinstance(operation, str) or operation not in IPC_READ_ONLY_OPERATIONS:
        raise LocalIPCError("ipc_operation_not_allowed")
    if value.get("payload") != {}:
        raise LocalIPCError("ipc_payload_not_allowed")
    return request_id, operation


def _pid_is_alive(pid: int) -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        # OpenProcess(SYNCHRONIZE) is a non-invasive process-liveness check on
        # Windows; os.kill(pid, 0) is not consistently implemented there.
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x00100000, 0, pid)
        if not handle:
            error = ctypes.get_last_error()
            return error == 5  # ERROR_ACCESS_DENIED means the process exists.
        kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


class _ThreadedIPCServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = False
    daemon_threads = True
    block_on_close = False
    request_queue_size = 16

    def process_request(self, request: socket.socket, client_address: Any) -> None:
        # Acquire before creating a thread, so unauthenticated clients cannot
        # exhaust the process with unbounded ThreadingTCPServer handler threads.
        if not self.ipc_owner._slots.acquire(blocking=False):  # type: ignore[attr-defined]
            self.shutdown_request(request)
            return
        self.ipc_owner._handler_started()  # type: ignore[attr-defined]
        try:
            super().process_request(request, client_address)
        except Exception:
            self.ipc_owner._handler_finished()  # type: ignore[attr-defined]
            self.ipc_owner._slots.release()  # type: ignore[attr-defined]
            raise

    def process_request_thread(self, request: socket.socket, client_address: Any) -> None:
        try:
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            try:
                self.shutdown_request(request)
            finally:
                self.ipc_owner._handler_finished()  # type: ignore[attr-defined]
                self.ipc_owner._slots.release()  # type: ignore[attr-defined]


class _IPCRequestHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(IPC_SOCKET_TIMEOUT_SECONDS)
        self.server.ipc_owner._handle_connection(self.request)  # type: ignore[attr-defined]


class LocalIPCServer:
    """Single-user loopback server with mutual authentication and AEAD frames."""

    def __init__(
        self,
        operation_handler: Callable[[str], Mapping[str, Any]],
        *,
        secret: str | bytes,
        endpoint_file: Path | None = None,
        max_concurrent_clients: int = IPC_MAX_CONCURRENT_CLIENTS,
    ) -> None:
        if not callable(operation_handler):
            raise ValueError("A trusted local IPC operation handler is required.")
        if isinstance(max_concurrent_clients, bool) or not 1 <= max_concurrent_clients <= 16:
            raise ValueError("Local IPC concurrency must be between 1 and 16.")
        self._handler = operation_handler
        self._secret = _secret_bytes(secret)
        self.endpoint_file = Path(endpoint_file or default_ibkr_endpoint_file())
        self._slots = threading.BoundedSemaphore(max_concurrent_clients)
        self._handler_condition = threading.Condition()
        self._active_handlers = 0
        self._lock = threading.RLock()
        self._close_lock = threading.Lock()
        self._server: _ThreadedIPCServer | None = None
        self._thread: threading.Thread | None = None
        self._instance_id = str(uuid.uuid4())
        self._endpoint_id = str(uuid.uuid4())
        self._lock_file = self.endpoint_file.with_suffix(self.endpoint_file.suffix + ".lock")
        self._lock_owned = False
        self._lock_fd: int | None = None
        self._closed = False
        self._closing = False
        self._shutdown_started = False

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._server is not None and not self._closed and not self._closing

    def _handler_started(self) -> None:
        with self._handler_condition:
            self._active_handlers += 1

    def _handler_finished(self) -> None:
        with self._handler_condition:
            self._active_handlers = max(0, self._active_handlers - 1)
            self._handler_condition.notify_all()

    def _wait_for_handlers(self, timeout_seconds: float = 50.0) -> bool:
        end = time.monotonic() + timeout_seconds
        with self._handler_condition:
            while self._active_handlers:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    return False
                self._handler_condition.wait(timeout=min(remaining, 0.5))
            return True

    def _acquire_instance_lock(self) -> None:
        """Hold an OS lock for the server lifetime; process death releases it."""
        _ensure_private_directory(self._lock_file.parent)
        if self._lock_file.is_symlink():
            raise LocalIPCError("ipc_instance_lock_symlink_rejected")
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(self._lock_file, flags, 0o600)
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                raise LocalIPCError("ipc_instance_lock_invalid")
            if os.name != "nt":
                os.fchmod(descriptor, 0o600)
            else:
                _apply_windows_acl(self._lock_file, directory=False)

            if os.name == "nt":
                import msvcrt

                if metadata.st_size == 0:
                    os.write(descriptor, b"\\x00")
                    os.fsync(descriptor)
                os.lseek(descriptor, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    raise LocalIPCError("ipc_server_already_running") from exc
            else:
                import fcntl

                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise LocalIPCError("ipc_server_already_running") from exc

            payload = _canonical_json({
                "pid": os.getpid(),
                "instance_id": self._instance_id,
                "endpoint_id": self._endpoint_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            os.ftruncate(descriptor, 0)
            os.lseek(descriptor, 0, os.SEEK_SET)
            os.write(descriptor, payload)
            os.fsync(descriptor)
            self._lock_fd = descriptor
            self._lock_owned = True
        except LocalIPCError:
            if "descriptor" in locals() and descriptor != self._lock_fd:
                os.close(descriptor)
            raise
        except OSError as exc:
            if "descriptor" in locals() and descriptor != self._lock_fd:
                os.close(descriptor)
            raise LocalIPCError("ipc_instance_lock_unavailable") from exc

    def _release_instance_lock(self) -> None:
        descriptor = self._lock_fd
        if descriptor is None:
            self._lock_owned = False
            return
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            os.close(descriptor)
            self._lock_fd = None
            self._lock_owned = False

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._closed or self._closing:
                raise LocalIPCError("ipc_server_closed")
            if self._server is not None:
                raise LocalIPCError("ipc_server_already_running")
            self._acquire_instance_lock()
            try:
                server = _ThreadedIPCServer(("127.0.0.1", 0), _IPCRequestHandler)
                server.ipc_owner = self  # type: ignore[attr-defined]
                server.timeout = 0.25
                self._server = server
                record = {
                    "protocol_version": IPC_PROTOCOL_VERSION,
                    "endpoint_id": self._endpoint_id,
                    "instance_id": self._instance_id,
                    "host": "127.0.0.1",
                    "port": int(server.server_address[1]),
                    "pid": os.getpid(),
                    "started_at": datetime.now(timezone.utc).isoformat(),
                }
                record["mac"] = _endpoint_mac(self._secret, record)
                self._thread = threading.Thread(
                    target=server.serve_forever,
                    name="TTLLocalProviderIPC",
                    kwargs={"poll_interval": 0.25},
                    daemon=True,
                )
                self._thread.start()
                _write_endpoint_file(self.endpoint_file, record)
                return dict(record)
            except Exception:
                if self._server is not None:
                    thread = self._thread
                    if thread is not None and thread.is_alive():
                        self._server.shutdown()
                    self._server.server_close()
                    self._server = None
                thread = self._thread
                self._thread = None
                if thread is not None and thread is not threading.current_thread():
                    thread.join(timeout=3.0)
                try:
                    current = read_verified_endpoint(self.endpoint_file, secret=self._secret)
                    if current.get("instance_id") == self._instance_id:
                        self.endpoint_file.unlink(missing_ok=True)
                except LocalIPCError:
                    pass
                self._release_instance_lock()
                raise

    def _handle_connection(self, connection: socket.socket) -> None:
        try:
            self._serve_authenticated_request(connection)
        except LocalIPCError:
            # Do not write unauthenticated error details or raw exception text.
            return
        except Exception:
            return

    def _serve_authenticated_request(self, connection: socket.socket) -> None:
        server_nonce = secrets.token_bytes(32)
        _json_packet(connection, {
            "protocol_version": IPC_PROTOCOL_VERSION,
            "endpoint_id": self._endpoint_id,
            "server_nonce": base64.b64encode(server_nonce).decode("ascii"),
        }, limit=IPC_MAX_HANDSHAKE_BYTES)
        client_message = _receive_json_packet(connection, limit=IPC_MAX_HANDSHAKE_BYTES)
        if set(client_message) != {"endpoint_id", "client_nonce", "proof"}:
            raise LocalIPCError("ipc_authentication_failed")
        try:
            client_nonce = base64.b64decode(client_message["client_nonce"], validate=True)
            supplied_proof = str(client_message["proof"])
        except (KeyError, TypeError, ValueError) as exc:
            raise LocalIPCError("ipc_authentication_failed") from exc
        if (
            client_message.get("endpoint_id") != self._endpoint_id
            or len(client_nonce) != 32
            or not hmac.compare_digest(
                supplied_proof,
                _proof(self._secret, _CLIENT_DOMAIN, self._endpoint_id, server_nonce, client_nonce),
            )
        ):
            raise LocalIPCError("ipc_authentication_failed")

        _json_packet(connection, {
            "server_proof": _proof(
                self._secret,
                _SERVER_DOMAIN,
                self._endpoint_id,
                server_nonce,
                client_nonce,
            ),
        }, limit=IPC_MAX_HANDSHAKE_BYTES)
        session_key = _derive_session_key(
            self._secret,
            server_nonce,
            client_nonce,
            self._endpoint_id,
        )

        request_value = _decrypt_packet(
            session_key,
            self._endpoint_id,
            "client-to-server",
            _receive_packet(connection, limit=IPC_MAX_FRAME_BYTES),
        )
        request_id, operation = _validate_request(request_value)
        try:
            summary = _validate_summary(operation, self._handler(operation))
            response = {
                "schema_version": IPC_PROTOCOL_VERSION,
                "message_type": "response",
                "request_id": request_id,
                "operation": operation,
                "outcome": "succeeded",
                "result": summary,
                "error_code": None,
            }
        except LocalIPCError as exc:
            response = {
                "schema_version": IPC_PROTOCOL_VERSION,
                "message_type": "response",
                "request_id": request_id,
                "operation": operation,
                "outcome": "failed",
                "result": {},
                "error_code": exc.code,
            }
        except Exception:
            response = {
                "schema_version": IPC_PROTOCOL_VERSION,
                "message_type": "response",
                "request_id": request_id,
                "operation": operation,
                "outcome": "failed",
                "result": {},
                "error_code": "ipc_bridge_operation_failed",
            }
        encrypted = _encrypt_packet(
            session_key,
            self._endpoint_id,
            "server-to-client",
            response,
        )
        _send_packet(connection, encrypted, limit=IPC_MAX_FRAME_BYTES)

    def close(self, *, drain_timeout_seconds: float = 50.0) -> None:
        # Serialize close callers so no second caller can unlink the endpoint
        # while the first caller is still stopping the accept loop.
        with self._close_lock:
            self._close_once(drain_timeout_seconds=drain_timeout_seconds)

    def _close_once(self, *, drain_timeout_seconds: float) -> None:
        if (
            isinstance(drain_timeout_seconds, bool)
            or not isinstance(drain_timeout_seconds, (int, float))
            or not 1.0 <= float(drain_timeout_seconds) <= 180.0
        ):
            raise ValueError("IPC drain timeout must be between 1 and 180 seconds.")
        with self._lock:
            if self._closed:
                return
            self._closing = True
            server = self._server
            thread = self._thread
            shutdown_needed = server is not None and not self._shutdown_started
            if shutdown_needed:
                self._shutdown_started = True
        if shutdown_needed and server is not None:
            server.shutdown()
            server.server_close()
            with self._lock:
                self._server = None
                self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

        if not self._wait_for_handlers(float(drain_timeout_seconds)):
            # Leave endpoint/lock metadata intact until a later retry completes
            # the drain; a competing instance must not claim this endpoint.
            raise LocalIPCError("ipc_shutdown_active_requests")

        try:
            record = read_verified_endpoint(self.endpoint_file, secret=self._secret)
            if record.get("instance_id") == self._instance_id:
                self.endpoint_file.unlink(missing_ok=True)
        except LocalIPCError:
            pass
        self._release_instance_lock()
        with self._lock:
            self._closed = True
            self._closing = False

    def __enter__(self) -> "LocalIPCServer":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


class LocalIPCClient:
    """One-request authenticated client; each call uses a fresh session key."""

    def __init__(
        self,
        *,
        secret: str | bytes,
        endpoint_file: Path | None = None,
        timeout_seconds: float = IPC_CONNECT_TIMEOUT_SECONDS,
    ) -> None:
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 1.0 <= float(timeout_seconds) <= 15.0
        ):
            raise ValueError("Local IPC timeout must be between 1 and 15 seconds.")
        self._secret = _secret_bytes(secret)
        self.endpoint_file = Path(endpoint_file or default_ibkr_endpoint_file())
        self.timeout_seconds = float(timeout_seconds)

    @classmethod
    def from_credential_store(
        cls,
        credential_store: CredentialStore | None = None,
        *,
        endpoint_file: Path | None = None,
        timeout_seconds: float = IPC_CONNECT_TIMEOUT_SECONDS,
    ) -> "LocalIPCClient":
        return cls(
            secret=load_local_ipc_secret(credential_store),
            endpoint_file=endpoint_file,
            timeout_seconds=timeout_seconds,
        )

    def execute(self, operation: str, *, request_id: str | None = None) -> dict[str, Any]:
        if not isinstance(operation, str) or operation not in IPC_READ_ONLY_OPERATIONS:
            raise LocalIPCError("ipc_operation_not_allowed")
        endpoint = read_verified_endpoint(self.endpoint_file, secret=self._secret)
        try:
            request_id = str(uuid.UUID(request_id)) if request_id is not None else str(uuid.uuid4())
        except (ValueError, TypeError, AttributeError) as exc:
            raise LocalIPCError("ipc_request_invalid") from exc
        try:
            with socket.create_connection(
                (endpoint["host"], endpoint["port"]),
                timeout=self.timeout_seconds,
            ) as connection:
                connection.settimeout(IPC_SOCKET_TIMEOUT_SECONDS)
                session_key = self._perform_handshake(connection, endpoint)
                request = {
                    "schema_version": IPC_PROTOCOL_VERSION,
                    "message_type": "request",
                    "request_id": request_id,
                    "operation": operation,
                    "payload": {},
                }
                encrypted = _encrypt_packet(
                    session_key,
                    endpoint["endpoint_id"],
                    "client-to-server",
                    request,
                )
                _send_packet(connection, encrypted, limit=IPC_MAX_FRAME_BYTES)
                response = _decrypt_packet(
                    session_key,
                    endpoint["endpoint_id"],
                    "server-to-client",
                    _receive_packet(connection, limit=IPC_MAX_FRAME_BYTES),
                )
        except LocalIPCError:
            raise
        except (OSError, TimeoutError) as exc:
            raise LocalIPCError("ipc_connection_failed") from exc
        if set(response) != {
            "schema_version", "message_type", "request_id", "operation",
            "outcome", "result", "error_code",
        }:
            raise LocalIPCError("ipc_response_invalid")
        if (
            isinstance(response.get("schema_version"), bool)
            or response.get("schema_version") != IPC_PROTOCOL_VERSION
            or response.get("message_type") != "response"
            or response.get("request_id") != request_id
            or response.get("operation") != operation
        ):
            raise LocalIPCError("ipc_response_correlation_failed")
        if response.get("outcome") != "succeeded":
            code = response.get("error_code")
            if not isinstance(code, str) or not code.replace("_", "").isalnum():
                code = "ipc_remote_operation_failed"
            raise LocalIPCError(code)
        return _validate_summary(operation, response.get("result"))

    def _perform_handshake(self, connection: socket.socket, endpoint: Mapping[str, Any]) -> bytes:
        hello = _receive_json_packet(connection, limit=IPC_MAX_HANDSHAKE_BYTES)
        if set(hello) != {"protocol_version", "endpoint_id", "server_nonce"}:
            raise LocalIPCError("ipc_peer_identity_failed")
        if (
            isinstance(hello.get("protocol_version"), bool)
            or hello.get("protocol_version") != IPC_PROTOCOL_VERSION
            or hello.get("endpoint_id") != endpoint["endpoint_id"]
        ):
            raise LocalIPCError("ipc_peer_identity_failed")
        try:
            server_nonce = base64.b64decode(hello["server_nonce"], validate=True)
        except (KeyError, ValueError, TypeError) as exc:
            raise LocalIPCError("ipc_authentication_failed") from exc
        if len(server_nonce) != 32:
            raise LocalIPCError("ipc_authentication_failed")
        client_nonce = secrets.token_bytes(32)
        _json_packet(connection, {
            "endpoint_id": endpoint["endpoint_id"],
            "client_nonce": base64.b64encode(client_nonce).decode("ascii"),
            "proof": _proof(
                self._secret,
                _CLIENT_DOMAIN,
                endpoint["endpoint_id"],
                server_nonce,
                client_nonce,
            ),
        }, limit=IPC_MAX_HANDSHAKE_BYTES)
        server_message = _receive_json_packet(connection, limit=IPC_MAX_HANDSHAKE_BYTES)
        if set(server_message) != {"server_proof"}:
            raise LocalIPCError("ipc_server_authentication_failed")
        expected = _proof(
            self._secret,
            _SERVER_DOMAIN,
            endpoint["endpoint_id"],
            server_nonce,
            client_nonce,
        )
        if not hmac.compare_digest(str(server_message.get("server_proof", "")), expected):
            raise LocalIPCError("ipc_server_authentication_failed")
        return _derive_session_key(
            self._secret,
            server_nonce,
            client_nonce,
            endpoint["endpoint_id"],
        )

    def execute_local_operation(
        self,
        operation: str,
        payload: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        if payload is not None and payload:
            raise LocalIPCError("ipc_payload_not_allowed")
        return self.execute(operation)

    def close(self) -> None:
        """No persistent socket or background thread is owned by the client."""


class _KeyringCredentialStore:
    """Lazy adapter so endpoint/transport tests can inject an in-memory store."""

    def __init__(self) -> None:
        self._store = OSCredentialStore(service_name=IPC_KEYRING_SERVICE)

    def set_secret(self, reference: str, value: str) -> None:
        self._store.set_secret(reference, value)

    def get_secret(self, reference: str) -> str | None:
        return self._store.get_secret(reference)

    def delete_secret(self, reference: str) -> bool:
        return self._store.delete_secret(reference)


def create_local_ipc_client(
    *,
    endpoint_file: Path | None = None,
    credential_store: CredentialStore | None = None,
) -> LocalIPCClient:
    return LocalIPCClient.from_credential_store(
        credential_store or _KeyringCredentialStore(),
        endpoint_file=endpoint_file,
    )


class IBKRLocalIPCService:
    """Own the loopback IPC server around an existing TTLIBKRBridge instance."""

    def __init__(
        self,
        bridge: Any,
        *,
        secret: str | bytes | None = None,
        credential_store: CredentialStore | None = None,
        endpoint_file: Path | None = None,
    ) -> None:
        if not callable(getattr(bridge, "execute_local_operation", None)):
            raise LocalIPCError("ipc_bridge_operation_port_required")
        if secret is None:
            secret = load_local_ipc_secret(credential_store)
        self._server = LocalIPCServer(
            lambda operation: bridge.execute_local_operation(operation, None),
            secret=secret,
            endpoint_file=endpoint_file,
        )
        self._lock = threading.RLock()
        self._endpoint: dict[str, Any] | None = None
        self._closed = False

    @property
    def endpoint(self) -> Mapping[str, Any] | None:
        if self._endpoint is None:
            return None
        return dict(self._endpoint)

    def start(self) -> Mapping[str, Any]:
        with self._lock:
            if self._closed:
                raise LocalIPCError("ipc_service_closed")
            if self._endpoint is not None:
                raise LocalIPCError("ipc_service_already_started")
            self._endpoint = self._server.start()
            return dict(self._endpoint)

    def close(self, *, drain_timeout_seconds: float = 180.0) -> None:
        with self._lock:
            if self._closed:
                return
            self._server.close(drain_timeout_seconds=drain_timeout_seconds)
            self._closed = True
            self._endpoint = None

    def __enter__(self) -> "IBKRLocalIPCService":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
