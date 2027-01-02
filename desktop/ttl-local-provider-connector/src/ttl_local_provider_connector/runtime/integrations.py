"""Opt-in bindings to the existing Windows Agent and IBKR Bridge runtimes.

These adapters do not own enrollment, command claiming, credentials, provider
identity or Provider Connection records. They adapt already-authorized local
runtime operations and require a caller-supplied canonical TTL identity
resolver.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from collections.abc import Callable, Mapping, MutableMapping
from typing import Any, Protocol

from ttl_local_provider_connector.contracts.worker_protocol import (
    WorkerRequest,
    WorkerResponse,
)
from ttl_local_provider_connector.runtime.worker_host import (
    WorkerExecutionError,
)


class RuntimeIntegrationError(RuntimeError):
    """A local runtime binding is invalid or unavailable."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Local provider runtime integration failed ({code}).")


_FINGERPRINT_RE = re.compile(r"^[a-f0-9]{64}$")
_SAFE_AGENT_ERROR_RE = re.compile(r"^[A-Z0-9_]{1,96}$")
_AGENT_CLOUD_STATES = frozenset({
    "connected", "reconnecting", "disconnected", "revoked",
    "reauth_required", "unknown", "not_paired",
})
_AGENT_RUNTIME_STATES = frozenset({
    "starting", "running", "degraded", "stopping", "stopped", "unknown", "stale",
})


@dataclass(frozen=True, slots=True)
class AgentIdentityProjection:
    """Non-secret Agent identity facts safe to expose to a local shared host."""

    agent_id: str | None
    public_key_fingerprint: str | None
    identity_state: str

    def __post_init__(self) -> None:
        if self.identity_state not in {"paired", "not_paired", "identity_error"}:
            raise RuntimeIntegrationError("agent_identity_projection_state_invalid")
        if self.identity_state == "paired":
            if (
                not isinstance(self.agent_id, str)
                or not self.agent_id
                or len(self.agent_id) > 128
                or not isinstance(self.public_key_fingerprint, str)
                or not _FINGERPRINT_RE.fullmatch(self.public_key_fingerprint)
            ):
                raise RuntimeIntegrationError("agent_identity_projection_invalid")
        elif self.agent_id is not None or self.public_key_fingerprint is not None:
            raise RuntimeIntegrationError("agent_identity_projection_invalid")

    @classmethod
    def from_device_identity(cls, identity: Any | None) -> "AgentIdentityProjection":
        """Copy only public metadata; never retain the identity object or its secrets."""
        if identity is None:
            return cls(None, None, "not_paired")
        try:
            agent_id = getattr(identity, "agent_id")
            public_key_hex = getattr(identity, "public_key_hex")
            public_key = bytes.fromhex(public_key_hex)
            if len(public_key) != 32:
                raise ValueError("public key length")
            fingerprint = hashlib.sha256(public_key).hexdigest()
            return cls(str(agent_id), fingerprint, "paired")
        except Exception as exc:
            raise RuntimeIntegrationError("agent_identity_projection_invalid") from exc


@dataclass(frozen=True, slots=True)
class AgentControlPlaneSnapshot:
    """Read-only, secret-free projection of Agent identity and control-plane health."""

    agent_id: str | None
    public_key_fingerprint: str | None
    identity_state: str
    cloud_connection_state: str
    runtime_state: str
    agent_version: str | None
    heartbeat_age_seconds: float | None
    cloud_connected_at: str | None
    cloud_disconnected_at: str | None
    last_error_code: str | None


def _safe_agent_timestamp(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc).isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


