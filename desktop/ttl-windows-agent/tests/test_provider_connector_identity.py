from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections import deque
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ttl_windows_agent.device_identity import DeviceIdentity
from ttl_windows_agent.provider_connector_identity import (
    ProviderConnectorIdentity,
    ProviderConnectorIdentityError,
    ProviderConnectorIdentityStore,
    ProviderConnectorPairingClient,
    ProviderConnectorCommandClient,
)


class FakeProtector:
    _KEY = b"ttl-agent-test-protector-v1"

    def protect(self, plaintext: bytes) -> bytes:
        return b"TEST1" + bytes(
            value ^ self._KEY[index % len(self._KEY)]
            for index, value in enumerate(plaintext)
        )

    def unprotect(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(b"TEST1"):
            raise ValueError("invalid test ciphertext")
        return bytes(
            value ^ self._KEY[index % len(self._KEY)]
            for index, value in enumerate(ciphertext[5:])
        )


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self) -> dict[str, Any]:
        return dict(self.payload)


class FakeClient:
    def __init__(self, responses: deque[Any], calls: list[dict[str, Any]]) -> None:
        self.responses = responses
        self.calls = calls

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    async def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        result = self.responses.popleft()
        if isinstance(result, BaseException):
            raise result
        return result


def _device_identity() -> DeviceIdentity:
    key = Ed25519PrivateKey.generate()
    private_key = key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return DeviceIdentity(
        agent_id=str(uuid.uuid4()),
        access_token="ttl_agent_" + "a" * 64,
        private_key=private_key,
        api_base_url="https://api.tradingtruthlayer.example/",
    )


def _connector_identity(enrollment_id: str | None = None) -> ProviderConnectorIdentity:
    key = Ed25519PrivateKey.generate()
    private_key = key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return ProviderConnectorIdentity(
        workspace_id=41,
        enrollment_id=enrollment_id or str(uuid.uuid4()),
        provider_key="mt5",
        private_key=private_key,
        api_base_url="https://api.tradingtruthlayer.example",
        connector_id=str(uuid.uuid4()),
        credential_token="ttl_provider_connector_" + "b" * 64,
    )


def test_connector_identity_store_encrypts_and_round_trips(tmp_path: Path) -> None:
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    identity = _connector_identity()

    store.save(identity)

    path = store.path_for(identity.enrollment_id)
    text = path.read_text(encoding="utf-8")
    assert "windows-dpapi-current-user" in text
    assert identity.credential_token not in text
    assert base64.urlsafe_b64encode(identity.private_key).decode("ascii") not in text
    assert "private_key" not in text
    assert store.load(identity.enrollment_id) == identity
    assert store.delete(identity.enrollment_id) is True
    assert store.load(identity.enrollment_id) is None
    assert store.delete(identity.enrollment_id) is False


def test_connector_identity_store_rejects_path_traversal(tmp_path: Path) -> None:
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    with pytest.raises(ProviderConnectorIdentityError):
        store.path_for("../../outside")


def test_connector_identity_signs_the_server_proof_message() -> None:
    identity = _connector_identity()
    message = b"ttl-provider-connector-pairing-v1|workspace=41|connector=123"
    encoded = base64.urlsafe_b64encode(message).decode("ascii").rstrip("=")
    signature = base64.urlsafe_b64decode(
        identity.sign_pairing_proof(encoded) + "=" * (-len(identity.sign_pairing_proof(encoded)) % 4)
    )
    public_key = Ed25519PrivateKey.from_private_bytes(identity.private_key).public_key()
    public_key.verify(signature, message)


