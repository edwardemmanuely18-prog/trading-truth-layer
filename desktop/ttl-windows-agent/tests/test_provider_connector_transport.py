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
from ttl_windows_agent.provider_connector_identity import ProviderConnectorIdentityError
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
    def __init__(
        self,
        connector_id: str,
        heartbeat_results: list[Any] | None = None,
        commands: list[dict[str, Any]] | None = None,
    ) -> None:
        self.connector_id = connector_id
        self.heartbeats: list[str] = []
        self.claims = 0
        self.completions: list[dict[str, Any]] = []
        self.heartbeat_results = list(heartbeat_results or [])
        self.commands = list(commands or [])

    async def heartbeat(self, *, enrollment_id: str) -> dict[str, Any]:
        self.heartbeats.append(enrollment_id)
        if self.heartbeat_results:
            result = self.heartbeat_results.pop(0)
            if isinstance(result, BaseException):
                raise result
            return result
        return {"connector_id": self.connector_id, "status": "connected"}

    async def claim_commands(self, **kwargs: Any) -> dict[str, Any]:
        self.claims += 1
        return {"connector_id": self.connector_id, "commands": list(self.commands)}

    async def complete_command(self, **kwargs: Any) -> dict[str, Any]:
        self.completions.append(kwargs)
        return {"command_id": kwargs["command_id"], "status": "completed"}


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
                "provider_key": "metatrader_5",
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
    assert pairing_client.calls[0]["provider_key"] == "metatrader_5"
    assert command_client.heartbeats == [enrollment_id]
    # The canonical catalog provider key is mapped to the local MT5 executor.
    # An empty queue is still claimed only for the supported provider.
    assert command_client.claims == 1
    assert command_client.completions == []



def test_transport_repairs_only_expired_connector_credentials_and_retries_heartbeat(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    connector_id = str(uuid.uuid4())
    response_queue = deque([
        FakeResponse({
            "schema_version": 1,
            "workspace_id": 41,
            "enrollments": [{
                "enrollment_id": enrollment_id,
                "provider_key": "mt5",
                "status": "completed",
            }],
        })
    ])
    pairing_client = FakePairingClient(connector_id)
    command_client = FakeCommandClient(
        connector_id,
        heartbeat_results=[
            ProviderConnectorIdentityError(
                "expired",
                http_status=401,
                error_code="connector_credential_expired",
            ),
            {"connector_id": connector_id, "status": "connected"},
        ],
    )
    identity = _device_identity()
    transport = AgentTransportClient(
        identity=identity,
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        logger=logging.getLogger("ttl_windows_agent.tests"),
        http_client_factory=lambda **kwargs: FakeHttpClient(response_queue, []),
        provider_connector_pairing_client=pairing_client,
        provider_connector_command_client=command_client,
    )

    assert asyncio.run(transport._poll_provider_enrollments_once()) is True
    assert command_client.heartbeats == [enrollment_id, enrollment_id]
    assert len(pairing_client.calls) == 2
    assert pairing_client.calls[0].get("force_repair") is None
    assert pairing_client.calls[1]["force_repair"] is True
    assert pairing_client.calls[1]["workspace_id"] == 41
    assert pairing_client.calls[1]["enrollment_id"] == enrollment_id
    assert command_client.claims == 1
    assert command_client.completions == []


def test_transport_does_not_repair_for_non_expiry_connector_authorization_failure(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    connector_id = str(uuid.uuid4())
    response_queue = deque([
        FakeResponse({
            "schema_version": 1,
            "workspace_id": 41,
            "enrollments": [{
                "enrollment_id": enrollment_id,
                "provider_key": "mt5",
                "status": "completed",
            }],
        })
    ])
    pairing_client = FakePairingClient(connector_id)
    command_client = FakeCommandClient(
        connector_id,
        heartbeat_results=[
            ProviderConnectorIdentityError(
                "revoked",
                http_status=401,
                error_code="connector_credential_invalid",
            ),
        ],
    )
    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        logger=logging.getLogger("ttl_windows_agent.tests"),
        http_client_factory=lambda **kwargs: FakeHttpClient(response_queue, []),
        provider_connector_pairing_client=pairing_client,
        provider_connector_command_client=command_client,
    )

    assert asyncio.run(transport._poll_provider_enrollments_once()) is False
    assert len(pairing_client.calls) == 1
    assert command_client.claims == 0



def test_transport_claims_and_completes_only_bounded_mt5_connector_commands(tmp_path: Path, monkeypatch) -> None:
    enrollment_id = str(uuid.uuid4())
    command_id = str(uuid.uuid4())
    completed_result = {
        "success": True,
        "verified": True,
        "provider_key": "mt5",
        "records": [{"evidence_type": "DEAL", "provider_ids": {"deal_id": "deal-1"}}],
    }
    command_client = FakeCommandClient(
        str(uuid.uuid4()),
        commands=[{
            "command_id": command_id,
            "command_type": "synchronize_history",
            "payload": {"provider_key": "mt5"},
        }],
    )
    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        logger=logging.getLogger("ttl_windows_agent.tests"),
        provider_connector_pairing_client=FakePairingClient(command_client.connector_id),
        provider_connector_command_client=command_client,
    )
    execution_calls: list[dict[str, Any]] = []

    def fake_executor(command, provider_key, state_store):
        execution_calls.append({
            "command": command,
            "provider_key": provider_key,
            "state_store": state_store,
        })
        return completed_result

    monkeypatch.setattr(
        AgentTransportClient,
        "_execute_provider_connector_command",
        staticmethod(fake_executor),
    )

    count = asyncio.run(transport._process_provider_connector_commands(
        enrollment_id=enrollment_id,
        provider_key="mt5",
        limit=5,
    ))

    assert count == 1
    assert command_client.claims == 1
    assert len(execution_calls) == 1
    assert execution_calls[0]["provider_key"] == "mt5"
    assert command_client.completions == [{
        "enrollment_id": enrollment_id,
        "command_id": command_id,
        "response": completed_result,
        "failed": False,
    }]