class AgentControlPlaneAdapter:
    """Read-only status projection over Agent-owned identity metadata and state.

    The adapter receives an immutable public identity projection, not the
    DeviceIdentity object, bearer token, private key, connector keys or pairing
    credentials. The injected state store is used through its read-only method.
    """

    def __init__(
        self,
        identity: AgentIdentityProjection,
        state_store: Any,
        *,
        heartbeat_stale_after_seconds: float = 45.0,
    ) -> None:
        if not isinstance(identity, AgentIdentityProjection):
            raise RuntimeIntegrationError("agent_identity_projection_required")
        if not callable(getattr(state_store, "read", None)):
            raise RuntimeIntegrationError("agent_state_read_port_unavailable")
        if (
            isinstance(heartbeat_stale_after_seconds, bool)
            or not isinstance(heartbeat_stale_after_seconds, (int, float))
            or not 5.0 <= float(heartbeat_stale_after_seconds) <= 600.0
        ):
            raise RuntimeIntegrationError("agent_heartbeat_stale_threshold_invalid")
        self._identity = identity
        self._state_store = state_store
        self._stale_after = float(heartbeat_stale_after_seconds)

    @classmethod
    def from_device_identity(
        cls,
        identity: Any | None,
        state_store: Any,
        *,
        heartbeat_stale_after_seconds: float = 45.0,
    ) -> "AgentControlPlaneAdapter":
        return cls(
            AgentIdentityProjection.from_device_identity(identity),
            state_store,
            heartbeat_stale_after_seconds=heartbeat_stale_after_seconds,
        )

    def snapshot(self, *, now: datetime | None = None) -> AgentControlPlaneSnapshot:
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise RuntimeIntegrationError("agent_snapshot_time_must_be_timezone_aware")
        try:
            current = self._state_store.read()
        except Exception as exc:
            raise RuntimeIntegrationError("agent_state_read_failed") from exc
        if current is None:
            current = {}
        if not isinstance(current, Mapping):
            raise RuntimeIntegrationError("agent_state_projection_invalid")

        raw_cloud_state = current.get("cloud_connection_state", "unknown")
        cloud_state = (
            raw_cloud_state
            if isinstance(raw_cloud_state, str) and raw_cloud_state in _AGENT_CLOUD_STATES
            else "unknown"
        )
        if self._identity.identity_state != "paired" and cloud_state == "unknown":
            cloud_state = "not_paired"

        raw_runtime_state = current.get("status", "unknown")
        runtime_state = (
            raw_runtime_state
            if isinstance(raw_runtime_state, str) and raw_runtime_state in _AGENT_RUNTIME_STATES
            else "unknown"
        )
        heartbeat_at = _safe_agent_timestamp(current.get("heartbeat_at"))
        heartbeat_age: float | None = None
        if heartbeat_at is not None:
            parsed_heartbeat = datetime.fromisoformat(heartbeat_at)
            heartbeat_age = max(
                0.0,
                (current_time.astimezone(timezone.utc) - parsed_heartbeat).total_seconds(),
            )
            if heartbeat_age > self._stale_after and runtime_state not in {"stopped", "stopping"}:
                runtime_state = "stale"

        raw_version = current.get("agent_version")
        version = (
            raw_version.strip()[:64]
            if isinstance(raw_version, str) and raw_version.strip()
            else None
        )
        raw_error = current.get("cloud_last_error_code") or current.get("last_error_code")
        error_code = (
            raw_error[:96]
            if isinstance(raw_error, str) and _SAFE_AGENT_ERROR_RE.fullmatch(raw_error)
            else None
        )

        return AgentControlPlaneSnapshot(
            agent_id=self._identity.agent_id,
            public_key_fingerprint=self._identity.public_key_fingerprint,
            identity_state=self._identity.identity_state,
            cloud_connection_state=cloud_state,
            runtime_state=runtime_state,
            agent_version=version,
            heartbeat_age_seconds=heartbeat_age,
            cloud_connected_at=_safe_agent_timestamp(current.get("cloud_connected_at")),
            cloud_disconnected_at=_safe_agent_timestamp(current.get("cloud_disconnected_at")),
            last_error_code=error_code,
        )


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
            if self._closed or self._loop is None or self._loop.is_closed():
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
        current_thread = threading.current_thread()
        if current_thread is self._thread:
            raise RuntimeIntegrationError("worker_host_runner_close_reentrant")

        with self._state_lock:
            owner = not self._closed
            if owner:
                self._closed = True
            loop = self._loop

        if not owner:
            if not self._close_done.wait(timeout=self._close_timeout):
                raise RuntimeIntegrationError("worker_host_runner_close_in_progress")
            if self._close_error is not None:
                raise RuntimeIntegrationError(self._close_error.code) from self._close_error
            return

        close_error: RuntimeIntegrationError | None = None
        try:
            if loop is not None and not loop.is_closed():
                future = asyncio.run_coroutine_threadsafe(self._host.close(), loop)
                try:
                    future.result(timeout=self._close_timeout)
                except concurrent.futures.TimeoutError as exc:
                    future.cancel()
                    close_error = RuntimeIntegrationError("worker_host_runner_close_timeout")
                    close_error.__cause__ = exc
                except BaseException as exc:
                    close_error = RuntimeIntegrationError("worker_host_runner_close_failed")
                    close_error.__cause__ = exc
                finally:
                    if not loop.is_closed():
                        loop.call_soon_threadsafe(loop.stop)

            self._thread.join(timeout=self._close_timeout)
            if self._thread.is_alive() and close_error is None:
                close_error = RuntimeIntegrationError("worker_host_runner_thread_not_stopped")
        except BaseException as exc:
            if close_error is None:
                close_error = RuntimeIntegrationError("worker_host_runner_close_failed")
                close_error.__cause__ = exc
        finally:
            self._close_error = close_error
            self._close_done.set()

        if close_error is not None:
            raise close_error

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

    def _detach_locked(self) -> None:
        while self._registered:
            provider_key, executor = self._registered[-1]
            try:
                detached = self._transport.unregister_provider_executor(
                    provider_key,
                    executor,
                    drain_timeout_seconds=self._drain_timeout_seconds,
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

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._detach_locked()


class LocalProviderConnectorHost:
    """Own worker processes, Agent executor bindings and optional IBKR IPC client.

    Definitions and request factories are supplied only by trusted host code.
    The local manifest registry is not an executable package loader. An empty
    definition/factory set is valid and enables no provider.
    """

    def __init__(
        self,
        *,
        worker_definitions: Mapping[str, Any],
        canonical_engine_resolver: CanonicalEngineResolver,
        agent_request_factories: Mapping[str, AgentRequestFactory] | None = None,
        ibkr_ipc_client: Any | None = None,
        package_trust_store: Any | None = None,
        agent_control_plane: AgentControlPlaneAdapter | None = None,
    ) -> None:
        from ttl_local_provider_connector.runtime.worker_host import WorkerProcessHost

        if not isinstance(worker_definitions, Mapping):
            raise RuntimeIntegrationError("worker_definitions_invalid")
        factories = dict(agent_request_factories or {})
        if set(factories) - set(worker_definitions):
            raise RuntimeIntegrationError("agent_factory_without_worker_definition")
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
        self._lifecycle_lock = threading.RLock()
        if agent_control_plane is not None and not isinstance(
            agent_control_plane, AgentControlPlaneAdapter
        ):
            self.worker_runner.close()
            raise RuntimeIntegrationError("agent_control_plane_adapter_invalid")
        self.agent_control_plane = agent_control_plane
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
            self.worker_runner.close()
            raise

    def attach_agent_transport(
        self,
        agent_transport: Any,
        *,
        drain_timeout_seconds: float = 30.0,
    ) -> AgentProviderExecutorBinding:
        """Register the host's approved executors in the existing Agent dispatch map."""
        with self._lifecycle_lock:
            if self._closed:
                raise RuntimeIntegrationError("local_provider_connector_host_closed")
            if self._agent_executor_binding is not None:
                raise RuntimeIntegrationError("agent_executor_binding_already_attached")
            binding = AgentProviderExecutorBinding(
                agent_transport,
                self.agent_provider_executors,
                drain_timeout_seconds=drain_timeout_seconds,
            )
            # Keep the reference before attaching so partial rollback timeouts
            # remain retryable and cannot be followed by premature host close.
            self._agent_executor_binding = binding
            try:
                binding.attach()
            except Exception:
                if binding.drained:
                    self._agent_executor_binding = None
                raise
            return binding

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
        agent_control_plane: AgentControlPlaneAdapter | None = None,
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
        now: datetime | None = None,
    ) -> AgentControlPlaneSnapshot:
        """Return a sanitized read-only snapshot; no identity or credentials are exported."""
        if self.agent_control_plane is None:
            raise RuntimeIntegrationError("agent_control_plane_not_configured")
        return self.agent_control_plane.snapshot(now=now)

    def close(self) -> None:
        with self._lifecycle_lock:
            if self._closed:
                return
            # Do not stop the worker loop while the Agent may still be executing
            # a claimed provider command through one of these executor callables.
            if self._agent_executor_binding is not None:
                self._agent_executor_binding.close()
                self._agent_executor_binding = None
            try:
                self.worker_runner.close()
            finally:
                if self.ibkr_gateway_adapter is not None:
                    self.ibkr_gateway_adapter.close()
            self._closed = True

    def __enter__(self) -> "LocalProviderConnectorHost":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
