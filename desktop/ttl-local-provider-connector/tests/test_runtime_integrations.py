from __future__ import annotations

import asyncio
import threading
import uuid
from pathlib import Path

import pytest

from ttl_local_provider_connector.contracts.worker_protocol import (
    WorkerRequest,
    WorkerResponse,
)
from ttl_local_provider_connector.runtime.integrations import (
    AgentProviderExecutorBinding,
    AgentProviderConnectorExecutor,
    IBKRBridgeRuntimeAdapter,
    IBKRLocalIPCRuntimeAdapter,
    LocalProviderConnectorHost,
    RuntimeIntegrationError,
    WorkerHostThreadRunner,
    register_agent_provider_executor,
)
from ttl_local_provider_connector.runtime.worker_host import WorkerExecutionError


def make_request(*, request_id: str | None = None, provider_id: str = "mt5") -> WorkerRequest:
    return WorkerRequest(
        request_id=request_id or str(uuid.uuid4()),
        provider_id=provider_id,
        operation="verify",
        connection_ref="connection-ref-1",
        environment="demo",
        credential_refs=("mt5.connection.paper",),
        account_ref="account-ref-1",
        evidence_categories=("accounts",),
        parameters={"source": "accepted-agent-command"},
    )


class FakeAsyncHost:
    def __init__(self) -> None:
        self.calls: list[WorkerRequest] = []
        self.closed = False
        self.cancelled = threading.Event()
        self.started = threading.Event()
        self.block = False
        self.outcome = "succeeded"
        self.result = {"record_count": 2}
        self.close_calls = 0

    async def execute(self, request: WorkerRequest) -> WorkerResponse:
        self.calls.append(request)
        self.started.set()
        if self.block:
            try:
                await asyncio.Event().wait()
            finally:
                self.cancelled.set()
        if self.outcome == "failed":
            return WorkerResponse(
                request_id=request.request_id,
                provider_id=request.provider_id,
                operation=request.operation,
                outcome="failed",
                completed_at="2027-01-01T00:00:00Z",
                verified=False,
                error_code="provider_unavailable",
            )
        return WorkerResponse.successful(
            request,
            evidence_refs=("evidence-ref-1",),
            result=self.result,
        )

    async def close(self) -> None:
        self.close_calls += 1
        await asyncio.sleep(0.05)
        self.closed = True


@pytest.mark.asyncio
async def test_worker_host_thread_runner_marshals_requests_and_closes_loop() -> None:
    host = FakeAsyncHost()
    runner = WorkerHostThreadRunner(host)
    request = make_request()
    try:
        response = await asyncio.to_thread(runner.execute, request)
        assert response.request_id == request.request_id
        assert response.provider_id == "mt5"
        assert host.calls == [request]
    finally:
        runner.close()

    assert host.closed is True
    assert runner._thread.is_alive() is False
    with pytest.raises(RuntimeIntegrationError, match="worker_host_runner_closed"):
        runner.execute(request)


@pytest.mark.asyncio
async def test_worker_host_thread_runner_cancels_timed_out_work_and_closes_cleanly() -> None:
    host = FakeAsyncHost()
    host.block = True
    runner = WorkerHostThreadRunner(host, request_timeout_seconds=1.0)
    try:
        with pytest.raises(WorkerExecutionError, match="agent_worker_executor_timeout"):
            await asyncio.to_thread(runner.execute, make_request())
        assert host.cancelled.wait(timeout=2.0)
    finally:
        runner.close()

    assert host.closed is True
    assert runner._thread.is_alive() is False


def test_agent_executor_requires_canonical_desktop_engine() -> None:
    host = FakeAsyncHost()
    runner = WorkerHostThreadRunner(host)
    try:
        with pytest.raises(RuntimeIntegrationError, match="canonical_engine_owner_mismatch"):
            AgentProviderConnectorExecutor(
                provider_id="mt5",
                canonical_engine_resolver=lambda _provider: "gateway",
                worker_runner=runner,
                request_factory=lambda _command, _state: make_request(),
            )
    finally:
        runner.close()


