from __future__ import annotations

import pytest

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
from ttl_windows_agent.transport import AgentTransportClient, AgentTransportError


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
    # No adapter executor is registered in the shared foundation yet.
    assert command_client.claims == 0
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
    # Credential repair and heartbeat do not activate provider command execution.
    assert command_client.claims == 0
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



def test_transport_never_claims_commands_for_providers_without_an_accepted_executor(tmp_path: Path) -> None:
    for index, provider_key in enumerate(("ctrader", "mt5", "ninjatrader")):
        command_client = FakeCommandClient(str(uuid.uuid4()), commands=[{
            "command_id": str(uuid.uuid4()),
            "command_type": "synchronize_history",
            "payload": {},
        }])
        transport = AgentTransportClient(
            identity=_device_identity(),
            state_store=AgentStateStore(tmp_path / f"agent-state-{index}.json"),
            logger=logging.getLogger("ttl_windows_agent.tests"),
            provider_connector_command_client=command_client,
        )
        count = asyncio.run(transport._process_provider_connector_commands(
            enrollment_id=str(uuid.uuid4()),
            provider_key=provider_key,
        ))
        assert count == 0
        assert command_client.claims == 0
        assert command_client.completions == []



def test_transport_runs_only_an_explicitly_registered_adapter_executor(tmp_path: Path) -> None:
    enrollment_id = str(uuid.uuid4())
    command_id = str(uuid.uuid4())
    state_store = AgentStateStore(tmp_path / "agent-state.json")
    command_client = FakeCommandClient(
        str(uuid.uuid4()),
        commands=[{
            "command_id": command_id,
            "command_type": "adapter.read_only_sync",
            "payload": {"scope": "approved"},
        }],
    )
    expected = {"success": True, "verified": True, "provider_key": "test_adapter", "records": []}
    calls = []

    def executor(command, current_state_store):
        calls.append((command, current_state_store))
        return expected

    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=state_store,
        logger=logging.getLogger("ttl_windows_agent.tests"),
        provider_connector_command_client=command_client,
        provider_connector_executors={"test_adapter": executor},
    )
    completed = asyncio.run(transport._process_provider_connector_commands(
        enrollment_id=enrollment_id,
        provider_key="test_adapter",
    ))

    assert completed == 1
    assert command_client.claims == 1
    assert calls == [({
        "command_id": command_id,
        "command_type": "adapter.read_only_sync",
        "payload": {"scope": "approved"},
    }, state_store)]
    assert command_client.completions == [{
        "enrollment_id": enrollment_id,
        "command_id": command_id,
        "response": expected,
        "failed": False,
    }]



def test_agent_transport_registers_and_unregisters_exact_provider_handlers(tmp_path):
    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
    )
    original = lambda command, state: {"success": True}
    replacement = lambda command, state: {"success": False}

    transport.register_provider_executor("mt5", original)
    with pytest.raises(AgentTransportError, match="already registered"):
        transport.register_provider_executor("MT5", replacement)
    assert transport.provider_connector_executors["mt5"] is original

    assert transport.unregister_provider_executor("mt5", replacement) is False
    assert transport.unregister_provider_executor("mt5", original) is True
    assert transport.provider_connector_executors == {}


def test_agent_transport_executor_keys_are_validated(tmp_path):
    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
    )
    with pytest.raises(AgentTransportError, match="key is invalid"):
        transport.register_provider_executor("../mt5", lambda command, state: {})


def test_agent_transport_unregistration_waits_for_claimed_commands_to_finish(tmp_path):
    enrollment_id = str(uuid.uuid4())
    command_id = str(uuid.uuid4())
    started = threading.Event()
    release = threading.Event()
    command_client = FakeCommandClient(
        str(uuid.uuid4()),
        commands=[{
            "command_id": command_id,
            "command_type": "mt5.verify",
            "payload": {},
        }],
    )

    def executor(command, state_store):
        started.set()
        release.wait(timeout=3.0)
        return {"success": True, "verified": False}

    transport = AgentTransportClient(
        identity=_device_identity(),
        state_store=AgentStateStore(tmp_path / "agent-state.json"),
        provider_connector_command_client=command_client,
    )
    transport.register_provider_executor("mt5", executor)
    result = []
    worker = threading.Thread(
        target=lambda: result.append(asyncio.run(
            transport._process_provider_connector_commands(
                enrollment_id=enrollment_id,
                provider_key="mt5",
            )
        ))
    )
    worker.start()
    assert started.wait(timeout=2.0)

    with pytest.raises(AgentTransportError, match="did not drain"):
        transport.unregister_provider_executor(
            "mt5", executor, drain_timeout_seconds=0.1
        )
    assert "mt5" not in transport.provider_connector_executors

    release.set()
    worker.join(timeout=3.0)
    assert not worker.is_alive()
    assert result == [1]
    assert command_client.completions[0]["command_id"] == command_id
    assert transport.unregister_provider_executor("mt5", executor) is True
