"""Provider discovery plugin contract and orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from . import __version__
from .catalogue import DESKTOP_PROVIDER_SPECS, ProviderSpec
from .provider_plugins import build_desktop_provider_plugins
from .models import (
    AgentDiscoveryReport,
    DiscoveryStatus,
    HostInventory,
    ProviderDiscoveryResult,
    ProviderFamily,
    utc_now,
)


class ProviderDiscoveryPlugin(Protocol):
    """Contract implemented by one provider-specific discovery plugin."""

    spec: ProviderSpec

    def discover(self, inventory: HostInventory) -> ProviderDiscoveryResult:
        ...


@dataclass(frozen=True, slots=True)
class ManifestDiscoveryPlugin:
    """Manifest installation detection plus its provider-native read-only plugin."""

    spec: ProviderSpec

    def discover(self, inventory: HostInventory) -> ProviderDiscoveryResult:
        if self.spec.family is not ProviderFamily.DESKTOP:
            raise ValueError("The initial Windows Agent catalogue accepts Desktop plugins only.")

        installations = tuple(
            application
            for application in inventory.installed_applications
            if self.spec.matches_application(application.display_name, application.publisher)
        )
        running = tuple(
            process
            for process in inventory.running_processes
            if self.spec.matches_process(process.name, process.executable_path)
        )

        if running:
            status = DiscoveryStatus.RUNNING
        elif installations:
            status = DiscoveryStatus.INSTALLED
        else:
            status = DiscoveryStatus.NOT_DETECTED

        native_plugin = build_desktop_provider_plugins()[self.spec.key]
        probe = native_plugin.probe(
            installed=bool(installations),
            running=running,
        )

        return ProviderDiscoveryResult(
            provider_key=self.spec.key,
            display_name=self.spec.display_name,
            family=self.spec.family,
            integration_kind=self.spec.integration_kind,
            status=status,
            installed_applications=installations,
            running_instances=running,
            notes=self.spec.notes,
            readiness=probe.to_readiness(),
            provider_accounts=probe.accounts,
        )


class DiscoveryRegistry:
    """Local plugin registry; deliberately separate from TTL engine registries."""

    def __init__(self, plugins: tuple[ProviderDiscoveryPlugin, ...] | None = None) -> None:
        self._plugins: dict[str, ProviderDiscoveryPlugin] = {}
        for plugin in plugins or tuple(
            ManifestDiscoveryPlugin(spec) for spec in DESKTOP_PROVIDER_SPECS
        ):
            self.register(plugin)

    def register(self, plugin: ProviderDiscoveryPlugin) -> None:
        key = plugin.spec.key
        if plugin.spec.family is not ProviderFamily.DESKTOP:
            raise ValueError("Gateway providers must not be registered in the Desktop discovery catalogue.")
        if key in self._plugins:
            raise ValueError(f"Discovery plugin already registered: {key}")
        self._plugins[key] = plugin

    def get(self, provider_key: str) -> ProviderDiscoveryPlugin:
        return self._plugins[provider_key]

    def plugins(self) -> tuple[ProviderDiscoveryPlugin, ...]:
        return tuple(self._plugins[key] for key in sorted(self._plugins))


class DiscoveryService:
    def __init__(self, registry: DiscoveryRegistry | None = None) -> None:
        self.registry = registry or DiscoveryRegistry()

    def scan(self, inventory: HostInventory) -> AgentDiscoveryReport:
        results = tuple(plugin.discover(inventory) for plugin in self.registry.plugins())
        return AgentDiscoveryReport(
            agent_version=__version__,
            platform_name=inventory.platform_name,
            architecture=inventory.architecture,
            platform_supported=inventory.platform_supported,
            discovered_at=utc_now(),
            providers=results,
        )


def discover_local_providers(inventory: HostInventory) -> AgentDiscoveryReport:
    return DiscoveryService().scan(inventory)
