"""Canonical QR rendering for published V2 non-claim report identities.

A QR is only a locator. The public report page re-resolves publication state
and AIV2 proof on every request; the QR itself is not a cryptographic proof
and never grants document access.
"""
from __future__ import annotations

from io import BytesIO

import qrcode
from qrcode.constants import ERROR_CORRECT_H

from .verification_urls import build_public_report_verification_url


class PublicReportVerificationQRError(ValueError):
    """The configured V2 report origin or report identity is invalid."""


def build_public_report_verification_qr_png(public_origin: str, report_id: str) -> bytes:
    """Render one high-error-correction QR to the canonical V2 report page."""
    try:
        verification_url = build_public_report_verification_url(public_origin, report_id)
        qr = qrcode.QRCode(
            version=None,
            error_correction=ERROR_CORRECT_H,
            box_size=10,
            border=4,
        )
        qr.add_data(verification_url)
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()
    except Exception as exc:
        if isinstance(exc, PublicReportVerificationQRError):
            raise
        raise PublicReportVerificationQRError(
            "The V2 public report verification QR could not be generated from the configured origin."
        ) from exc


__all__ = ["PublicReportVerificationQRError", "build_public_report_verification_qr_png"]
