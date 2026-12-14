from __future__ import annotations


class ProviderReportingError(Exception):
    """Base exception for Provider Reporting Engine failures."""


class ProviderReportingConfigurationError(ProviderReportingError):
    """Invalid reporting-engine configuration."""


class ProviderReportingConnectionError(ProviderReportingError):
    """Provider connection could not be resolved or used."""


class UnsupportedReportingProviderError(ProviderReportingError):
    """Provider has no registered reporting adapter."""


class UnsupportedReportDefinitionError(ProviderReportingError):
    """Requested report is not declared by the provider adapter."""


class UnsupportedReportingMethodError(ProviderReportingError):
    """Requested acquisition method is not supported."""


class ReportingAcquisitionError(ProviderReportingError):
    """Report artifact acquisition failed."""


class ReportingArtifactError(ProviderReportingError):
    """Report artifact identity/storage failure."""


class ProviderReportingArtifactIntegrityError(ProviderReportingError):
    """Shared Artifact Integrity V2 ownership could not be established safely."""


class ReportingParseError(ProviderReportingError):
    """Report artifact parsing failed."""


class ReportingMappingError(ProviderReportingError):
    """Report-to-canonical-evidence mapping failed."""


class ReportingValidationError(ProviderReportingError):
    """Reporting artifact/evidence failed validation."""


class ReportingSynchronizationError(ProviderReportingError):
    """Reporting evidence could not cross the UEA boundary."""

# Backwards-compatible short names used by the first reporting-engine skeleton.
ConfigurationError = ProviderReportingConfigurationError
ConnectionError = ProviderReportingConnectionError
UnsupportedProviderError = UnsupportedReportingProviderError
UnsupportedReportError = UnsupportedReportDefinitionError
UnsupportedAcquisitionMethodError = UnsupportedReportingMethodError
ArtifactError = ReportingArtifactError
ParsingError = ReportingParseError
MappingError = ReportingMappingError
ValidationError = ReportingValidationError
SynchronizationError = ReportingSynchronizationError