def test_agent_executor_requires_request_uuid_to_match_claimed_command() -> None:
    host = FakeAsyncHost()
    runner = WorkerHostThreadRunner(host)
    executor = AgentProviderConnectorExecutor(
        provider_id="mt5",
        canonical_engine_resolver=lambda provider: "desktop_trading" if provider == "mt5" else None,
        worker_runner=runner,
        request_factory=lambda _command, _state: make_request(),
    )
    try:
        result = executor(
            {"command_id": str(uuid.uuid4()), "command_type": "mt5.verify", "payload": {}},
            object(),
        )
    finally:
        runner.close()

    assert result == {
        "success": False,
        "verified": False,
        "error_code": "agent_request_command_correlation_mismatch",
    }
    assert host.calls == []


def test_agent_executor_returns_only_correlated_worker_result_and_never_sets_verified() -> None:
    host = FakeAsyncHost()
    runner = WorkerHostThreadRunner(host)
    command_id = str(uuid.uuid4())
    executor = AgentProviderConnectorExecutor(
        provider_id="mt5",
        canonical_engine_resolver=lambda provider: "desktop_trading" if provider == "mt5" else None,
        worker_runner=runner,
        request_factory=lambda command, _state: make_request(request_id=command["command_id"]),
    )
    try:
        result = executor(
            {"command_id": command_id, "command_type": "mt5.verify", "payload": {}},
            object(),
        )
    finally:
        runner.close()

    assert result == {
        "success": True,
        "verified": False,
        "operation": "verify",
        "evidence_ref_count": 1,
        "result": {"record_count": 2},
    }


def test_agent_executor_returns_sanitized_failure_code() -> None:
    host = FakeAsyncHost()
    host.outcome = "failed"
    runner = WorkerHostThreadRunner(host)
    command_id = str(uuid.uuid4())
    executor = AgentProviderConnectorExecutor(
        provider_id="mt5",
        canonical_engine_resolver=lambda _provider: "desktop_trading",
        worker_runner=runner,
        request_factory=lambda command, _state: make_request(request_id=command["command_id"]),
    )
    try:
        result = executor(
            {"command_id": command_id, "command_type": "mt5.verify", "payload": {}},
            object(),
        )
    finally:
        runner.close()

    assert result["success"] is False
    assert result["verified"] is False
    assert result["error_code"] == "provider_unavailable"


def test_executor_registration_is_opt_in_and_never_overwrites_existing_handler() -> None:
    host = FakeAsyncHost()
    runner = WorkerHostThreadRunner(host)
    executor = AgentProviderConnectorExecutor(
        provider_id="mt5",
        canonical_engine_resolver=lambda _provider: "desktop_trading",
        worker_runner=runner,
        request_factory=lambda command, _state: make_request(request_id=command["command_id"]),
    )
    try:
        handlers = {}
        register_agent_provider_executor(handlers, executor)
        assert handlers == {"mt5": executor}
        with pytest.raises(RuntimeIntegrationError, match="already_registered"):
            register_agent_provider_executor(handlers, executor)
        assert handlers["mt5"] is executor
    finally:
        runner.close()


class FakeIBKRBridge:
    def __init__(self, results: dict[str, dict]) -> None:
        self.results = results
        self.calls: list[tuple[str, object]] = []

    def execute_local_operation(self, operation, payload=None):
        self.calls.append((operation, payload))
        return self.results[operation]


