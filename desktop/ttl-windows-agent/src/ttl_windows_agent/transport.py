"""Outbound-only, mutually authenticated Agent WebSocket transport."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import random
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

import httpx
from websockets.asyncio.client import connect as websocket_connect

from . import __version__
from .device_identity import DeviceIdentity
from .state import AgentStateStore


class AgentTransportError(RuntimeError):
    pass


_PROVIDER_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _normalize_provider_executor_key(value: str) -> str:
    if not isinstance(value, str):
        raise AgentTransportError("Provider executor key is invalid.")
    normalized = value.strip().lower()
    if not _PROVIDER_KEY_PATTERN.fullmatch(normalized):
        raise AgentTransportError("Provider executor key is invalid.")
    return normalized


class AgentAuthorizationError(AgentTransportError):
    """The server no longer accepts this device identity."""

    def __init__(self, message: str, *, revoked: bool = False) -> None:
        super().__init__(message)
        self.revoked = revoked



def build_signed_challenge_message(agent_id: str, challenge_id: str, nonce: str) -> bytes:
    return (
        "ttl-agent-ws-v1\n"
        f"{agent_id}\n"
        f"{challenge_id}\n"
        f"{nonce}"
    ).encode("utf-8")


def _websocket_url(api_base_url: str, agent_id: str) -> str:
    parsed = urlsplit(api_base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    path = parsed.path.rstrip("/") + f"/api/ttl-windows-agent/v1/agents/{agent_id}/stream"
    return urlunsplit((scheme, parsed.netloc, path, "", ""))


def _health_payload(state: dict[str, Any] | None) -> dict[str, Any]:
    current = state or {}
    summary = current.get("last_scan_summary")
    summary = summary if isinstance(summary, dict) else {}
    provider_count = int(summary.get("provider_count") or 0)
    return {
        "runtime_state": "degraded" if current.get("last_error_code") else "running",
        "agent_version": __version__,
        "provider_count": max(0, min(10, provider_count)),
        "installed_provider_count": max(0, min(10, int(summary.get("installed_provider_count") or 0))),
        "running_provider_count": max(0, min(10, int(summary.get("running_provider_count") or 0))),
        "last_scan_at": current.get("last_scan_at"),
    }


class AgentTransportClient:
    """Reconnects with bounded backoff and signs each fresh WebSocket challenge."""

    def __init__(
        self,
        *,
        identity: DeviceIdentity,
        state_store: AgentStateStore,
        logger: logging.Logger | None = None,
        heartbeat_interval_seconds: int = 15,
        connector=websocket_connect,
        http_client_factory=httpx.AsyncClient,
        random_source=random.random,
        provider_enrollment_poll_interval_seconds: float = 60.0,
        provider_connector_pairing_client: Any | None = None,
        provider_connector_command_client: Any | None = None,
        provider_connector_executors: dict[str, Callable[[dict[str, Any], AgentStateStore], dict[str, Any]]] | None = None,
    ) -> None:
        self.identity = identity
        self.state_store = state_store
        self.logger = logger or logging.getLogger("ttl_windows_agent")
        self.heartbeat_interval_seconds = max(5, min(30, int(heartbeat_interval_seconds)))
        self.connector = connector
        self.http_client_factory = http_client_factory
        self.random_source = random_source
        self.provider_enrollment_poll_interval_seconds = max(
            30.0, min(300.0, float(provider_enrollment_poll_interval_seconds))
        )
        self.provider_connector_pairing_client = provider_connector_pairing_client
        self.provider_connector_command_client = provider_connector_command_client
        self.provider_connector_executors: dict[
            str, Callable[[dict[str, Any], AgentStateStore], dict[str, Any]]
        ] = {}
        self._provider_executor_condition = threading.Condition(threading.RLock())
        self._active_provider_executor_calls: dict[str, int] = {}
        for provider_key, executor in (provider_connector_executors or {}).items():
            normalized_key = _normalize_provider_executor_key(provider_key)
            if not callable(executor):
                raise AgentTransportError("Provider executor must be callable.")
            if normalized_key in self.provider_connector_executors:
                raise AgentTransportError("Provider executor is already registered.")
            if self._active_provider_executor_calls.get(normalized_key, 0):
                raise AgentTransportError("Provider executor is still draining.")
            self.provider_connector_executors[normalized_key] = executor
        self._next_provider_enrollment_poll_at = 0.0

    def register_provider_executor(
        self,
        provider_key: str,
        executor: Callable[[dict[str, Any], AgentStateStore], dict[str, Any]],
    ) -> None:
        """Attach one explicitly approved local executor without changing transport ownership."""
        key = _normalize_provider_executor_key(provider_key)
        if not callable(executor):
            raise AgentTransportError("Provider executor must be callable.")
        with self._provider_executor_condition:
            if key in self.provider_connector_executors:
                raise AgentTransportError("Provider executor is already registered.")
            if self._active_provider_executor_calls.get(key, 0):
                raise AgentTransportError("Provider executor is still draining.")
            self.provider_connector_executors[key] = executor

    def unregister_provider_executor(
        self,
        provider_key: str,
        executor: Callable[[dict[str, Any], AgentStateStore], dict[str, Any]],
        *,
        drain_timeout_seconds: float = 30.0,
    ) -> bool:
        """Detach the exact handler and wait for its claimed work to finish.

        A timeout leaves the handler detached but preserves the active-call
        counter, allowing the caller to retry draining before closing its host.
        """
        if (
            isinstance(drain_timeout_seconds, bool)
            or not isinstance(drain_timeout_seconds, (int, float))
            or not 0.1 <= float(drain_timeout_seconds) <= 180.0
        ):
            raise AgentTransportError("Provider executor drain timeout is invalid.")
        key = _normalize_provider_executor_key(provider_key)
        deadline = time.monotonic() + float(drain_timeout_seconds)
        with self._provider_executor_condition:
            current = self.provider_connector_executors.get(key)
            if current is not None and current is not executor:
                return False
            if current is executor:
                del self.provider_connector_executors[key]
            while self._active_provider_executor_calls.get(key, 0):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AgentTransportError("Provider executor did not drain before shutdown.")
                self._provider_executor_condition.wait(timeout=min(remaining, 0.25))
            return True

    async def run_forever(self, stop_event: threading.Event) -> None:
        attempt = 0
        while not stop_event.is_set():
            try:
                await self._run_connection(stop_event)
                attempt = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                close_code = self._close_code(exc)
                if isinstance(exc, AgentAuthorizationError) or close_code in {4401, 4403}:
                    revoked = close_code == 4403 or bool(getattr(exc, "revoked", False))
                    self.state_store.update(
                        cloud_connection_state="revoked" if revoked else "reauth_required",
                        cloud_last_error_code=f"WS_CLOSE_{close_code}" if close_code else type(exc).__name__.upper(),
                    )
                    self.logger.error("Agent cloud session is no longer authorized; close_code=%s", close_code)
                    return

                attempt += 1
                delay = min(60.0, 2.0 ** min(attempt - 1, 6))
                delay *= 0.75 + (self.random_source() * 0.5)
                self.state_store.update(
                    cloud_connection_state="reconnecting",
                    cloud_last_error_code=f"TRANSPORT_{type(exc).__name__.upper()}"[:96],
                )
                self.logger.warning(
                    "Agent cloud connection unavailable; error_type=%s retry_seconds=%.1f",
                    type(exc).__name__,
                    delay,
                )
                await asyncio.to_thread(stop_event.wait, delay)

    async def _run_connection(self, stop_event: threading.Event) -> None:
        headers = {"Authorization": f"Bearer {self.identity.access_token}"}
        challenge_url = (
            f"{self.identity.api_base_url}/api/ttl-windows-agent/v1/"
            f"agents/{self.identity.agent_id}/challenge"
        )
        async with self.http_client_factory(
            verify=True,
            timeout=httpx.Timeout(15.0, connect=8.0),
            follow_redirects=False,
        ) as client:
            response = await client.get(challenge_url, headers=headers)
            if response.status_code == 410:
                raise AgentAuthorizationError("Agent identity has been revoked.", revoked=True)
            if response.status_code in {401, 403, 404}:
                raise AgentAuthorizationError("Agent identity is unknown or no longer authorized.")
            response.raise_for_status()
            challenge = response.json()

        if challenge.get("agent_status") == "revoked":
            raise AgentAuthorizationError("Agent identity has been revoked.", revoked=True)
        self.state_store.ensure_transport_sequence(int(challenge.get("last_sequence") or 0))
        challenge_id = str(challenge["challenge_id"])
        nonce = str(challenge["nonce"])
        signature = self.identity.sign(
            build_signed_challenge_message(self.identity.agent_id, challenge_id, nonce)
        )
        websocket_headers = {
            "Authorization": f"Bearer {self.identity.access_token}",
            "X-TTL-Agent-Challenge": challenge_id,
            "X-TTL-Agent-Nonce": nonce,
            "X-TTL-Agent-Signature": base64.urlsafe_b64encode(signature).decode("ascii").rstrip("="),
        }

        async with self.connector(
            _websocket_url(self.identity.api_base_url, self.identity.agent_id),
            additional_headers=websocket_headers,
            open_timeout=10,
            close_timeout=5,
            ping_interval=20,
            ping_timeout=20,
            max_size=32_768,
            compression=None,
        ) as websocket:
            greeting = json.loads(await asyncio.wait_for(websocket.recv(), timeout=10))
            if greeting.get("type") != "session.ready" or greeting.get("schema_version") != 1:
                raise AgentTransportError("Agent stream greeting is not supported.")

            self.state_store.update(
                cloud_connection_state="connected",
                cloud_connected_at=datetime.now(timezone.utc).isoformat(),
                cloud_last_error_code=None,
            )

            while not stop_event.is_set():
                state = self.state_store.read() or {}
                sequence = self.state_store.next_transport_sequence()
                message = {
                    "schema_version": 1,
                    "type": "heartbeat",
                    "message_id": str(uuid.uuid4()),
                    "sequence": sequence,
                    "sent_at": datetime.now(timezone.utc).isoformat(),
                    "payload": _health_payload(state),
                }
                await websocket.send(json.dumps(message, separators=(",", ":")))
                raw_ack = await asyncio.wait_for(
                    websocket.recv(),
                    timeout=self.heartbeat_interval_seconds + 10,
                )
                ack = json.loads(raw_ack)
                if ack.get("schema_version") != 1:
                    raise AgentTransportError("Unsupported TTL Agent stream protocol version.")
                if ack.get("type") == "session.revoked":
                    self.state_store.update(
                        cloud_connection_state="revoked",
                        cloud_last_error_code="DEVICE_REVOKED",
                    )
                    return
                if ack.get("type") != "heartbeat.ack" or ack.get("sequence") != sequence:
                    raise AgentTransportError("Heartbeat acknowledgement did not match the request.")

                current = self.state_store.read() or {}
                inventory = current.get("last_inventory_projection")
                if isinstance(inventory, dict):
                    canonical_inventory = json.dumps(inventory, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                    inventory_sha256 = hashlib.sha256(canonical_inventory.encode("utf-8")).hexdigest()
                    if inventory_sha256 != current.get("last_inventory_sha256"):
                        inventory_sequence = self.state_store.next_transport_sequence()
                        inventory_message = {
                            "schema_version": 1,
                            "type": "inventory.snapshot",
                            "message_id": str(uuid.uuid4()),
                            "sequence": inventory_sequence,
                            "sent_at": datetime.now(timezone.utc).isoformat(),
                            "payload": inventory,
                        }
                        await websocket.send(json.dumps(inventory_message, separators=(",", ":"), ensure_ascii=False))
                        raw_inventory_ack = await asyncio.wait_for(
                            websocket.recv(), timeout=self.heartbeat_interval_seconds + 10
                        )
                        inventory_ack = json.loads(raw_inventory_ack)
                        if (
                            inventory_ack.get("schema_version") != 1
                            or inventory_ack.get("type") != "inventory.ack"
                            or inventory_ack.get("sequence") != inventory_sequence
                        ):
                            raise AgentTransportError("Inventory acknowledgement did not match the request.")
                        self.state_store.update(last_inventory_sha256=inventory_sha256)

                # Discover only owner-scoped, connector-capable provider
                # enrollments. Pairing uses a separate per-enrollment Ed25519
                # key and DPAPI-protected bearer; the Agent identity and its
                # existing MT5 command channel remain unchanged.
                if not stop_event.is_set():
                    await self._poll_provider_enrollments_once()

                # Commands are fetched over authenticated HTTPS. The WebSocket
                # remains the heartbeat/inventory channel; provider operations
                # are bounded request/response work items, never unsolicited
                # server-side terminal control frames.
                if not stop_event.is_set():
                    await self._poll_agent_command_once()

                await asyncio.to_thread(stop_event.wait, self.heartbeat_interval_seconds)

            await websocket.close(code=1000, reason="Agent stopping")
        self.state_store.update(
            cloud_connection_state="disconnected",
            cloud_disconnected_at=datetime.now(timezone.utc).isoformat(),
        )

    async def _poll_provider_enrollments_once(self) -> bool:
        """Discover and pair eligible owner-scoped connector enrollments."""
        now = asyncio.get_running_loop().time()
        if now < self._next_provider_enrollment_poll_at:
            return False
        self._next_provider_enrollment_poll_at = now + self.provider_enrollment_poll_interval_seconds

        url = (
            f"{self.identity.api_base_url}/api/ttl-windows-agent/v1/"
            f"agents/{self.identity.agent_id}/provider-enrollments"
        )
        headers = {"Authorization": f"Bearer {self.identity.access_token}"}
        try:
            async with self.http_client_factory(
                verify=True,
                timeout=httpx.Timeout(15.0, connect=8.0),
                follow_redirects=False,
            ) as client:
                response = await client.get(url, headers=headers)
                # Enrollment remains disabled until the deployment gate is
                # deliberately enabled. This is not an Agent authorization error.
                if response.status_code in {404, 503}:
                    return False
                if response.status_code in {401, 403, 410}:
                    raise AgentAuthorizationError(
                        "Agent provider enrollment discovery is no longer authorized.",
                        revoked=response.status_code == 410,
                    )
                response.raise_for_status()
                body = response.json()
        except AgentAuthorizationError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            self.logger.warning(
                "Agent provider enrollment discovery unavailable; error_type=%s",
                type(exc).__name__,
            )
            return False

        enrollments = body.get("enrollments") if isinstance(body, dict) else None
        if (
            not isinstance(body, dict)
            or body.get("schema_version") != 1
            or not isinstance(enrollments, list)
        ):
            self.logger.warning("Agent provider enrollment response rejected; reason=invalid_shape")
            return False

        if self.provider_connector_pairing_client is None:
            from .provider_connector_identity import (
                ProviderConnectorCommandClient,
                ProviderConnectorIdentityStore,
                ProviderConnectorPairingClient,
            )

            store = ProviderConnectorIdentityStore(self.state_store.state_file.parent)
            self.provider_connector_pairing_client = ProviderConnectorPairingClient(
                identity_store=store,
                timeout_seconds=15.0,
                client_factory=self.http_client_factory,
            )
            self.provider_connector_command_client = ProviderConnectorCommandClient(
                identity_store=store,
                timeout_seconds=15.0,
                client_factory=self.http_client_factory,
            )

        paired_count = 0
        for enrollment in enrollments[:50]:
            if not isinstance(enrollment, dict):
                continue
            enrollment_id = enrollment.get("enrollment_id")
            provider_key = enrollment.get("provider_key")
            if not isinstance(enrollment_id, str) or not isinstance(provider_key, str):
                continue
            if enrollment.get("status") in {"cancelled", "expired", "failed"}:
                continue
            try:
                paired_identity = await self.provider_connector_pairing_client.pair_enrollment(
                    device_identity=self.identity,
                    workspace_id=int(body.get("workspace_id") or self._agent_workspace_id(enrollment)),
                    enrollment_id=enrollment_id,
                    provider_key=provider_key,
                    software_name="TTL Windows Agent",
                    software_version=__version__,
                    device_label="Customer Windows computer",
                )
                if self.provider_connector_command_client is not None:
                    try:
                        heartbeat = await self.provider_connector_command_client.heartbeat(
                            enrollment_id=enrollment_id,
                        )
                    except Exception as heartbeat_error:
                        from .provider_connector_identity import ProviderConnectorIdentityError

                        recoverable_codes = {
                            "connector_credential_expired",
                        }
                        if not (
                            isinstance(heartbeat_error, ProviderConnectorIdentityError)
                            and heartbeat_error.http_status == 401
                            and heartbeat_error.error_code in recoverable_codes
                        ):
                            raise

                        # Reuse the same Ed25519 identity. The server refuses
                        # this repair if the connector was explicitly revoked.
                        paired_identity = await self.provider_connector_pairing_client.pair_enrollment(
                            device_identity=self.identity,
                            workspace_id=int(body.get("workspace_id") or self._agent_workspace_id(enrollment)),
                            enrollment_id=enrollment_id,
                            provider_key=provider_key,
                            force_repair=True,
                            software_name="TTL Windows Agent",
                            software_version=__version__,
                            device_label="Customer Windows computer",
                        )
                        heartbeat = await self.provider_connector_command_client.heartbeat(
                            enrollment_id=enrollment_id,
                        )

                    if str(heartbeat.get("connector_id") or "") != str(paired_identity.connector_id):
                        raise AgentTransportError("Provider connector heartbeat identity did not match the paired enrollment.")

                    # Provider commands are claimed only for providers with
                    # an explicitly registered bounded executor. Pairing and
                    # heartbeat alone never authorize local provider operations.
                await self._process_provider_connector_commands(
                    enrollment_id=enrollment_id,
                    provider_key=provider_key,
                )
                paired_count += 1
                self.logger.info(
                    "Provider connector paired and heartbeat verified; provider_key=%s",
                    provider_key[:48],
                )
            except Exception as exc:
                # Never log pairing challenges, bearer credentials, public
                # identity material, customer labels, or raw exception text.
                self.logger.warning(
                    "Provider connector pairing unavailable; provider_key=%s error_type=%s",
                    provider_key[:48],
                    type(exc).__name__,
                )
        return paired_count > 0

    async def _process_provider_connector_commands(
        self,
        *,
        enrollment_id: str,
        provider_key: str,
        limit: int = 5,
    ) -> int:
        """Execute explicitly registered work while tracking its full lifecycle."""
        try:
            provider_executor_key = _normalize_provider_executor_key(provider_key)
        except AgentTransportError:
            return 0

        with self._provider_executor_condition:
            executor = self.provider_connector_executors.get(provider_executor_key)
            if executor is None or self.provider_connector_command_client is None:
                return 0
            # Increment before claim_commands: unregistration must wait for a
            # claimed batch and its acknowledgements, not just the worker call.
            self._active_provider_executor_calls[provider_executor_key] = (
                self._active_provider_executor_calls.get(provider_executor_key, 0) + 1
            )

        try:
            batch = await self.provider_connector_command_client.claim_commands(
                enrollment_id=enrollment_id,
                limit=max(1, min(int(limit), 5)),
            )
            commands = batch.get("commands", [])
            if not isinstance(commands, list):
                raise AgentTransportError("Provider connector command batch is invalid.")

            completed = 0
            for command in commands:
                if not isinstance(command, dict):
                    continue
                command_id = command.get("command_id")
                command_type = str(command.get("command_type") or "")
                if not isinstance(command_id, str) or not command_id:
                    continue
                try:
                    result = await asyncio.to_thread(executor, command, self.state_store)
                    if not isinstance(result, dict):
                        raise AgentTransportError("Provider adapter returned an invalid command result.")
                    failed = result.get("success") is not True
                except Exception as exc:
                    code = str(getattr(exc, "code", None) or "provider_connector_execution_failed")[:96]
                    result = {"success": False, "verified": False, "error_code": code}
                    failed = True

                try:
                    await self.provider_connector_command_client.complete_command(
                        enrollment_id=enrollment_id,
                        command_id=command_id,
                        response=result,
                        failed=failed,
                    )
                    completed += 1
                    self.logger.info(
                        "Provider connector command acknowledged; provider_key=%s command_type=%s success=%s",
                        provider_executor_key[:48],
                        command_type[:48],
                        not failed,
                    )
                except Exception as exc:
                    self.logger.warning(
                        "Provider connector command acknowledgement unavailable; provider_key=%s command_type=%s error_type=%s",
                        provider_executor_key[:48],
                        command_type[:48],
                        type(exc).__name__,
                    )
            return completed
        finally:
            with self._provider_executor_condition:
                remaining = self._active_provider_executor_calls.get(provider_executor_key, 0) - 1
                if remaining > 0:
                    self._active_provider_executor_calls[provider_executor_key] = remaining
                else:
                    self._active_provider_executor_calls.pop(provider_executor_key, None)
                self._provider_executor_condition.notify_all()

    @staticmethod
    def _agent_workspace_id(enrollment: dict[str, Any]) -> int:
        workspace_id = enrollment.get("workspace_id")
        if isinstance(workspace_id, bool):
            raise AgentTransportError("Provider enrollment workspace identity is invalid.")
        try:
            value = int(workspace_id)
        except (TypeError, ValueError) as exc:
            raise AgentTransportError("Provider enrollment workspace identity is invalid.") from exc
        if value <= 0:
            raise AgentTransportError("Provider enrollment workspace identity is invalid.")
        return value

    async def _poll_agent_command_once(self) -> bool:
        """Claim and execute at most one bounded Agent command per heartbeat."""
        command_url = (
            f"{self.identity.api_base_url}/api/ttl-windows-agent/v1/"
            f"agents/{self.identity.agent_id}/commands/next"
        )
        headers = {"Authorization": f"Bearer {self.identity.access_token}"}
        try:
            async with self.http_client_factory(
                verify=True,
                timeout=httpx.Timeout(20.0, connect=8.0),
                follow_redirects=False,
            ) as client:
                response = await client.get(command_url, headers=headers)
                if response.status_code in {401, 403, 404}:
                    raise AgentAuthorizationError("Agent command authorization is no longer valid.")
                response.raise_for_status()
                body = response.json()
        except AgentAuthorizationError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            # A transient command-poll failure must not interrupt the active
            # heartbeat/inventory session. The server will leave pending work
            # queued for the next poll.
            self.logger.warning("Agent command poll unavailable; error_type=%s", type(exc).__name__)
            return False

        command = body.get("command") if isinstance(body, dict) else None
        if command is None:
            return False
        if not isinstance(command, dict):
            self.logger.warning("Agent command response rejected; reason=invalid_shape")
            return False

        command_id = command.get("command_id")
        command_type = str(command.get("command_type") or "")
        command_payload = command.get("payload")
        if not isinstance(command_id, str) or not isinstance(command_payload, dict):
            self.logger.warning("Agent command rejected; reason=missing_fields")
            return False

        result = await asyncio.to_thread(
            self._execute_agent_command,
            command,
            self.state_store,
        )
        result_url = (
            f"{self.identity.api_base_url}/api/ttl-windows-agent/v1/"
            f"agents/{self.identity.agent_id}/commands/{command_id}/result"
        )
        result_headers = {
            **headers,
            "Content-Type": "application/json",
        }
        # Result submission is idempotent server-side. Retry a few times while
        # retaining the exact result in memory; never log evidence or account data.
        for attempt in range(3):
            try:
                async with self.http_client_factory(
                    verify=True,
                    timeout=httpx.Timeout(90.0, connect=8.0),
                    follow_redirects=False,
                ) as client:
                    response = await client.post(
                        result_url,
                        headers=result_headers,
                        json={"result": result},
                    )
                    if response.status_code in {401, 403, 404}:
                        raise AgentAuthorizationError("Agent command result authorization failed.")
                    response.raise_for_status()
                    receipt = response.json()
                    if not isinstance(receipt, dict) or receipt.get("accepted") is not True:
                        raise AgentTransportError("TTL did not acknowledge the Agent command result.")
                    self.logger.info(
                        "Agent command completed; command_type=%s success=%s",
                        command_type,
                        bool(result.get("success")),
                    )
                    return True
            except AgentAuthorizationError:
                raise
            except (httpx.HTTPError, ValueError, AgentTransportError) as exc:
                if attempt == 2:
                    self.logger.error(
                        "Agent command result could not be acknowledged; command_type=%s error_type=%s",
                        command_type,
                        type(exc).__name__,
                    )
                    return False
                await asyncio.sleep(0.5 * (2 ** attempt))
        return False

    @staticmethod
    def _execute_agent_command(command: dict[str, Any], state_store: AgentStateStore) -> dict[str, Any]:
        """Run only the explicitly allowlisted MT5 read-only command surface."""
        command_type = str(command.get("command_type") or "")
        payload = command.get("payload") if isinstance(command.get("payload"), dict) else {}
        operation = "verify" if command_type == "mt5.verify" else "acquire"
        account_ref = payload.get("account_ref") if isinstance(payload.get("account_ref"), str) else None
        try:
            from .mt5_acquisition import MT5AcquisitionError, execute_mt5_agent_command

            if command_type not in {"mt5.verify", "mt5.acquire"}:
                raise MT5AcquisitionError("agent_command_unsupported", "Unsupported Agent command type.")
            return execute_mt5_agent_command(command, state_store)
        except Exception as exc:
            error_code = getattr(exc, "code", None) or "mt5_agent_execution_failed"
            return {
                "success": False,
                "operation": operation,
                "verified": False,
                "account_ref": account_ref,
                "error_code": str(error_code)[:96],
            }

    @staticmethod
    def _close_code(exc: Exception) -> int | None:
        code = getattr(exc, "code", None)
        if code is not None:
            return int(code)
        received = getattr(exc, "rcvd", None)
        return int(received.code) if received is not None and getattr(received, "code", None) is not None else None
