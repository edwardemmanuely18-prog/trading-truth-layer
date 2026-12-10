from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.services.artifact_integrity_v2.iis_integration import (
    IISArtifactIntegrityError,
    IISReportPDFIntegrityContext,
    build_iis_report_pdf_registration_request,
    read_iis_artifact_bytes,
    register_and_store_iis_report_pdf,
)
from app.services.artifact_integrity_v2.integration_mode import (
    ArtifactIntegrityCoordinator,
    ArtifactIntegrityMode,
)
from app.services.artifact_integrity_v2.preservation_store import FileSystemContentAddressedStore
from app.services.artifact_integrity_v2.producer_runtime import (
    ArtifactIntegrityProducerRuntime,
    bind_artifact_integrity_runtime,
)
from app.services.artifact_integrity_v2.storage_adapter import (
    ContentAddressedArtifactStorage,
    IntegrityBackedArtifactStorage,
)


class LegacyStorage:
    def __init__(self):
        self.data = {"legacy/iis.pdf": b"%PDF-1.7-legacy"}

    def get(self, key):
        return self.data[key]

    def delete(self, key):
        self.data.pop(key, None)


class Registrar:
    def __init__(self):
        self.requests = []

    def register(self, request):
        self.requests.append(request)
        return SimpleNamespace(
            artifact_id=__import__("uuid").uuid4(),
            artifact_version=request.artifact_version,
            manifest_sha256="f" * 64,
            signing_key_id="iis-test-key",
        )


@dataclass
class Rendered:
    content: bytes
    file_name: str = "IIS-RPT-001_v1.0.0.pdf"
    media_type: str = "application/pdf"
    renderer_id: str = "playwright-html-pdf"
    renderer_version: str = "1.3.0"
    engine_version: str = "playwright=test; chromium=test"
    rendered_at: datetime = datetime(2026, 11, 30, tzinfo=timezone.utc)

    @property
    def sha256(self):
        return sha256(self.content).hexdigest()

    @property
    def byte_length(self):
        return len(self.content)


class RuntimeFixture:
    def __init__(self, tmp_path, workspace_id=7):
        self.session = SimpleNamespace(
            info={},
            commit=lambda: None,
            rollback=lambda: None,
        )
        self.legacy = LegacyStorage()
        self.store = FileSystemContentAddressedStore(tmp_path / "cas")
        self.shared = ContentAddressedArtifactStorage(
            workspace_id, self.store, allow_application_append_only=True,
        )
        self.storage = IntegrityBackedArtifactStorage(self.shared, self.legacy)
        self.registrar = Registrar()
        self.coordinator = ArtifactIntegrityCoordinator(ArtifactIntegrityMode.ENFORCE, self.registrar)
        self.runtime = ArtifactIntegrityProducerRuntime(
            self.session, workspace_id, self.registrar, self.storage, self.coordinator,
        )


def context(**overrides):
    values = dict(
        workspace_id=7,
        investigation_id="IIS-CASE-001",
        report_id="IIS-RPT-001",
        version_number=1,
        document_id="IIS-RPT-DOC-001",
        artifact_id="IIS-RPT-ART-001",
        document_sha256="a" * 64,
        contract_hash="b" * 64,
        source_snapshot_sha256="c" * 64,
        classification="CONFIDENTIAL",
        audience="INTERNAL_REVIEWER",
        disclosure_layer="INVESTIGATIVE_ASSESSMENT",
        actor_id="42",
        renderer_id="playwright-html-pdf",
        renderer_version="1.3.0",
        engine_version="playwright=test; chromium=test",
    )
    values.update(overrides)
    return IISReportPDFIntegrityContext(**values)


def report_document():
    metadata = SimpleNamespace(
        report_id="IIS-RPT-001",
        report_type="DETAILED_INVESTIGATION_REPORT",
        domain="INSTITUTIONAL_INVESTIGATION",
        classification="CONFIDENTIAL",
    )
    lineage = SimpleNamespace(
        snapshot_ref="iis-report-source-snapshot:test-001",
        snapshot_sha256="c" * 64,
        sources=(
            SimpleNamespace(
                source_domain="IIS", object_type="INVESTIGATION_CASE",
                source_ref="IIS-CASE-001", source_version="1",
                content_sha256="d" * 64, relationship="CONTEXTUALIZES",
            ),
            SimpleNamespace(
                source_domain="IIS", object_type="UNHASHED_SOURCE",
                source_ref="IIS-SOURCE-UNHASHED", source_version="1",
                content_sha256=None, relationship="SUPPORTS",
            ),
        ),
    )
    return SimpleNamespace(
        metadata=metadata,
        source_lineage=lineage,
        schema_version="1.0",
        layout_id="institutional_standard",
        layout_version="1.0.0",
    )


