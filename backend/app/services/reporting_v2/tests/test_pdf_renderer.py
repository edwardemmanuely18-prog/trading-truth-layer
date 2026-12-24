from io import BytesIO
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.services.reporting_v2.renderers import PDFRenderer
from app.services.reporting_v2.renderers.html_document import HTMLDocumentRenderer


def _valid_test_pdf() -> bytes:
    buffer = BytesIO()
    page = canvas.Canvas(buffer, pagesize=A4)
    page.drawString(48, 780, "Synthetic report page")
    page.showPage()
    page.save()
    return buffer.getvalue()


class FakePage:
    def __init__(self):
        self.html = None
        self.pdf_options = None
        self.media = None

    def set_content(self, html, wait_until):
        self.html = html
        self.wait_until = wait_until

    def emulate_media(self, media):
        self.media = media

    def pdf(self, **kwargs):
        from io import BytesIO
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        self.pdf_options = kwargs
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=A4)
        pdf.drawString(48, 800, "Synthetic renderer test PDF")
        pdf.save()
        return buffer.getvalue()


class FakeBrowserContext:
    def __init__(self, browser, options):
        self.browser = browser
        self.options = options
        self.closed = False

    def new_page(self):
        return self.browser.page

    def close(self):
        self.closed = True
        self.browser.events.append("context.close")


class FakeBrowser:
    def __init__(self, events=None):
        self.page = FakePage()
        self.closed = False
        self.events = events if events is not None else []
        self.context = None
        self.context_options = None

    def new_context(self, **kwargs):
        self.context_options = kwargs
        self.context = FakeBrowserContext(self, kwargs)
        return self.context

    def new_page(self, **kwargs):
        self.page_options = kwargs
        return self.page

    version = "Chromium Fixture 1.0"

    def close(self):
        self.closed = True
        self.events.append("browser.close")


class FakePlaywrightContext:
    def __init__(self):
        self.events = []
        self.browser = FakeBrowser(self.events)
        self.chromium = SimpleNamespace(launch=self.launch)
        self.launch_options = None

    def launch(self, **kwargs):
        self.launch_options = kwargs
        return self.browser


class FakePlaywrightManager:
    def __init__(self, context):
        self.context = context

    def __enter__(self):
        return self.context

    def __exit__(self, exc_type, exc, tb):
        self.context.events.append("playwright.exit")
        return False


def test_pdf_renderer_uses_chromium_adapter_and_closes_browser(sample_document):
    context = FakePlaywrightContext()
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))
    document = sample_document.model_copy(update={"include_contents": False})
    artifact = renderer.render(document)
    assert artifact.content.startswith(b"%PDF-")
    assert artifact.media_type == "application/pdf"
    assert artifact.sha256
    assert artifact.layout_version == "1.0.0"
    assert artifact.renderer_id == "playwright-html-pdf"
    assert "chromium=Chromium Fixture" in artifact.engine_version
    assert artifact.rendered_at.tzinfo is not None
    assert context.browser.closed is True
    assert context.events == ["context.close", "browser.close", "playwright.exit"]
    assert context.browser.context.closed is True
    assert context.browser.page.media == "print"
    assert context.launch_options["headless"] is True
    assert context.browser.context_options["viewport"] == {"width": 1240, "height": 1754}
    assert "java_script_enabled" not in context.browser.context_options
    assert context.launch_options["args"] == []
    assert "pageNumber" in context.browser.page.pdf_options["footer_template"]
    assert context.browser.page.pdf_options["outline"] is True
    assert context.browser.page.pdf_options["tagged"] is True


class FailingChromiumContext(FakePlaywrightContext):
    def __init__(self):
        self.events = []
        self.chromium = SimpleNamespace(launch=self.launch_failure)

    def launch_failure(self, **kwargs):
        raise RuntimeError("browser executable not installed")