@pytest.mark.asyncio
async def test_ibkr_adapter_exposes_only_operational_summaries() -> None:
    bridge = FakeIBKRBridge({
        "health": {"connected": True, "account_count": 2, "local_api_port": 4002},
        "connect": {"connected": True},
        "discover_accounts": {"account_count": 2, "account_ids": ["DU123456", "U987654"]},
        "acquire": {
            "collection_counts": {"accounts": 2, "positions": 4, "balances": 2},
            "snapshot": {"accounts": [{"account_id": "DU123456"}]},
        },
        "disconnect": {"connected": False},
    })
    adapter = IBKRBridgeRuntimeAdapter(
        bridge,
        canonical_engine_resolver=lambda provider: "gateway" if provider == "ibkr" else None,
    )

    assert await adapter.execute("health_check") == {"connected": True, "account_count": 2}
    assert await adapter.execute("connect") == {"connected": True}
    assert await adapter.execute("discover") == {"account_count": 2}
    assert await adapter.execute("acquire_summary") == {
        "collection_counts": {"accounts": 2, "positions": 4, "balances": 2}
    }
    assert await adapter.execute("disconnect") == {"connected": False}
    assert [call[0] for call in bridge.calls] == [
        "health", "connect", "discover_accounts", "acquire", "disconnect"
    ]
    assert all(payload is None for _, payload in bridge.calls)
    assert "DU123456" not in repr({
        "health": await adapter.execute("health_check"),
        "discover": {"account_count": 2},
        "acquire_summary": {"collection_counts": {"accounts": 2, "positions": 4, "balances": 2}},
    })


@pytest.mark.asyncio
async def test_ibkr_adapter_rejects_raw_discovery_and_snapshot_payloads() -> None:
    raw_discovery = FakeIBKRBridge({
        "discover_accounts": {"account_ids": ["DU123456"]},
    })
    adapter = IBKRBridgeRuntimeAdapter(
        raw_discovery,
        canonical_engine_resolver=lambda _provider: "gateway",
    )
    with pytest.raises(RuntimeIntegrationError, match="discovery_result_invalid"):
        await adapter.execute("discover")

    raw_snapshot = FakeIBKRBridge({
        "acquire": {"snapshot": {"accounts": [{"account_id": "DU123456"}]}},
    })
    adapter = IBKRBridgeRuntimeAdapter(
        raw_snapshot,
        canonical_engine_resolver=lambda _provider: "gateway",
    )
    with pytest.raises(RuntimeIntegrationError, match="acquisition_summary_invalid"):
        await adapter.execute("acquire_summary")


@pytest.mark.asyncio
async def test_ibkr_adapter_rejects_mutating_or_payload_selecting_operations() -> None:
    bridge = FakeIBKRBridge({"health": {"connected": True, "account_count": 0}})
    adapter = IBKRBridgeRuntimeAdapter(
        bridge,
        canonical_engine_resolver=lambda _provider: "gateway",
    )
    for operation in ("place_order", "modify_order", "cancel_order", "transfer", "withdraw"):
        with pytest.raises(RuntimeIntegrationError, match="not_supported"):
            await adapter.execute(operation)
    with pytest.raises(RuntimeIntegrationError, match="payload_not_supported"):
        await adapter.execute("health_check", payload={"account_id": "DU123456"})
    assert bridge.calls == []


def test_ibkr_adapter_requires_canonical_gateway_owner() -> None:
    bridge = FakeIBKRBridge({})
    with pytest.raises(RuntimeIntegrationError, match="canonical_engine_owner_mismatch"):
        IBKRBridgeRuntimeAdapter(
            bridge,
            canonical_engine_resolver=lambda _provider: "desktop_trading",
        )


def test_worker_host_thread_runner_serializes_concurrent_close_calls() -> None:
    host = FakeAsyncHost()
    runner = WorkerHostThreadRunner(host)
    failures: list[BaseException] = []

    def close_runner() -> None:
        try:
            runner.close()
        except BaseException as exc:
            failures.append(exc)

    first = threading.Thread(target=close_runner)
    second = threading.Thread(target=close_runner)
    first.start()
    second.start()
    first.join(timeout=3.0)
    second.join(timeout=3.0)

    assert not first.is_alive()
    assert not second.is_alive()
    assert failures == []
    assert host.close_calls == 1
    assert runner._thread.is_alive() is False


