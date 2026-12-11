"""PDF post-processing for cross-reference page numbers in the contents list.

Chromium preserves in-document link destinations but does not paint target-counter()
page references into flow content. This module resolves those destinations from the
PDF link annotations and paints the actual page numbers into the reserved contents
column. It does not rewrite report data or alter artifact identity metadata.
"""
from __future__ import annotations

from io import BytesIO
from typing import Any


class PDFPostProcessingDependencyError(RuntimeError):
    """Raised when the pinned PDF post-processing libraries are unavailable."""


def _named_destination_page(reader: Any, name: Any) -> int | None:
    """Resolve a PDF named destination to a zero-based page index.

    Chromium can emit internal links using a named destination string or PDF
    name object instead of an explicit ``[page, /Fit]`` destination array.
    ``PdfReader.get_page_number`` expects a page reference, not the first
    character of that destination name, so resolve it through the document's
    named-destination tree first.
    """
    key = str(name).strip()
    if not key:
        return None
    candidates = [key]
    if key.startswith("/"):
        candidates.append(key[1:])
    else:
        candidates.append("/" + key)

    try:
        named_destinations = reader.named_destinations
    except (AttributeError, TypeError, ValueError, KeyError):
        return None

    destination = None
    for candidate in candidates:
        destination = named_destinations.get(candidate)
        if destination is not None:
            break
    if destination is None:
        return None
    try:
        page_number = reader.get_destination_page_number(destination)
        return int(page_number) if page_number is not None else None
    except (AttributeError, TypeError, ValueError, IndexError, KeyError):
        return None


def _internal_destination_page(reader: Any, annotation: Any) -> int | None:
    obj = annotation.get_object()
    destination = obj.get("/Dest")
    if destination is None:
        action = obj.get("/A")
        if action is not None:
            action = action.get_object()
            if str(action.get("/S") or "") == "/GoTo":
                destination = action.get("/D")
    if destination is None:
        return None

    # Resolve indirect destination objects before inspecting their shape.
    if hasattr(destination, "get_object"):
        destination = destination.get_object()

    # PDF named destinations may be represented by either a text string or a
    # name object. These are keys into the catalog's named-destination tree.
    if isinstance(destination, str):
        return _named_destination_page(reader, destination)

    # Explicit destinations are arrays whose first item is the target page
    # reference. Keep support for Chromium/ReportLab's direct page-array form.
    if isinstance(destination, (list, tuple)):
        if not destination:
            return None
        page_reference = destination[0]
        if isinstance(page_reference, str):
            return _named_destination_page(reader, page_reference)
        try:
            return int(reader.get_page_number(page_reference))
        except (AttributeError, TypeError, ValueError, IndexError, KeyError):
            return None

    # pypdf Destination instances are supported by this dedicated resolver.
    try:
        page_number = reader.get_destination_page_number(destination)
        return int(page_number) if page_number is not None else None
    except (AttributeError, TypeError, ValueError, IndexError, KeyError):
        return None


def add_contents_page_references(
    pdf_bytes: bytes,
    *,
    contents_start_page: int,
    contents_page_limit: int = 8,
) -> bytes:
    """Paint resolved page references in the initial contents pages.

    ``contents_start_page`` is zero-based and is derived from the immutable
    document contract (cover present => page 2, otherwise page 1). Contents pages
    are contiguous and end at the first page with no internal section links.
    """
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("PDF post-processing requires a valid PDF byte stream")
    try:
        from pypdf import PdfReader, PdfWriter
        from reportlab.lib.colors import HexColor, white
        from reportlab.pdfgen import canvas
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise PDFPostProcessingDependencyError(
            "The pypdf package is required to add resolved contents page references. "
            "Install the pinned backend requirement with: python -m pip install pypdf==5.9.0"
        ) from exc

    reader = PdfReader(BytesIO(pdf_bytes), strict=True)
    if contents_start_page < 0 or contents_start_page >= len(reader.pages):
        return pdf_bytes

    overlays: dict[int, list[tuple[float, float, str, float]]] = {}
    for page_index in range(contents_start_page, min(len(reader.pages), contents_start_page + contents_page_limit)):
        page = reader.pages[page_index]
        internal_links: list[tuple[float, float, float, int]] = []
        for reference in page.get("/Annots", []) or []:
            annotation = reference.get_object()
            if str(annotation.get("/Subtype") or "") != "/Link":
                continue
            target_page = _internal_destination_page(reader, reference)
            rectangle = annotation.get("/Rect")
            if target_page is None or rectangle is None:
                continue
            x0, y0, x1, y1 = [float(value) for value in rectangle]
            internal_links.append((y1, x0, x1, target_page))

        if not internal_links:
            # The contents section has ended. Do not inspect later narrative links.
            break

        # Top-to-bottom order matches the ordered section links authored in the HTML.
        for y_top, x_left, x_right, target_page in sorted(internal_links, key=lambda item: (-item[0], item[1])):
            page_label = f"p. {target_page + 1}"
            overlays.setdefault(page_index, []).append((x_right, (y_top + 2.0), page_label, max(18.0, x_right - x_left)))

    if not overlays:
        return pdf_bytes

    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    for page_index, marks in overlays.items():
        page = writer.pages[page_index]
        width = float(page.mediabox.width)
        height = float(page.mediabox.height)
        buffer = BytesIO()
        overlay = canvas.Canvas(buffer, pagesize=(width, height), pageCompression=1)
        overlay.setFont("Helvetica", 7.5)
        overlay.setFillColor(white)
        for x_right, y_top, label, row_width in marks:
            # Cover the neutral placeholder in the right-aligned contents column.
            box_width = 24.0
            x = min(width - 34.0, max(18.0, x_right - box_width - 2.5))
            y = max(8.0, min(height - 10.0, y_top - 12.5))
            overlay.rect(x, y - 2.0, box_width + 4.0, 12.0, fill=1, stroke=0)
            overlay.setFillColor(HexColor("#64748b"))
            overlay.drawRightString(x + box_width + 1.0, y + 1.0, label)
            overlay.setFillColor(white)
        overlay.save()
        buffer.seek(0)
        overlay_reader = PdfReader(buffer, strict=True)
        page.merge_page(overlay_reader.pages[0])

    result = BytesIO()
    writer.write(result)
    processed = result.getvalue()
    if not processed.startswith(b"%PDF-"):
        raise RuntimeError("PDF contents page-number post-processing returned an invalid PDF")
    return processed



