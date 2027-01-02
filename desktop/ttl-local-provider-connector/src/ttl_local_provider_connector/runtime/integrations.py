"""Opt-in bindings to the existing Windows Agent and IBKR Bridge runtimes.

These adapters do not own enrollment, command claiming, credentials, provider
identity or Provider Connection records. They adapt already-authorized local
runtime operations and require a caller-supplied canonical TTL identity
resolver.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
import uuid
import weakref
from datetime import datetime, timezone
from collections.abc import Callable, Mapping, MutableMapping
from typing import Any, Protocol

from ttl_local_provider_connector.contracts.worker_protocol import (
    WorkerRequest,
    WorkerResponse,
)
from ttl_local_provider_connector.runtime.control_plane import (
    AgentControlPlaneAdapter,
    AgentControlPlanePort,
    AgentControlPlaneSnapshot,
    AgentIdentityProjection,
    AgentTransportControlPlaneAdapter,
)
from ttl_local_provider_connector.runtime.worker_host import (
    WorkerExecutionError,
)
from ttl_local_provider_connector.runtime.readiness import (
    LocalProviderConnectorReadiness,
)


class RuntimeIntegrationError(RuntimeError):
    """A local runtime binding is invalid or unavailable."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Local provider runtime integration failed ({code}).")


CanonicalEngineResolver = Callable[[str], str | None]
AgentRequestFactory = Callable[[Mapping[str, Any], Any], WorkerRequest]
AgentExecutorMap = MutableMapping[str, Callable[[dict[str, Any], Any], dict[str, Any]]]

_SAFE_WORKER_RESULT_COUNTS = frozenset({
    "record_count",
    "evidence_count",
    "account_count",
    "warnings_count",
    "skipped_count",
    "rejected_count",
})
_SAFE_WORKER_COLLECTIONS = frozenset({
    "accounts", "balances", "equities", "margins", "positions",
    "orders", "executions", "trades", "quotes", "market_data",
})


def _validate_worker_result_projection(value: Any) -> None:
    """Permit only aggregate result metadata, never provider-native records."""
    if not isinstance(value, Mapping):
        raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
    for raw_key, child in value.items():
        key = str(raw_key)
        if key in _SAFE_WORKER_RESULT_COUNTS:
            if isinstance(child, bool) or not isinstance(child, int) or not 0 <= child <= 10_000_000:
                raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            continue
        if key == "connected":
            if not isinstance(child, bool):
                raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            continue
        if key == "status":
            if not isinstance(child, str) or child not in {
                "ready", "connected", "disconnected", "degraded",
                "unsupported", "authorization_required", "failed",
            }:
                raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            continue
        if key == "environment":
            if not isinstance(child, str) or child not in {"demo", "live"}:
                raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            continue
        if key == "collection_counts":
            if not isinstance(child, Mapping) or set(child) - _SAFE_WORKER_COLLECTIONS:
                raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            for name, count in child.items():
                if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 10_000_000:
                    raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            continue
        if key == "evidence_categories":
            if (
                not isinstance(child, (tuple, list))
                or len(child) > 32
                or any(
                    not isinstance(item, str)
                    or not item
                    or len(item) > 128
                    or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-" for ch in item)
                    for item in child
                )
            ):
                raise RuntimeIntegrationError("agent_worker_result_summary_invalid")
            continue
        raise RuntimeIntegrationError("agent_worker_result_contains_unapproved_field")


def _require_canonical_engine(
    provider_id: str,
    expected_engine: str,
    resolver: CanonicalEngineResolver,
) -> None:
    if not isinstance(provider_id, str) or not provider_id.strip():
        raise RuntimeIntegrationError("provider_id_invalid")
    if not callable(resolver):
        raise RuntimeIntegrationError("canonical_identity_resolver_required")
    engine = resolver(provider_id.strip())
    if engine is None:
        raise RuntimeIntegrationError("provider_not_in_canonical_catalogue")
    if engine != expected_engine:
        raise RuntimeIntegrationError("canonical_engine_owner_mismatch")


class AsyncWorkerHost(Protocol):
    async def execute(self, request: WorkerRequest) -> WorkerResponse: ...
    async def close(self) -> None: ...


