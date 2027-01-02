"""Composite, secret-free readiness contracts for the shared LPC host."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from ttl_local_provider_connector.runtime.control_plane import AgentControlPlaneSnapshot
from ttl_local_provider_connector.runtime.package_trust import PackageTrustReadiness
from ttl_local_provider_connector.runtime.worker_host import WorkerHostHealth, WorkerHostReadiness


@dataclass(frozen=True, slots=True)
class LocalProviderConnectorReadiness:
    """One safe snapshot spanning lifecycle, Agent control plane and worker security.

    `ready` means the configured host scope is ready. For a control-plane-only
    host with no provider workers registered, it can be true while
    `provider_execution_ready` remains false. Once workers are configured,
    their package-trust and complete OS-sandbox prerequisites must also pass.
    This is distinct from provider authorization, vendor connectivity, account
    consent, evidence ingestion, or TTL verification.
    """

    checked_at: str
    lifecycle_state: str
    status: str
    ready: bool
    control_plane_ready: bool
    provider_execution_ready: bool
    agent_transport_attached: bool
    agent_control_plane_binding_verified: bool
    agent_executor_binding_state: str
    registered_agent_executors: int
    agent: AgentControlPlaneSnapshot | None
    worker: WorkerHostHealth
    worker_readiness: WorkerHostReadiness
    package_trust: PackageTrustReadiness | None
    ibkr_gateway_state: str
    issues: Tuple[str, ...]
    warnings: Tuple[str, ...]


__all__ = ["LocalProviderConnectorReadiness"]
