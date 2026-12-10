from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Iterable
from uuid import uuid4

from .exceptions import ReportingAcquisitionError, UnsupportedAcquisitionMethodError
from .models import AcquisitionMethod, ReportArtifact, ReportRequest, ReportDefinition
from .provider import ProviderReportingAdapter


DEFAULT_MAX_ARTIFACT_BYTES = 25 * 1024 * 1024

# Provider Reporting owns only a staging boundary here. The final immutable
# artifact is still created by the connector/engine and passed through the
# existing artifact-store -> parser -> mapper -> UEA pipeline.
ARTIFACT_ROOT_ENV = "TTL_PROVIDER_REPORTING_ARTIFACT_DIR"


class Connector(ABC):
    acquisition_method: AcquisitionMethod

    @abstractmethod
    def acquire_report(
        self,
        *,
        request: ReportRequest,
        adapter: ProviderReportingAdapter,
        connection: Any,
        report: ReportDefinition,
    ) -> ReportArtifact:
        raise NotImplementedError


class PortalExportConnector(Connector):
    acquisition_method = AcquisitionMethod.PORTAL_EXPORT

    def acquire_report(self, *, request, adapter, connection, report):
        path_value = request.parameters.get("artifact_path")
        if not path_value:
            raise ReportingAcquisitionError(
                "PORTAL_EXPORT requires an uploaded provider report artifact. "
                "Upload the provider-generated PDF/HTML/CSV first."
            )

        return _artifact_from_path(
            request=request,
            path=Path(str(path_value)),
            user_mediated=True,
            source_kind="PROVIDER_PORTAL_EXPORT",
            source_authority=(
                adapter.provider_name.upper().replace(" ", "_")
                + "_PORTAL_REPORT"
            ),
            adapter=adapter,
            connection=connection,
        )


class ManualUploadConnector(Connector):
    acquisition_method = AcquisitionMethod.MANUAL_UPLOAD

    def acquire_report(self, *, request, adapter, connection, report):
        path_value = request.parameters.get("artifact_path")
        if not path_value:
            raise ReportingAcquisitionError(
                "MANUAL_UPLOAD requires an uploaded provider-issued report artifact."
            )

        return _artifact_from_path(
            request=request,
            path=Path(str(path_value)),
            user_mediated=True,
            source_kind="PROVIDER_ISSUED_ARTIFACT_UPLOAD",
            source_authority="PROVIDER_ISSUED_REPORT",
            adapter=adapter,
            connection=connection,
        )


class AuthenticatedAccountRuntimeConnector(Connector):
    """
    Legacy-compatible runtime connector for providers that legitimately own
    authenticated account/runtime synchronization.

    This connector remains available at the shared engine boundary for
    non-MT5 providers that explicitly declare AUTHENTICATED_ACCOUNT_RUNTIME.
    MT5 Provider Reporting no longer declares that method; its runtime
    synchronization remains a Desktop Trading Engine responsibility.
    """

    acquisition_method = AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME

    def acquire_report(self, *, request, adapter, connection, report):
        acquire_direct = getattr(adapter, "acquire_direct", None)
        if not callable(acquire_direct):
            raise UnsupportedAcquisitionMethodError(
                f"{adapter.provider_name} declares "
                f"{self.acquisition_method.value}, but no authenticated "
                "provider-account acquisition implementation is wired."
            )

        return acquire_direct(
            request=request,
            connection=connection,
            report=report,
        )