def add_page_frames(
    pdf_bytes: bytes,
    *,
    inset_points: float = 20.0,
    vertical_clearance_points: float = 2.0,
    stroke_width: float = 0.65,
    color: str = "#cbd3df",
    radius_points: float = 6.0,
) -> bytes:
    """Draw a restrained perimeter frame in each page's reserved print margins.

    Frames are added as an underlay, not as a fixed HTML element. This keeps
    page-frame geometry independent of the printable content box and prevents
    borders from crossing report text, tables or evidence cards. The horizontal
    inset remains unchanged; ``vertical_clearance_points`` adds a small extra
    top/bottom inset to separate the frame from the running header and footer.
    The function preserves the document catalog, links, outlines and existing
    page content.
    """
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("PDF page framing requires a valid PDF byte stream")
    if inset_points < 0 or vertical_clearance_points < 0 or stroke_width <= 0 or radius_points < 0:
        raise ValueError("page-frame geometry values are invalid")
    try:
        from pypdf import PdfReader, PdfWriter
        from reportlab.lib.colors import HexColor
        from reportlab.pdfgen import canvas
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise PDFPostProcessingDependencyError(
            "The pypdf and reportlab packages are required to draw institutional PDF page frames."
        ) from exc

    reader = PdfReader(BytesIO(pdf_bytes), strict=True)
    if not reader.pages:
        return pdf_bytes

    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    for page in writer.pages:
        media_box = page.mediabox
        x0, y0 = float(media_box.left), float(media_box.bottom)
        width, height = float(media_box.width), float(media_box.height)
        # Preserve the existing horizontal inset and move only the top/bottom
        # edges inward by the small, explicit vertical clearance adjustment.
        vertical_inset_points = inset_points + vertical_clearance_points
        frame_width = width - (2 * inset_points)
        frame_height = height - (2 * vertical_inset_points)
        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("page-frame inset leaves no drawable page area")

        buffer = BytesIO()
        overlay = canvas.Canvas(buffer, pagesize=(width, height), pageCompression=1)
        overlay.setStrokeColor(HexColor(color))
        overlay.setLineWidth(stroke_width)
        overlay.roundRect(
            x0 + inset_points,
            y0 + vertical_inset_points,
            frame_width,
            frame_height,
            min(radius_points, frame_width / 20, frame_height / 20),
            stroke=1,
            fill=0,
        )
        overlay.save()
        buffer.seek(0)
        overlay_reader = PdfReader(buffer, strict=True)
        page.merge_page(overlay_reader.pages[0], over=False)

    result = BytesIO()
    writer.write(result)
    framed = result.getvalue()
    if not framed.startswith(b"%PDF-"):
        raise RuntimeError("Institutional page-frame post-processing returned an invalid PDF")
    return framed

def add_pdf_metadata(
    pdf_bytes: bytes,
    *,
    title: str,
    author: str,
    subject: str,
    keywords: str,
) -> bytes:
    """Set standard PDF document information without changing report content.

    This writes only descriptive document metadata. The immutable artifact digest
    is computed later by the artifact storage service over the final PDF bytes.
    """
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("PDF metadata processing requires a valid PDF byte stream")
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise PDFPostProcessingDependencyError(
            "The pypdf package is required to set PDF document metadata. "
            "Install the pinned backend requirement with: python -m pip install pypdf==5.9.0"
        ) from exc

    reader = PdfReader(BytesIO(pdf_bytes), strict=True)
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    writer.add_metadata({
        "/Title": title[:300],
        "/Author": author[:200],
        "/Subject": subject[:500],
        "/Keywords": keywords[:2000],
        "/Creator": "Trading Truth Layer — Institutional Reporting Framework",
        "/Producer": "Trading Truth Layer Reporting V2 / Chromium PDF renderer",
    })
    result = BytesIO()
    writer.write(result)
    processed = result.getvalue()
    if not processed.startswith(b"%PDF-"):
        raise RuntimeError("PDF metadata post-processing returned an invalid PDF")
    return processed


__all__ = ["PDFPostProcessingDependencyError", "add_contents_page_references", "add_page_frames", "add_pdf_metadata"]
