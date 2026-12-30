from io import BytesIO
import os
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.services.reporting_v2.renderers.reportlab_allocator_renderer import (
    ReportLabAllocatorPDFRenderer,
)
from app.services.reporting_v2.contracts.report_metadata import (
    ReportAudience,
    ReportClassification,
)


def _write_acceptance_pdf(filename: str, pdf_bytes: bytes) -> None:
    output_dir = os.getenv("TTL_REPORT_ACCEPTANCE_ARTIFACT_DIR")
    if not output_dir:
        return
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_bytes(pdf_bytes)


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



def test_native_allocator_renderer_embeds_artifact_integrity_verification_qr(sample_document):
    document = _allocator_document(sample_document)
    verification_ref = "d1b75f61-fbf9-4f66-9758-e8d9cf7eb6bf"
    verification_uri = (
        "https://www.tradingtruthlayer.com/verify/artifact/"
        f"{verification_ref}"
    )

    artifact = ReportLabAllocatorPDFRenderer().render_with_verification(
        document,
        verification_uri=verification_uri,
        verification_ref=verification_ref,
        verification_kind="REPORT_ARTIFACT",
    )

    reader = PdfReader(BytesIO(artifact.content), strict=True)
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "VERIFY REPORT AUTHENTICITY" in extracted
    assert verification_ref in extracted
    assert verification_uri in extracted
    assert "Ed25519" in extracted
    assert artifact.sha256
    assert artifact.byte_length == len(artifact.content)
    _write_acceptance_pdf("reporting-v2-native-allocator-sample.pdf", artifact.content)


def test_allocator_semantic_status_display_preserves_opaque_identifiers():
    from app.services.reporting_v2.renderers.reportlab_allocator_renderer import (
        _display_semantic_codes,
    )

    narrative = (
        "Verification posture: ESTABLISHMENT_READY. "
        "Historical state: NOT_ESTABLISHED. "
        "Ticker XAU_USD is a source identifier."
    )
    displayed = _display_semantic_codes(narrative)

    assert "Establishment Ready" in displayed
    assert "Not Established" in displayed
    assert "ESTABLISHMENT_READY" not in displayed
    assert "NOT_ESTABLISHED" not in displayed
    assert "XAU_USD" in displayed

@pytest.mark.parametrize(
    "artifact_type",
    (
        "VERIFICATION_CERTIFICATE",
        "INSTITUTIONAL_CLAIM_REPORT",
        "ALLOCATOR_DUE_DILIGENCE_REPORT",
        "INVESTIGATION_REPORT_PROJECTION",
    ),
)
def test_native_ptl_renderer_generates_valid_pdf_for_each_ptl_artifact_type(sample_document, artifact_type):
    from app.services.reporting_v2.renderers.reportlab_allocator_renderer import ReportLabPTLPDFRenderer

    source = _allocator_document(sample_document)
    metadata = source.metadata.model_copy(update={
        "report_id": f"PTL-{artifact_type}-TEST-001",
        "report_type": artifact_type,
        "title": f"{artifact_type.replace('_', ' ').title()} — internal preview",
    })
    document = source.model_copy(update={"metadata": metadata})

    artifact = ReportLabPTLPDFRenderer().render(document)
    reader = PdfReader(BytesIO(artifact.content), strict=True)
    extracted = "\\n".join(page.extract_text() or "" for page in reader.pages)

    assert artifact.content.startswith(b"%PDF-")
    assert artifact.media_type == "application/pdf"
    assert artifact.renderer_id == "reportlab-platypus"
    assert artifact.layout_id == document.layout_id
    assert artifact.layout_version == document.layout_version
    assert artifact.sha256
    assert artifact.byte_length == len(artifact.content)
    assert reader.metadata.title == document.metadata.title
    assert document.metadata.report_type in extracted or document.metadata.title in extracted


@pytest.mark.parametrize(
    ("verification_kind", "expected_title", "expected_reference_label"),
    (
        ("REPORT_ARTIFACT", "VERIFY REPORT AUTHENTICITY", "Artifact reference"),
        ("TVS_CLAIM", "Canonical TVS verification", "TVS certificate reference"),
        ("PUBLIC_REPORT_V2", "PUBLIC REPORT VERIFICATION V2", "RPT2 report reference"),
    ),
)
def test_native_ptl_renderer_preserves_all_verification_qr_presentations(
    sample_document, verification_kind, expected_title, expected_reference_label
):
    from app.services.reporting_v2.renderers.reportlab_allocator_renderer import ReportLabPTLPDFRenderer

    document = _allocator_document(sample_document)
    verification_ref = f"{verification_kind}-TEST-0001"
    verification_uri = f"https://www.tradingtruthlayer.com/verify/{verification_kind.lower()}/{verification_ref}"

    artifact = ReportLabPTLPDFRenderer().render_with_verification(
        document,
        verification_uri=verification_uri,
        verification_ref=verification_ref,
        verification_kind=verification_kind,
    )
    reader = PdfReader(BytesIO(artifact.content), strict=True)
    extracted = "\\n".join(page.extract_text() or "" for page in reader.pages)

    assert artifact.content.startswith(b"%PDF-")
    assert expected_title in extracted
    assert expected_reference_label in extracted
    assert verification_ref in extracted
    assert verification_uri in extracted
    assert artifact.sha256
    assert artifact.byte_length == len(artifact.content)



def test_renderer_value_formatter_humanizes_statuses_and_timestamps_without_inventing_timezone():
    from app.services.reporting_v2.renderers.reportlab_allocator_renderer import _value_text

    rendered = _value_text({
        "observed_start": "2026-10-21T04:28:00Z",
        "observed_end": "2026-10-21T11:28:00Z",
        "provenance_status": "CURRENT_HASH_MATCH",
        "source_reference": "CLAIM_SOURCE_059_V1",
    })

    assert "21 October 2026, 04:28:00 UTC" in rendered
    assert "21 October 2026, 11:28:00 UTC" in rendered
    assert "Current source hash verified" in rendered
    assert "CLAIM_SOURCE_059_V1" in rendered
    assert "{" not in rendered and "}" not in rendered

    assert _value_text("2026-10-21T04:28:00") == "Timezone not provided by source"
    assert _value_text("NO_CURRENT_HASH_MATCH") == "No current hash-matched snapshot available"
