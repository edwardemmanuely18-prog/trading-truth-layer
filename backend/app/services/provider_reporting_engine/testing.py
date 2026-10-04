from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .registry import ReportingProviderRegistry
from .connection_resolver import ProviderConnectionResolver


@dataclass(frozen=True, slots=True)
class ReportingAdapterSmokeResult:
    provider_id: str
    provider_name: str
    report_count: int
    report_ids: tuple[str, ...]
    supported_methods: tuple[str, ...]
    connection_compatible: bool | None
    errors: tuple[str, ...] = ()


class ProviderReportingSmokeTester:
    """
    Deterministic pre-network adapter test.

    Verifies:
      - registry registration
      - report catalog coherence
      - acquisition-method declarations
      - connection compatibility when a real ProviderConnection is supplied
    """

    def __init__(
        self,
        registry: ReportingProviderRegistry,
        connection_resolver: ProviderConnectionResolver | None = None,
    ) -> None:
        self.registry = registry
        self.connections = (
            connection_resolver
            or ProviderConnectionResolver()
        )

    def test(
        self,
        provider_id: str,
        connection_id: str | None = None,
    ) -> ReportingAdapterSmokeResult:
        errors: list[str] = []
        adapter = self.registry.get(
            provider_id
        )

        for report in adapter.reports:
            if not report.report_id:
                errors.append(
                    "report with empty report_id"
                )
            if not report.formats:
                errors.append(
                    f"{report.report_id}: no formats"
                )
            if not report.acquisition_methods:
                errors.append(
                    f"{report.report_id}: no acquisition methods"
                )
            if not report.evidence_types:
                errors.append(
                    f"{report.report_id}: no evidence types"
                )
            if any(
                item.value == "TTL_RECONCILED"
                for item in report.evidence_classes
            ):
                errors.append(
                    f"{report.report_id}: provider adapter cannot emit TTL_RECONCILED"
                )

        compatible = None
        if connection_id:
            try:
                connection = self.connections.resolve(
                    connection_id
                )
                connection_errors = adapter.validate_connection(
                    connection
                )
                if connection_errors:
                    compatible = False
                    errors.extend(
                        connection_errors
                    )
                else:
                    compatible = True
            except Exception as exc:
                compatible = False
                errors.append(
                    str(exc)
                )

        methods = sorted({
            method.value
            for report in adapter.reports
            for method in report.acquisition_methods
        })

        return ReportingAdapterSmokeResult(
            provider_id=adapter.provider_id,
            provider_name=adapter.provider_name,
            report_count=len(adapter.reports),
            report_ids=tuple(
                report.report_id
                for report in adapter.reports
            ),
            supported_methods=tuple(methods),
            connection_compatible=compatible,
            errors=tuple(errors),
        )

    def all(
        self,
    ) -> list[ReportingAdapterSmokeResult]:
        return [
            self.test(
                adapter.provider_id
            )
            for adapter in self.registry.descriptors()
        ]