def test_transport_claims_and_completes_ninjatrader_account_discovery_only(tmp_path: Path, monkeypatch) -> None:
    enrollment_id = str(uuid.uuid4())
    command_id = str(uuid.uuid4())
    discovery_result = {
        "success": True,
        "verified": True,
        "provider_key": "ninjatrader",
        "snapshot_id": "snapshot-nt-001",
        "revision": "revision-nt-001",
        "accounts": [{
            "account_ref": "a" * 64,
            "agent_account_ref": "a" * 64,
            "agent_installation_ref": "b" * 64,
            "agent_inventory_sha256": "c" * 64,
            "account_id": "NT-0001",
            "account_name": "Demo account",
            "environment": "demo",
            "eligible": True,
        }],
    }
    command_client = FakeCommandClient(
        str(uuid.uuid4()),
        commands=[{
            "command_id": command_id,
            "command_type": "discover_accounts",
            "payload": {"environment": "demo"},
        }],
    )
    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        logger=logging.getLogger("ttl_windows_agent.tests"),
        provider_connector_pairing_client=FakePairingClient(command_client.connector_id),
        provider_connector_command_client=command_client,
    )
    execution_calls: list[dict[str, Any]] = []

    def fake_executor(command, provider_key, state_store):
        execution_calls.append({
            "command": command,
            "provider_key": provider_key,
            "state_store": state_store,
        })
        return discovery_result

    monkeypatch.setattr(
        AgentTransportClient,
        "_execute_provider_connector_command",
        staticmethod(fake_executor),
    )
    count = asyncio.run(transport._process_provider_connector_commands(
        enrollment_id=enrollment_id,
        provider_key="ninjatrader",
        limit=5,
    ))

    assert count == 1
    assert command_client.claims == 1
    assert execution_calls[0]["provider_key"] == "ninjatrader"
    assert command_client.completions == [{
        "enrollment_id": enrollment_id,
        "command_id": command_id,
        "response": discovery_result,
        "failed": False,
    }]


def test_transport_dispatches_ninjatrader_to_its_read_only_executor(tmp_path: Path, monkeypatch) -> None:
    from ttl_windows_agent import ninjatrader_acquisition

    state_store = AgentStateStore(tmp_path / "agent-state.json")
    expected = {"success": True, "verified": True, "provider_key": "ninjatrader", "accounts": []}
    calls = []

    def fake_execute(command, *, state_store):
        calls.append((command, state_store))
        return expected

    monkeypatch.setattr(ninjatrader_acquisition, "execute_ninjatrader_connector_command", fake_execute)
    actual = AgentTransportClient._execute_provider_connector_command(
        {"command_type": "discover_accounts", "payload": {"environment": "demo"}},
        "ninjatrader",
        state_store,
    )

    assert actual == expected
    assert len(calls) == 1
    assert calls[0][1] is state_store


def test_transport_never_claims_commands_for_unsupported_provider(tmp_path: Path) -> None:
    command_client = FakeCommandClient(str(uuid.uuid4()), commands=[{
        "command_id": str(uuid.uuid4()),
        "command_type": "synchronize_history",
        "payload": {},
    }])
    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        logger=logging.getLogger("ttl_windows_agent.tests"),
        provider_connector_command_client=command_client,
    )
    count = asyncio.run(transport._process_provider_connector_commands(
        enrollment_id=str(uuid.uuid4()),
        provider_key="ctrader",
    ))
    assert count == 0
    assert command_client.claims == 0
    assert command_client.completions == []
