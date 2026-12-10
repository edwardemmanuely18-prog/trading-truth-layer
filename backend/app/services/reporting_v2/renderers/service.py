"""Reporting V2 rendering with an optional fail-closed shared integrity bridge."""
from __future__ import annotations

import os
from time import perf_counter
from typing import Any

from ..contracts.report_document import ReportDocument
from ..storage.artifact_storage import ArtifactStorage, StoredArtifact
from .renderer_interface import RenderedArtifact, ReportRenderer
from app.services.artifact_integrity_v2.producer_runtime import (
    ArtifactIntegrityProducerRuntime,
    ReportArtifactRegistrationContext,
    build_report_registration_request,
)
from app.services.artifact_integrity_v2.integration_mode import ArtifactIntegrityConfigurationError
from ..verification.presentation import VerificationKind, get_verification_presentation


_DEFAULT_VERIFICATION_KIND: VerificationKind = "REPORT_ARTIFACT"


def _log_render_service_performance(stage: str, started_at: float, **fields: Any) -> None:
    try:
        print(
            "[PTL PERF]",
            {"stage": str(stage), "elapsed_ms": round((perf_counter() - started_at) * 1000.0, 3), **fields},
            flush=True,
        )
    except Exception:
        pass


class ReportRenderService:  # PTL_PERFORMANCE_INSTRUMENTATION_1_0_0
    def __init__(
        self,
        renderer: ReportRenderer,
        storage: ArtifactStorage,
        *,
        integrity_runtime: ArtifactIntegrityProducerRuntime | None = None,
    ) -> None:
        self._renderer = renderer
        self._integrity_runtime = integrity_runtime
        mode = os.environ.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED").strip().upper()
        if mode not in {"DISABLED", "ENFORCE"}:
            raise ArtifactIntegrityConfigurationError(
                "TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE"
            )
        if mode == "ENFORCE" and integrity_runtime is None:
            raise ArtifactIntegrityConfigurationError(
                "Reporting V2 requires an explicit integrity runtime in ENFORCE mode; legacy fallback is prohibited"
            )
        if integrity_runtime is not None:
            if not integrity_runtime.coordinator.enabled:
                raise ArtifactIntegrityConfigurationError("Reporting V2 integrity runtime is not in ENFORCE mode")
            self._storage = integrity_runtime.storage
        else:
            self._storage = storage

    @staticmethod
    def _render_document(
        renderer: ReportRenderer,
        document: ReportDocument,
        *,
        verification_uri: str | None = None,
        verification_ref: str | None = None,
        verification_kind: VerificationKind = _DEFAULT_VERIFICATION_KIND,
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> RenderedArtifact:
        # A QR is permitted only when both the exact verification URL and its
        # scope-specific reference are supplied by the authoritative caller.
        if (verification_uri is None) != (verification_ref is None):
            raise ValueError("verification_uri and verification_ref must be supplied together")
        if verification_uri is None:
            return renderer.render(document)
        if not verification_uri.strip() or not verification_ref.strip():
            raise ValueError("verification_uri and verification_ref must be non-empty")
        presentation = get_verification_presentation(verification_kind)
        render_with_verification = getattr(renderer, "render_with_verification", None)
        if not callable(render_with_verification):
            raise TypeError("The configured renderer does not support canonical verification QR rendering")
        return render_with_verification(
            document,
            verification_uri=verification_uri,
            verification_ref=verification_ref,
            verification_kind=verification_kind,
            verification_title=verification_title or presentation.title,
            verification_description=verification_description or presentation.description,
        )

    @staticmethod
    def _assert_storage_matches(stored: StoredArtifact, artifact: RenderedArtifact) -> None:
        if stored.sha256.lower() != artifact.sha256.lower() or int(stored.byte_length) != int(artifact.byte_length):
            raise RuntimeError("stored artifact SHA-256/byte length does not match renderer output")

    def render_and_store(
        self,
        document: ReportDocument,
        *,
        integrity_context: ReportArtifactRegistrationContext | None = None,
        verification_uri: str | None = None,
        verification_ref: str | None = None,
        verification_kind: VerificationKind = _DEFAULT_VERIFICATION_KIND,
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> tuple[StoredArtifact, RenderedArtifact]:
        total_started = perf_counter()
        render_started = perf_counter()
        artifact = self._render_document(
            self._renderer,
            document,
            verification_uri=verification_uri,
            verification_ref=verification_ref,
            verification_kind=verification_kind,
            verification_title=verification_title,
            verification_description=verification_description,
        )
        _log_render_service_performance("report_render_service.render", render_started, report_type=document.metadata.report_type, byte_length=int(artifact.byte_length))
        key = f"reports/{artifact.report_id}/{artifact.report_version}/{artifact.file_name}"

        if self._integrity_runtime is None:
            if integrity_context is not None:
                raise ArtifactIntegrityConfigurationError(
                    "integrity_context was supplied but no enabled integrity runtime is configured"
                )
            storage_started = perf_counter()
            stored = self._storage.put(key, artifact.content, artifact.media_type)
            _log_render_service_performance("report_render_service.storage_put", storage_started, report_type=document.metadata.report_type, byte_length=int(artifact.byte_length))
        else:
            if integrity_context is None:
                raise ArtifactIntegrityConfigurationError(
                    "Reporting V2 registration requires explicit workspace, version, classification and producer context"
                )
            request = build_report_registration_request(artifact, document, integrity_context)
            storage_started = perf_counter()
            stored, _registration = self._integrity_runtime.register_and_store(request, key)
            _log_render_service_performance("report_render_service.integrity_registration_and_storage", storage_started, report_type=document.metadata.report_type, byte_length=int(artifact.byte_length))

        self._assert_storage_matches(stored, artifact)
        _log_render_service_performance("report_render_service.total", total_started, report_type=document.metadata.report_type, byte_length=int(artifact.byte_length))
        return stored, artifact

    def render_and_store_with_integrity(
        self,
        document: ReportDocument,
        *,
        integrity_context: ReportArtifactRegistrationContext,
        verification_uri: str | None = None,
        verification_ref: str | None = None,
        verification_kind: VerificationKind = _DEFAULT_VERIFICATION_KIND,
        verification_title: str | None = None,
        verification_description: str | None = None,
    ):
        """Return storage receipt, rendered bytes and registration result for audited callers."""
        if self._integrity_runtime is None:
            raise ArtifactIntegrityConfigurationError("an integrity runtime is required for registered Reporting V2 output")
        artifact = self._render_document(
            self._renderer,
            document,
            verification_uri=verification_uri,
            verification_ref=verification_ref,
            verification_kind=verification_kind,
            verification_title=verification_title,
            verification_description=verification_description,
        )
        key = f"reports/{artifact.report_id}/{artifact.report_version}/{artifact.file_name}"
        request = build_report_registration_request(artifact, document, integrity_context)
        stored, registration = self._integrity_runtime.register_and_store(request, key)
        self._assert_storage_matches(stored, artifact)
        return stored, artifact, registration
