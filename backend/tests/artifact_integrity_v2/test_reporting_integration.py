from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.services.artifact_integrity_v2.integration_mode import (
    ArtifactIntegrityConfigurationError,
    ArtifactIntegrityCoordinator,
    ArtifactIntegrityMode,
)
from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore
from app.services.artifact_integrity_v2.producer_runtime import (
    ArtifactIntegrityProducerRuntime,
    ReportArtifactRegistrationContext,
    bind_artifact_integrity_runtime,
    resolve_artifact_integrity_runtime,
)
from app.services.artifact_integrity_v2.storage_adapter import (
    ContentAddressedArtifactStorage,
    IntegrityBackedArtifactStorage,
)
from app.services.reporting_v2.renderers.renderer_interface import RenderedArtifact
from app.services.reporting_v2.renderers.service import ReportRenderService


class LegacyStorage:
    def __init__(self):
        self.data = {}

    def put(self, key, content, media_type):
        from types import SimpleNamespace
        self.data[key] = content
        return SimpleNamespace(key=key, sha256=sha256(content).hexdigest(), byte_length=len(content), media_type=media_type)

    def get(self, key):
        return self.data[key]

    def delete(self, key):
        self.data.pop(key, None)


class Registrar:
    def __init__(self):
        self.requests = []

    def register(self, request):
        self.requests.append(request)
        return SimpleNamespace(artifact_id="registered", signing_key_id="test-key")


class Renderer:
    def render(self, document):
        return RenderedArtifact.create(
            content=b"%PDF-1.7-reporting-v2-fixture",
            media_type="application/pdf",
            file_name="RPT-001_v1.0.0.pdf",
            document=document,
            renderer_id="reporting-v2-test",
            renderer_version="1.2.3",
            engine_version="test-engine",
        )


def sample_document(classification="INTERNAL"):
    metadata = SimpleNamespace(
        report_id="RPT-001",
        version="1.0.0",
        report_type="Institutional Report",
        domain="Trust Intelligence",
        classification=classification,
    )
    source_lineage = SimpleNamespace(
        snapshot_ref="snapshot:abc-123",
        snapshot_sha256="a" * 64,
        sources=(
            SimpleNamespace(
                source_ref="evidence:source-1",
                source_domain="Evidence Registry",
                object_type="Evidence Record",
                source_version="3",
                content_sha256="b" * 64,
                relationship="Derived From",
            ),
            SimpleNamespace(
                source_ref="provider:unhashed-1",
                source_domain="Provider Reporting",
                object_type="Imported Source",
                source_version="1",
                content_sha256=None,
                relationship="Supports",
            ),
        ),
    )
    return SimpleNamespace(
        metadata=metadata,
        source_lineage=source_lineage,
        schema_version="1.0",
        layout_id="institutional_standard",
        layout_version="1.0.0",
    )


def runtime_for(tmp_path, workspace_id=44):
    session = SimpleNamespace(info={})
    legacy = LegacyStorage()
    provider = FileSystemContentAddressedStore(tmp_path / "cas")
    shared = ContentAddressedArtifactStorage(workspace_id, provider, allow_application_append_only=True)
    storage = IntegrityBackedArtifactStorage(shared, legacy)
    registrar = Registrar()
    coordinator = ArtifactIntegrityCoordinator(ArtifactIntegrityMode.ENFORCE, registrar)
    runtime = ArtifactIntegrityProducerRuntime(session, workspace_id, registrar, storage, coordinator)
    return session, runtime, registrar, legacy


def test_reporting_v2_disabled_mode_preserves_existing_render_service_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    legacy = LegacyStorage()
    service = ReportRenderService(Renderer(), legacy)
    stored, rendered = service.render_and_store(sample_document())
    assert stored.sha256 == rendered.sha256
    # Legacy storage implementation remains the active path while DISABLED.
    assert legacy.data[stored.key] == rendered.content


def test_reporting_v2_enforce_mode_requires_runtime_and_never_falls_back(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    with pytest.raises(ArtifactIntegrityConfigurationError, match="explicit integrity runtime"):
        ReportRenderService(Renderer(), LegacyStorage())


def test_reporting_v2_registers_signed_producer_request_and_stores_same_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session, runtime, registrar, legacy = runtime_for(tmp_path)
    service = ReportRenderService(Renderer(), legacy, integrity_runtime=runtime)
    context = ReportArtifactRegistrationContext(
        workspace_id=44,
        artifact_version=1,
        actor_user_id=17,
    )
    stored, rendered, registration = service.render_and_store_with_integrity(
        sample_document(), integrity_context=context,
    )

    assert registration.signing_key_id == "test-key"
    assert len(registrar.requests) == 1
    request = registrar.requests[0]
    assert request.producer_domain == "TRUST_INTELLIGENCE"
    assert request.producer_kind == "INSTITUTIONAL_REPORT"
    assert request.producer_artifact_ref == "RPT-001"
    assert request.workspace_id == 44
    assert request.actor_user_id == 17
    assert request.classification == "INTERNAL"
    assert len(request.source_lineage) == 2
    assert request.producer_metadata["unhashed_source_reference_count"] == 1
    assert request.content == rendered.content
    assert stored.sha256 == sha256(rendered.content).hexdigest()
    assert runtime.storage.get(stored.key) == rendered.content
    assert stored.key.startswith("ttlcas1-")
    assert ":" not in stored.key and "\\" not in stored.key


def test_reporting_v2_requires_explicit_context_when_runtime_is_bound(tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    _session, runtime, _registrar, legacy = runtime_for(tmp_path)
    service = ReportRenderService(Renderer(), legacy, integrity_runtime=runtime)
    with pytest.raises(ArtifactIntegrityConfigurationError, match="explicit workspace"):
        service.render_and_store(sample_document())


def test_public_classification_cannot_enter_internal_integrity_registration(tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    _session, runtime, registrar, legacy = runtime_for(tmp_path)
    service = ReportRenderService(Renderer(), legacy, integrity_runtime=runtime)
    with pytest.raises(ValueError, match="does not permit PUBLIC"):
        service.render_and_store_with_integrity(
            sample_document("PUBLIC"),
            integrity_context=ReportArtifactRegistrationContext(workspace_id=44, artifact_version=1),
        )
    assert registrar.requests == []


def test_session_runtime_binding_rejects_workspace_mismatch(tmp_path, monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session, runtime, _registrar, _legacy = runtime_for(tmp_path)
    bind_artifact_integrity_runtime(session, runtime)
    assert resolve_artifact_integrity_runtime(session, 44) is runtime
    with pytest.raises(ArtifactIntegrityConfigurationError, match="session/workspace mismatch"):
        resolve_artifact_integrity_runtime(session, 45)


def test_session_runtime_binding_refuses_silent_replacement(tmp_path):
    session, runtime, _registrar, _legacy = runtime_for(tmp_path)
    bind_artifact_integrity_runtime(session, runtime)
    other_session, other_runtime, _r2, _l2 = runtime_for(tmp_path / "other")
    replacement = ArtifactIntegrityProducerRuntime(
        session, 44, other_runtime.registrar, other_runtime.storage, other_runtime.coordinator,
    )
    with pytest.raises(Exception, match="cannot be silently replaced"):
        bind_artifact_integrity_runtime(session, replacement)
