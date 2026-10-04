from __future__ import annotations

from typing import Any


class ProviderReportingAcquisitionBridgeAdapter:
    """Adapter exposing Provider Reporting through the shared acquisition bridge.

    The Reporting Engine remains authoritative for provider-report acquisition.
    This facade exists only so AcquisitionBridge can address all four current
    V2 acquisition engines through one routing contract.
    """

    name = "provider_reporting_engine"
    version = "1.6.0"

    def __init__(self, reporting_service=None) -> None:
        self._service = reporting_service

    @property
    def providers(self):
        if self._service is None:
            from app.services.provider_reporting_engine.connection_service import (
                ProviderReportingConnectionService,
            )
            self._service = ProviderReportingConnectionService()
        try:
            return self._service.reporting_registry.providers()
        except Exception:
            return []

    def initialize(self) -> None:
        return None

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def restart(self) -> None:
        return None

    def health(self) -> dict[str, Any]:
        try:
            providers = list(self.providers)
            return {
                "healthy": True,
                "initialized": True,
                "running": True,
                "registered_providers": len(providers),
            }
        except Exception as exc:
            return {
                "healthy": False,
                "initialized": True,
                "running": False,
                "error": str(exc),
            }

    def statistics(self) -> dict[str, Any]:
        return {
            "providers": len(list(self.providers)),
        }

    def acquire(self, **kwargs):
        if self._service is None:
            from app.services.provider_reporting_engine.connection_service import (
                ProviderReportingConnectionService,
            )
            self._service = ProviderReportingConnectionService()
        return self._service.synchronize(**kwargs)


provider_reporting_acquisition_bridge_adapter = ProviderReportingAcquisitionBridgeAdapter()

__all__ = ["ProviderReportingAcquisitionBridgeAdapter", "provider_reporting_acquisition_bridge_adapter"]
