from app.services.reporting_v2.renderers.renderer_interface import RenderedArtifact
from app.services.reporting_v2.renderers.service import ReportRenderService
from app.services.reporting_v2.storage import LocalArtifactStorage


class FakeRenderer:
    def render(self, document):
        return RenderedArtifact.create(
            content=b"%PDF-1.4 render-service-fixture",
            media_type="application/pdf",
            file_name="RPT-IIS-TEST-0001_v1.0.0.pdf",
            document=document,
        )


def test_render_service_persists_exact_artifact(sample_document, tmp_path):
    service = ReportRenderService(FakeRenderer(), LocalArtifactStorage(tmp_path))
    stored, rendered = service.render_and_store(sample_document)
    assert stored.sha256 == rendered.sha256
    assert stored.key == "reports/RPT-IIS-TEST-0001/1.0.0/RPT-IIS-TEST-0001_v1.0.0.pdf"
