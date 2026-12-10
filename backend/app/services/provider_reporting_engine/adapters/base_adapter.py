from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Protocol

from ..models import AcquisitionMethod, AcquisitionSupport, ReportArtifact, ReportRequest, ReportingCapability
from ..provider import ProviderReportingAdapter


class ReportConnector(Protocol):
    def acquire_report(self, request: ReportRequest, adapter: ProviderReportingAdapter) -> ReportArtifact: ...


class BaseProviderReportAdapter(ProviderReportingAdapter, ABC):
    """Common provider adapter contract."""

    provider_aliases: tuple[str, ...] = ()

    @abstractmethod
    def report_evidence_map(self, report_id: str) -> dict[str, tuple[str, ...]]: ...

    def describe(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "provider_name": self.provider_name,
            "provider_aliases": tuple(self.provider_aliases),
            "platform_kind": self.platform_kind,
            "capability": self.capability,
            "reports": self.reports,
        }