class WorkerHostThreadRunner:
    """Expose one async WorkerProcessHost to synchronous Agent executors.

    AgentTransportClient invokes provider executors in a worker thread. This
    runner owns a dedicated asyncio loop thread and safely marshals requests to
    it with run_coroutine_threadsafe; it does not create an additional command
    channel or poll the server.
    """

    def __init__(
        self,
        host: AsyncWorkerHost,
        *,
        request_timeout_seconds: float = 125.0,
        close_timeout_seconds: float = 10.0,
    ) -> None:
        if not isinstance(request_timeout_seconds, (int, float)) or isinstance(request_timeout_seconds, bool):
            raise ValueError("Worker runner request timeout is invalid.")
        if not 1.0 <= float(request_timeout_seconds) <= 130.0:
            raise ValueError("Worker runner request timeout must be between 1 and 130 seconds.")
        if (
            isinstance(close_timeout_seconds, bool)
            or not isinstance(close_timeout_seconds, (int, float))
            or not 1.0 <= float(close_timeout_seconds) <= 30.0
        ):
            raise ValueError("Worker runner close timeout must be between 1 and 30 seconds.")
        self._host = host
        self._request_timeout = float(request_timeout_seconds)
        self._close_timeout = float(close_timeout_seconds)
        self._state_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._closing_requested = False
        self._host_close_complete = False
        self._ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="ttl-lpc-worker-host",
            daemon=True,
        )
        self._loop: asyncio.AbstractEventLoop | None = None
        self._startup_error: BaseException | None = None
        self._closed = False
        self._close_done = threading.Event()
        self._close_error: RuntimeIntegrationError | None = None
        self._thread.start()
        if not self._ready.wait(timeout=5.0):
            raise RuntimeIntegrationError("worker_host_loop_start_timeout")
        if self._startup_error is not None:
            raise RuntimeIntegrationError("worker_host_loop_start_failed") from self._startup_error

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        except BaseException as exc:
            self._startup_error = exc
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            loop.close()

    def execute(self, request: WorkerRequest) -> WorkerResponse:
        if not isinstance(request, WorkerRequest):
            raise RuntimeIntegrationError("worker_request_invalid")
        if threading.current_thread() is self._thread:
            raise RuntimeIntegrationError("worker_host_runner_reentrant_call")
        with self._state_lock:
            if self._closed or self._closing_requested or self._loop is None or self._loop.is_closed():
                raise RuntimeIntegrationError("worker_host_runner_closed")
            loop = self._loop
            # Schedule while holding the same lock used by close(). This makes
            # submission order deterministic: accepted requests are queued
            # before host.close(), and later submissions are rejected.
            future = asyncio.run_coroutine_threadsafe(self._host.execute(request), loop)
        try:
            return future.result(timeout=self._request_timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise WorkerExecutionError("agent_worker_executor_timeout") from exc
        except WorkerExecutionError:
            raise
        except Exception as exc:
            raise RuntimeIntegrationError("worker_host_runner_failed") from exc

    def close(self) -> None:
        """Close the worker host; failed close attempts remain retryable.

        The runner stops accepting new work on the first attempt. If the host's
        async close exceeds the deadline, the loop is kept alive and a later
        close() call can retry cleanup rather than inheriting a permanent
        terminal error from the first timeout.
        """
        if threading.current_thread() is self._thread:
            raise RuntimeIntegrationError("worker_host_runner_close_reentrant")

        with self._close_lock:
            with self._state_lock:
                if self._closed:
                    return
                self._closing_requested = True
                loop = self._loop

            if loop is None or loop.is_closed():
                if self._thread.is_alive():
                    raise RuntimeIntegrationError("worker_host_runner_loop_unavailable")
                with self._state_lock:
                    self._closed = True
                return

            if not self._host_close_complete:
                future = asyncio.run_coroutine_threadsafe(self._host.close(), loop)
                try:
                    future.result(timeout=self._close_timeout)
                    self._host_close_complete = True
                except concurrent.futures.TimeoutError as exc:
                    future.cancel()
                    raise RuntimeIntegrationError(
                        "worker_host_runner_close_timeout"
                    ) from exc
                except BaseException as exc:
                    raise RuntimeIntegrationError(
                        "worker_host_runner_close_failed"
                    ) from exc

            if not loop.is_closed():
                loop.call_soon_threadsafe(loop.stop)
            self._thread.join(timeout=self._close_timeout)
            if self._thread.is_alive():
                raise RuntimeIntegrationError("worker_host_runner_thread_not_stopped")
            with self._state_lock:
                self._closed = True
    def __enter__(self) -> "WorkerHostThreadRunner":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


class AgentProviderConnectorExecutor:
    """Synchronous executor adapter for AgentTransportClient's existing map.

    The Agent continues to own enrollment, DPAPI identity, heartbeat, command
    claim/completion and retry policy. A caller-provided request_factory must
    translate the already-claimed command and current Agent state into a
    validated WorkerRequest, including any provider-specific consent and
    account-selection checks.
    """

    def __init__(
        self,
        *,
        provider_id: str,
        canonical_engine_resolver: CanonicalEngineResolver,
        worker_runner: WorkerHostThreadRunner,
        request_factory: AgentRequestFactory,
    ) -> None:
        _require_canonical_engine(provider_id, "desktop_trading", canonical_engine_resolver)
        if not isinstance(worker_runner, WorkerHostThreadRunner):
            raise RuntimeIntegrationError("worker_host_thread_runner_required")
        if not callable(request_factory):
            raise RuntimeIntegrationError("agent_request_factory_required")
        self.provider_id = provider_id.strip()
        self.worker_runner = worker_runner
        self.request_factory = request_factory

    def __call__(self, command: dict[str, Any], state_store: Any) -> dict[str, Any]:
        if not isinstance(command, Mapping):
            return {"success": False, "verified": False, "error_code": "agent_command_invalid"}
        if not isinstance(command.get("command_id"), str) or not command["command_id"]:
            return {"success": False, "verified": False, "error_code": "agent_command_id_invalid"}
        try:
            command_id = str(uuid.UUID(command["command_id"]))
        except (ValueError, TypeError, AttributeError):
            return {"success": False, "verified": False, "error_code": "agent_command_id_invalid"}
        try:
            request = self.request_factory(command, state_store)
            if not isinstance(request, WorkerRequest):
                raise RuntimeIntegrationError("agent_request_factory_returned_invalid_request")
            if request.provider_id != self.provider_id:
                raise RuntimeIntegrationError("agent_request_provider_mismatch")
            if request.request_id != command_id:
                raise RuntimeIntegrationError("agent_request_command_correlation_mismatch")
            response = self.worker_runner.execute(request)
            if not isinstance(response, WorkerResponse):
                raise RuntimeIntegrationError("agent_worker_response_invalid")
            if (
                response.request_id != request.request_id
                or response.provider_id != self.provider_id
                or response.operation != request.operation
            ):
                raise RuntimeIntegrationError("agent_worker_response_correlation_mismatch")
        except (RuntimeIntegrationError, WorkerExecutionError) as exc:
            code = str(getattr(exc, "code", "agent_worker_execution_failed"))[:96]
            return {"success": False, "verified": False, "error_code": code}
        except Exception:
            # Do not forward exception text: provider SDK errors may contain
            # local paths, account identifiers or other customer information.
            return {
                "success": False,
                "verified": False,
                "error_code": "agent_worker_request_translation_failed",
            }

        try:
            _validate_worker_result_projection(dict(response.result or {}))
        except RuntimeIntegrationError as exc:
            return {"success": False, "verified": False, "error_code": exc.code}

        result = {
            "success": response.outcome == "succeeded",
            # A worker's response is not an independent TTL verification
            # decision. Only a later trusted ingestion/verification receipt can
            # establish that state.
            "verified": False,
            "operation": response.operation,
            # Worker-supplied references are not TTL-issued evidence handles.
            # Preserve only the count until trusted ingestion assigns canonical
            # evidence references.
            "evidence_ref_count": len(response.evidence_refs),
            "result": dict(response.result or {}),
        }
        if response.outcome != "succeeded":
            result["error_code"] = response.error_code or response.outcome
        return result


def register_agent_provider_executor(
    executors: AgentExecutorMap,
    executor: AgentProviderConnectorExecutor,
) -> None:
    """Add an opt-in executor without replacing an existing provider handler."""
    if not isinstance(executors, MutableMapping):
        raise RuntimeIntegrationError("agent_executor_map_invalid")
    if not isinstance(executor, AgentProviderConnectorExecutor):
        raise RuntimeIntegrationError("agent_provider_executor_invalid")
    key = executor.provider_id.strip().lower()
    if key in executors:
        raise RuntimeIntegrationError("agent_provider_executor_already_registered")
    executors[key] = executor


class IBKRBridgePort(Protocol):
    def execute_local_operation(
        self,
        operation: str,
        payload: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]: ...


class IBKRBridgeRuntimeAdapter:
    """In-process adapter over an existing TTLIBKRBridge instance.

    It delegates to the Bridge object's serialized local operation port. It is
    not an IPC client and cannot control a separately running Bridge executable.
    The Bridge continues to own its OS-backed connection credential, local
    TWS/Gateway session and canonical IBKR adapter; this adapter never reads or
    copies the credential.
    """

    _OPERATIONS = {
        "health_check": "health",
        "connect": "connect",
        "discover": "discover_accounts",
        "acquire_summary": "acquire",
        "disconnect": "disconnect",
    }

    def __init__(
        self,
        bridge: IBKRBridgePort,
        *,
        canonical_engine_resolver: CanonicalEngineResolver,
        provider_id: str = "ibkr",
    ) -> None:
        _require_canonical_engine(provider_id, "gateway", canonical_engine_resolver)
        if not callable(getattr(bridge, "execute_local_operation", None)):
            raise RuntimeIntegrationError("ibkr_bridge_public_operation_port_required")
        self.bridge = bridge
        self.provider_id = provider_id.strip()

    async def execute(
        self,
        operation: str,
        *,
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if operation not in self._OPERATIONS:
            raise RuntimeIntegrationError("ibkr_bridge_operation_not_supported")
        if payload is not None and (not isinstance(payload, Mapping) or payload):
            # Connection profile, account scope and credential are owned by the
            # existing Bridge process. Never forward caller-selected local IDs.
            raise RuntimeIntegrationError("ibkr_bridge_payload_not_supported")
        try:
            result = await asyncio.to_thread(
                self.bridge.execute_local_operation,
                self._OPERATIONS[operation],
                None,
            )
        except RuntimeIntegrationError:
            raise
        except Exception as exc:
            raise RuntimeIntegrationError("ibkr_bridge_operation_failed") from exc
        if not isinstance(result, Mapping):
            raise RuntimeIntegrationError("ibkr_bridge_result_invalid")

        safe = dict(result)
        if operation == "health_check":
            connected = safe.get("connected")
            account_count = safe.get("account_count")
            if not isinstance(connected, bool) or (
                isinstance(account_count, bool)
                or not isinstance(account_count, int)
                or account_count < 0
            ):
                raise RuntimeIntegrationError("ibkr_bridge_health_result_invalid")
            return {"connected": connected, "account_count": account_count}
        if operation == "connect":
            if not isinstance(safe.get("connected"), bool):
                raise RuntimeIntegrationError("ibkr_bridge_connect_result_invalid")
            return {"connected": safe["connected"]}
        if operation == "discover":
            count = safe.get("account_count")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise RuntimeIntegrationError("ibkr_bridge_discovery_result_invalid")
            return {"account_count": count}
        if operation == "acquire_summary":
            counts = safe.get("collection_counts")
            if not isinstance(counts, Mapping):
                raise RuntimeIntegrationError("ibkr_bridge_acquisition_summary_invalid")
            allowed = {"accounts", "balances", "equities", "margins", "positions", "orders", "executions", "trades", "quotes", "market_data"}
            normalized: dict[str, int] = {}
            for key, value in counts.items():
                if key not in allowed or isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise RuntimeIntegrationError("ibkr_bridge_acquisition_summary_invalid")
                normalized[str(key)] = value
            return {"collection_counts": normalized}
        if operation == "disconnect":
            if safe.get("connected") is not False:
                raise RuntimeIntegrationError("ibkr_bridge_disconnect_result_invalid")
            return {"connected": False}
        raise RuntimeIntegrationError("ibkr_bridge_operation_not_supported")


class IBKRLocalIPCRuntimeAdapter:
    """Gateway adapter for the separately running, authenticated IBKR Bridge."""

    _OPERATIONS = {
        "health_check": "health",
        "discover": "discover_accounts",
        "acquire_summary": "acquire",
    }

    def __init__(
        self,
        client: Any,
        *,
        canonical_engine_resolver: CanonicalEngineResolver,
        provider_id: str = "ibkr",
    ) -> None:
        _require_canonical_engine(provider_id, "gateway", canonical_engine_resolver)
        if not callable(getattr(client, "execute", None)):
            raise RuntimeIntegrationError("ibkr_local_ipc_client_required")
        self.client = client
        self.provider_id = provider_id.strip()

    async def execute(
        self,
        operation: str,
        *,
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        remote_operation = self._OPERATIONS.get(operation)
        if remote_operation is None:
            raise RuntimeIntegrationError("ibkr_local_ipc_operation_not_supported")
        if payload is not None and (not isinstance(payload, Mapping) or payload):
            raise RuntimeIntegrationError("ibkr_local_ipc_payload_not_supported")
        try:
            result = await asyncio.to_thread(self.client.execute, remote_operation)
        except Exception as exc:
            code = str(getattr(exc, "code", "ibkr_local_ipc_unavailable"))
            if not code.replace("_", "").isalnum():
                code = "ibkr_local_ipc_unavailable"
            raise RuntimeIntegrationError(code[:96]) from exc
        if not isinstance(result, Mapping):
            raise RuntimeIntegrationError("ibkr_local_ipc_result_invalid")
        safe = dict(result)
        if operation == "health_check":
            connected = safe.get("connected")
            account_count = safe.get("account_count")
            if (
                not isinstance(connected, bool)
                or isinstance(account_count, bool)
                or not isinstance(account_count, int)
                or not 0 <= account_count <= 10_000_000
                or set(safe) != {"connected", "account_count"}
            ):
                raise RuntimeIntegrationError("ibkr_local_ipc_health_summary_invalid")
            return {"connected": connected, "account_count": account_count}
        if operation == "discover":
            count = safe.get("account_count")
            if (
                isinstance(count, bool)
                or not isinstance(count, int)
                or not 0 <= count <= 10_000_000
                or set(safe) != {"account_count"}
            ):
                raise RuntimeIntegrationError("ibkr_local_ipc_discovery_summary_invalid")
            return {"account_count": count}
        counts = safe.get("collection_counts")
        allowed = {
            "accounts", "balances", "equities", "margins", "positions",
            "orders", "executions", "trades", "quotes", "market_data",
        }
        if not isinstance(counts, Mapping) or set(safe) != {"collection_counts"}:
            raise RuntimeIntegrationError("ibkr_local_ipc_acquisition_summary_invalid")
        normalized: dict[str, int] = {}
        for key, value in counts.items():
            if (
                key not in allowed
                or isinstance(value, bool)
                or not isinstance(value, int)
                or not 0 <= value <= 10_000_000
            ):
                raise RuntimeIntegrationError("ibkr_local_ipc_acquisition_summary_invalid")
            normalized[str(key)] = value
        return {"collection_counts": normalized}

    def close(self) -> None:
        close = getattr(self.client, "close", None)
        if callable(close):
            close()


class AgentProviderExecutorBinding:
    """Attach LPC executors to the Agent's public dispatch port without owning transport.

    The Agent retains identity, pairing, command claiming, completion, revocation,
    diagnostics and update ownership. This binding only registers callables and
    drains their claimed work before the LPC host is closed.
    """

    def __init__(
        self,
        agent_transport: Any,
        executors: Mapping[str, Callable[[dict[str, Any], Any], dict[str, Any]]],
        *,
        drain_timeout_seconds: float = 30.0,
    ) -> None:
        register = getattr(agent_transport, "register_provider_executor", None)
        unregister = getattr(agent_transport, "unregister_provider_executor", None)
        if not callable(register) or not callable(unregister):
            raise RuntimeIntegrationError("agent_transport_executor_port_unavailable")
        if (
            isinstance(drain_timeout_seconds, bool)
            or not isinstance(drain_timeout_seconds, (int, float))
            or not 0.1 <= float(drain_timeout_seconds) <= 180.0
        ):
            raise RuntimeIntegrationError("agent_executor_drain_timeout_invalid")
        normalized: list[tuple[str, Callable[[dict[str, Any], Any], dict[str, Any]]]] = []
        seen: set[str] = set()
        for provider_key, executor in executors.items():
            if not isinstance(provider_key, str):
                raise RuntimeIntegrationError("agent_executor_provider_key_invalid")
            key = provider_key.strip().lower()
            if not key or len(key) > 64 or any(
                character not in "abcdefghijklmnopqrstuvwxyz0123456789_"
                for character in key
            ) or not key[0].isalpha():
                raise RuntimeIntegrationError("agent_executor_provider_key_invalid")
            if key in seen:
                raise RuntimeIntegrationError("agent_executor_provider_duplicate")
            if not callable(executor):
                raise RuntimeIntegrationError("agent_executor_not_callable")
            seen.add(key)
            normalized.append((key, executor))
        if not normalized:
            raise RuntimeIntegrationError("agent_executor_binding_empty")
        self._transport = agent_transport
        self._executors = tuple(normalized)
        self._drain_timeout_seconds = float(drain_timeout_seconds)
        self._registered: list[
            tuple[str, Callable[[dict[str, Any], Any], dict[str, Any]]]
        ] = []
        self._lock = threading.RLock()
        self._closed = False

    @property
    def drained(self) -> bool:
        with self._lock:
            return not self._registered

    @property
    def registered_provider_keys(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(key for key, _executor in self._registered)

    def attach(self) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeIntegrationError("agent_executor_binding_closed")
            if self._registered:
                raise RuntimeIntegrationError("agent_executor_binding_already_attached")
            try:
                for provider_key, executor in self._executors:
                    self._transport.register_provider_executor(provider_key, executor)
                    self._registered.append((provider_key, executor))
            except Exception as exc:
                try:
                    self._detach_locked()
                except RuntimeIntegrationError as rollback_error:
                    raise RuntimeIntegrationError(
                        "agent_executor_binding_rollback_incomplete"
                    ) from rollback_error
                raise RuntimeIntegrationError(
                    "agent_executor_binding_attach_failed"
                ) from exc

    def _detach_locked(self, drain_timeout_seconds: float | None = None) -> None:
        timeout = (
            self._drain_timeout_seconds
            if drain_timeout_seconds is None
            else float(drain_timeout_seconds)
        )
        while self._registered:
            provider_key, executor = self._registered[-1]
            try:
                detached = self._transport.unregister_provider_executor(
                    provider_key,
                    executor,
                    drain_timeout_seconds=timeout,
                )
            except Exception as exc:
                raise RuntimeIntegrationError(
                    "agent_executor_binding_drain_failed"
                ) from exc
            if detached is not True:
                raise RuntimeIntegrationError(
                    "agent_executor_binding_ownership_lost"
                )
            self._registered.pop()
        self._closed = True

    def close(self, *, drain_timeout_seconds: float | None = None) -> None:
        if drain_timeout_seconds is not None and (
            isinstance(drain_timeout_seconds, bool)
            or not isinstance(drain_timeout_seconds, (int, float))
            or not 0.1 <= float(drain_timeout_seconds) <= 180.0
        ):
            raise RuntimeIntegrationError("agent_executor_drain_timeout_invalid")
        with self._lock:
            if self._closed:
                return
            self._detach_locked(drain_timeout_seconds)


class LocalProviderConnectorHost:
    """Own shared workers and opt-in bindings while preserving Agent/Bridge ownership."""

    def __init__(
        self,
        *,
        worker_definitions: Mapping[str, Any],
        canonical_engine_resolver: CanonicalEngineResolver,
        agent_request_factories: Mapping[str, AgentRequestFactory] | None = None,
        ibkr_ipc_client: Any | None = None,
        package_trust_store: Any | None = None,
        agent_control_plane: AgentControlPlanePort | None = None,
    ) -> None:
        from ttl_local_provider_connector.runtime.worker_host import WorkerProcessHost

        if not isinstance(worker_definitions, Mapping):
            raise RuntimeIntegrationError("worker_definitions_invalid")
        factories = dict(agent_request_factories or {})
        if set(factories) - set(worker_definitions):
            raise RuntimeIntegrationError("agent_factory_without_worker_definition")
        if agent_control_plane is not None and not callable(
            getattr(agent_control_plane, "snapshot", None)
        ):
            raise RuntimeIntegrationError("agent_control_plane_adapter_invalid")

        self.package_trust_store = package_trust_store
        self.worker_host = WorkerProcessHost(
            worker_definitions,
            package_trust_store=package_trust_store,
        )
        self.worker_runner = WorkerHostThreadRunner(self.worker_host)
        self.agent_provider_executors: dict[
            str, Callable[[dict[str, Any], Any], dict[str, Any]]
        ] = {}
        self.ibkr_gateway_adapter: IBKRLocalIPCRuntimeAdapter | None = None
        self._agent_executor_binding: AgentProviderExecutorBinding | None = None
        self._agent_transport_ref = None
        self._lifecycle_lock = threading.RLock()
        self.agent_control_plane = agent_control_plane
        self._lifecycle_state = "starting"
        self._closed = False
        try:
            for provider_id, request_factory in factories.items():
                executor = AgentProviderConnectorExecutor(
                    provider_id=provider_id,
                    canonical_engine_resolver=canonical_engine_resolver,
                    worker_runner=self.worker_runner,
                    request_factory=request_factory,
                )
                register_agent_provider_executor(self.agent_provider_executors, executor)
            if ibkr_ipc_client is not None:
                self.ibkr_gateway_adapter = IBKRLocalIPCRuntimeAdapter(
                    ibkr_ipc_client,
                    canonical_engine_resolver=canonical_engine_resolver,
                )
        except Exception:
            try:
                self.worker_runner.close()
            finally:
                if self.ibkr_gateway_adapter is not None:
                    self.ibkr_gateway_adapter.close()
            self._lifecycle_state = "failed"
            raise
        self._lifecycle_state = "running"

    @property
    def lifecycle_state(self) -> str:
        with self._lifecycle_lock:
            return self._lifecycle_state

    @property
    def agent_executor_binding_state(self) -> str:
        with self._lifecycle_lock:
            if self._agent_executor_binding is not None and not self._agent_executor_binding.drained:
                return "attached"
            if self._agent_transport_ref is not None and self._agent_transport_ref() is not None:
                return "control_plane_only"
            return "detached"

    def attach_agent_transport(
        self,
        agent_transport: Any,
        *,
        drain_timeout_seconds: float = 30.0,
    ) -> AgentProviderExecutorBinding | None:
        """Bind identity/status and (when present) executor dispatch to one Agent owner."""
        with self._lifecycle_lock:
            if self._closed or self._lifecycle_state == "stopped":
                raise RuntimeIntegrationError("local_provider_connector_host_closed")
            if self._lifecycle_state != "running":
                raise RuntimeIntegrationError("local_provider_connector_host_not_running")
            current_transport = (
                self._agent_transport_ref()
                if self._agent_transport_ref is not None
                else None
            )
            if current_transport is agent_transport and (
                self.agent_control_plane is not None
            ):
                raise RuntimeIntegrationError("agent_transport_already_attached")
            if current_transport is not None and current_transport is not agent_transport:
                raise RuntimeIntegrationError("different_agent_transport_already_attached")

            if self.agent_control_plane is not None:
                if not isinstance(self.agent_control_plane, AgentTransportControlPlaneAdapter):
                    raise RuntimeIntegrationError("agent_control_plane_transport_binding_required")
                if not self.agent_control_plane.is_bound_to(agent_transport):
                    raise RuntimeIntegrationError("agent_control_plane_transport_mismatch")
                projection = self.agent_control_plane
            else:
                try:
                    projection = AgentTransportControlPlaneAdapter(agent_transport)
                except Exception as exc:
                    code = getattr(exc, "code", "agent_control_plane_adapter_invalid")
                    raise RuntimeIntegrationError(str(code)) from exc

            try:
                transport_ref = weakref.ref(agent_transport)
            except TypeError as exc:
                raise RuntimeIntegrationError("agent_transport_reference_unavailable") from exc

            # No executor means attach only the read-only control-plane port.
            if not self.agent_provider_executors:
                self.agent_control_plane = projection
                self._agent_transport_ref = transport_ref
                return None

            if self._agent_executor_binding is not None:
                raise RuntimeIntegrationError("agent_executor_binding_already_attached")
            binding = AgentProviderExecutorBinding(
                agent_transport,
                self.agent_provider_executors,
                drain_timeout_seconds=drain_timeout_seconds,
            )
            # Save the exact owner before registration; incomplete rollback can
            # then be retried via detach_agent_transport().
            self._agent_executor_binding = binding
            self._agent_transport_ref = transport_ref
            self.agent_control_plane = projection
            try:
                binding.attach()
            except Exception as exc:
                if binding.drained:
                    self._agent_executor_binding = None
                    self._agent_transport_ref = None
                    self.agent_control_plane = None
                else:
                    self._lifecycle_state = "degraded"
                raise
            return binding

    def detach_agent_transport(
        self,
        *,
        drain_timeout_seconds: float | None = None,
        clear_control_plane: bool = True,
    ) -> bool:
        """Detach the exact Agent owner; a drain failure remains retryable."""
        with self._lifecycle_lock:
            if self._lifecycle_state == "stopped":
                return True
            if self._agent_executor_binding is not None:
                self._agent_executor_binding.close(
                    drain_timeout_seconds=drain_timeout_seconds
                )
                self._agent_executor_binding = None
            if clear_control_plane:
                self.agent_control_plane = None
                self._agent_transport_ref = None
            if clear_control_plane and self._lifecycle_state == "degraded" and not self._closed:
                self._lifecycle_state = "running"
            return True

    @classmethod
    def from_os_credentials(
        cls,
        *,
        worker_definitions: Mapping[str, Any],
        canonical_engine_resolver: CanonicalEngineResolver,
        agent_request_factories: Mapping[str, AgentRequestFactory] | None = None,
        enable_ibkr_ipc: bool = False,
        endpoint_file: Any | None = None,
        package_trust_store: Any | None = None,
        agent_control_plane: AgentControlPlanePort | None = None,
    ) -> "LocalProviderConnectorHost":
        client = None
        if enable_ibkr_ipc:
            from ttl_local_provider_connector.runtime.local_ipc import create_local_ipc_client

            client = create_local_ipc_client(endpoint_file=endpoint_file)
        return cls(
            worker_definitions=worker_definitions,
            canonical_engine_resolver=canonical_engine_resolver,
            agent_request_factories=agent_request_factories,
            ibkr_ipc_client=client,
            package_trust_store=package_trust_store,
            agent_control_plane=agent_control_plane,
        )

    def agent_control_plane_snapshot(
        self,
        *,
        now: Any | None = None,
    ) -> AgentControlPlaneSnapshot:
        """Return a sanitized read-only snapshot from the configured Agent owner."""
        if self.agent_control_plane is None:
            raise RuntimeIntegrationError("agent_control_plane_not_configured")
        try:
            return self.agent_control_plane.snapshot(now=now)
        except Exception as exc:
            code = getattr(exc, "code", "agent_control_plane_unavailable")
            raise RuntimeIntegrationError(str(code)) from exc

    def readiness(
        self,
        *,
        now: datetime | None = None,
    ) -> LocalProviderConnectorReadiness:
        """Compose safe Agent, lifecycle, package, worker and sandbox readiness."""
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise RuntimeIntegrationError("host_readiness_time_must_be_timezone_aware")
        checked_at = current_time.astimezone(timezone.utc).isoformat()
        issues: list[str] = []
        warnings: list[str] = []

        with self._lifecycle_lock:
            lifecycle_state = self._lifecycle_state
            binding = self._agent_executor_binding
            transport = self._agent_transport_ref() if self._agent_transport_ref else None
            attached = transport is not None
            binding_state = (
                "attached"
                if binding is not None and not binding.drained
                else "control_plane_only" if attached else "detached"
            )
            binding_verified = bool(
                attached
                and (
                    self.agent_control_plane is None
                    or (
                        isinstance(self.agent_control_plane, AgentTransportControlPlaneAdapter)
                        and self.agent_control_plane.is_bound_to(transport)
                    )
                )
            )
            closed = self._closed

        if lifecycle_state != "running" or closed:
            issues.append(f"host_lifecycle_{lifecycle_state}")
        if not attached:
            issues.append("agent_transport_not_attached")
        if not binding_verified and attached:
            issues.append("agent_control_plane_transport_mismatch")

        agent_snapshot: AgentControlPlaneSnapshot | None = None
        if self.agent_control_plane is None:
            issues.append("agent_control_plane_not_configured")
        else:
            try:
                agent_snapshot = self.agent_control_plane.snapshot(now=current_time)
            except Exception as exc:
                code = getattr(exc, "code", "agent_control_plane_unavailable")
                issues.append(str(code)[:96])

        agent_ok = False
        if agent_snapshot is not None:
            if agent_snapshot.identity_state != "paired":
                issues.append("agent_identity_not_paired")
            if agent_snapshot.runtime_state != "running":
                issues.append(f"agent_runtime_{agent_snapshot.runtime_state}")
            if agent_snapshot.cloud_connection_state != "connected":
                issues.append(f"agent_cloud_{agent_snapshot.cloud_connection_state}")
            if agent_snapshot.heartbeat_state != "fresh":
                issues.append(f"agent_heartbeat_{agent_snapshot.heartbeat_state}")
            if not agent_snapshot.state_available:
                issues.append("agent_state_unavailable")
            agent_ok = (
                agent_snapshot.identity_state == "paired"
                and agent_snapshot.runtime_state == "running"
                and agent_snapshot.cloud_connection_state == "connected"
                and agent_snapshot.heartbeat_state == "fresh"
                and agent_snapshot.state_available
            )

        worker_health = self.worker_host.health()
        worker_readiness = self.worker_host.readiness()
        if not worker_readiness.registered_workers:
            if self.agent_provider_executors:
                issues.append("agent_executors_without_worker_definitions")
            else:
                warnings.append("no_provider_workers_registered")
        if worker_readiness.issues:
            issues.extend(worker_readiness.issues)

        package_readiness = None
        if self.package_trust_store is not None:
            try:
                package_readiness = self.package_trust_store.readiness()
            except Exception:
                issues.append("package_trust_readiness_unavailable")
        elif worker_readiness.registered_workers:
            issues.append("package_trust_store_unavailable")

        if worker_readiness.containment_mode == "windows_job_object_partial":
            warnings.append("windows_job_object_is_partial_containment")
        elif worker_readiness.containment_mode == "unavailable" and worker_readiness.registered_workers:
            issues.append("worker_os_sandbox_unavailable")

        provider_execution_ready = bool(
            worker_readiness.execution_ready
            and worker_readiness.registered_workers > 0
            and package_readiness is not None
            and package_readiness.install_ready
        )
        if worker_readiness.registered_workers and not provider_execution_ready:
            issues.append("provider_execution_not_ready")

        control_plane_ready = bool(
            attached and binding_verified and agent_ok and lifecycle_state == "running"
        )
        ibkr_state = "configured" if self.ibkr_gateway_adapter is not None else "not_configured"
        configured_provider_workers = worker_readiness.registered_workers > 0
        ready = (
            control_plane_ready
            and (provider_execution_ready if configured_provider_workers else True)
            and not issues
        )
        status = "ready" if ready else ("degraded" if lifecycle_state == "degraded" else "blocked")
        return LocalProviderConnectorReadiness(
            checked_at=checked_at,
            lifecycle_state=lifecycle_state,
            status=status,
            ready=ready,
            control_plane_ready=control_plane_ready,
            provider_execution_ready=provider_execution_ready,
            agent_transport_attached=attached,
            agent_control_plane_binding_verified=binding_verified,
            agent_executor_binding_state=binding_state,
            registered_agent_executors=len(self.agent_provider_executors),
            agent=agent_snapshot,
            worker=worker_health,
            worker_readiness=worker_readiness,
            package_trust=package_readiness,
            ibkr_gateway_state=ibkr_state,
            issues=tuple(dict.fromkeys(issues)),
            warnings=tuple(dict.fromkeys(warnings)),
        )

    def close(self) -> None:
        with self._lifecycle_lock:
            if self._closed:
                return
            self._lifecycle_state = "draining"
            try:
                if self._agent_executor_binding is not None:
                    self._agent_executor_binding.close()
                    self._agent_executor_binding = None
                self._agent_transport_ref = None
                self.agent_control_plane = None
                self.worker_runner.close()
                if self.ibkr_gateway_adapter is not None:
                    self.ibkr_gateway_adapter.close()
                    self.ibkr_gateway_adapter = None
                self._closed = True
                self._lifecycle_state = "stopped"
            except Exception:
                self._lifecycle_state = "degraded"
                raise

    def __enter__(self) -> "LocalProviderConnectorHost":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
