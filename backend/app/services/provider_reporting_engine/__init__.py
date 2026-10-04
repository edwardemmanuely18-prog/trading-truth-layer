from .engine import ProviderReportingEngine, provider_reporting_engine
from .models import (
    AcquisitionImplementationStatus,
    AcquisitionMethod,
    AcquisitionSupport,
    ArtifactFormat,
    EvidenceClass,
    ProviderReportingConnection,
    ReportDefinition,
    ReportRequest,
    ReportArtifact,
)
from .registry import (
    ReportingProviderRegistry,
    reporting_provider_registry,
)
from .connection_resolver import ProviderConnectionResolver
from .testing import (
    ProviderReportingSmokeTester,
    ReportingAdapterSmokeResult,
)

__all__ = [
    "ProviderReportingEngine",
    "provider_reporting_engine",
    "ReportingProviderRegistry",
    "reporting_provider_registry",
    "ProviderConnectionResolver",
    "ProviderReportingSmokeTester",
    "ReportingAdapterSmokeResult",
    "AcquisitionImplementationStatus",
    "AcquisitionMethod",
    "AcquisitionSupport",
    "ArtifactFormat",
    "EvidenceClass",
    "ProviderReportingConnection",
    "ReportDefinition",
    "ReportRequest",
    "ReportArtifact",
]

from .connection_service import ProviderReportingConnectionService

__all__.append('ProviderReportingConnectionService')

# Expose Provider Reporting through the shared acquisition bridge without
# transferring provider-specific acquisition ownership out of this engine.
try:
    from app.services.evidence_acquisition.acquisition_bridge import acquisition_bridge
    from app.services.evidence_acquisition.reporting_engine_bridge import (
        provider_reporting_acquisition_bridge_adapter,
    )

    if not acquisition_bridge.has_engine(
        __import__("app.services.evidence_acquisition.acquisition_bridge", fromlist=["AcquisitionEngineType"]).AcquisitionEngineType.REPORTING
    ):
        acquisition_bridge.register_reporting_engine(
            provider_reporting_acquisition_bridge_adapter
        )
except Exception:
    # Acquisition bridge registration is a runtime composition concern.
    # Reporting acquisition remains operational independently if this optional
    # bridge registration is unavailable during partial imports/tests.
    pass