class AuthenticatedProviderReportConnector(Connector):
    """Acquire a provider-generated report through an authenticated reporting surface.

    This connector deliberately does not call the Desktop Trading Engine or a
    runtime account acquisition method. A provider-specific report adapter, or an
    injected provider report fetcher, must produce the report artifact/result.
    """

    acquisition_method = AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT

    def __init__(self, fetcher: Any = None) -> None:
        self.fetcher = fetcher

    def acquire_report(self, *, request, adapter, connection, report):
        producer = self.fetcher
        if producer is None:
            producer = getattr(adapter, "acquire_authenticated_provider_report", None)

        if not callable(producer):
            raise UnsupportedAcquisitionMethodError(
                f"{adapter.provider_name} declares {self.acquisition_method.value}, "
                "but no authenticated provider-report acquisition implementation is wired."
            )

        result = producer(
            request=request,
            connection=connection,
            report=report,
        )
        artifact = _coerce_authenticated_provider_report_artifact(
            result=result,
            request=request,
            adapter=adapter,
        )
        _validate_authenticated_provider_report_artifact(
            artifact=artifact,
            request=request,
            adapter=adapter,
        )
        return artifact


class DelegatingCredentialConnector(Connector):
    """
    Secure boundary for OAuth/API/SFTP reporting.

    Remote implementations are injected. No raw broker password is handled
    here as a special shortcut.
    """

    def __init__(self, acquisition_method: AcquisitionMethod, fetcher: Any = None):
        self.acquisition_method = acquisition_method
        self.fetcher = fetcher

    def acquire_report(self, *, request, adapter, connection, report):
        if self.fetcher is not None:
            return self.fetcher(
                request=request,
                adapter=adapter,
                connection=connection,
                report=report,
            )

        acquire_direct = getattr(adapter, "acquire_direct", None)
        if callable(acquire_direct):
            return acquire_direct(
                request=request,
                connection=connection,
                report=report,
            )

        raise UnsupportedAcquisitionMethodError(
            f"{adapter.provider_name} declares {self.acquisition_method.value}, "
            "but no direct provider-account report source is wired."
        )


def _coerce_authenticated_provider_report_artifact(*, result: Any, request: ReportRequest, adapter: ProviderReportingAdapter) -> ReportArtifact:
    """Normalize a provider-report producer result into an immutable artifact.

    Provider adapters may return an already-built ReportArtifact or a mapping with
    content/filename/mime_type plus provenance metadata. The connector remains
    provider-neutral and never derives report semantics.
    """
    if isinstance(result, ReportArtifact):
        return result

    if not isinstance(result, dict):
        raise ReportingAcquisitionError(
            f"{adapter.provider_name} authenticated provider-report acquisition "
            "must return ReportArtifact or a report-result mapping."
        )

    content = result.get("content")
    if not isinstance(content, (bytes, bytearray, memoryview)):
        raise ReportingAcquisitionError(
            f"{adapter.provider_name} authenticated provider-report acquisition "
            "did not return immutable report bytes."
        )

    filename = str(result.get("filename") or f"{request.provider_id}_{request.report_id}.report")
    mime_type = str(result.get("mime_type") or infer_mime_type(filename))
    metadata = dict(result.get("metadata") or {})
    metadata.update(
        {
            "source_kind": metadata.get("source_kind", "AUTHENTICATED_PROVIDER_REPORT"),
            "source_authority": metadata.get("source_authority", "PROVIDER_REPORT"),
            "provider_generated_artifact": True,
            "direct_from_authenticated_account": True,
            "user_mediated": False,
        }
    )

    return ReportArtifact.new(
        request=request,
        content=bytes(content),
        filename=filename,
        mime_type=mime_type,
        user_mediated=False,
        provider_account_id=result.get("provider_account_id") or request.account_id,
        source_timestamp=result.get("source_timestamp"),
        metadata=metadata,
    )


def _validate_authenticated_provider_report_artifact(*, artifact: ReportArtifact, request: ReportRequest, adapter: ProviderReportingAdapter) -> None:
    if artifact.acquisition_method is not AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT:
        raise ReportingAcquisitionError(
            f"{adapter.provider_name} returned artifact acquisition method "
            f"{artifact.acquisition_method.value}, expected "
            f"{AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT.value}."
        )
    if artifact.user_mediated:
        raise ReportingAcquisitionError(
            "Authenticated provider-report acquisition cannot be user mediated."
        )
    if artifact.metadata.get("direct_from_authenticated_account") is not True:
        raise ReportingAcquisitionError(
            "Authenticated provider-report artifact is missing direct authenticated-account provenance."
        )
    if artifact.metadata.get("provider_generated_artifact") is not True:
        raise ReportingAcquisitionError(
            "Authenticated provider-report artifact is not marked provider generated."
        )
    if artifact.metadata.get("source_authority") != "PROVIDER_REPORT":
        raise ReportingAcquisitionError(
            "Authenticated provider-report artifact must declare source_authority=PROVIDER_REPORT."
        )
    if not artifact.content:
        raise ReportingAcquisitionError("Authenticated provider-report artifact is empty.")