def test_pdf_renderer_reports_missing_chromium_runtime(sample_document):
    import pytest
    from app.services.reporting_v2.renderers import PDFRendererRuntimeError

    context = FailingChromiumContext()
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))
    with pytest.raises(PDFRendererRuntimeError, match="headless-shell runtime"):
        renderer.render(sample_document)


def test_pdf_renderer_verification_mode_embeds_qr_and_retains_artifact_metadata(sample_document):
    context = FakePlaywrightContext()
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))
    document = sample_document.model_copy(update={"include_contents": False})
    artifact = renderer.render_with_verification(
        document,
        verification_uri="https://ttl.example/workspace/1/reporting-closure?verifyReport=RPT-1&verifyVersion=1&verifyArtifact=ART-1",
        verification_ref="ART-1",
    )
    assert artifact.content.startswith(b"%PDF-")
    assert 'class="cover-verification"' in context.browser.page.html
    assert "VERIFY REPORT AUTHENTICITY" in context.browser.page.html
    assert "Artifact reference: ART-1" in context.browser.page.html
    assert "report-artifact-verification" in context.browser.page.html
    assert "canonical TVS verification" not in context.browser.page.html


def test_pdf_renderer_tvs_claim_mode_keeps_claim_verification_scope(sample_document):
    context = FakePlaywrightContext()
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))
    document = sample_document.model_copy(update={"include_contents": False})
    artifact = renderer.render_with_verification(
        document,
        verification_uri="https://ttl.example/verify/claim/TVS2-61",
        verification_ref="TVS2-61",
        verification_kind="TVS_CLAIM",
    )
    assert artifact.content.startswith(b"%PDF-")
    assert "Canonical TVS verification" in context.browser.page.html
    assert "TVS certificate reference: TVS2-61" in context.browser.page.html
    assert "canonical-tvs-verification" in context.browser.page.html
    assert "VERIFY REPORT AUTHENTICITY" not in context.browser.page.html


def test_header_and_footer_rules_are_inset_from_frame_edges(sample_document):
    header = PDFRenderer._header_template(sample_document)
    footer = PDFRenderer._footer_template(sample_document)

    # The perimeter frame is inset 6 mm. Separator rules begin 16 mm from
    # each side, so they cannot intersect the frame's vertical edges.
    for template in (header, footer):
        assert "width:calc(100% - 32mm)" in template
        assert "margin:0 16mm" in template
        assert "box-sizing:border-box" in template
    assert "border-bottom:0.6px solid" in header
    assert "border-top:0.6px solid" in footer
    assert "padding:0 0 3.5mm" in header
    assert "padding:3.5mm 0 0" in footer



def test_pdf_keywords_follow_report_domain_and_type_not_a_hardcoded_domain(sample_document):
    from pypdf import PdfReader

    context = FakePlaywrightContext()
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))
    metadata = sample_document.metadata.model_copy(update={
        "domain": "PUBLIC_TRUST_LAYER",
        "report_type": "INSTITUTIONAL_CLAIM_REPORT",
        "tags": ("PTL", "INTERNAL_PREVIEW"),
    })
    document = sample_document.model_copy(update={
        "metadata": metadata,
        "include_contents": False,
    })

    artifact = renderer.render(document)
    reader = PdfReader(BytesIO(artifact.content), strict=True)
    keywords = reader.metadata.get("/Keywords", "")

    assert "Public Trust Layer" in keywords
    assert "Institutional Claim Report" in keywords
    assert "Institutional Investigation Centre" not in keywords



def test_pdf_renderer_uses_constrained_render_context_when_on_render(monkeypatch, sample_document):
    monkeypatch.setenv("RENDER", "true")
    context = FakePlaywrightContext()
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))

    artifact = renderer.render(sample_document.model_copy(update={"include_contents": False}))

    assert artifact.content.startswith(b"%PDF-")
    assert "--disable-gpu" in context.launch_options["args"]
    assert "--renderer-process-limit=1" in context.launch_options["args"]
    assert context.browser.context_options["java_script_enabled"] is False
    assert context.browser.context_options["service_workers"] == "block"
    assert context.browser.context.closed is True
    assert context.browser.closed is True


