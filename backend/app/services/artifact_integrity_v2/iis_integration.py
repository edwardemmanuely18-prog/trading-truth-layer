"""IIS-08-03 bridge to the shared TTL artifact-integrity producer runtime.

This module contains no transaction commit, schema mutation, key provisioning,
public verification, or producer-mode activation. IIS remains the owner of its
case/report transaction. Shared registration, preservation and storage writes
use the exact same SQLAlchemy Session and workspace-bound runtime.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Mapping

from .integration_mode import ArtifactIntegrityConfigurationError
from .producer_runtime import (
    ArtifactIntegrityProducerRuntime,
    ReportArtifactRegistrationContext,
    RUNTIME_SESSION_INFO_KEY,
    build_report_registration_request,
    resolve_artifact_integrity_runtime,
)
from .storage_adapter import ContentAddressedArtifactStorage


class IISArtifactIntegrityError(RuntimeError):
    """IIS could not safely register or retrieve a shared-integrity artifact."""


@dataclass(frozen=True, slots=True)
class IISReportPDFIntegrityContext:
    workspace_id: int
    investigation_id: str
    report_id: str
    version_number: int
    document_id: str
    artifact_id: str
    document_sha256: str
    contract_hash: str
    source_snapshot_sha256: str
    classification: str
    audience: str
    disclosure_layer: str
    actor_id: str | int | None
    renderer_id: str
    renderer_version: str
    engine_version: str

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if isinstance(self.version_number, bool) or not isinstance(self.version_number, int) or self.version_number <= 0:
            raise ValueError("version_number must be a positive integer")
        if _actor_user_id(self.actor_id) is None:
            raise ValueError("actor_id must be a positive numeric TTL user id")
        for name in (
            "investigation_id", "report_id", "document_id", "artifact_id",
            "renderer_id", "renderer_version", "engine_version",
        ):
            value = str(getattr(self, name) or "").strip()
            if not value or "\x00" in value or len(value) > 256:
                raise ValueError(f"{name} must be a bounded non-empty identifier")
            object.__setattr__(self, name, value)
        for name in ("document_sha256", "contract_hash", "source_snapshot_sha256"):
            value = str(getattr(self, name) or "").strip().lower()
            if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
                raise ValueError(f"{name} must be a SHA-256 digest")
            object.__setattr__(self, name, value)
        classification = str(self.classification or "").strip().upper()
        if classification not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
            raise ValueError("IIS report classification must be INTERNAL, CONFIDENTIAL or RESTRICTED")
        object.__setattr__(self, "classification", classification)
        audience = str(self.audience or "").strip().upper()
        if audience not in {"INTERNAL_REVIEWER", "MANAGEMENT"}:
            raise ValueError("IIS-08-03 integrity registration is restricted to internal audiences")
        object.__setattr__(self, "audience", audience)
        disclosure = str(self.disclosure_layer or "").strip().upper()
        if disclosure not in {"EXECUTIVE_SUMMARY", "INVESTIGATIVE_ASSESSMENT", "DETAILED_WORKPAPERS"}:
            raise ValueError("IIS report disclosure layer is invalid")
        object.__setattr__(self, "disclosure_layer", disclosure)


def _actor_user_id(value: str | int | None) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def build_iis_report_pdf_registration_request(
    rendered: Any,
    document: Any,
    context: IISReportPDFIntegrityContext,
):
    """Build the canonical shared producer contract from the governed IIS output."""
    if not isinstance(context, IISReportPDFIntegrityContext):
        raise TypeError("context must be IISReportPDFIntegrityContext")
    if str(getattr(rendered, "media_type", "")).lower() != "application/pdf":
        raise IISArtifactIntegrityError("IIS shared integrity registration accepts PDF output only")
    content = getattr(rendered, "content", None)
    if not isinstance(content, bytes) or not content.startswith(b"%PDF-"):
        raise IISArtifactIntegrityError("IIS renderer did not return valid PDF bytes")
    if sha256(content).hexdigest() != str(getattr(rendered, "sha256", "")).lower():
        raise IISArtifactIntegrityError("IIS renderer SHA-256 does not match its final PDF bytes")
    if len(content) != int(getattr(rendered, "byte_length", -1)):
        raise IISArtifactIntegrityError("IIS renderer byte length does not match its final PDF bytes")

    metadata = {
        "iis_investigation_id": context.investigation_id,
        "iis_report_id": context.report_id,
        "iis_version_number": context.version_number,
        "iis_document_id": context.document_id,
        "iis_document_sha256": context.document_sha256,
        "iis_contract_hash": context.contract_hash,
        "iis_source_snapshot_sha256": context.source_snapshot_sha256,
        "iis_audience": context.audience,
        "iis_disclosure_layer": context.disclosure_layer,
        "iis_artifact_status": "INTERNAL_REVIEW_COPY",
        "iis_renderer_id": context.renderer_id,
        "iis_renderer_version": context.renderer_version,
        "iis_engine_version": context.engine_version,
        "iis_verification_route_class": "AUTHENTICATED_IIS_CASE_ROUTE",
    }
    registration_context = ReportArtifactRegistrationContext(
        workspace_id=context.workspace_id,
        artifact_version=context.version_number,
        artifact_role="IIS_INTERNAL_REVIEW_REPORT",
        classification=context.classification,
        producer_domain="INSTITUTIONAL_INVESTIGATION",
        producer_kind="IIS_REPORT_PDF",
        producer_artifact_ref=context.artifact_id,
        producer_version="IIS-08-03/1.0.0",
        actor_user_id=_actor_user_id(context.actor_id),
        producer_metadata=metadata,
    )
    request = build_report_registration_request(rendered, document, registration_context)
    if request.producer_artifact_ref != context.artifact_id:
        raise IISArtifactIntegrityError("IIS producer reference did not preserve the domain artifact identity")
    return request


def register_and_store_iis_report_pdf(
    runtime: ArtifactIntegrityProducerRuntime,
    rendered: Any,
    document: Any,
    context: IISReportPDFIntegrityContext,
    logical_storage_key: str,
):
    """Register/preserve final PDF bytes and return the domain pointer plus result."""
    if not isinstance(runtime, ArtifactIntegrityProducerRuntime):
        raise TypeError("runtime must be ArtifactIntegrityProducerRuntime")
    if runtime.workspace_id != context.workspace_id:
        raise IISArtifactIntegrityError("IIS PDF workspace does not match the bound integrity runtime")
    request = build_iis_report_pdf_registration_request(rendered, document, context)
    try:
        stored, registration = runtime.register_and_store(request, logical_storage_key)
        # AIV2 persistence commits independently of the IIS business transaction.
        # Preserved registrations are reconciled explicitly if the later domain
        # commit fails; no immutable original is deleted or silently rewritten.
        runtime.commit_integrity()
    except Exception:
        runtime.rollback_integrity()
        raise
    pointer = str(stored.key)
    if not ContentAddressedArtifactStorage.is_shared_reference(pointer):
        raise IISArtifactIntegrityError("IIS shared storage adapter did not return a content-addressed pointer")
    if ":" in pointer or "\\" in pointer or len(pointer) > 700:
        raise IISArtifactIntegrityError("IIS shared storage pointer violates the domain storage-key constraint")
    if stored.sha256.lower() != sha256(request.content).hexdigest() or int(stored.byte_length) != len(request.content):
        raise IISArtifactIntegrityError("IIS shared storage bytes differ from the registered final PDF")
    return stored, registration


def resolve_iis_runtime_for_registration(session: Any, workspace_id: int):
    """Resolve the ENFORCE runtime; DISABLED mode preserves legacy IIS storage."""
    return resolve_artifact_integrity_runtime(session, workspace_id)


def _bound_runtime_for_storage(session: Any, workspace_id: int):
    info = getattr(session, "info", None)
    runtime = info.get(RUNTIME_SESSION_INFO_KEY) if isinstance(info, dict) else None
    if runtime is not None:
        if not isinstance(runtime, ArtifactIntegrityProducerRuntime):
            raise IISArtifactIntegrityError("bound IIS integrity runtime has an unsupported type")
        if runtime.session is not session or runtime.workspace_id != workspace_id:
            raise IISArtifactIntegrityError("bound IIS integrity runtime session/workspace mismatch")
        return runtime
    # When ENFORCE is active, missing or invalid request binding must fail closed.
    # Normalize the shared runtime's configuration exception into the IIS bridge
    # contract so callers never mistake it for a legacy-storage miss.
    try:
        return resolve_artifact_integrity_runtime(session, workspace_id)
    except ArtifactIntegrityConfigurationError as exc:
        raise IISArtifactIntegrityError(
            "shared IIS artifact pointer requires its bound integrity storage runtime"
        ) from exc


def read_iis_artifact_bytes(
    storage_key: str,
    *,
    workspace_id: int,
    session: Any,
    legacy_storage: Any,
) -> bytes:
    """Resolve shared pointers through the bound runtime and legacy keys locally.

    A recognized shared pointer is never sent to the legacy storage adapter.
    Missing runtime/provider context therefore fails closed instead of silently
    returning not-found or treating the pointer as a filesystem path.
    """
    if ContentAddressedArtifactStorage.is_shared_reference(storage_key):
        runtime = _bound_runtime_for_storage(session, workspace_id)
        if runtime is None:
            raise IISArtifactIntegrityError("shared IIS artifact pointer requires its bound integrity storage runtime")
        try:
            return runtime.storage.get(storage_key)
        except Exception as exc:
            raise IISArtifactIntegrityError("shared IIS artifact original bytes are unavailable") from exc
    return legacy_storage.get(storage_key)


__all__ = [
    "IISArtifactIntegrityError", "IISReportPDFIntegrityContext",
    "build_iis_report_pdf_registration_request", "read_iis_artifact_bytes",
    "register_and_store_iis_report_pdf", "resolve_iis_runtime_for_registration",
]
