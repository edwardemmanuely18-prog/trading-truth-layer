from __future__ import annotations

from .models import AcquisitionImplementationStatus, AcquisitionMethod, ReportingCapability
from .registry import ReportingProviderRegistry


class ProviderCapabilityRegistry:
    def __init__(self, provider_registry: ReportingProviderRegistry) -> None:
        self.provider_registry = provider_registry

    def get(self, provider_id: str) -> ReportingCapability:
        return self.provider_registry.get(provider_id).get_capability()

    def supported_methods(self, provider_id: str):
        return self.get(provider_id).acquisition_methods

    def supports(self, provider_id: str, *, report_id: str, acquisition_method: AcquisitionMethod) -> bool:
        adapter = self.provider_registry.get(provider_id)
        if report_id not in tuple(adapter.report_ids()):
            return False
        support = adapter.acquisition_support(adapter.get_report(report_id), acquisition_method)
        return support is not None and support.status is not AcquisitionImplementationStatus.NOT_IMPLEMENTED
