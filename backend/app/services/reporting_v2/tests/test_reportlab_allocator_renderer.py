from io import BytesIO

import pytest
from pypdf import PdfReader

from app.services.reporting_v2.renderers.reportlab_allocator_renderer import (
    ReportLabAllocatorPDFRenderer,
)
from app.services.reporting_v2.contracts.report_metadata import (
    ReportAudience,
    ReportClassification,
)


def _allocator_document(sample_document):
    metadata = sample_document.metadata.model_copy(update={
        "report_id": "PTL-ALLOCATOR-TEST-001",
        "report_type": "ALLOCATOR_DUE_DILIGENCE_REPORT",
        "domain": "PUBLIC_TRUST_LAYER",
        "title": "Allocator Due-Diligence Report — Meridian Crown Capital Partners",
        "subtitle": "Internal preview for institutional review",
        "classification": ReportClassification.CONFIDENTIAL,
        "intended_audience": ReportAudience.ALLOCATOR,
        "purpose": "Evaluate the explicitly selected canonical claim versions.",
        "tags": ("PTL", "INTERNAL_PREVIEW"),
    })
    return sample_document.model_copy(update={
        "metadata": metadata,
        "include_cover": True,
        "include_contents": True,
        "footer_note": "INTERNAL PREVIEW — NOT PUBLISHED — NO EXTERNAL ACCESS",
    })


def test_native_allocator_renderer_emits_parseable_pdf_with_lineage(sample_document):
    document = _allocator_document(sample_document)
    artifact = ReportLabAllocatorPDFRenderer().render(document)

    reader = PdfReader(BytesIO(artifact.content), strict=True)
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)

    assert artifact.content.startswith(b"%PDF-")
    assert artifact.media_type == "application/pdf"
    assert artifact.file_name == "PTL-ALLOCATOR-TEST-001_v1.0.0.pdf"
    assert artifact.renderer_id == "reportlab-platypus"
    assert artifact.renderer_version == "1.0.0"
    assert artifact.sha256
    assert artifact.byte_length == len(artifact.content)
    assert reader.metadata.title == document.metadata.title
    assert "Allocator Due-Diligence Report" in extracted
    assert "Executive Summary" in extracted
    assert "Detailed Assessment" in extracted
    assert "Source register and lineage" in extracted
    assert "iis:case-001" in extracted
    assert "registry:evidence-001" in extracted
    assert "method:review" in extracted
    assert "INTERNAL PREVIEW" in extracted


def test_native_allocator_renderer_embeds_public_report_v2_verification_locator(sample_document):
    document = _allocator_document(sample_document)
    verification_uri = (
        "https://www.tradingtruthlayer.com/verify/report/RPT2-TEST-0001"
        "?version=1"
    )
    verification_ref = "RPT2-TEST-0001"

    artifact = ReportLabAllocatorPDFRenderer().render_with_verification(
        document,
        verification_uri=verification_uri,
        verification_ref=verification_ref,
    )

    reader = PdfReader(BytesIO(artifact.content), strict=True)
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)

    assert artifact.content.startswith(b"%PDF-")
    assert "PUBLIC REPORT VERIFICATION V2" in extracted
    assert verification_ref in extracted
    assert verification_uri in extracted
    normalized_text = " ".join(extracted.lower().split())
    assert "the locator resolves only after independent report publication approval" in normalized_text


def test_native_allocator_renderer_rejects_unavailable_layout_version(sample_document):
    document = _allocator_document(sample_document).model_copy(
        update={"layout_version": "99.0.0"}
    )
    with pytest.raises(ValueError, match="unsupported layout version"):
        ReportLabAllocatorPDFRenderer().render(document)


def test_native_allocator_renderer_requires_verification_uri_and_reference_together(sample_document):
    document = _allocator_document(sample_document)
    with pytest.raises(ValueError, match="supplied together"):
        ReportLabAllocatorPDFRenderer().render(
            document,
            verification_uri="https://www.tradingtruthlayer.com/verify/report/RPT2-TEST-0001",
        )