def provider_reporting_artifact_root() -> Path:
    """Return the controlled server-side staging root for report artifacts."""
    configured = os.getenv(ARTIFACT_ROOT_ENV, "").strip()
    root = Path(configured) if configured else Path(tempfile.gettempdir()) / "trading_truth_layer" / "provider_reporting_artifacts"
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def max_artifact_bytes() -> int:
    configured = os.getenv("TTL_PROVIDER_REPORTING_MAX_ARTIFACT_BYTES", "").strip()
    if not configured:
        return DEFAULT_MAX_ARTIFACT_BYTES
    try:
        value = int(configured)
    except ValueError as exc:
        raise ReportingAcquisitionError(
            "TTL_PROVIDER_REPORTING_MAX_ARTIFACT_BYTES must be an integer."
        ) from exc
    if value <= 0:
        raise ReportingAcquisitionError(
            "TTL_PROVIDER_REPORTING_MAX_ARTIFACT_BYTES must be greater than zero."
        )
    return value


def _safe_filename(filename: str) -> str:
    candidate = Path(str(filename or "")).name.strip()
    candidate = re.sub(r"[^A-Za-z0-9._-]+", "_", candidate)
    if not candidate or candidate in {".", ".."}:
        candidate = "provider_report"
    return candidate[:180]


def _mime_for_suffix(suffix: str) -> str:
    return {
        ".pdf": "application/pdf",
        ".csv": "text/csv",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xml": "application/xml",
        ".json": "application/json",
        ".html": "text/html",
        ".htm": "text/html",
        ".txt": "text/plain",
        ".zip": "application/zip",
    }.get(str(suffix).lower(), "application/octet-stream")


def infer_mime_type(filename: str) -> str:
    return _mime_for_suffix(Path(str(filename or "")).suffix.lower())


def supported_extensions_for_formats(formats: Iterable[Any]) -> set[str]:
    """Map report MIME formats to accepted filename extensions."""
    result: set[str] = set()
    for item in formats or ():
        value = getattr(item, "value", item)
        mime = str(value or "").lower().strip()
        result.update(
            {
                "application/pdf": {".pdf"},
                "text/csv": {".csv"},
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {".xlsx"},
                "application/xml": {".xml"},
                "application/json": {".json"},
                "text/html": {".html", ".htm"},
                "text/plain": {".txt"},
                "application/zip": {".zip"},
            }.get(mime, set())
        )
    return result


def _resolve_staged_artifact_path(path: Path) -> Path:
    """
    Resolve an artifact path only if it is inside the governed reporting
    artifact staging root.

    This prevents the synchronization API from becoming an arbitrary local
    file-read primitive.
    """
    root = provider_reporting_artifact_root()
    candidate = path.expanduser().resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ReportingAcquisitionError(
            "Provider report artifact_path must reference a file uploaded "
            "through the Provider Reporting artifact staging boundary."
        ) from exc
    return candidate


