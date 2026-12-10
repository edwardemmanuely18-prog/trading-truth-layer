from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Iterable

from .models import AcquisitionImplementationStatus, AcquisitionMethod, AcquisitionSupport, ReportDefinition, ReportingCapability


class ProviderReportingAdapter(ABC):
    provider_id: str = ""
    provider_name: str = ""
    provider_aliases: tuple[str, ...] = ()
    platform_kind: str = "PROVIDER"
    capability: ReportingCapability
    reports: tuple[ReportDefinition, ...] = ()

    def get_capability(self) -> ReportingCapability:
        return self.capability

    def get_report(self, report_id: str) -> ReportDefinition:
        for report in self.reports:
            if report.report_id == report_id:
                return report
        raise KeyError(report_id)

    def report_ids(self) -> Iterable[str]:
        return (r.report_id for r in self.reports)

    def acquisition_support(self, report: ReportDefinition, method: AcquisitionMethod) -> AcquisitionSupport | None:
        support = report.support_for(method)
        if support is not None:
            return support
        if method in report.acquisition_methods:
            return AcquisitionSupport(
                method=method,
                status=AcquisitionImplementationStatus.NOT_IMPLEMENTED,
                source_kind="UNSPECIFIED",
                source_authority=report.source_authority,
                provider_generated_artifact=False,
                description="Method is declared but has no implementation metadata.",
            )
        return None

    def prepare_parsed_report(self, parsed, *, artifact=None, definition=None):
        """Provider-specific semantic preparation hook for shared parsed reports."""
        return parsed

    def acquire_direct(self, *, request, connection: Any, report: ReportDefinition):
        raise NotImplementedError(
            f"{self.provider_name} does not implement direct report acquisition for {report.report_id}."
        )

    def validate_connection(self, connection: Any) -> list[str]:
        if connection is None:
            return ["Provider connection is missing"]
        provider = str(getattr(connection, "provider", "")).strip().lower()
        aliases = {self.provider_id.lower(), self.provider_name.lower(), *(a.lower() for a in self.provider_aliases)}
        if provider not in aliases:
            return [f"Connection provider '{getattr(connection, 'provider', '')}' does not match reporting adapter '{self.provider_name}'."]
        if getattr(connection, "workspace_id", None) is None:
            return ["Provider connection workspace is missing"]
        return []

    def report_evidence_classes(self, report: ReportDefinition):
        return report.evidence_classes or ((),)

    def has_report(self, report_id: str) -> bool:
        return any(report.report_id == report_id for report in self.reports)

    def acquire(self, request, connector, connection=None):
        return connector.acquire_report(
            request=request,
            adapter=self,
            connection=connection,
            report=self.get_report(request.report_id),
        )

    def describe(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "provider_name": self.provider_name,
            "provider_aliases": tuple(self.provider_aliases),
            "platform_kind": self.platform_kind,
            "capability": self.capability,
            "reports": self.reports,
        }
