from __future__ import annotations

import json
import os
import stat
import threading
import time
from pathlib import Path

import pytest

from ttl_local_provider_connector.runtime.local_ipc import (
    IPC_CREDENTIAL_REFERENCE,
    IPC_KEYRING_SERVICE,
    LocalIPCClient,
    LocalIPCError,
    LocalIPCServer,
    _CLIENT_DOMAIN,
    _SERVER_DOMAIN,
    _proof,
    _receive_packet,
    _send_packet,
    _endpoint_mac,
    provision_local_ipc_secret,
    read_verified_endpoint,
)


SECRET = "a5" * 32


class MemoryCredentialStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set_secret(self, reference: str, value: str) -> None:
        self.values[reference] = value

    def get_secret(self, reference: str) -> str | None:
        return self.values.get(reference)

    def delete_secret(self, reference: str) -> bool:
        return self.values.pop(reference, None) is not None


class FakeSocket:
    def __init__(self, payload: bytes) -> None:
        self.payload = bytearray(payload)

    def recv(self, size: int) -> bytes:
        result = bytes(self.payload[:size])
        del self.payload[:size]
        return result


def test_provision_local_ipc_secret_stores_random_key_once(tmp_path: Path) -> None:
    store = MemoryCredentialStore()
    lock_file = tmp_path / "ipc-credential.lock"
    provision_local_ipc_secret(store, lock_file=lock_file)
    saved = store.get_secret(IPC_CREDENTIAL_REFERENCE)

    assert isinstance(saved, str)
    assert len(saved) == 64
    assert saved != SECRET
    with pytest.raises(LocalIPCError, match="already_provisioned"):
        provision_local_ipc_secret(store, lock_file=lock_file)
    assert store.get_secret(IPC_CREDENTIAL_REFERENCE) == saved
    assert IPC_KEYRING_SERVICE.endswith("local-provider-connector")


