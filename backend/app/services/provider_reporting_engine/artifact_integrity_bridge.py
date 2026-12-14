from __future__ import annotations

import os
import re
from collections.abc import Mapping
from hashlib import sha256
from typing import Any
from uuid import UUID

from app.services.artifact_integrity_v2.registration import ProducerArtifactRegistration
from app.services.universal_evidence_adapter.domain.transport.artifact_lineage import (
    PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION,
)

from .exceptions import ProviderReportingArtifactIntegrityError
from .models import REPORTING_ENGINE_VERSION

CLASSIFICATION_ENV = "TTL_PROVIDER_REPORTING_ARTIFACT_CLASSIFICATION"
_ALLOWED_CLASSIFICATIONS = {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class ProviderReportingLegacyArtifactStorage:
    """Fail-closed read adapter: Provider Reporting has no durable legacy blob pointer.

    New Provider Reporting artifacts are preserved by AIV2 registration itself.
    The adapter exists only because the shared runtime requires a legacy ``get``
    and ``delete`` contract for historical compatibility. It never writes or
    deletes local staging files.
    """

    def get(self, key: str) -> bytes:
        raise FileNotFoundError(
            "No durable legacy Provider Reporting artifact pointer exists for this key"
        )

    def delete(self, key: str) -> None:
        raise ProviderReportingArtifactIntegrityError(
            "Provider Reporting legacy artifacts are not deletable through AIV2"
        )


def resolve_provider_reporting_artifact_classification(environ=None) -> str:
    """Read an explicitly governed server-side classification; never infer it."""
    source = os.environ if environ is None else environ
    raw = str(source.get(CLASSIFICATION_ENV, "") or "").strip().upper()
    if raw not in _ALLOWED_CLASSIFICATIONS:
        raise ProviderReportingArtifactIntegrityError(
            f"{CLASSIFICATION_ENV} must be explicitly set to INTERNAL, CONFIDENTIAL or RESTRICTED"
        )
    return raw


def register_provider_report_artifact(
    runtime: Any,
    *,
    report_request: Any,
    artifact: Any,
    reporting_connection_id: str,
    actor_user_id: int,
    classification: str,
) -> dict[str, Any]:
    """Register original provider report bytes through the existing AIV2 runtime.

    AIV2 registration already preserves the original bytes and canonical content
    snapshot in shared retention-locked storage. This function deliberately does
    not call ``runtime.register_and_store`` and therefore creates no duplicate
    storage copy or unowned domain pointer.
    """
    if runtime is None or not callable(getattr(runtime, "register", None)):
        raise ProviderReportingArtifactIntegrityError("A request-bound Artifact Integrity V2 runtime is required")
    workspace_id = getattr(report_request, "workspace_id", None)
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ProviderReportingArtifactIntegrityError("Provider report request workspace is invalid")
    if getattr(runtime, "workspace_id", None) != workspace_id:
        raise ProviderReportingArtifactIntegrityError("Provider report workspace does not match the bound integrity runtime")
    if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
        raise ProviderReportingArtifactIntegrityError("Provider report actor identity is invalid")
    if not str(reporting_connection_id or "").strip():
        raise ProviderReportingArtifactIntegrityError("Reporting connection identity is required")
    if getattr(artifact, "immutable", False) is not True:
        raise ProviderReportingArtifactIntegrityError("Provider report artifact must be immutable")

    content = getattr(artifact, "content", None)
    if not isinstance(content, bytes) or not content:
        raise ProviderReportingArtifactIntegrityError("Provider report artifact must contain non-empty bytes")
    source_digest = sha256(content).hexdigest()
    supplied_digest = str(getattr(artifact, "sha256", "") or "").strip().lower()
    if not _SHA256_PATTERN.fullmatch(supplied_digest) or supplied_digest != source_digest:
        raise ProviderReportingArtifactIntegrityError("Provider report artifact SHA-256 does not match its bytes")

    source_artifact_ref = str(getattr(artifact, "artifact_id", "") or "").strip()
    try:
        source_artifact_ref = str(UUID(source_artifact_ref))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ProviderReportingArtifactIntegrityError("Provider report source artifact identity is invalid") from exc

    filename = str(getattr(artifact, "filename", "") or "").strip()
    if (
        not filename
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
    ):
        raise ProviderReportingArtifactIntegrityError("Provider report artifact filename must be a leaf filename")
    media_type = str(getattr(artifact, "mime_type", "") or "").strip()
    report_id = str(getattr(report_request, "report_id", "") or "").strip()
    provider_id = str(getattr(report_request, "provider_id", "") or "").strip()
    provider_connection_id = str(getattr(report_request, "connection_id", "") or "").strip()
    if not all((report_id, provider_id, provider_connection_id)):
        raise ProviderReportingArtifactIntegrityError("Provider report source identity is incomplete")

    normalized_classification = str(classification or "").strip().upper()
    if normalized_classification not in _ALLOWED_CLASSIFICATIONS:
        raise ProviderReportingArtifactIntegrityError("Provider report classification is not governed")

    parameters = getattr(report_request, "parameters", None)
    parameters = parameters if isinstance(parameters, Mapping) else {}
    source_context_id = parameters.get("provider_source_context_id")
    acquisition_method = getattr(report_request, "acquisition_method", None)
    acquisition_method = getattr(acquisition_method, "value", acquisition_method)
    acquired_at = getattr(artifact, "acquired_at", None)

    try:
        registration_request = ProducerArtifactRegistration(
            workspace_id=workspace_id,
            producer_domain="PROVIDER_REPORTING",
            producer_kind="RAW_PROVIDER_REPORT",
            producer_artifact_ref=source_artifact_ref,
            producer_version=f"PROVIDER_REPORTING_ENGINE/{REPORTING_ENGINE_VERSION}",
            artifact_version=1,
            artifact_role="SOURCE_REPORT",
            file_name=filename,
            media_type=media_type,
            classification=normalized_classification,
            content=content,
            actor_user_id=actor_user_id,
            source_lineage=(),
            producer_metadata={
                "provider_id": provider_id,
                "provider_connection_id": provider_connection_id,
                "reporting_connection_id": str(reporting_connection_id).strip(),
                "report_id": report_id,
                "source_artifact_id": source_artifact_ref,
                "source_artifact_sha256": source_digest,
                "provider_source_context_id": str(source_context_id) if source_context_id not in (None, "") else None,
                "acquisition_method": str(acquisition_method) if acquisition_method is not None else None,
            },
            created_at=acquired_at,
        )
        registration_result = runtime.register(registration_request)
        runtime.commit_integrity()
    except Exception as exc:
        rollback = getattr(runtime, "rollback_integrity", None)
        if callable(rollback):
            try:
                rollback()
            except Exception:
                pass
        if isinstance(exc, ProviderReportingArtifactIntegrityError):
            raise
        raise ProviderReportingArtifactIntegrityError(
            "Provider report artifact could not be durably registered with Artifact Integrity V2"
        ) from exc

    try:
        integrity_artifact_id = str(UUID(str(registration_result.artifact_id)))
        registration_key = str(UUID(str(registration_result.registration_key)))
        manifest_digest = str(registration_result.manifest_sha256).strip().lower()
        if not _SHA256_PATTERN.fullmatch(manifest_digest):
            raise ValueError("invalid manifest SHA-256")
        if int(registration_result.artifact_version) <= 0:
            raise ValueError("invalid registered artifact version")
    except Exception as exc:
        raise ProviderReportingArtifactIntegrityError(
            "Artifact Integrity V2 returned an invalid registration identity"
        ) from exc

    lineage = {
        "contract_version": PROVIDER_REPORTING_ARTIFACT_LINEAGE_VERSION,
        "workspace_id": workspace_id,
        "reporting_connection_id": str(reporting_connection_id).strip(),
        "provider_connection_id": provider_connection_id,
        "provider_id": provider_id,
        "report_id": report_id,
        "provider_source_context_id": str(source_context_id) if source_context_id not in (None, "") else None,
        "source_artifact_id": source_artifact_ref,
        "source_artifact_sha256": source_digest,
        "artifact_integrity_artifact_id": integrity_artifact_id,
        "artifact_integrity_artifact_version": int(registration_result.artifact_version),
        "artifact_integrity_manifest_sha256": manifest_digest,
        "artifact_integrity_registration_key": registration_key,
        "artifact_integrity_classification": normalized_classification,
    }
    return lineage


__all__ = [
    "CLASSIFICATION_ENV",
    "ProviderReportingLegacyArtifactStorage",
    "register_provider_report_artifact",
    "resolve_provider_reporting_artifact_classification",
]
