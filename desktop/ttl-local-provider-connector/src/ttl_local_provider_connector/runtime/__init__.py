"""Runtime composition, worker supervision and opt-in platform bindings."""

from ttl_local_provider_connector.runtime.manifest_registry import (
    ManifestRegistryError,
    ProviderManifestRegistry,
    RegisteredManifest,
)
from ttl_local_provider_connector.runtime.control_plane import (
    AgentControlPlaneAdapter,
    AgentControlPlaneError,
    AgentControlPlanePort,
    AgentControlPlaneSnapshot,
    AgentIdentityProjection,
    AgentTransportControlPlaneAdapter,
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
from ttl_local_provider_connector.runtime.local_ipc import (
    IBKRLocalIPCService,
    LocalIPCClient,
    LocalIPCError,
    LocalIPCServer,
    create_local_ipc_client,
    default_ibkr_endpoint_file,
    load_local_ipc_secret,
    provision_local_ipc_secret,
    read_verified_endpoint,
)
from ttl_local_provider_connector.runtime.package_trust import (
    PackageTrustError,
    PackageTrustReadiness,
    PackageTrustStore,
    SignedPackageInstaller,
    TrustedSigningKey,
    verify_installed_package_for_launch,
    verify_signed_package,
)
from ttl_local_provider_connector.runtime.readiness import (
    LocalProviderConnectorReadiness,
)
from ttl_local_provider_connector.runtime.worker_host import (
    WorkerExecutionError,
    WorkerHostHealth,
    WorkerHostReadiness,
    WorkerLaunchSpec,
    WorkerProcessHost,
)

__all__ = [
    "ManifestRegistryError",
    "ProviderManifestRegistry",
    "RegisteredManifest",
    "AgentControlPlaneAdapter",
    "AgentControlPlaneError",
    "AgentControlPlanePort",
    "AgentControlPlaneSnapshot",
    "AgentIdentityProjection",
    "AgentTransportControlPlaneAdapter",
    "AgentProviderExecutorBinding",
    "LocalProviderConnectorReadiness",
    "PackageTrustReadiness",
    "WorkerHostReadiness",
    "AgentProviderConnectorExecutor",
    "IBKRBridgeRuntimeAdapter",
    "IBKRLocalIPCRuntimeAdapter",
    "LocalProviderConnectorHost",
    "IBKRLocalIPCService",
    "LocalIPCClient",
    "LocalIPCError",
    "LocalIPCServer",
    "create_local_ipc_client",
    "default_ibkr_endpoint_file",
    "load_local_ipc_secret",
    "provision_local_ipc_secret",
    "read_verified_endpoint",
    "RuntimeIntegrationError",
    "WorkerHostThreadRunner",
    "register_agent_provider_executor",
    "WorkerExecutionError",
    "WorkerHostHealth",
    "WorkerLaunchSpec",
    "WorkerProcessHost",
    "PackageTrustError",
    "PackageTrustStore",
    "SignedPackageInstaller",
    "TrustedSigningKey",
    "verify_installed_package_for_launch",
    "verify_signed_package",

]