def test_iis_registration_request_binds_exact_pdf_document_contract_and_snapshot():
    rendered = Rendered(b"%PDF-1.7-iis-exact-final-bytes")
    request = build_iis_report_pdf_registration_request(rendered, report_document(), context())

    assert request.workspace_id == 7
    assert request.producer_domain == "INSTITUTIONAL_INVESTIGATION"
    assert request.producer_kind == "IIS_REPORT_PDF"
    assert request.producer_artifact_ref == "IIS-RPT-ART-001"
    assert request.producer_version == "IIS-08-03/1.0.0"
    assert request.artifact_version == 1
    assert request.artifact_role == "IIS_INTERNAL_REVIEW_REPORT"
    assert request.classification == "CONFIDENTIAL"
    assert request.actor_user_id == 42
    assert request.content == rendered.content
    assert len(request.source_lineage) == 2
    assert request.producer_metadata["iis_document_sha256"] == "a" * 64
    assert request.producer_metadata["iis_contract_hash"] == "b" * 64
    assert request.producer_metadata["iis_source_snapshot_sha256"] == "c" * 64
    assert request.producer_metadata["unhashed_source_reference_count"] == 1
    assert request.producer_metadata["iis_verification_route_class"] == "AUTHENTICATED_IIS_CASE_ROUTE"
    assert not any("token" in key.lower() or "private" in key.lower() for key in request.producer_metadata)


def test_iis_registration_rejects_public_classification_and_external_audience():
    rendered = Rendered(b"%PDF-1.7-iis")
    with pytest.raises(ValueError, match="INTERNAL, CONFIDENTIAL or RESTRICTED"):
        build_iis_report_pdf_registration_request(
            rendered, report_document(), context(classification="PUBLIC"),
        )
    with pytest.raises(ValueError, match="internal audiences"):
        replace(context(), audience="PUBLIC")



def test_iis_integrity_context_requires_a_valid_ttl_actor_user_id():
    with pytest.raises(ValueError, match="actor_id must be a positive numeric TTL user id"):
        context(actor_id=None)
    with pytest.raises(ValueError, match="actor_id must be a positive numeric TTL user id"):
        context(actor_id="service-account")
    with pytest.raises(ValueError, match="actor_id must be a positive numeric TTL user id"):
        context(actor_id=0)


def test_iis_registration_rejects_mismatched_final_pdf_digest():
    rendered = SimpleNamespace(
        content=b"%PDF-1.7-iis",
        media_type="application/pdf",
        sha256="0" * 64,
        byte_length=len(b"%PDF-1.7-iis"),
        file_name="IIS-RPT-001_v1.0.0.pdf",
        renderer_id="playwright-html-pdf",
        renderer_version="1.3.0",
        engine_version="test-engine",
        rendered_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )
    with pytest.raises(IISArtifactIntegrityError, match="SHA-256"):
        build_iis_report_pdf_registration_request(rendered, report_document(), context())


def test_iis_registration_and_storage_use_same_final_bytes_and_safe_domain_pointer(tmp_path):
    fixture = RuntimeFixture(tmp_path)
    rendered = Rendered(b"%PDF-1.7-iis-registration-payload")
    stored, result = register_and_store_iis_report_pdf(
        fixture.runtime, rendered, report_document(), context(),
        "iis-reports/" + "a" * 64 + "/original.pdf",
    )

    assert len(fixture.registrar.requests) == 1
    assert fixture.registrar.requests[0].content == rendered.content
    assert result.signing_key_id == "iis-test-key"
    assert stored.sha256 == rendered.sha256
    assert stored.byte_length == rendered.byte_length
    assert stored.key.startswith("ttlcas1-")
    assert ":" not in stored.key and "\\" not in stored.key
    assert fixture.runtime.storage.get(stored.key) == rendered.content


def test_iis_legacy_storage_keys_continue_to_use_domain_legacy_storage(tmp_path):
    fixture = RuntimeFixture(tmp_path)
    value = read_iis_artifact_bytes(
        "legacy/iis.pdf", workspace_id=7, session=fixture.session,
        legacy_storage=fixture.legacy,
    )
    assert value == b"%PDF-1.7-legacy"


def test_iis_shared_pointer_resolves_through_exact_session_runtime(tmp_path):
    fixture = RuntimeFixture(tmp_path)
    stored = fixture.runtime.storage.put(
        "iis-reports/" + "b" * 64 + "/original.pdf",
        b"%PDF-1.7-shared-iis", "application/pdf",
    )
    bind_artifact_integrity_runtime(fixture.session, fixture.runtime)
    result = read_iis_artifact_bytes(
        stored.key, workspace_id=7, session=fixture.session,
        legacy_storage=fixture.legacy,
    )
    assert result == b"%PDF-1.7-shared-iis"


def test_iis_shared_pointer_never_falls_back_to_legacy_storage_without_runtime(tmp_path):
    fixture = RuntimeFixture(tmp_path)
    stored = fixture.runtime.storage.put(
        "iis-reports/" + "d" * 64 + "/original.pdf",
        b"%PDF-1.7-private-pointer", "application/pdf",
    )
    no_runtime_session = SimpleNamespace(info={})
    with pytest.raises(IISArtifactIntegrityError, match="requires its bound integrity storage runtime"):
        read_iis_artifact_bytes(
            stored.key, workspace_id=7, session=no_runtime_session,
            legacy_storage=fixture.legacy,
        )
    assert stored.key not in fixture.legacy.data


def test_iis_shared_pointer_rejects_cross_workspace_runtime(tmp_path):
    fixture = RuntimeFixture(tmp_path, workspace_id=7)
    stored = fixture.runtime.storage.put(
        "iis-reports/" + "e" * 64 + "/original.pdf",
        b"%PDF-1.7-workspace-bound", "application/pdf",
    )
    bind_artifact_integrity_runtime(fixture.session, fixture.runtime)
    with pytest.raises(IISArtifactIntegrityError, match="workspace mismatch"):
        read_iis_artifact_bytes(
            stored.key, workspace_id=8, session=fixture.session,
            legacy_storage=fixture.legacy,
        )