def test_agent_executor_rejects_provider_native_result_fields() -> None:
    host = FakeAsyncHost()
    host.result = {"record_count": 2, "account_id": "DU123456"}
    runner = WorkerHostThreadRunner(host)
    command_id = str(uuid.uuid4())
    executor = AgentProviderConnectorExecutor(
        provider_id="mt5",
        canonical_engine_resolver=lambda _provider: "desktop_trading",
        worker_runner=runner,
        request_factory=lambda command, _state: make_request(request_id=command["command_id"]),
    )
    try:
        result = executor(
            {"command_id": command_id, "command_type": "mt5.verify", "payload": {}},
            object(),
        )
    finally:
        runner.close()

    assert result == {
        "success": False,
        "verified": False,
        "error_code": "agent_worker_result_contains_unapproved_field",
    }


@pytest.mark.parametrize(
    "result",
    [
        {"environment": []},
        {"evidence_categories": [1]},
        {"collection_counts": {"accounts": True}},
        {"raw_snapshot": {}},
    ],
)
def test_agent_executor_rejects_malformed_or_unapproved_result_summaries(result) -> None:
    from ttl_local_provider_connector.runtime.integrations import _validate_worker_result_projection

    with pytest.raises(RuntimeIntegrationError):
        _validate_worker_result_projection(result)

class FakeLocalIPCClient:
    def __init__(self, results: dict[str, dict]) -> None:
        self.results = results
        self.calls: list[str] = []
        self.closed = False

    def execute(self, operation: str):
        self.calls.append(operation)
        return self.results[operation]

    def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_ibkr_local_ipc_adapter_calls_only_approved_gateway_summaries() -> None:
    client = FakeLocalIPCClient({
        "health": {"connected": True, "account_count": 2},
        "discover_accounts": {"account_count": 2},
        "acquire": {"collection_counts": {"accounts": 2, "positions": 3}},
    })
    adapter = IBKRLocalIPCRuntimeAdapter(
        client,
        canonical_engine_resolver=lambda provider: "gateway" if provider == "ibkr" else None,
    )
    assert await adapter.execute("health_check") == {
        "connected": True,
        "account_count": 2,
    }
    assert await adapter.execute("discover") == {"account_count": 2}
    assert await adapter.execute("acquire_summary") == {
        "collection_counts": {"accounts": 2, "positions": 3},
    }
    assert client.calls == ["health", "discover_accounts", "acquire"]
    assert "DU123456" not in repr(await adapter.execute("health_check"))


@pytest.mark.asyncio
async def test_ibkr_local_ipc_adapter_rejects_unapproved_operations_and_payloads() -> None:
    client = FakeLocalIPCClient({})
    adapter = IBKRLocalIPCRuntimeAdapter(
        client,
        canonical_engine_resolver=lambda _provider: "gateway",
    )
    for operation in ("connect", "disconnect", "place_order", "transfer", "withdraw"):
        with pytest.raises(RuntimeIntegrationError, match="not_supported"):
            await adapter.execute(operation)
    with pytest.raises(RuntimeIntegrationError, match="payload_not_supported"):
        await adapter.execute("health_check", payload={"account_id": "DU123456"})
    assert client.calls == []


def test_local_provider_connector_host_composes_optional_gateway_ipc_only_explicitly() -> None:
    client = FakeLocalIPCClient({
        "health": {"connected": True, "account_count": 1},
    })
    resolver = lambda provider: "gateway" if provider == "ibkr" else "desktop_trading"

    host = LocalProviderConnectorHost(
        worker_definitions={},
        canonical_engine_resolver=resolver,
        ibkr_ipc_client=client,
    )
    try:
        assert host.agent_provider_executors == {}
        assert host.ibkr_gateway_adapter is not None
    finally:
        host.close()
        host.close()

    assert client.closed is True
    assert host.worker_runner._thread.is_alive() is False


def test_local_provider_connector_host_does_not_create_gateway_adapter_by_default() -> None:
    host = LocalProviderConnectorHost(
        worker_definitions={},
        canonical_engine_resolver=lambda _provider: "desktop_trading",
    )
    try:
        assert host.agent_provider_executors == {}
        assert host.ibkr_gateway_adapter is None
    finally:
        host.close()



