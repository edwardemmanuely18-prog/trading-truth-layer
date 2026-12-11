from __future__ import annotations

import io

import pytest
import struct
import zlib
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.services.artifact_integrity_v2.content_adapters import ContentAdapterError, ContentSecurityError, PdfAdapter


def _pdf(text="Institutional evidence statement"):
    output = io.BytesIO()
    page = canvas.Canvas(output, pagesize=(612, 792))
    page.setTitle("TTL test report")
    page.drawString(72, 720, text)
    page.showPage()
    page.drawString(72, 720, "Second page")
    page.save()
    return output.getvalue()


def test_pdf_adapter_extracts_pages_text_metadata_and_components():
    result = PdfAdapter().inspect(_pdf(), "application/pdf", "report.pdf")
    assert result.format_family == "PDF"
    assert result.page_count == 2
    assert result.extracted_text_characters > 0
    assert len([c for c in result.components if c.component_type == "PDF_PAGE"]) == 2
    assert b"Institutional evidence statement" in result.canonical_snapshot_bytes
    assert b"ttl test report" in result.canonical_snapshot_bytes.lower()


def test_pdf_adapter_rejects_mime_signature_mismatch():
    with pytest.raises(ContentAdapterError, match="signature"):
        PdfAdapter().inspect(b"not pdf", "application/pdf", "bad.pdf")


def test_pdf_adapter_enforces_input_limit():
    from app.services.artifact_integrity_v2.content_adapters import AdapterLimits
    with pytest.raises(ContentSecurityError, match="input byte limit"):
        PdfAdapter(AdapterLimits(max_input_bytes=8)).inspect(_pdf(), "application/pdf", "large.pdf")


def test_pdf_adapter_fingerprints_embedded_image_assets():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress((b"\x00" + bytes([220, 30, 40]) * 8) * 8))
           + chunk(b"IEND", b""))
    image_buffer = io.BytesIO(png)
    output = io.BytesIO()
    page = canvas.Canvas(output)
    page.drawImage(ImageReader(image_buffer), 40, 40, width=80, height=80)
    page.save()
    result = PdfAdapter().inspect(output.getvalue(), "application/pdf", "image-report.pdf")
    images = [component for component in result.components if component.component_type == "PDF_IMAGE"]
    assert len(images) == 1
    assert images[0].byte_length > 0
    assert result.coverage_complete is True