def test_pair_client_registers_and_pairs_with_separate_credentials(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    connector_id = str(uuid.uuid4())
    proof = base64.urlsafe_b64encode(b"server-generated-proof").decode("ascii").rstrip("=")
    responses = deque([
        FakeResponse({"connector_id": connector_id, "challenge": "challenge-1", "proof_message": proof}),
        FakeResponse({"credential_token": "ttl_provider_connector_" + "c" * 64}),
    ])
    calls: list[dict[str, Any]] = []
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    client = ProviderConnectorPairingClient(
        identity_store=store,
        client_factory=lambda **kwargs: FakeClient(responses, calls),
    )
    device = _device_identity()

    paired = asyncio.run(client.pair_enrollment(
        device_identity=device,
        workspace_id=41,
        enrollment_id=enrollment_id,
        provider_key="mt5",
    ))

    assert paired.connector_id == connector_id
    assert paired.credential_token == "ttl_provider_connector_" + "c" * 64
    assert paired.pairing_challenge is None
    assert len(calls) == 2
    assert calls[0]["url"] == (
        "https://api.tradingtruthlayer.example/api/ttl-windows-agent/v1/agents/"
        f"{device.agent_id}/provider-enrollments/{enrollment_id}/connector"
    )
    assert calls[0]["headers"] == {"Authorization": f"Bearer {device.access_token}"}
    assert calls[1]["url"] == f"https://api.tradingtruthlayer.example/api/provider-connectors/{connector_id}/pair"
    assert "headers" not in calls[1]
    assert calls[1]["json"]["challenge"] == "challenge-1"
    assert len(calls[1]["json"]["signature"]) >= 80
    assert store.load(enrollment_id) == paired


def test_pair_client_recovers_when_pair_response_is_lost(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    connector_id = str(uuid.uuid4())
    proof1 = base64.urlsafe_b64encode(b"proof-one").decode("ascii").rstrip("=")
    proof2 = base64.urlsafe_b64encode(b"proof-two").decode("ascii").rstrip("=")
    responses = deque([
        FakeResponse({"connector_id": connector_id, "challenge": "first", "proof_message": proof1}),
        httpx.ReadTimeout("pair response was lost"),
        FakeResponse({"connector_id": connector_id, "challenge": "replacement", "proof_message": proof2}),
        FakeResponse({"credential_token": "ttl_provider_connector_" + "d" * 64}),
    ])
    calls: list[dict[str, Any]] = []
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    client = ProviderConnectorPairingClient(
        identity_store=store,
        client_factory=lambda **kwargs: FakeClient(responses, calls),
    )
    device = _device_identity()

    with pytest.raises(httpx.ReadTimeout):
        asyncio.run(client.pair_enrollment(
            device_identity=device, workspace_id=41,
            enrollment_id=enrollment_id, provider_key="mt5",
        ))

    pending = store.load(enrollment_id)
    assert pending is not None and pending.connector_id == connector_id
    assert pending.credential_token is None

    paired = asyncio.run(client.pair_enrollment(
        device_identity=device, workspace_id=41,
        enrollment_id=enrollment_id, provider_key="mt5",
    ))
    assert paired.connector_id == connector_id
    assert paired.credential_token == "ttl_provider_connector_" + "d" * 64
    pair_url = f"https://api.tradingtruthlayer.example/api/provider-connectors/{connector_id}/pair"
    assert [call["url"] for call in calls].count(pair_url) == 2
    assert store.load(enrollment_id) == paired


def test_pair_client_rejects_saved_identity_from_another_workspace(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    store.save(_connector_identity(enrollment_id))
    client = ProviderConnectorPairingClient(
        identity_store=store,
        client_factory=lambda **kwargs: pytest.fail("unexpected network request"),
    )

    with pytest.raises(ProviderConnectorIdentityError):
        asyncio.run(client.pair_enrollment(
            device_identity=_device_identity(),
            workspace_id=99,
            enrollment_id=enrollment_id,
            provider_key="mt5",
        ))


def test_connector_command_client_uses_connector_bearer_for_heartbeat_claim_and_complete(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    identity = _connector_identity(enrollment_id)
    command_id = str(uuid.uuid4())
    responses = deque([
        FakeResponse({
            "connector_id": identity.connector_id,
            "status": "connected",
            "server_time": "2026-12-26T00:00:00Z",
            "credential_expires_at": "2027-01-01T00:00:00Z",
        }),
        FakeResponse({
            "connector_id": identity.connector_id,
            "commands": [{
                "command_id": command_id,
                "command_type": "discover_accounts",
                "payload": {"environment": "demo"},
                "status": "claimed",
            }],
            "server_time": "2026-12-26T00:00:00Z",
        }),
        FakeResponse({
            "command_id": command_id,
            "status": "completed",
        }),
    ])
    calls: list[dict[str, Any]] = []
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    store.save(identity)
    client = ProviderConnectorCommandClient(
        identity_store=store,
        client_factory=lambda **kwargs: FakeClient(responses, calls),
    )

    heartbeat = asyncio.run(client.heartbeat(enrollment_id=enrollment_id))
    claimed = asyncio.run(client.claim_commands(enrollment_id=enrollment_id, limit=5))
    completed = asyncio.run(client.complete_command(
        enrollment_id=enrollment_id,
        command_id=command_id,
        response={"accounts": [{"account_name": "Demo", "account_type": "Cash"}]},
    ))

    assert heartbeat["status"] == "connected"
    assert len(claimed["commands"]) == 1
    assert completed["status"] == "completed"
    assert [call["url"] for call in calls] == [
        f"https://api.tradingtruthlayer.example/api/provider-connectors/{identity.connector_id}/heartbeat",
        f"https://api.tradingtruthlayer.example/api/provider-connectors/{identity.connector_id}/commands/claim",
        f"https://api.tradingtruthlayer.example/api/provider-connectors/{identity.connector_id}/commands/{command_id}/complete",
    ]
    for call in calls:
        assert call["headers"]["Authorization"] == f"Bearer {identity.credential_token}"
    assert calls[1]["params"] == {"limit": 5}
    assert calls[2]["json"]["failed"] is False
    assert "access_token" not in str(calls)


def test_connector_command_client_rejects_wrong_connector_and_malformed_commands(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    identity = _connector_identity(enrollment_id)
    wrong_connector = str(uuid.uuid4())
    responses = deque([
        FakeResponse({"connector_id": wrong_connector, "status": "connected"}),
    ])
    calls: list[dict[str, Any]] = []
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    store.save(identity)
    client = ProviderConnectorCommandClient(
        identity_store=store,
        client_factory=lambda **kwargs: FakeClient(responses, calls),
    )

    with pytest.raises(ProviderConnectorIdentityError):
        asyncio.run(client.heartbeat(enrollment_id=enrollment_id))

    malformed = ProviderConnectorCommandClient(
        identity_store=store,
        client_factory=lambda **kwargs: FakeClient(deque([
            FakeResponse({"connector_id": identity.connector_id, "commands": [{"payload": []}]})
        ]), []),
    )
    with pytest.raises(ProviderConnectorIdentityError):
        asyncio.run(malformed.claim_commands(enrollment_id=enrollment_id))


def test_connector_command_client_rejects_oversized_completion_and_invalid_command_id(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    identity = _connector_identity(enrollment_id)
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    store.save(identity)
    client = ProviderConnectorCommandClient(
        identity_store=store,
        client_factory=lambda **kwargs: pytest.fail("network must not be called"),
    )

    with pytest.raises(ProviderConnectorIdentityError):
        asyncio.run(client.complete_command(
            enrollment_id=enrollment_id,
            command_id="not-a-uuid",
            response={},
        ))
    with pytest.raises(ProviderConnectorIdentityError):
        asyncio.run(client.complete_command(
            enrollment_id=enrollment_id,
            command_id=str(uuid.uuid4()),
            response={"blob": "x" * 260_000},
        ))


def test_pair_client_force_repair_rotates_bearer_without_rotating_ed25519_identity(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    old_identity = _connector_identity(enrollment_id)
    old_private_key = old_identity.private_key
    old_connector_id = old_identity.connector_id
    old_token = old_identity.credential_token
    proof = base64.urlsafe_b64encode(b"renewed-server-proof").decode("ascii").rstrip("=")
    new_token = "ttl_provider_connector_" + "e" * 64
    responses = deque([
        FakeResponse({
            "connector_id": old_connector_id,
            "challenge": "renewal-challenge",
            "proof_message": proof,
        }),
        FakeResponse({"credential_token": new_token}),
    ])
    calls: list[dict[str, Any]] = []
    store = ProviderConnectorIdentityStore(tmp_path, protector=FakeProtector())
    store.save(old_identity)
    client = ProviderConnectorPairingClient(
        identity_store=store,
        client_factory=lambda **kwargs: FakeClient(responses, calls),
    )

    renewed = asyncio.run(client.pair_enrollment(
        device_identity=_device_identity(),
        workspace_id=41,
        enrollment_id=enrollment_id,
        provider_key="mt5",
        force_repair=True,
    ))

    assert renewed.private_key == old_private_key
    assert renewed.connector_id == old_connector_id
    assert renewed.credential_token == new_token
    assert renewed.credential_token != old_token
    assert renewed.pairing_challenge is None
    assert store.load(enrollment_id) == renewed
    assert len(calls) == 2
    assert calls[0]["url"].endswith(
        f"/provider-enrollments/{enrollment_id}/connector"
    )
    assert calls[1]["url"].endswith(f"/provider-connectors/{old_connector_id}/pair")
