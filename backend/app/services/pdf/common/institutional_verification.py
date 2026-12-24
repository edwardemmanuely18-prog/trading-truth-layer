"""Canonical final-page verification presentation for ReportLab PDFs.

The QR is a locator to the TTL Report Registry. It is not a signature or a
cryptographic proof by itself; the authoritative registry page exposes the
registered SHA-256 digest for the exact stored PDF bytes.
"""
from __future__ import annotations

from html import escape
from io import BytesIO

import qrcode
from qrcode.constants import ERROR_CORRECT_H
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Flowable, KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from .institutional_sections import build_section_title
from .institutional_theme import BODY_STYLE, CAPTION_STYLE, CONTENT_WIDTH, SPACE_MD, TTL_BORDER


class _FixedVerificationQR(Flowable):
    """Draw a QR into a fixed flowable box without ReportLab image auto-expansion."""

    def __init__(self, value: str, size: float = 80) -> None:
        super().__init__()
        if not isinstance(value, str) or not value.strip():
            raise ValueError("verification URL must be a non-empty string")
        qr = qrcode.QRCode(
            version=None,
            error_correction=ERROR_CORRECT_H,
            box_size=8,
            border=4,
        )
        qr.add_data(value.strip())
        qr.make(fit=True)
        image = qr.make_image(fill_color="#14243a", back_color="#ffffff").convert("RGB")
        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        buffer.seek(0)
        self._buffer = buffer
        self._image = ImageReader(buffer)
        self.width = float(size)
        self.height = float(size)

    def draw(self) -> None:
        self.canv.drawImage(
            self._image,
            0,
            0,
            width=self.width,
            height=self.height,
            preserveAspectRatio=True,
            anchor="c",
            mask="auto",
        )


def build_verification_page(
    *,
    verification_url: str,
    report_id: str,
    report_title: str,
    report_version: str = "1.0",
) -> list:
    """Build the mandatory final verification page for a registered report."""
    if not isinstance(verification_url, str) or not verification_url.strip():
        raise ValueError("A canonical verification URL is required.")
    if not isinstance(report_id, str) or not report_id.strip():
        raise ValueError("A registered report ID is required.")
    if not isinstance(report_title, str) or not report_title.strip():
        raise ValueError("A report title is required.")

    qr = _FixedVerificationQR(verification_url.strip(), size=80)
    copy = [
        Paragraph("INDEPENDENT REPORT VERIFICATION", CAPTION_STYLE),
        Spacer(1, 5),
        Paragraph(
            "Scan this code to open the canonical TTL Report Registry record "
            "for this exact report artifact. The registry record identifies the "
            "stored PDF and displays its SHA-256 digest for local comparison.",
            BODY_STYLE,
        ),
        Spacer(1, 8),
        Paragraph(f"<b>Report reference:</b> {escape(report_id)}", BODY_STYLE),
        Paragraph(f"<b>Report version:</b> {escape(report_version)}", BODY_STYLE),
        Paragraph(f"<b>Report title:</b> {escape(report_title)}", BODY_STYLE),
        Paragraph(
            f'<b>Verification record:</b> <link href="{escape(verification_url, quote=True)}" '
            f'color="#1D4ED8">{escape(verification_url)}</link>',
            CAPTION_STYLE,
        ),
    ]
    panel = Table(
        [[qr, KeepTogether(copy)]],
        colWidths=[112, CONTENT_WIDTH - 112],
        hAlign="LEFT",
    )
    panel.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
        ("BOX", (0, 0), (-1, -1), 0.8, TTL_BORDER),
        ("LINEBEFORE", (1, 0), (1, -1), 0.8, TTL_BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 0), (0, 0), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))

    return [
        PageBreak(),
        *build_section_title("Independent report verification"),
        panel,
        Spacer(1, SPACE_MD),
        Paragraph(
            "<b>Integrity check:</b> compare the SHA-256 value shown on the "
            "canonical registry page with the PDF saved locally. A matching "
            "digest confirms that the downloaded bytes match the registered "
            "artifact. The QR code is a locator; it does not grant access or "
            "replace the registry's independent verification controls.",
            BODY_STYLE,
        ),
    ]


def append_verification_page(
    story: list,
    *,
    verification_url: str,
    report_id: str,
    report_title: str,
    report_version: str = "1.0",
) -> list:
    """Append the canonical verification page without changing report content."""
    story.extend(build_verification_page(
        verification_url=verification_url,
        report_id=report_id,
        report_title=report_title,
        report_version=report_version,
    ))
    return story


__all__ = ["build_verification_page", "append_verification_page"]