def stage_artifact_bytes(
    *,
    content: bytes,
    filename: str,
    workspace_id: int,
    reporting_connection_id: str,
    report_id: str,
    allowed_extensions: Iterable[str] | None = None,
) -> dict[str, Any]:
    """
    Persist uploaded report bytes into the controlled staging area.

    The returned artifact_path is intentionally server-generated and can only
    be consumed by the reporting connectors after path containment validation.
    """
    if not isinstance(content, (bytes, bytearray, memoryview)):
        raise ReportingAcquisitionError("Provider report content must be bytes-like.")

    raw = bytes(content)
    if not raw:
        raise ReportingAcquisitionError("Provider report artifact is empty.")

    limit = max_artifact_bytes()
    if len(raw) > limit:
        raise ReportingAcquisitionError(
            f"Provider report artifact exceeds the configured size limit of {limit} bytes."
        )

    safe_name = _safe_filename(filename)
    suffix = Path(safe_name).suffix.lower()
    allowed = {str(value).lower() for value in (allowed_extensions or ())}
    if allowed and suffix not in allowed:
        supported = ", ".join(sorted(allowed))
        raise ReportingAcquisitionError(
            f"Unsupported provider report artifact format '{suffix or 'unknown'}'. "
            f"Expected one of: {supported}."
        )

    connection_dir = (
        provider_reporting_artifact_root()
        / f"workspace_{int(workspace_id)}"
        / _safe_filename(reporting_connection_id)
        / _safe_filename(report_id)
    )
    connection_dir.mkdir(parents=True, exist_ok=True)

    artifact_id = str(uuid4())
    target = connection_dir / f"{artifact_id}_{safe_name}"
    target.write_bytes(raw)

    digest = hashlib.sha256(raw).hexdigest()
    return {
        "artifact_id": artifact_id,
        "artifact_path": str(target),
        "filename": safe_name,
        "size_bytes": len(raw),
        "sha256": digest,
        "mime_type": _mime_for_suffix(suffix),
    }


def _artifact_from_path(
    *,
    request,
    path: Path,
    user_mediated: bool,
    source_kind: str,
    source_authority: str,
    adapter: ProviderReportingAdapter | None = None,
    connection: Any = None,
) -> ReportArtifact:
    safe_path = _resolve_staged_artifact_path(path)

    if not safe_path.is_file():
        raise ReportingAcquisitionError(
            f"Provider report artifact does not exist: {safe_path.name}"
        )

    try:
        size = safe_path.stat().st_size
    except OSError as exc:
        raise ReportingAcquisitionError(
            f"Unable to inspect provider report artifact: {exc}"
        ) from exc

    limit = max_artifact_bytes()
    if size <= 0:
        raise ReportingAcquisitionError("Provider report artifact is empty.")
    if size > limit:
        raise ReportingAcquisitionError(
            f"Provider report artifact exceeds the configured size limit of {limit} bytes."
        )

    content = safe_path.read_bytes()
    suffix = safe_path.suffix.lower()
    mime = _mime_for_suffix(suffix)

    metadata = {
        "source_path_name": safe_path.name,
        "source_kind": source_kind,
        "source_authority": source_authority,
        "provider_generated_artifact": True,
        "direct_from_authenticated_account": False,
        "staging_root": str(provider_reporting_artifact_root()),
    }

    # Preserve authoritative provider connection context for manually supplied
    # provider-report artifacts when the artifact itself does not repeat it.
    # Adapters may opt into this existing metadata channel; providers that do
    # not implement the hook retain the previous behavior unchanged.
    context_reader = getattr(adapter, "report_connection_context", None)
    if callable(context_reader) and connection is not None:
        try:
            context = context_reader(connection)
        except Exception:
            context = {}
        if isinstance(context, dict):
            for key, value in context.items():
                if value not in (None, "") and metadata.get(key) in (None, ""):
                    metadata[key] = value

    return ReportArtifact(
        artifact_id=str(uuid4()),
        report_id=request.report_id,
        provider_id=request.provider_id,
        provider_account_id=request.account_id,
        acquisition_method=(
            AcquisitionMethod.PORTAL_EXPORT
            if user_mediated
            else AcquisitionMethod.MANUAL_UPLOAD
        ),
        mime_type=mime,
        filename=safe_path.name,
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
        acquired_at=datetime.now(timezone.utc),
        user_mediated=user_mediated,
        metadata=metadata,
    )