def test_pdf_renderer_keeps_explicit_launch_args(monkeypatch, sample_document):
    monkeypatch.setenv("RENDER", "true")
    context = FakePlaywrightContext()
    renderer = PDFRenderer(
        launch_args=["--custom-render-option"],
        playwright_factory=lambda: FakePlaywrightManager(context),
    )

    renderer.render(sample_document.model_copy(update={"include_contents": False}))

    assert context.launch_options["args"] == ["--custom-render-option"]



def test_pdf_renderer_always_closes_browser_when_context_close_raises(monkeypatch, sample_document):
    import pytest

    context = FakePlaywrightContext()

    def fail_context_close(self):
        self.closed = True
        self.browser.events.append("context.close")
        raise RuntimeError("context cleanup failed")

    monkeypatch.setattr(FakeBrowserContext, "close", fail_context_close)
    renderer = PDFRenderer(playwright_factory=lambda: FakePlaywrightManager(context))

    with pytest.raises(RuntimeError, match="context cleanup failed"):
        renderer.render(sample_document.model_copy(update={"include_contents": False}))

    assert context.browser.closed is True
    assert context.events == ["context.close", "browser.close", "playwright.exit"]



@pytest.mark.skipif(
    os.getenv("TTL_RUN_REAL_CHROMIUM_SAMPLE") != "true",
    reason="Real Chromium PDF sample is generated only in the browser-enabled CI workflow.",
)
def test_real_chromium_report_pdf_acceptance_artifact(sample_document):
    document = sample_document.model_copy(
        update={"include_cover": True, "include_contents": True}
    )
    verification_ref = "RPT-IIS-CI-ACCEPTANCE-0001"
    verification_uri = (
        "https://reports.example.test/verify/report/"
        f"{verification_ref}"
    )
    artifact = PDFRenderer().render_with_verification(
        document,
        verification_uri=verification_uri,
        verification_ref=verification_ref,
    )

    output_dir = os.getenv("TTL_REPORT_ACCEPTANCE_ARTIFACT_DIR")
    assert output_dir, "The real Chromium acceptance artifact directory must be configured."
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "reporting-v2-chromium-investigation-sample.pdf").write_bytes(
        artifact.content
    )

    # Chromium converts the locally generated SVG QR into PDF vector paths;
    # pypdf therefore does not expose it in page.images. Assert both QR image
    # nodes and the two distinct placements in the exact HTML sent to Chromium.
    html = HTMLDocumentRenderer().render_html(
        document,
        verification_uri=verification_uri,
        verification_ref=verification_ref,
    )
    assert 'class="cover-verification"' in html
    assert 'class="report-canonical-verification-qr"' in html
    assert html.count("data:image/svg+xml;base64,") >= 2

    reader = PdfReader(BytesIO(artifact.content), strict=True)
    assert artifact.content.startswith(b"%PDF-")
    assert len(reader.pages) >= 3
    cover_text = " ".join((reader.pages[0].extract_text() or "").split())
    final_text = reader.pages[-1].extract_text() or ""
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Institutional Investigation Report" in cover_text
    assert "VERIFY REPORT AUTHENTICITY" in html
    assert "VERIFY REPORT AUTHENTICITY" in final_text
    assert verification_ref in extracted

    def page_link_uris(page):
        uris = []
        for annotation_ref in page.get("/Annots", []):
            annotation = annotation_ref.get_object()
            action = annotation.get("/A")
            if action and action.get("/URI"):
                uris.append(str(action.get("/URI")))
        return uris

    assert verification_uri in page_link_uris(reader.pages[0])
    assert verification_uri in page_link_uris(reader.pages[-1])