def test_authenticated_encrypted_loopback_round_trip_for_approved_summaries(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "ibkr.endpoint.json"
    results = {
        "health": {"connected": True, "account_count": 3},
        "discover_accounts": {"account_count": 3},
        "acquire": {"collection_counts": {"accounts": 3, "positions": 8, "balances": 3}},
    }
    server = LocalIPCServer(
        lambda operation: results[operation],
        secret=SECRET,
        endpoint_file=endpoint,
    )
    server.start()
    client = LocalIPCClient(secret=SECRET, endpoint_file=endpoint)
    try:
        assert client.execute("health") == {"connected": True, "account_count": 3}
        assert client.execute("discover_accounts") == {"account_count": 3}
        assert client.execute("acquire") == {
            "collection_counts": {"accounts": 3, "positions": 8, "balances": 3}
        }
    finally:
        client.close()
        server.close()

    assert endpoint.exists() is False
    assert server.is_running is False


def test_endpoint_record_is_hmac_protected_and_private(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "ibkr.endpoint.json"
    server = LocalIPCServer(lambda _operation: {"connected": True, "account_count": 0}, secret=SECRET, endpoint_file=endpoint)
    server.start()
    try:
        assert read_verified_endpoint(endpoint, secret=SECRET)["host"] == "127.0.0.1"
        if os.name != "nt":
            assert stat.S_IMODE(endpoint.stat().st_mode) == 0o600
            assert stat.S_IMODE(endpoint.parent.stat().st_mode) == 0o700
        record = json.loads(endpoint.read_text(encoding="utf-8"))
        record["port"] = 1 if record["port"] != 1 else 2
        endpoint.write_text(json.dumps(record), encoding="utf-8")
        with pytest.raises(LocalIPCError, match="endpoint_authentication_failed"):
            read_verified_endpoint(endpoint, secret=SECRET)
    finally:
        server.close()


def test_wrong_secret_cannot_read_endpoint_or_authenticate(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "ibkr.endpoint.json"
    server = LocalIPCServer(lambda _operation: {"account_count": 1}, secret=SECRET, endpoint_file=endpoint)
    server.start()
    try:
        client = LocalIPCClient(secret="b6" * 32, endpoint_file=endpoint)
        with pytest.raises(LocalIPCError, match="endpoint_authentication_failed"):
            client.execute("discover_accounts")
    finally:
        server.close()


def test_endpoint_symlink_and_non_regular_file_are_rejected(tmp_path: Path) -> None:
    endpoint = tmp_path / "endpoint.json"
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="utf-8")
    try:
        endpoint.symlink_to(target)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symlink creation is not available on this runner: {exc}")
    with pytest.raises(LocalIPCError, match="symlink"):
        read_verified_endpoint(endpoint, secret=SECRET)


def test_unauthorized_trade_and_payload_operations_are_rejected_before_connect(tmp_path: Path) -> None:
    client = LocalIPCClient(secret=SECRET, endpoint_file=tmp_path / "missing.json")
    for operation in ("connect", "disconnect", "place_order", "modify_order", "cancel_order", "transfer", "withdraw"):
        with pytest.raises(LocalIPCError, match="operation_not_allowed"):
            client.execute(operation)
    with pytest.raises(LocalIPCError, match="payload_not_allowed"):
        client.execute_local_operation("health", {"account_id": "DU123456"})


def test_server_rejects_raw_account_identifiers_and_unapproved_summaries(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "endpoint.json"
    server = LocalIPCServer(
        lambda operation: (
            {"account_id": "DU123456"}
            if operation == "health"
            else {"collection_counts": {"accounts": True}}
        ),
        secret=SECRET,
        endpoint_file=endpoint,
    )
    server.start()
    client = LocalIPCClient(secret=SECRET, endpoint_file=endpoint)
    try:
        for operation in ("health", "acquire"):
            with pytest.raises(LocalIPCError, match="ipc_bridge_summary_invalid"):
                client.execute(operation)
    finally:
        server.close()


def test_mutual_authentication_proofs_are_nonce_and_direction_bound() -> None:
    endpoint_id = "00000000-0000-4000-8000-000000000001"
    server_nonce = bytes(range(32))
    client_nonce = bytes(reversed(range(32)))
    client_proof = _proof(bytes.fromhex(SECRET), _CLIENT_DOMAIN, endpoint_id, server_nonce, client_nonce)
    server_proof = _proof(bytes.fromhex(SECRET), _SERVER_DOMAIN, endpoint_id, server_nonce, client_nonce)

    assert client_proof != server_proof
    assert client_proof != _proof(
        bytes.fromhex(SECRET), _CLIENT_DOMAIN, endpoint_id, bytes(reversed(server_nonce)), client_nonce
    )
    assert client_proof != _proof(
        bytes.fromhex(SECRET), _CLIENT_DOMAIN, endpoint_id, server_nonce, bytes(reversed(client_nonce))
    )


def test_frame_reader_rejects_oversized_frame_before_reading_payload() -> None:
    fake = FakeSocket((64 * 1024 + 1).to_bytes(4, "big"))
    with pytest.raises(LocalIPCError, match="frame_size_invalid"):
        _receive_packet(fake, limit=64 * 1024)
    assert fake.payload == b""


def test_frame_writer_rejects_empty_and_oversized_payload() -> None:
    class Sink:
        sent = b""

        def sendall(self, value: bytes) -> None:
            self.sent += value

    sink = Sink()
    with pytest.raises(LocalIPCError, match="frame_size_invalid"):
        _send_packet(sink, b"", limit=4)
    with pytest.raises(LocalIPCError, match="frame_size_invalid"):
        _send_packet(sink, b"12345", limit=4)
    assert sink.sent == b""


def test_second_bridge_instance_cannot_take_active_endpoint_lock(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "endpoint.json"
    first = LocalIPCServer(lambda _operation: {"connected": True, "account_count": 0}, secret=SECRET, endpoint_file=endpoint)
    second = LocalIPCServer(lambda _operation: {"connected": True, "account_count": 0}, secret=SECRET, endpoint_file=endpoint)
    first.start()
    try:
        with pytest.raises(LocalIPCError, match="already_running"):
            second.start()
    finally:
        first.close()
        second.close()


def test_shutdown_stops_listener_then_waits_for_active_request_and_can_retry(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "endpoint.json"
    entered = threading.Event()
    release = threading.Event()

    def operation(_name: str):
        entered.set()
        release.wait(timeout=4.0)
        return {"connected": True, "account_count": 1}

    server = LocalIPCServer(operation, secret=SECRET, endpoint_file=endpoint)
    server.start()
    client = LocalIPCClient(secret=SECRET, endpoint_file=endpoint)
    results: list[object] = []

    def call() -> None:
        try:
            results.append(client.execute("health"))
        except Exception as exc:
            results.append(exc)

    worker = threading.Thread(target=call)
    worker.start()
    assert entered.wait(timeout=3.0)
    with pytest.raises(LocalIPCError, match="active_requests"):
        server.close(drain_timeout_seconds=1.0)

    release.set()
    worker.join(timeout=4.0)
    assert not worker.is_alive()
    assert results == [{"connected": True, "account_count": 1}]
    server.close()
    assert endpoint.exists() is False


def test_endpoint_pid_must_be_live_after_valid_mac(tmp_path: Path) -> None:
    endpoint = tmp_path / "ipc" / "endpoint.json"
    server = LocalIPCServer(lambda _operation: {"connected": True, "account_count": 0}, secret=SECRET, endpoint_file=endpoint)
    server.start()
    try:
        record = json.loads(endpoint.read_text(encoding="utf-8"))
        record["pid"] = 2_000_000_000
        record["mac"] = _endpoint_mac(bytes.fromhex(SECRET), record)
        endpoint.write_text(json.dumps(record), encoding="utf-8")
        with pytest.raises(LocalIPCError, match="ipc_server_not_running"):
            read_verified_endpoint(endpoint, secret=SECRET)
    finally:
        server.close()


def test_endpoint_record_remains_valid_after_multiple_days(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone
    endpoint = tmp_path / "ipc" / "endpoint.json"
    server = LocalIPCServer(lambda _operation: {"connected": True, "account_count": 0}, secret=SECRET, endpoint_file=endpoint)
    server.start()
    try:
        record = json.loads(endpoint.read_text(encoding="utf-8"))
        record["started_at"] = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        record["mac"] = _endpoint_mac(bytes.fromhex(SECRET), record)
        endpoint.write_text(json.dumps(record), encoding="utf-8")
        assert read_verified_endpoint(endpoint, secret=SECRET)["pid"] == os.getpid()
    finally:
        server.close()
