"""Low-memory native PDF renderer for allocator due-diligence reports.

This renderer is deliberately limited to Render's 512 MiB production runtime.
It uses ReportLab directly and never starts Chromium or a browser subprocess.
The renderer consumes the same validated immutable ReportDocument contract as
the browser renderer, including its typed blocks and canonical source lineage.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from hashlib import sha1
from html import escape
from io import BytesIO
from importlib.metadata import PackageNotFoundError, version as package_version
import re
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    ListFlowable,
    ListItem,
    LongTable,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.tableofcontents import TableOfContents

from ..contracts.report_blocks import (
    AppendixBlock,
    BulletListBlock,
    CalloutBlock,
    ChartBlock,
    DividerBlock,
    FindingBlock,
    HeadingBlock,
    MarkdownBlock,
    MethodologyBlock,
    MetricGridBlock,
    ParagraphBlock,
    SemanticCodeValue,
    TableBlock,
    TimelineBlock,
)
from ..contracts.report_document import ReportDocument
from ..presentation import format_semantic_label, format_timestamp
from .renderer_interface import RenderedArtifact
from ..layouts import LAYOUTS
from ..validation.document_validator import assert_valid_document
from ..verification.presentation import VerificationKind, get_verification_presentation


INK = colors.HexColor("#17243A")
MUTED = colors.HexColor("#5C6878")
ACCENT = colors.HexColor("#1D4ED8")
ACCENT_PALE = colors.HexColor("#EAF1FF")
BORDER = colors.HexColor("#D9E0E8")
SURFACE = colors.HexColor("#F4F6F9")
WARNING = colors.HexColor("#FFF6D8")
SUCCESS = colors.HexColor("#EAF7EF")
RISK = colors.HexColor("#FDECEC")
WHITE = colors.white


def _rss_kib() -> int | None:
    try:
        with open("/proc/self/status", "r", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def _log(stage: str, started: float, *, artifact_type: str = "PTL_ARTIFACT", **fields: Any) -> None:
    try:
        from time import perf_counter
        print(
            "[PTL PERF]",
            {
                "stage": stage,
                "elapsed_ms": round((perf_counter() - started) * 1000.0, 3),
                "artifact_type": str(artifact_type).strip().upper(),
                "rss_kib": _rss_kib(),
                **fields,
            },
            flush=True,
        )
    except Exception:
        pass


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()["BodyText"]
    return {
        "body": ParagraphStyle(
            "TTLBody", parent=base, fontName="Helvetica", fontSize=8.6,
            leading=12.2, textColor=INK, spaceAfter=5, allowWidows=0, allowOrphans=0,
        ),
        "small": ParagraphStyle(
            "TTLSmall", parent=base, fontName="Helvetica", fontSize=7.2,
            leading=9.5, textColor=MUTED, spaceAfter=2,
        ),
        "title": ParagraphStyle(
            "TTLTitle", parent=base, fontName="Helvetica-Bold", fontSize=23,
            leading=28, textColor=INK, spaceAfter=10,
        ),
        "subtitle": ParagraphStyle(
            "TTLSubtitle", parent=base, fontName="Helvetica", fontSize=11,
            leading=15, textColor=MUTED, spaceAfter=12,
        ),
        "section": ParagraphStyle(
            "TTLSection", parent=base, fontName="Helvetica-Bold", fontSize=14,
            leading=18, textColor=INK, spaceBefore=11, spaceAfter=6, keepWithNext=True,
        ),
        "subsection": ParagraphStyle(
            "TTLSubsection", parent=base, fontName="Helvetica-Bold", fontSize=10.5,
            leading=14, textColor=INK, spaceBefore=7, spaceAfter=4, keepWithNext=True,
        ),
        "minor": ParagraphStyle(
            "TTLMinor", parent=base, fontName="Helvetica-Bold", fontSize=9,
            leading=12, textColor=INK, spaceBefore=5, spaceAfter=3, keepWithNext=True,
        ),
        "callout_title": ParagraphStyle(
            "TTLCalloutTitle", parent=base, fontName="Helvetica-Bold", fontSize=8.7,
            leading=11, textColor=INK, spaceAfter=3,
        ),
        "table_header": ParagraphStyle(
            "TTLTableHeader", parent=base, fontName="Helvetica-Bold", fontSize=7.5,
            leading=9, textColor=WHITE,
        ),
        "table_cell": ParagraphStyle(
            "TTLTableCell", parent=base, fontName="Helvetica", fontSize=7.1,
            leading=8.8, textColor=INK, spaceAfter=0, splitLongWords=1, wordWrap="CJK",
        ),
        "toc": ParagraphStyle(
            "TTLTOC", parent=base, fontName="Helvetica", fontSize=8.5,
            leading=12, textColor=INK, leftIndent=5, firstLineIndent=0, spaceBefore=3,
        ),
        "cover_label": ParagraphStyle(
            "TTLCoverLabel", parent=base, fontName="Helvetica-Bold", fontSize=8,
            leading=10, textColor=ACCENT, spaceAfter=9,
        ),
    }


def _display_semantic_codes(value: str) -> str:
    """Humanise known status codes while preserving opaque IDs and symbols."""
    semantic_codes = {
        "ESTABLISHMENT_READY",
        "NOT_ESTABLISHED",
        "GENERATED_INTERNAL_PREVIEW",
        "NOT_APPROVED_FOR_PUBLICATION",
        "SOURCE_UNAVAILABLE",
        "NOT_CLASSIFIED_BY_PTL",
        "TVS_V1",
        "TVS_V2",
        "NO_CURRENT_HASH_MATCH",
        "NOT_ASSESSED",
        "NOT_SUPPORTED",
        "CURRENT_HASH_MATCH",
        "DOMAIN_PILLAR",
        "CROSS_PILLAR_SYNTHESIS",
        "REQUIRES_PROFILE_ALIGNMENT",
        "PROVISIONAL_PENDING_PROFILE_ALIGNMENT",
        "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED",
        "LEGACY_HASH_UNVERIFIED",
        "DRAFT",
        "UNRESOLVED_MAPPING",
        "FUTURE_EFFECTIVE",
        "EFFECTIVE_DATED",
        "EXPLICIT_TIMEZONE_NORMALIZED_TO_UTC",
        "NOT_REPORTED",
        "NOT_EVALUATED",
        "NOT_APPLICABLE",
        "SOURCE_REPORTED",
        "CONFIGURED_NOT_OBSERVED",
    }
    raw = str(value or "")
    return re.sub(
        r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b",
        lambda match: format_semantic_label(match.group(0))
        if match.group(0) in semantic_codes else match.group(0),
        raw,
    )

def _markdown_markup(value: str) -> str:
    safe = escape(_display_semantic_codes(_humanize_timestamp_tokens(str(value or ""))))
    safe = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", safe)
    safe = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", safe)
    return safe.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")


def _humanize_timestamp_tokens(value: str) -> str:
    """Format ISO timestamps/dates only when their source timezone is explicit."""
    timestamp_pattern = re.compile(
        r"(?<![0-9])\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?(?![A-Za-z0-9])"
    )

    def replace_timestamp(match: re.Match[str]) -> str:
        raw = match.group(0)
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return "Timezone not provided by source"
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return "Timezone not provided by source"
        return format_timestamp(parsed)

    value = timestamp_pattern.sub(replace_timestamp, value)
    date_pattern = re.compile(r"(?<![0-9])\d{4}-\d{2}-\d{2}(?![0-9T])")
    def replace_date(match: re.Match[str]) -> str:
        try:
            parsed_date = date.fromisoformat(match.group(0))
        except ValueError:
            return match.group(0)
        return parsed_date.strftime("%d %B %Y")
    return date_pattern.sub(replace_date, value)


def _value_text(value: Any, *, depth: int = 0) -> str:
    """Render typed values without leaking raw Python dictionaries or ISO timestamps."""
    if value is None:
        return "Not supplied"
    if isinstance(value, SemanticCodeValue):
        return format_semantic_label(value.code)
    if isinstance(value, datetime):
        return format_timestamp(value) if value.tzinfo is not None and value.utcoffset() is not None else "Timezone not provided by source"
    if isinstance(value, date):
        return value.strftime("%d %B %Y")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if depth > 3:
        return "Structured source detail retained in the provenance record"
    if isinstance(value, Mapping):
        parts = [
            f"{format_semantic_label(str(key))}: {_value_text(item, depth=depth + 1)}"
            for key, item in list(value.items())[:24]
            if item not in (None, "", [], {})
        ]
        return "; ".join(parts) if parts else "Not supplied"
    if isinstance(value, (list, tuple, set)):
        parts = [
            _value_text(item, depth=depth + 1)
            for item in list(value)[:24]
            if item not in (None, "", [], {})
        ]
        return "; ".join(part for part in parts if part) if parts else "Not supplied"
    if isinstance(value, str):
        return _display_semantic_codes(_humanize_timestamp_tokens(value))
    return str(value)


class _VerificationQR(Flowable):
    """Small, vector QR locator embedded in the final signed PDF."""

    def __init__(self, value: str, size: float = 34 * mm):
        super().__init__()
        self.value = value
        self.width = size
        self.height = size
        self._widget = QrCodeWidget(value)

    def draw(self) -> None:
        x0, y0, x1, y1 = self._widget.getBounds()
        source_width = max(float(x1 - x0), 1.0)
        source_height = max(float(y1 - y0), 1.0)
        # ReportLab's renderPDF.draw expects a Drawing, not a bare Widget.
        # Add the QR widget to a drawing sized to the widget's natural bounds;
        # then scale that drawing to the requested flowable dimensions.
        from reportlab.graphics.shapes import Drawing

        drawing = Drawing(source_width, source_height)
        drawing.add(self._widget)
        self.canv.saveState()
        self.canv.scale(self.width / source_width, self.height / source_height)
        renderPDF.draw(drawing, self.canv, 0, 0)
        self.canv.restoreState()


class _ClaimHeaderMarker(Flowable):
    """Update the claim context used by the running header before a new chapter page."""

    def __init__(self, document: "_TTLDocument", label: str | None):
        super().__init__()
        self.document = document
        self.label = label
        self.width = 0
        self.height = 0

    def wrap(self, available_width: float, available_height: float) -> tuple[float, float]:
        return 0, 0

    def draw(self) -> None:
        self.document._active_claim_header = self.label
        if self.label:
            self.canv.saveState()
            self.canv.setFillColor(MUTED)
            self.canv.setFont("Helvetica-Bold", 6.2)
            self.canv.drawString(16 * mm, A4[1] - 20.5 * mm, self.label[:115])
            self.canv.restoreState()


class _TTLDocument(BaseDocTemplate):
    def __init__(self, buffer: BytesIO, *, title: str, classification: str, footer: str):
        self._report_title = title
        self._classification = classification
        self._footer = footer
        self._active_claim_header: str | None = None
        self._toc_keys: set[str] = set()
        self._toc_index = 0
        super().__init__(
            buffer,
            pagesize=A4,
            leftMargin=16 * mm,
            rightMargin=16 * mm,
            topMargin=22 * mm,
            bottomMargin=18 * mm,
        )
        frame = Frame(
            self.leftMargin, self.bottomMargin, self.width, self.height,
            id="ttl-frame", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
        )
        self.addPageTemplates([PageTemplate(id="ttl", frames=[frame], onPage=self._on_page)])

    def _on_page(self, canvas: Any, doc: Any) -> None:
        canvas.saveState()
        page_width, page_height = A4
        canvas.setTitle(self._report_title)
        canvas.setAuthor("Trading Truth Layer")
        canvas.setSubject("Internal PTL artifact preview")
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.55)
        canvas.roundRect(6 * mm, 6 * mm, page_width - 12 * mm, page_height - 12 * mm, 2 * mm, stroke=1, fill=0)
        if doc.page > 1:
            canvas.setFillColor(MUTED)
            canvas.setFont("Helvetica-Bold", 7)
            canvas.drawString(16 * mm, page_height - 12 * mm, "TRADING TRUTH LAYER")
            canvas.setFont("Helvetica", 7)
            canvas.drawRightString(page_width - 16 * mm, page_height - 12 * mm, self._classification)
            if self._active_claim_header:
                canvas.setFont("Helvetica-Bold", 6.2)
                canvas.drawString(16 * mm, page_height - 17 * mm, self._active_claim_header[:115])
            canvas.setStrokeColor(BORDER)
            canvas.line(16 * mm, page_height - 14 * mm, page_width - 16 * mm, page_height - 14 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica", 6.8)
        canvas.drawString(16 * mm, 11 * mm, self._footer[:120])
        canvas.drawRightString(page_width - 16 * mm, 11 * mm, f"{doc.page}")
        canvas.restoreState()

    def beforeDocument(self) -> None:
        self._active_claim_header = None
        # multiBuild lays out the document more than once. ReportLab requires
        # TOC notifications on every pass; reset pass-local outline tracking
        # while keeping bookmark keys deterministic for stable destinations.
        self._toc_keys.clear()
        self._toc_index = 0

    def afterFlowable(self, flowable: Any) -> None:
        if not isinstance(flowable, Paragraph):
            return
        style_name = getattr(flowable.style, "name", "")
        if style_name not in {"TTLSection", "TTLSubsection"}:
            return
        level = 0 if style_name == "TTLSection" else 1
        label = flowable.getPlainText()
        self._toc_index += 1
        key = "ttl-" + sha1(
            f"{level}:{self._toc_index}:{label}".encode("utf-8")
        ).hexdigest()[:16]
        if key not in self._toc_keys:
            self._toc_keys.add(key)
            self.canv.bookmarkPage(key)
            try:
                self.canv.addOutlineEntry(label[:120], key, level=level, closed=False)
            except (ValueError, KeyError):
                pass
        include_in_contents = bool(
            getattr(flowable, "_ttl_include_in_contents", style_name == "TTLSection")
        )
        if include_in_contents:
            self.notify("TOCEntry", (level, label, self.page, key))


class ReportLabPTLPDFRenderer:
    """Render governed PTL artifacts without Chromium or browser subprocesses."""

    def render(
        self,
        document: ReportDocument,
        *,
        verification_uri: str | None = None,
        verification_ref: str | None = None,
        verification_kind: VerificationKind = "REPORT_ARTIFACT",
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> RenderedArtifact:
        from time import perf_counter
        started = perf_counter()
        assert_valid_document(document)
        layout = LAYOUTS[document.layout_id]
        if document.layout_version != layout.layout_version:
            raise ValueError(
                f"unsupported layout version {document.layout_version!r} for {document.layout_id!r}; "
                f"available version is {layout.layout_version!r}"
            )
        if bool(verification_uri) != bool(verification_ref):
            raise ValueError("verification_uri and verification_ref must be supplied together")
        presentation = (
            get_verification_presentation(verification_kind)
            if verification_uri
            else None
        )
        styles = _styles()
        buffer = BytesIO()
        title = document.metadata.title
        classification = format_semantic_label(document.metadata.classification)
        footer = document.footer_note or document.metadata.report_id
        doc = _TTLDocument(buffer, title=title, classification=classification, footer=footer)
        story: list[Any] = []
        if document.include_cover:
            story.extend([
                Spacer(1, 14 * mm),
                Paragraph("TRADING TRUTH LAYER  /  INSTITUTIONAL ARTIFACT", styles["cover_label"]),
                Paragraph(escape(title), styles["title"]),
            ])
            if document.metadata.subtitle:
                story.append(Paragraph(escape(document.metadata.subtitle), styles["subtitle"]))
        banner_style = ParagraphStyle(
            "TTLPreviewBanner", parent=styles["body"], fontName="Helvetica-Bold",
            textColor=colors.HexColor("#8A5A00"), backColor=WARNING,
            borderColor=colors.HexColor("#E6C56B"), borderWidth=0.6,
            borderPadding=8, spaceBefore=4, spaceAfter=12,
        )
        if document.include_cover:
            story.append(Paragraph("INTERNAL PREVIEW ONLY — NOT PUBLISHED", banner_style))
        created = format_timestamp(document.metadata.created_at)
        if document.include_cover:
            metadata_rows = [
                ("Report reference", document.metadata.report_id),
                ("Report type", format_semantic_label(document.metadata.report_type)),
                ("Classification", classification),
                ("Intended audience", format_semantic_label(document.metadata.intended_audience)),
                ("Subject", document.metadata.subject or "Not supplied"),
                ("Issuer", document.metadata.issuer or "Trading Truth Layer"),
                ("Generated", created),
                ("Version", document.metadata.version),
            ]
            metadata_table = Table(
                [[Paragraph(f"<b>{escape(label)}</b>", styles["table_cell"]),
                  Paragraph(escape(str(value)), styles["table_cell"])] for label, value in metadata_rows],
                colWidths=[42 * mm, doc.width - 42 * mm],
                hAlign="LEFT",
            )
            metadata_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (0, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.45, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]))
            story.extend([metadata_table, Spacer(1, 12 * mm)])
            if document.metadata.purpose:
                story.append(Paragraph(f"<b>Purpose:</b> {escape(format_semantic_label(document.metadata.purpose))}", styles["body"]))
            # Use the same canonical QR locator on the cover and final page.
            # This is a locator only; the registry page supplies the artifact hash.
            if verification_uri and verification_ref and presentation:
                cover_copy = [
                    Paragraph(escape(verification_title or presentation.title), styles["callout_title"]),
                    Paragraph(escape(verification_description or presentation.description), styles["small"]),
                    Paragraph(
                        f"<b>{escape(presentation.reference_label)}:</b> {escape(verification_ref)}",
                        styles["small"],
                    ),
                ]
                cover_qr = _VerificationQR(verification_uri, size=24 * mm)
                cover_verification = Table(
                    [[cover_qr, cover_copy]],
                    colWidths=[29 * mm, doc.width - 29 * mm],
                    hAlign="LEFT",
                )
                cover_verification.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), WHITE),
                    ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]))
                story.extend([cover_verification, Spacer(1, 4 * mm)])
            story.append(PageBreak())

        if document.include_contents:
            story.extend([
                Paragraph("Contents", styles["section"]),
                Paragraph("Sections and supporting schedules in this internal report.", styles["small"]),
            ])
            toc = TableOfContents()
            toc.levelStyles = [
                styles["toc"],
                ParagraphStyle("TTLTOCSubsection", parent=styles["toc"], leftIndent=18, fontSize=7.6, textColor=MUTED),
            ]
            toc.dotsMinLevel = 0
            story.extend([toc, PageBreak()])

        for section in document.sections:
            if section.page_break_before:
                story.append(_ClaimHeaderMarker(doc, None))
                story.append(PageBreak())
            is_claim_chapter = section.section_id.startswith("claim_") and section.section_id.endswith("_claim_identity")
            if is_claim_chapter:
                story.append(_ClaimHeaderMarker(doc, section.title))
            elif section.section_id.startswith(("profile_", "subject_relationship")):
                story.append(_ClaimHeaderMarker(doc, None))
            heading = Paragraph(escape(section.title), styles["section"])
            heading._ttl_include_in_contents = bool(section.include_in_contents)
            story.append(heading)
            if section.description:
                story.append(Paragraph(escape(section.description), styles["small"]))
            for block in section.blocks:
                story.extend(self._block_flowables(block, styles, doc.width))

        story.append(_ClaimHeaderMarker(doc, None))
        story.extend(self._source_lineage_flowables(document, styles, doc.width))
        if bool(verification_uri) != bool(verification_ref):
            raise ValueError("verification_uri and verification_ref must be supplied together")
        if verification_uri and verification_ref:
            story.extend([
                PageBreak(),
                Paragraph(
                    escape(verification_title or (presentation.title if presentation else "Verify report authenticity")),
                    styles["section"],
                ),
                Paragraph(
                    escape(verification_description or (presentation.description if presentation else "Scan the QR code to open the canonical verification record.")),
                    styles["body"],
                ),
                _VerificationQR(verification_uri),
                Spacer(1, 4 * mm),
                Paragraph(
                    f"<b>{escape(presentation.reference_label if presentation else 'Report reference')}:</b> {escape(verification_ref)}",
                    styles["body"],
                ),
                Paragraph(escape(verification_uri), styles["small"]),
            ])

        _log("pdf.reportlab_story_build", started, artifact_type=document.metadata.report_type, section_count=len(document.sections), story_items=len(story))
        build_started = perf_counter()
        doc.multiBuild(story, maxPasses=3)
        pdf_bytes = buffer.getvalue()
        if not pdf_bytes.startswith(b"%PDF-"):
            raise RuntimeError("ReportLab did not produce a valid PDF")
        _log("pdf.reportlab_pdf_emit", build_started, artifact_type=document.metadata.report_type, pdf_bytes=len(pdf_bytes))
        safe_report_id = "".join(ch for ch in document.metadata.report_id if ch.isalnum() or ch in "-_")[:80]
        filename = f"{safe_report_id or 'ttl-report'}_v{document.metadata.version}.pdf"
        try:
            engine = f"reportlab={package_version('reportlab')}; platypus=native"
        except PackageNotFoundError:
            engine = "reportlab=unknown; platypus=native"
        artifact = RenderedArtifact.create(
            content=pdf_bytes,
            media_type="application/pdf",
            file_name=filename,
            document=document,
            renderer_id="reportlab-platypus",
            renderer_version="1.0.0",
            engine_version=engine,
        )
        _log("pdf.reportlab_renderer_total", started, artifact_type=document.metadata.report_type, pdf_bytes=len(pdf_bytes), byte_length=len(pdf_bytes))
        return artifact

    def render_with_verification(
        self,
        document: ReportDocument,
        *,
        verification_uri: str,
        verification_ref: str,
        verification_kind: str = "PUBLIC_REPORT_V2",
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> RenderedArtifact:
        if not verification_uri.strip() or not verification_ref.strip():
            raise ValueError("verification URI and reference are required")
        return self.render(
            document,
            verification_uri=verification_uri,
            verification_ref=verification_ref,
            verification_kind=verification_kind,
            verification_title=verification_title,
            verification_description=verification_description,
        )

    def _block_flowables(self, block: Any, styles: dict[str, ParagraphStyle], width: float) -> list[Any]:
        if isinstance(block, HeadingBlock):
            return [Paragraph(escape(block.text), styles["subsection"] if block.level == 2 else styles["minor"])]
        if isinstance(block, ParagraphBlock):
            return [Paragraph(_markdown_markup(block.text), styles["body"])]
        if isinstance(block, MarkdownBlock):
            return self._markdown_flowables(block.content, styles)
        if isinstance(block, BulletListBlock):
            items = [ListItem(Paragraph(_markdown_markup(item), styles["body"])) for item in block.items]
            return [ListFlowable(items, bulletType="1" if block.ordered else "bullet", leftIndent=14, bulletFontName="Helvetica", bulletFontSize=7)]
        if isinstance(block, CalloutBlock):
            tone = {"warning": WARNING, "risk": RISK, "success": SUCCESS}.get(str(block.tone.value), ACCENT_PALE)
            body = [Paragraph(escape(block.title), styles["callout_title"]), Paragraph(_markdown_markup(block.text), styles["body"])]
            table = Table([[body]], colWidths=[width], hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), tone),
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                ("LINEBEFORE", (0, 0), (0, -1), 2.2, ACCENT),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            return [table, Spacer(1, 4)]
        if isinstance(block, MetricGridBlock):
            rows = []
            for metric in block.metrics:
                value = _value_text(metric.value)
                if metric.unit:
                    value = f"{value} {metric.unit}"
                cell = [Paragraph(escape(metric.label), styles["small"]), Paragraph(f"<b>{escape(value)}</b>", styles["body"])]
                if metric.note:
                    cell.append(Paragraph(escape(metric.note), styles["small"]))
                rows.append([cell])
            table = Table(rows, colWidths=[width], hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.45, BORDER),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            return [table, Spacer(1, 4)]
        if isinstance(block, TableBlock):
            result: list[Any] = []
            if block.title:
                result.append(Paragraph(escape(block.title), styles["subsection"]))
            data = [[Paragraph(escape(column), styles["table_header"]) for column in block.columns]]
            for row in block.rows:
                data.append([Paragraph(escape(_value_text(cell)), styles["table_cell"]) for cell in row])
            col_width = width / max(1, len(block.columns))
            table = LongTable(data, colWidths=[col_width] * len(block.columns), repeatRows=1, hAlign="LEFT", splitByRow=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), INK),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SURFACE]),
                ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            result.append(table)
            if block.note:
                result.append(Paragraph(escape(block.note), styles["small"]))
            return result + [Spacer(1, 5)]
        if isinstance(block, ChartBlock):
            columns = ["Series"] + [str(label) for label in block.labels]
            data = [[Paragraph(escape(item), styles["table_header"]) for item in columns]]
            for series in block.series:
                data.append([Paragraph(escape(series.name), styles["table_cell"])] + [
                    Paragraph(escape(_value_text(value)), styles["table_cell"]) for value in series.values
                ])
            chart_width = width / max(1, len(columns))
            table = LongTable(data, colWidths=[chart_width] * len(columns), repeatRows=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), INK),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SURFACE]),
                ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            output = [Paragraph(escape(block.title), styles["subsection"]), table]
            if block.note:
                output.append(Paragraph(escape(block.note), styles["small"]))
            return output + [Spacer(1, 5)]
        if isinstance(block, TimelineBlock):
            output: list[Any] = []
            if block.title:
                output.append(Paragraph(escape(block.title), styles["subsection"]))
            data = [[Paragraph(label, styles["table_header"]) for label in ("When", "Event", "Details", "State")]]
            for event in block.events:
                data.append([
                    Paragraph(escape(format_timestamp(event.occurred_at)), styles["table_cell"]),
                    Paragraph(escape(event.title), styles["table_cell"]),
                    Paragraph(escape(event.detail or "Not supplied"), styles["table_cell"]),
                    Paragraph(escape(event.state or "Not supplied"), styles["table_cell"]),
                ])
            table = LongTable(data, colWidths=[25 * mm, 42 * mm, width - 85 * mm, 18 * mm], repeatRows=1, hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), INK),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SURFACE]),
                ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            return output + [table, Spacer(1, 5)]
        if isinstance(block, FindingBlock):
            lines = [
                Paragraph(escape(block.title), styles["callout_title"]),
                Paragraph(f"<b>Status:</b> {escape(block.status)}    <b>Materiality:</b> {escape(block.materiality or 'Not supplied')}", styles["small"]),
                Paragraph(_markdown_markup(block.narrative), styles["body"]),
            ]
            if block.limitations:
                lines.append(Paragraph("<b>Limitations</b>", styles["small"]))
                lines.extend(self._bullet_flowables(block.limitations, styles))
            table = Table([[lines]], colWidths=[width], hAlign="LEFT")
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            return [table, Spacer(1, 5)]
        if isinstance(block, MethodologyBlock):
            output = [Paragraph(escape(block.title), styles["subsection"]), Paragraph(_markdown_markup(block.description), styles["body"])]
            if block.method_ref or block.method_version:
                output.append(Paragraph(f"<b>Method:</b> {escape(block.method_ref or 'Not supplied')}  <b>Version:</b> {escape(block.method_version or 'Not supplied')}", styles["small"]))
            if block.assumptions:
                output.append(Paragraph("<b>Assumptions</b>", styles["small"]))
                output.extend(self._bullet_flowables(block.assumptions, styles))
            if block.exclusions:
                output.append(Paragraph("<b>Exclusions</b>", styles["small"]))
                output.extend(self._bullet_flowables(block.exclusions, styles))
            return output + [Spacer(1, 4)]
        if isinstance(block, AppendixBlock):
            output = [Paragraph(escape(block.title), styles["subsection"])]
            output.extend(Paragraph(_markdown_markup(item), styles["body"]) for item in block.paragraphs)
            if block.references:
                output.append(Paragraph("<b>References</b>", styles["small"]))
                output.extend(self._bullet_flowables(block.references, styles))
            return output
        if isinstance(block, DividerBlock):
            return [HRFlowable(width="100%", thickness=0.5, color=BORDER, spaceBefore=5, spaceAfter=7)]
        raise TypeError(f"Unsupported report block type: {type(block).__name__}")

    @staticmethod
    def _bullet_flowables(items: Any, styles: dict[str, ParagraphStyle]) -> list[Any]:
        return [ListFlowable(
            [ListItem(Paragraph(_markdown_markup(item), styles["body"])) for item in items],
            bulletType="bullet", leftIndent=14, bulletFontName="Helvetica", bulletFontSize=7,
        )]

    def _markdown_flowables(self, content: str, styles: dict[str, ParagraphStyle]) -> list[Any]:
        output: list[Any] = []
        paragraph_lines: list[str] = []
        bullet_lines: list[str] = []

        def flush_paragraph() -> None:
            if paragraph_lines:
                output.append(Paragraph(_markdown_markup(" ".join(paragraph_lines)), styles["body"]))
                paragraph_lines.clear()

        def flush_bullets() -> None:
            if bullet_lines:
                output.extend(self._bullet_flowables(tuple(bullet_lines), styles))
                bullet_lines.clear()

        for raw in str(content or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            line = raw.strip()
            if not line:
                flush_paragraph()
                flush_bullets()
                continue
            if line.startswith(("- ", "* ", "• ")):
                flush_paragraph()
                bullet_lines.append(line[2:].strip())
                continue
            if line.startswith("#"):
                flush_paragraph()
                flush_bullets()
                level = min(len(line) - len(line.lstrip("#")), 3)
                text = line.lstrip("#").strip()
                output.append(Paragraph(_markdown_markup(text), styles["subsection"] if level <= 2 else styles["minor"]))
                continue
            flush_bullets()
            paragraph_lines.append(line)
        flush_paragraph()
        flush_bullets()
        return output

    def _source_lineage_flowables(self, document: ReportDocument, styles: dict[str, ParagraphStyle], width: float) -> list[Any]:
        lineage = document.source_lineage
        output: list[Any] = [
            PageBreak(),
            Paragraph("Source register and lineage", styles["section"]),
            Paragraph(
                "The readable register identifies the source authorities, versions and relationships used by this report. "
                "Full identifiers and cryptographic references are preserved separately in the technical provenance appendix.",
                styles["body"],
            ),
            Paragraph(
                f"<b>Scope:</b> {escape(lineage.scope_statement or 'Not supplied')}",
                styles["small"],
            ),
        ]

        if lineage.sources:
            output.append(Paragraph("Readable source register", styles["subsection"]))
            readable_data = [[
                Paragraph(label, styles["table_header"])
                for label in ("Source", "Authority", "Source version", "Relationship", "Scope")
            ]]
            for source in lineage.sources:
                readable_data.append([
                    Paragraph(escape(_value_text(source.source_ref)), styles["table_cell"]),
                    Paragraph(escape(format_semantic_label(source.source_domain)), styles["table_cell"]),
                    Paragraph(escape(_value_text(source.source_version)), styles["table_cell"]),
                    Paragraph(escape(format_semantic_label(source.relationship)), styles["table_cell"]),
                    Paragraph(escape(_value_text(source.scope)), styles["table_cell"]),
                ])
            readable_table = LongTable(
                readable_data,
                colWidths=[width * 0.25, width * 0.15, width * 0.12, width * 0.20, width * 0.28],
                repeatRows=1,
                hAlign="LEFT",
            )
            readable_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), INK),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SURFACE]),
                ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            output.extend([readable_table, Spacer(1, 5)])

            output.extend([
                PageBreak(),
                Paragraph("Technical provenance appendix", styles["section"]),
                Paragraph(
                    "The canonical source identifiers, immutable snapshot references, complete SHA-256 values and capture timestamps below "
                    "are retained for audit and independent reconciliation. Missing upstream values remain explicitly unavailable.",
                    styles["body"],
                ),
                Paragraph(f"<b>Report snapshot reference:</b> {escape(_value_text(lineage.snapshot_ref))}", styles["small"]),
                Paragraph(f"<b>Report snapshot SHA-256:</b> {escape(_value_text(lineage.snapshot_sha256))}", styles["small"]),
                Paragraph(f"<b>Report captured:</b> {escape(_value_text(lineage.captured_at))}", styles["small"]),
            ])
            technical_data = [[
                Paragraph(label, styles["table_header"])
                for label in ("Source reference / identifier", "Object type", "Snapshot reference", "Content SHA-256", "Captured")
            ]]
            for source in lineage.sources:
                technical_data.append([
                    Paragraph(escape(_value_text(source.source_ref)), styles["table_cell"]),
                    Paragraph(escape(format_semantic_label(source.object_type)), styles["table_cell"]),
                    Paragraph(escape(_value_text(source.source_snapshot_ref)), styles["table_cell"]),
                    Paragraph(escape(_value_text(source.content_sha256)), styles["table_cell"]),
                    Paragraph(escape(_value_text(source.captured_at)), styles["table_cell"]),
                ])
            technical_table = LongTable(
                technical_data,
                colWidths=[width * 0.22, width * 0.14, width * 0.24, width * 0.25, width * 0.15],
                repeatRows=1,
                hAlign="LEFT",
            )
            technical_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), INK),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, SURFACE]),
                ("GRID", (0, 0), (-1, -1), 0.3, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]))
            output.extend([technical_table, Spacer(1, 5)])

        if lineage.methods:
            output.append(Paragraph("Methods", styles["subsection"]))
            output.extend(
                Paragraph(
                    f"<b>{escape(format_semantic_label(method.method_name))}</b> · {escape(_value_text(method.method_version))}"
                    + f"<br/><b>Method reference:</b> {escape(_value_text(method.method_ref))}"
                    + (f"<br/>{escape(method.description)}" if method.description else ""),
                    styles["body"],
                )
                for method in lineage.methods
            )
        if lineage.limitations:
            output.append(Paragraph("Limitations", styles["subsection"]))
            output.extend(self._bullet_flowables(lineage.limitations, styles))
        return output


# Backward-compatible import name retained for existing allocator-specific callers.
ReportLabAllocatorPDFRenderer = ReportLabPTLPDFRenderer


__all__ = ["ReportLabPTLPDFRenderer", "ReportLabAllocatorPDFRenderer"]
