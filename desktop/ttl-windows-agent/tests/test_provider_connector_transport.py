from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections import deque
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ttl_windows_agent.device_identity import DeviceIdentity
from ttl_windows_agent.state import AgentStateStore
from ttl_windows_agent.transport import AgentTransportClient


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self) -> dict[str, Any]:
        return dict(self.payload)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"unexpected HTTP {self.status_code}")


class FakeHttpClient:
    def __init__(self, responses: deque[FakeResponse], calls: list[dict[str, Any]]) -> None:
        self.responses = responses
        self.calls = calls

    async def __aenter__(self) -> "FakeHttpClient":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    async def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return self.responses.popleft()


class FakePairingClient:
    def __init__(self, connector_id: str) -> None:
        self.connector_id = connector_id
        self.calls: list[dict[str, Any]] = []

    async def pair_enrollment(self, **kwargs: Any):
        self.calls.append(kwargs)
        return type("PairedIdentity", (), {"connector_id": self.connector_id})()


class FakeCommandClient:
    def __init__(self, connector_id: str) -> None:
        self.connector_id = connector_id
        self.heartbeats: list[str] = []
        self.claims = 0

    async def heartbeat(self, *, enrollment_id: str) -> dict[str, Any]:
        self.heartbeats.append(enrollment_id)
        return {"connector_id": self.connector_id, "status": "connected"}

    async def claim_commands(self, **kwargs: Any) -> dict[str, Any]:
        self.claims += 1
        return {"commands": []}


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
        api_base_url="https://api.tradingtruthlayer.example",
    )


def test_transport_discovers_pairs_and_heartbeats_without_claiming_provider_commands(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    connector_id = str(uuid.uuid4())
    calls: list[dict[str, Any]] = []
    response_queue = deque([
        FakeResponse({
            "schema_version": 1,
            "workspace_id": 41,
            "enrollments": [{
                "enrollment_id": enrollment_id,
                "provider_key": "mt5",
                "status": "pending",
            }],
        })
    ])
    pairing_client = FakePairingClient(connector_id)
    command_client = FakeCommandClient(connector_id)
    identity = _device_identity()
    transport = AgentTransportClient(
        identity=identity,
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        logger=logging.getLogger("ttl_windows_agent.tests"),
        http_client_factory=lambda **kwargs: FakeHttpClient(response_queue, calls),
        provider_connector_pairing_client=pairing_client,
        provider_connector_command_client=command_client,
    )

    paired = asyncio.run(transport._poll_provider_enrollments_once())

    assert paired is True
    assert len(calls) == 1
    assert calls[0]["url"] == (
        "https://api.tradingtruthlayer.example/api/ttl-windows-agent/v1/"
        f"agents/{identity.agent_id}/provider-enrollments"
    )
    assert calls[0]["headers"] == {"Authorization": f"Bearer {identity.access_token}"}
    assert pairing_client.calls[0]["workspace_id"] == 41
    assert pairing_client.calls[0]["enrollment_id"] == enrollment_id
    assert pairing_client.calls[0]["provider_key"] == "mt5"
    assert command_client.heartbeats == [enrollment_id]
    assert command_client.claims == 0