class FakeAgentExecutorPort:
    def __init__(self, *, fail_register_key: str | None = None):
        self.handlers = {}
        self.calls = []
        self.fail_register_key = fail_register_key

    def register_provider_executor(self, provider_key, executor):
        self.calls.append(("register", provider_key))
        if provider_key == self.fail_register_key:
            raise RuntimeError("registration rejected")
        if provider_key in self.handlers:
            raise RuntimeError("already registered")
        self.handlers[provider_key] = executor

    def unregister_provider_executor(
        self, provider_key, executor, *, drain_timeout_seconds=30.0
    ):
        self.calls.append(("unregister", provider_key, drain_timeout_seconds))
        if self.handlers.get(provider_key) is not executor:
            return False
        del self.handlers[provider_key]
        return True


def test_agent_executor_binding_attaches_and_detaches_only_its_own_handlers():
    transport = FakeAgentExecutorPort()
    first = lambda command, state: {"success": True}
    second = lambda command, state: {"success": True}
    binding = AgentProviderExecutorBinding(
        transport,
        {"mt5": first, "ninjatrader": second},
        drain_timeout_seconds=4.0,
    )

    binding.attach()
    assert binding.registered_provider_keys == ("mt5", "ninjatrader")
    assert transport.handlers == {"mt5": first, "ninjatrader": second}

    binding.close()
    assert binding.drained is True
    assert transport.handlers == {}
    assert [call[:2] for call in transport.calls] == [
        ("register", "mt5"),
        ("register", "ninjatrader"),
        ("unregister", "ninjatrader"),
        ("unregister", "mt5"),
    ]


def test_agent_executor_binding_rolls_back_partial_registration():
    transport = FakeAgentExecutorPort(fail_register_key="ninjatrader")
    first = lambda command, state: {"success": True}
    binding = AgentProviderExecutorBinding(
        transport,
        {"mt5": first, "ninjatrader": lambda command, state: {"success": True}},
    )

    with pytest.raises(RuntimeIntegrationError, match="attach_failed"):
        binding.attach()

    assert binding.drained is True
    assert transport.handlers == {}
    assert transport.calls == [
        ("register", "mt5"),
        ("register", "ninjatrader"),
        ("unregister", "mt5", 30.0),
    ]


def test_agent_executor_binding_preserves_a_conflicting_existing_owner():
    existing = lambda command, state: {"success": True}
    transport = FakeAgentExecutorPort()
    transport.handlers["mt5"] = existing
    proposed = lambda command, state: {"success": True}
    binding = AgentProviderExecutorBinding(transport, {"mt5": proposed})

    with pytest.raises(RuntimeIntegrationError, match="attach_failed"):
        binding.attach()

    assert transport.handlers["mt5"] is existing
    assert binding.drained is True


def test_local_provider_host_detaches_agent_before_worker_shutdown(monkeypatch):
    events = []
    transport = FakeAgentExecutorPort()
    host = LocalProviderConnectorHost(
        worker_definitions={},
        canonical_engine_resolver=lambda _provider: "desktop_trading",
    )
    host.agent_provider_executors["mt5"] = lambda command, state: {"success": True}
    original_close = host.worker_runner.close

    def tracked_close():
        events.append("worker_close")
        original_close()

    monkeypatch.setattr(host.worker_runner, "close", tracked_close)
    host.attach_agent_transport(transport)
    assert transport.handlers["mt5"] is host.agent_provider_executors["mt5"]

    host.close()
    host.close()

    assert events == ["worker_close"]
    assert transport.handlers == {}
    assert transport.calls[-1][0] == "unregister"
    assert host.worker_runner._thread.is_alive() is False


def test_local_provider_host_rejects_attach_after_shutdown():
    host = LocalProviderConnectorHost(
        worker_definitions={},
        canonical_engine_resolver=lambda _provider: "desktop_trading",
    )
    host.close()
    with pytest.raises(RuntimeIntegrationError, match="host_closed"):
        host.attach_agent_transport(FakeAgentExecutorPort())
