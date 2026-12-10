from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping
from uuid import uuid4

REPORTING_ENGINE_VERSION = "1.6.0"


class AcquisitionMethod(str, Enum):
    """Provider Reporting acquisition modes.

    AUTHENTICATED_ACCOUNT_RUNTIME belongs to engines that own runtime/account
    synchronization. Provider Reporting must use AUTHENTICATED_PROVIDER_REPORT
    when acquiring a provider-controlled reporting artifact directly from an
    authenticated provider reporting surface.
    """

    AUTHENTICATED_ACCOUNT_RUNTIME = "AUTHENTICATED_ACCOUNT_RUNTIME"
    AUTHENTICATED_PROVIDER_REPORT = "AUTHENTICATED_PROVIDER_REPORT"
    OAUTH_REPORTING_API = "OAUTH_REPORTING_API"
    API_REPORTING = "API_REPORTING"
    PORTAL_EXPORT = "PORTAL_EXPORT"
    SFTP = "SFTP"
    MANUAL_UPLOAD = "MANUAL_UPLOAD"


class AuthenticationMethod(str, Enum):
    OAUTH = "OAUTH"
    API_KEY = "API_KEY"
    API_SECRET = "API_SECRET"
    SFTP_KEY = "SFTP_KEY"
    NONE = "NONE"


class ArtifactFormat(str, Enum):
    PDF = "application/pdf"
    CSV = "text/csv"
    XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    XML = "application/xml"
    JSON = "application/json"
    TEXT = "text/plain"
    HTML = "text/html"
    ZIP = "application/zip"


class EvidenceClass(str, Enum):
    PROVIDER_SOURCE = "PROVIDER_SOURCE"
    PROVIDER_DERIVED = "PROVIDER_DERIVED"
    TTL_RECONCILED = "TTL_RECONCILED"


class AcquisitionImplementationStatus(str, Enum):
    OPERATIONAL = "OPERATIONAL"
    CONNECTION_DEPENDENT = "CONNECTION_DEPENDENT"
    PORTAL_ONLY = "PORTAL_ONLY"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"


@dataclass(frozen=True, slots=True)
class AcquisitionSupport:
    method: AcquisitionMethod
    status: AcquisitionImplementationStatus
    source_kind: str
    source_authority: str
    provider_generated_artifact: bool
    required_connection_fields: tuple[str, ...] = ()
    description: str | None = None

    def supports_runtime(self) -> bool:
        return self.method is AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME

    def is_provider_generated(self) -> bool:
        return bool(self.provider_generated_artifact)


class ReportStatus(str, Enum):
    DISCOVERED = "DISCOVERED"
    REQUESTED = "REQUESTED"
    CONNECTION_RESOLVED = "CONNECTION_RESOLVED"
    CAPABILITY_RESOLVED = "CAPABILITY_RESOLVED"
    ACQUIRING = "ACQUIRING"
    ARTIFACT_PRESERVED = "ARTIFACT_PRESERVED"
    PARSED = "PARSED"
    MAPPED = "MAPPED"
    NORMALIZED = "NORMALIZED"
    VALIDATED = "VALIDATED"
    SYNCHRONIZED = "SYNCHRONIZED"
    FAILED = "FAILED"
    ACQUIRED = "ACQUIRED"


@dataclass(frozen=True, slots=True)
class ReportingCapability:
    provider_id: str
    provider_name: str
    platform_kind: str
    acquisition_methods: tuple[AcquisitionMethod, ...]
    authentication_methods: tuple[AuthenticationMethod, ...]
    report_ids: tuple[str, ...]
    provider_aliases: tuple[str, ...] = ()
    read_only: bool = True
    requires_existing_provider_connection: bool = True
    description: str | None = None


@dataclass(frozen=True, slots=True)
class ReportDefinition:
    report_id: str
    display_name: str
    status: str
    formats: tuple[ArtifactFormat, ...]
    acquisition_methods: tuple[AcquisitionMethod, ...]
    evidence_types: tuple[str, ...]
    evidence_classes: tuple[EvidenceClass, ...]
    source_authority: str
    description: str | None = None
    historical: bool = True
    machine_readable: bool = False
    acquisition_support: tuple[AcquisitionSupport, ...] = ()

    def support_for(self, method: AcquisitionMethod) -> AcquisitionSupport | None:
        for item in self.acquisition_support:
            if item.method is method:
                return item
        return None


