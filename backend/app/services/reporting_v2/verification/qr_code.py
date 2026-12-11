"""Offline SVG QR generation for controlled, authenticated report verification links.

The QR is generated locally and embedded in the PDF. No third-party QR endpoint,
analytics service or remote asset is contacted.
"""
from __future__ import annotations

import base64
from io import BytesIO


class QRCodeDependencyError(RuntimeError):
    """Raised when the optional pure-Python qrcode dependency is unavailable."""


def qr_svg_data_uri(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("verification URI must be a non-empty string")
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_Q
        from qrcode.image.svg import SvgPathImage
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise QRCodeDependencyError(
            "The qrcode package is required for IIS verification QR generation. "
            "Install it in the backend environment with: python -m pip install 'qrcode>=7.4,<9'."
        ) from exc

    qr = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_Q,
        box_size=8,
        border=4,
    )
    qr.add_data(value.strip())
    qr.make(fit=True)
    image = qr.make_image(
        image_factory=SvgPathImage,
        fill_color="#14243a",
        back_color="#ffffff",
    )
    buffer = BytesIO()
    image.save(buffer)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


__all__ = ["QRCodeDependencyError", "qr_svg_data_uri"]
