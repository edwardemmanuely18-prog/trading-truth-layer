"""Normalized, privacy-aware models used by the local discovery runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ProviderFamily(StrEnum):
    DESKTOP = "desktop"
    GATEWAY = "gateway"


class IntegrationKind(StrEnum):
    NATIVE = "native"
    TTL_BRIDGE = "ttl_bridge"
    OAUTH = "oauth"
    SDK = "sdk"


class DiscoveryStatus(StrEnum):
    NOT_DETECTED = "not_detected"
    INSTALLED = "installed"
    RUNNING = "running"


@dataclass(frozen=True, slots=True)
class InstalledApplication:
    display_name: str
    publisher: str | None = None
    display_version: str | None = None
    install_location: str | None = None
    source: str = "windows_uninstall_registry"

    def to_dict(self, *, include_local_paths: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "display_name": self.display_name,
            "publisher": self.publisher,
            "display_version": self.display_version,
            "source": self.source,
        }
        if include_local_paths:
            result["install_location"] = self.install_location
        return result


@dataclass(frozen=True, slots=True)
class RunningProcess:
    process_id: int
    name: str
    executable_path: str | None = None

    def to_dict(self, *, include_local_paths: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {"name": self.name}
        if include_local_paths:
            result["process_id"] = self.process_id
            result["executable_path"] = self.executable_path
        return result


@dataclass(frozen=True, slots=True)
class HostInventory:
    platform_name: str
    architecture: str
    platform_supported: bool
    installed_applications: tuple[InstalledApplication, ...] = ()
    running_processes: tuple[RunningProcess, ...] = ()
    collected_at: datetime = field(default_factory=utc_now)


@dataclass(frozen=True, slots=True)
class ProviderDiscoveryResult:
    provider_key: str
    display_name: str
    family: ProviderFamily
    integration_kind: IntegrationKind
    status: DiscoveryStatus
    installed_applications: tuple[InstalledApplication, ...] = ()
    running_instances: tuple[RunningProcess, ...] = ()
    notes: tuple[str, ...] = ()
    readiness: dict[str, str] | None = None
    provider_accounts: tuple[Any, ...] = ()

    def to_dict(self, *, include_local_paths: bool = False) -> dict[str, Any]:
        return {
            "provider_key": self.provider_key,
            "display_name": self.display_name,
            "family": self.family.value,
            "integration_kind": self.integration_kind.value,
            "status": self.status.value,
            "installation_count": len(self.installed_applications),
            "running_instance_count": len(self.running_instances),
            "installed_applications": [
                item.to_dict(include_local_paths=include_local_paths)
                for item in self.installed_applications
            ],
            "running_instances": [
                item.to_dict(include_local_paths=include_local_paths)
                for item in self.running_instances
            ],
            "notes": list(self.notes),
            "readiness": dict(self.readiness) if self.readiness else None,
            "provider_accounts": [
                account.to_safe_dict() for account in self.provider_accounts
                if callable(getattr(account, "to_safe_dict", None))
            ],
        }


@dataclass(frozen=True, slots=True)
class AgentDiscoveryReport:
    agent_version: str
    platform_name: str
    architecture: str
    platform_supported: bool
    discovered_at: datetime
    providers: tuple[ProviderDiscoveryResult, ...]

    def to_dict(self, *, include_local_paths: bool = False) -> dict[str, Any]:
        return {
            "agent_version": self.agent_version,
            "platform": self.platform_name,
            "architecture": self.architecture,
            "platform_supported": self.platform_supported,
            "discovered_at": self.discovered_at.isoformat(),
            "provider_count": len(self.providers),
            "providers": [
                provider.to_dict(include_local_paths=include_local_paths)
                for provider in self.providers
            ],
        }
