from __future__ import annotations

import os
from uuid import uuid4

from app.services.artifact_integrity_v2.integration_mode import ArtifactIntegrityMode

from .artifact_store import ArtifactStore, InMemoryArtifactStore
from .capability_registry import ProviderCapabilityRegistry
from .connection_resolver import ProviderConnectionResolver
from .connectors import (
    AuthenticatedAccountRuntimeConnector,
    AuthenticatedProviderReportConnector,
    DelegatingCredentialConnector,
    ManualUploadConnector,
    PortalExportConnector,
)
from .exceptions import (
    ProviderReportingArtifactIntegrityError,
    ReportingSynchronizationError,
    UnsupportedAcquisitionMethodError,
    UnsupportedReportError,
)
from .artifact_integrity_bridge import register_provider_report_artifact
from .models import (
    AcquisitionMethod,
    ReportRequest,
    ReportStatus,
    ReportingSession,
)
from .normalizer import ReportNormalizer
from .raw_evidence_adapter import ReportingRawEvidenceAdapter
from .registry import ReportingProviderRegistry, reporting_provider_registry
from .report_mapper import ReportMapper
from .report_parser import ReportParser
from .synchronizer import ReportingEvidenceSynchronizer
from .validators import ReportingValidator


class ProviderReportingEngine:
    """Provider Reporting acquisition and evidence pipeline.

    ProviderConnection
        -> Capability
        -> Report Definition
        -> Provider Report Acquisition
        -> Immutable Artifact
        -> Parse
        -> Map
        -> Normalize
        -> Validate
        -> UEA RawEvidence
        -> Existing UEA synchronization
        -> Evidence Registry downstream

    Provider Reporting owns provider-report acquisition. It must not silently
    substitute Desktop Trading Engine runtime synchronization for a provider
    report request.
    """

    def __init__(
        self,
        *,
        registry: ReportingProviderRegistry | None = None,
        connection_resolver: ProviderConnectionResolver | None = None,
        artifact_store: ArtifactStore | None = None,
        connector_fetchers: dict[AcquisitionMethod, object] | None = None,
        uea_synchronizer=None,
    ) -> None:
        self.registry = registry or reporting_provider_registry
        self.capabilities = ProviderCapabilityRegistry(self.registry)
        self.connections = connection_resolver or ProviderConnectionResolver()
        self.artifact_store = artifact_store or InMemoryArtifactStore()
        self.connector_fetchers = dict(connector_fetchers or {})
        self.parser = ReportParser()
        self.mapper = ReportMapper()
        self.normalizer = ReportNormalizer()
        self.validator = ReportingValidator()
        self.raw_adapter = ReportingRawEvidenceAdapter()
        self.synchronizer = ReportingEvidenceSynchronizer(
            uea_synchronizer=uea_synchronizer
        )

    @property
    def name(self) -> str:
        return "provider_reporting_engine"

    @property
    def version(self) -> str:
        return "1.6.0"

    @property
    def providers(self):
        return self.registry.providers()

    def reports(self, provider: str):
        return self.registry.get(provider).reports

    def capability(self, provider: str):
        return self.capabilities.get(provider)

    def request(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        provider_id: str,
        report_id: str,
        acquisition_method: AcquisitionMethod,
        account_id: str | None = None,
        period_start=None,
        period_end=None,
        parameters: dict | None = None,
    ) -> ReportRequest:
        return ReportRequest(
            workspace_id=workspace_id,
            connection_id=connection_id,
            provider_id=provider_id,
            report_id=report_id,
            acquisition_method=acquisition_method,
            account_id=account_id,
            period_start=period_start,
            period_end=period_end,
            parameters=dict(parameters or {}),
        )

    def acquire(
        self,
        request: ReportRequest,
        *,
        artifact_integrity_runtime=None,
        actor_user_id: int | None = None,
        artifact_integrity_classification: str | None = None,
        reporting_connection_id: str | None = None,
    ):
        raw_mode = os.environ.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED").strip().upper()
        try:
            integrity_mode = ArtifactIntegrityMode(raw_mode)
        except ValueError as exc:
            raise ProviderReportingArtifactIntegrityError(
                "TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE"
            ) from exc
        if integrity_mode is ArtifactIntegrityMode.DISABLED:
            artifact_integrity_runtime = None
        elif artifact_integrity_runtime is None:
            raise ProviderReportingArtifactIntegrityError(
                "ENFORCE mode requires a request-bound Provider Reporting Artifact Integrity runtime"
            )

        self.validator.validate_request(request)
        connection = self.connections.resolve(request.connection_id)
        if request.workspace_id != connection.workspace_id:
            raise ValueError(
                "Report request workspace does not match ProviderConnection workspace."
            )

        adapter = self.registry.get(connection.provider)
        if not self.registry.exists(request.provider_id):
            raise UnsupportedReportError(
                f"Reporting provider '{request.provider_id}' is not registered."
            )
        if adapter.provider_id != self.registry.get(request.provider_id).provider_id:
            raise ValueError(
                "Report request provider and ProviderConnection provider do not match."
            )

        connection_issues = adapter.validate_connection(connection)
        if connection_issues:
            raise ValueError("; ".join(connection_issues))

        try:
            report = adapter.get_report(request.report_id)
        except KeyError as exc:
            raise UnsupportedReportError(
                f"Provider '{adapter.provider_name}' does not declare report "
                f"'{request.report_id}'."
            ) from exc

        if request.acquisition_method not in report.acquisition_methods:
            raise UnsupportedAcquisitionMethodError(
                f"Report '{report.report_id}' does not support "
                f"{request.acquisition_method.value}."
            )

        support = adapter.acquisition_support(
            report,
            request.acquisition_method,
        )
        if support is None or support.status.value == "NOT_IMPLEMENTED":
            raise UnsupportedAcquisitionMethodError(
                f"Report '{report.report_id}' does not have an operational "
                f"implementation for {request.acquisition_method.value}."
            )

        session = ReportingSession(
            session_id=str(uuid4()),
            request=request,
        )
        try:
            session.advance(ReportStatus.CONNECTION_RESOLVED)
            session.advance(ReportStatus.CAPABILITY_RESOLVED)
            connector = self._connector(request.acquisition_method)
            session.advance(ReportStatus.ACQUIRING)

            artifact = adapter.acquire(
                request=request,
                connector=connector,
                connection=connection,
            )
            self.validator.validate_artifact(artifact)
            provider_reporting_lineage = None
            if artifact_integrity_runtime is None:
                # Legacy/disabled mode remains unchanged. ENFORCE-mode requests
                # must supply the request-bound AIV2 runtime from the route.
                self.artifact_store.put(artifact)
            else:
                provider_reporting_lineage = register_provider_report_artifact(
                    artifact_integrity_runtime,
                    report_request=request,
                    artifact=artifact,
                    reporting_connection_id=str(reporting_connection_id or ""),
                    actor_user_id=actor_user_id,
                    classification=str(artifact_integrity_classification or ""),
                )
            session.artifact_id = artifact.artifact_id
            session.advance(ReportStatus.ARTIFACT_PRESERVED)

            parsed = self.parser.parse(artifact)
            parsed = adapter.prepare_parsed_report(
                parsed,
                artifact=artifact,
                definition=report,
            )
            session.advance(ReportStatus.PARSED)

            package = self.mapper.map(
                request=request,
                artifact=artifact,
                parsed=parsed,
                definition=report,
                adapter=adapter,
            )
            if isinstance(getattr(package, "metadata", None), dict):
                provider_source_context_id = (request.parameters or {}).get("provider_source_context_id")
                if provider_source_context_id:
                    package.metadata["provider_source_context_id"] = str(provider_source_context_id)
                if reporting_connection_id:
                    package.metadata["reporting_connection_id"] = str(reporting_connection_id)
                package.metadata["provider_connection_id"] = str(request.connection_id)
                if provider_reporting_lineage is not None:
                    package.metadata["provider_reporting_artifact_lineage"] = provider_reporting_lineage
            session.package_id = package.package_id
            session.advance(ReportStatus.MAPPED)

            self.normalizer.normalize_package(package)
            session.advance(ReportStatus.NORMALIZED)
            self.validator.validate_package(package)
            session.advance(ReportStatus.VALIDATED)

            raw_evidence = self.raw_adapter.build(package)
            sync_result = self.synchronizer.synchronize(raw_evidence)
            sync_errors = (
                sync_result.get("errors")
                if isinstance(sync_result, dict)
                else getattr(sync_result, "errors", None)
            )
            has_sync_errors = (
                bool(sync_result.get("has_errors"))
                if isinstance(sync_result, dict)
                else bool(getattr(sync_result, "has_errors", False))
            )
            sync_succeeded = getattr(sync_result, "succeeded", None)
            if isinstance(sync_result, dict):
                sync_succeeded = sync_result.get("succeeded", sync_result.get("status") in {"SUCCESS", "SUCCEEDED"})
            if sync_result is None or has_sync_errors or sync_errors or sync_succeeded is False:
                raise ReportingSynchronizationError(
                    "One or more provider-report evidence records failed UEA synchronization."
                )
            session.complete(ReportStatus.SYNCHRONIZED)
            return session, package, sync_result
        except Exception as exc:
            session.fail(str(exc))
            raise

    def _connector(self, method: AcquisitionMethod):
        if method is AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME:
            return AuthenticatedAccountRuntimeConnector()

        if method is AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT:
            return AuthenticatedProviderReportConnector(
                fetcher=self.connector_fetchers.get(method)
            )

        if method is AcquisitionMethod.PORTAL_EXPORT:
            return PortalExportConnector()

        if method is AcquisitionMethod.MANUAL_UPLOAD:
            return ManualUploadConnector()

        if method in {
            AcquisitionMethod.OAUTH_REPORTING_API,
            AcquisitionMethod.API_REPORTING,
            AcquisitionMethod.SFTP,
        }:
            return DelegatingCredentialConnector(
                acquisition_method=method,
                fetcher=self.connector_fetchers.get(method),
            )

        raise UnsupportedAcquisitionMethodError(
            f"Unsupported reporting acquisition method: {method.value}"
        )


provider_reporting_engine = ProviderReportingEngine()