@dataclass(slots=True)
class ProviderReportingConnection:
    connection_id: str
    workspace_id: int
    provider_id: str
    provider_account_id: str | None
    acquisition_method: AcquisitionMethod
    authentication_method: AuthenticationMethod
    credential_reference: str | None = None
    authorized_scopes: tuple[str, ...] = ()
    status: str = "CONNECTED"
    health: str = "UNKNOWN"
    capability_snapshot: Mapping[str, Any] = field(default_factory=dict)

    def validate(self) -> list[str]:
        issues: list[str] = []
        if not self.connection_id:
            issues.append("connection_id is required")
        if not self.provider_id:
            issues.append("provider_id is required")
        if self.workspace_id < 0:
            issues.append("workspace_id must be non-negative")
        return issues


@dataclass(frozen=True, slots=True)
class ReportRequest:
    connection_id: str
    provider_id: str
    report_id: str
    requested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    workspace_id: int | None = None
    acquisition_method: AcquisitionMethod | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    account_id: str | None = None
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def validate(self) -> list[str]:
        issues: list[str] = []
        if not self.connection_id:
            issues.append("connection_id is required")
        if not self.provider_id:
            issues.append("provider_id is required")
        if not self.report_id:
            issues.append("report_id is required")
        if self.workspace_id is not None and self.workspace_id < 0:
            issues.append("workspace_id must be non-negative")
        if self.period_start and self.period_end and self.period_start > self.period_end:
            issues.append("period_start cannot exceed period_end")
        return issues


@dataclass(slots=True)
class ReportArtifact:
    artifact_id: str
    report_id: str
    provider_id: str
    provider_account_id: str | None
    acquisition_method: AcquisitionMethod
    mime_type: str
    filename: str
    content: bytes
    sha256: str
    source_timestamp: datetime | None = None
    acquired_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    user_mediated: bool = False
    immutable: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def new(
        cls,
        *,
        request: "ReportRequest" | None = None,
        provider_id: str | None = None,
        report_id: str | None = None,
        connection_id: str | None = None,
        acquisition_method: AcquisitionMethod | None = None,
        content: bytes,
        filename: str,
        mime_type: str,
        user_mediated: bool,
        provider_account_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
        source_timestamp: datetime | None = None,
    ) -> "ReportArtifact":
        import hashlib

        if request is not None:
            provider_id = request.provider_id
            report_id = request.report_id
            connection_id = request.connection_id
            acquisition_method = request.acquisition_method
            provider_account_id = provider_account_id or request.account_id
        if not provider_id:
            raise ValueError("provider_id is required")
        if not report_id:
            raise ValueError("report_id is required")
        if not connection_id:
            raise ValueError("connection_id is required")
        if acquisition_method is None:
            raise ValueError("acquisition_method is required")
        if not isinstance(content, (bytes, bytearray, memoryview)):
            raise TypeError("ReportArtifact content must be bytes-like.")

        normalized_content = bytes(content)
        return cls(
            artifact_id=str(uuid4()),
            report_id=report_id,
            provider_id=provider_id,
            provider_account_id=provider_account_id,
            acquisition_method=acquisition_method,
            mime_type=mime_type,
            filename=filename,
            content=normalized_content,
            sha256=hashlib.sha256(normalized_content).hexdigest(),
            source_timestamp=source_timestamp,
            user_mediated=user_mediated,
            immutable=True,
            metadata=dict(metadata or {}),
        )


@dataclass(slots=True)
class ParsedReport:
    artifact_id: str
    provider_id: str
    report_id: str
    mime_type: str
    columns: tuple[str, ...]
    rows: list[dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CanonicalEvidenceItem:
    evidence_id: str
    evidence_type: str
    evidence_class: EvidenceClass
    provider_id: str
    provider_account_id: str | None
    report_id: str
    source_record: Mapping[str, Any]
    normalized: Mapping[str, Any]
    source_authority: str
    source_timestamp: datetime | None
    artifact_id: str
    artifact_hash: str


@dataclass(slots=True)
class CanonicalEvidencePackage:
    package_id: str
    workspace_id: int | None
    connection_id: str
    provider_id: str
    report_id: str
    artifact_id: str
    acquisition_method: AcquisitionMethod
    evidence: list[CanonicalEvidenceItem]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ReportingSession:
    session_id: str
    request: ReportRequest
    status: ReportStatus = ReportStatus.REQUESTED
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None
    artifact_id: str | None = None
    package_id: str | None = None
    diagnostics: list[str] = field(default_factory=list)

    def advance(self, status: ReportStatus) -> None:
        self.status = status

    def complete(self, status: ReportStatus) -> None:
        self.status = status
        self.completed_at = datetime.now(timezone.utc)

    def fail(self, message: str) -> None:
        self.status = ReportStatus.FAILED
        self.diagnostics.append(message)
        self.completed_at = datetime.now(timezone.utc)
