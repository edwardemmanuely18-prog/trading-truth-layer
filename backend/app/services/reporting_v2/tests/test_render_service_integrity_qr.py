from __future__ import annotations

import pytest

from app.services.reporting_v2.renderers import service as service_module
from app.services.reporting_v2.renderers.renderer_interface import RenderedArtifact
from app.services.reporting_v2.renderers.service import ReportRenderService
from app.services.artifact_integrity_v2.integration_mode import ArtifactIntegrityConfigurationError
from app.services.reporting_v2.storage import LocalArtifactStorage


class FakeRenderer:
    def __init__(self):
        self.verification_args = None

    def render(self, document):
        return RenderedArtifact.create(
            content=b"%PDF-1.4 render-service-integrity-qr-fixture",
            media_type="application/pdf",
            file_name="RPT-PTL-TEST-0001_v1.0.0.pdf",
            document=document,
        )

    def render_with_verification(self, document, **kwargs):
        self.verification_args = kwargs
        return self.render(document)


class FakeCoordinator:
    enabled = True


class FakeIntegrityRuntime:
    def __init__(self, storage):
        self.coordinator = FakeCoordinator()
        self.storage = storage
        self.registration_calls = []

    def register_and_store(self, request, key):
        self.registration_calls.append((request, key))
        # The renderer's fixture returns stable bytes; use these bytes as the
        # persisted content to exercise the real storage receipt and hash checks.
        content = b"%PDF-1.4 render-service-integrity-qr-fixture"
        stored = self.storage.put(key, content, "application/pdf")
        return stored, {"registered": True}


def test_qr_arguments_are_forwarded_without_bypassing_integrity_registration(sample_document, tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    storage = LocalArtifactStorage(tmp_path)
    runtime = FakeIntegrityRuntime(storage)
    renderer = FakeRenderer()
    built = []
    monkeypatch.setattr(
        service_module,
        "build_report_registration_request",
        lambda artifact, document, context: built.append((artifact, document, context)) or {"request": "fixture"},
    )
    integrity_context = object()
    service = ReportRenderService(renderer, storage, integrity_runtime=runtime)

    stored, rendered = service.render_and_store(
        sample_document,
        integrity_context=integrity_context,
        verification_uri="https://ttl.example/verify/claim/TVS2-61",
        verification_ref="TVS2-61",
        verification_kind="TVS_CLAIM",
    )

    assert renderer.verification_args == {
        "verification_uri": "https://ttl.example/verify/claim/TVS2-61",
        "verification_ref": "TVS2-61",
        "verification_kind": "TVS_CLAIM",
        "verification_title": "Canonical TVS verification",
        "verification_description": (
            "Scan to open the canonical TVS verification record for this exact claim version. "
            "This QR does not independently verify the PDF file bytes."
        ),
    }
    assert len(built) == 1 and built[0][2] is integrity_context
    assert runtime.registration_calls[0][0] == {"request": "fixture"}
    assert runtime.registration_calls[0][1] == (
        f"reports/{rendered.report_id}/{rendered.report_version}/{rendered.file_name}"
    )
    assert stored.sha256 == rendered.sha256
    assert stored.byte_length == rendered.byte_length


def test_qr_arguments_must_be_supplied_as_a_complete_pair(sample_document, tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    service = ReportRenderService(FakeRenderer(), LocalArtifactStorage(tmp_path))
    with pytest.raises(ValueError, match="supplied together"):
        service.render_and_store(
            sample_document,
            verification_uri="https://ttl.example/verify/claim/TVS2-61",
        )
    with pytest.raises(ValueError, match="supplied together"):
        service.render_and_store(
            sample_document,
            verification_ref="TVS2-61",
        )


def test_qr_is_not_silently_dropped_when_renderer_lacks_verification_support(sample_document, tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    class NoVerificationRenderer:
        def render(self, document):
            return FakeRenderer().render(document)

    service = ReportRenderService(NoVerificationRenderer(), LocalArtifactStorage(tmp_path))
    with pytest.raises(TypeError, match="does not support canonical verification QR"):
        service.render_and_store(
            sample_document,
            verification_uri="https://ttl.example/verify/claim/TVS2-61",
            verification_ref="TVS2-61",
        )


def test_integrity_context_is_still_required_when_integrity_runtime_is_enabled(sample_document, tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    runtime = FakeIntegrityRuntime(LocalArtifactStorage(tmp_path))
    service = ReportRenderService(FakeRenderer(), LocalArtifactStorage(tmp_path), integrity_runtime=runtime)
    with pytest.raises(ArtifactIntegrityConfigurationError, match="explicit workspace, version, classification and producer context"):
        service.render_and_store(
            sample_document,
            verification_uri="https://ttl.example/verify/claim/TVS2-61",
            verification_ref="TVS2-61",
        )
