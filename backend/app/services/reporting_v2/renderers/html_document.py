"""Deterministic, self-contained HTML composition for the PDF renderer."""
from __future__ import annotations

from html import escape
import re

from ..components.renderer_registry import render_block
from ..contracts.report_document import ReportDocument
from ..contracts.report_blocks import MarkdownBlock
from ..presentation import format_semantic_label, format_timestamp
from ..themes.theme import DEFAULT_THEME, ReportTheme
from ..validation.document_validator import assert_valid_document
from ..layouts import LAYOUTS
from ..verification.qr_code import qr_svg_data_uri
from ..verification.presentation import VerificationKind, VerificationPresentation, get_verification_presentation


class HTMLDocumentRenderer:
    def __init__(self, theme: ReportTheme = DEFAULT_THEME, *, require_source_references: bool = False) -> None:
        self._theme = theme
        self._require_source_references = require_source_references

    def render_html(
        self,
        document: ReportDocument,
        *,
        verification_uri: str | None = None,
        verification_ref: str | None = None,
        verification_kind: VerificationKind = "REPORT_ARTIFACT",
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> str:
        assert_valid_document(document, require_source_references=self._require_source_references)
        self._validate_markdown_source_references(document)
        layout = LAYOUTS[document.layout_id]
        if document.layout_version != layout.layout_version:
            raise ValueError(
                f"unsupported layout version {document.layout_version!r} for {document.layout_id!r}; "
                f"available version is {layout.layout_version!r}"
            )
        section_parts: list[str] = []
        for section in document.sections:
            page_break = " page-break-before" if section.page_break_before else ""
            description = (
                f'<p class="report-section-description">{escape(section.description)}</p>'
                if section.description else ""
            )
            if section.section_id == "iis-methodology":
                rendered_blocks = self._render_iis_methodology_blocks(section.blocks)
            else:
                rendered_blocks = []
                for block in section.blocks:
                    if isinstance(block, MarkdownBlock):
                        block = self._without_duplicate_section_heading(block, section.title)
                        if not block.content.strip():
                            continue
                    rendered_blocks.append(render_block(block, self._theme))
            blocks = "".join(rendered_blocks)
            section_parts.append(
                f'<section class="report-section{page_break}" id="{escape(section.section_id)}">'
                f'<h2 class="section-heading">{escape(section.title)}</h2>{description}{blocks}</section>'
            )
        body = "".join(section_parts) + self._source_register(document)
        if bool(verification_uri) != bool(verification_ref):
            raise ValueError("verification_uri and verification_ref must be supplied together")
        presentation = get_verification_presentation(verification_kind)
        effective_title = verification_title or presentation.title
        effective_description = verification_description or presentation.description
        qr_data_uri = qr_svg_data_uri(verification_uri) if verification_uri else None
        if qr_data_uri and verification_uri and verification_ref:
            body += self._canonical_verification_page(
                qr_data_uri,
                verification_uri,
                verification_ref,
                presentation,
                effective_title,
                effective_description,
            )
        return layout.render(
            document,
            body,
            self._theme,
            verification_qr_data_uri=qr_data_uri,
            verification_ref=verification_ref,
            verification_uri=verification_uri,
            verification_kind=verification_kind,
            verification_title=effective_title,
            verification_description=effective_description,
        )

    def _render_iis_methodology_blocks(self, blocks: tuple[object, ...]) -> list[str]:
        """Render IIS criterion groups with stable, page-aware wrappers.

        The block ids are emitted by the server-owned IIS report assembler. The
        wrappers preserve the original heading and list elements (so PDF outline
        and bookmark extraction remain unchanged) while allowing compact,
        IIS-only pagination rules. Evidence headings stay attached to their own
        requirement list instead of being stranded at a page boundary.
        """
        criterion_pattern = re.compile(r"^iis-criterion-(\d{3})-")
        rendered: list[str] = []
        index = 0

        def render_one(block: object) -> str:
            if isinstance(block, MarkdownBlock):
                block = self._without_duplicate_section_heading(block, "Methodology, criteria and limitations")
                if not block.content.strip():
                    return ""
            return render_block(block, self._theme)

        while index < len(blocks):
            block = blocks[index]
            block_id = str(getattr(block, "block_id", ""))
            match = criterion_pattern.match(block_id)
            if not match:
                html = render_one(block)
                if html:
                    rendered.append(html)
                index += 1
                continue

            criterion_number = match.group(1)
            prefix = f"iis-criterion-{criterion_number}-"
            criterion_blocks: list[object] = []
            while index < len(blocks) and str(getattr(blocks[index], "block_id", "")).startswith(prefix):
                criterion_blocks.append(blocks[index])
                index += 1

            criterion_html: list[str] = []
            child_index = 0
            while child_index < len(criterion_blocks):
                current = criterion_blocks[child_index]
                current_id = str(getattr(current, "block_id", ""))
                if (
                    current_id == prefix + "evidence-heading"
                    and child_index + 1 < len(criterion_blocks)
                    and str(getattr(criterion_blocks[child_index + 1], "block_id", "")) == prefix + "evidence"
                ):
                    heading_html = render_one(current)
                    list_html = render_one(criterion_blocks[child_index + 1])
                    criterion_html.append(
                        f'<div class="iis-evidence-requirements">{heading_html}{list_html}</div>'
                    )
                    child_index += 2
                    continue
                html = render_one(current)
                if html:
                    criterion_html.append(html)
                child_index += 1

            rendered.append(
                f'<div class="iis-assessment-criterion" data-criterion="{criterion_number}">'
                f'{"".join(criterion_html)}</div>'
            )

        return rendered


    @staticmethod
    def _without_duplicate_section_heading(block: MarkdownBlock, section_title: str) -> MarkdownBlock:
        """Remove a leading Markdown heading that duplicates the typed section title.

        Report sections already receive a semantic renderer-owned heading. Keeping a
        repeated ``# Section Title`` inside the narrative creates duplicate titles and
        wastes page space, as observed in the IIS report visual review.
        """
        lines = block.content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        first_index = next((index for index, line in enumerate(lines) if line.strip()), None)
        if first_index is None:
            return block
        match = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", lines[first_index])
        if not match:
            return block
        candidate = re.sub(r"[*_`~]", "", match.group(1)).strip().casefold()
        if candidate != section_title.strip().casefold():
            return block
        remainder = "\n".join(lines[:first_index] + lines[first_index + 1:]).strip()
        return block.model_copy(update={"content": remainder})

    @staticmethod
    def _canonical_verification_page(
        qr_data_uri: str,
        verification_uri: str,
        verification_ref: str,
        presentation: VerificationPresentation,
        verification_title: str,
        verification_description: str,
    ) -> str:
        return (
            f'<section class="report-canonical-verification" id="{escape(presentation.page_id)}">'
            '<div class="report-canonical-verification-card">'
            f'<img class="report-canonical-verification-qr" src="{escape(qr_data_uri, quote=True)}" '
            f'alt="{escape(presentation.image_alt, quote=True)}"/>'
            '<div class="report-canonical-verification-copy">'
            f'<h2>{escape(verification_title)}</h2>'
            f'<p>{escape(verification_description)}</p>'
            f'<code>{escape(presentation.reference_label)}: {escape(verification_ref)}</code>'
            f'<a href="{escape(verification_uri, quote=True)}">{escape(presentation.link_label)}</a>'
            '</div></div>'
            f'<p class="report-canonical-verification-note"><strong>Important:</strong> '
            f'{escape(presentation.page_note)}</p>'
            '</section>'
        )

    @staticmethod
    def _validate_markdown_source_references(document: ReportDocument) -> None:
        """Reject criterion citations that do not resolve to this immutable snapshot."""
        available = {source.source_ref for source in document.source_lineage.sources}
        citation_pattern = re.compile(r"\[\[source:([A-Za-z0-9][A-Za-z0-9._:-]{2,159})\]\]")
        for section in document.sections:
            for block in section.blocks:
                if not isinstance(block, MarkdownBlock):
                    continue
                for match in citation_pattern.finditer(block.content):
                    source_ref = match.group(1)
                    if source_ref not in available:
                        raise ValueError(
                            f"Markdown source citation {source_ref!r} does not resolve to an exact source reference in this report snapshot"
                        )

    @staticmethod
    def _source_field(label: str, value: str, *, code: bool = False, full_width: bool = False) -> str:
        classes = ["source-field"]
        if code:
            classes.append("source-code")
        if full_width:
            classes.append("source-field-full")
        return (
            f'<div class="{" ".join(classes)}"><dt>{escape(label)}</dt>'
            f'<dd>{escape(value)}</dd></div>'
        )

    @classmethod
    def _source_record(cls, source: object, index: int) -> str:
        fields = [
            cls._source_field("Source domain", format_semantic_label(source.source_domain)),
            cls._source_field("Record type", format_semantic_label(source.object_type)),
            cls._source_field("Source version", source.source_version, code=True),
            cls._source_field(
                "Snapshot reference", source.source_snapshot_ref or "—", code=True, full_width=True
            ),
            cls._source_field("Relationship", format_semantic_label(source.relationship)),
            cls._source_field("Captured at", format_timestamp(source.captured_at)),
            cls._source_field("Source SHA-256", source.content_sha256 or "—", code=True, full_width=True),
        ]
        if source.scope:
            fields.append(cls._source_field("Scope", source.scope, full_width=True))
        return (
            f'<article class="source-record" id="source-{escape(source.source_ref)}" aria-label="Source reference {index}">'
            f'<div class="source-record-heading"><span>Source reference {index}</span>'
            f'<strong class="source-reference-value">{escape(source.source_ref)}</strong></div>'
            f'<dl class="source-record-grid">{"".join(fields)}</dl>'
            '</article>'
        )

    @classmethod
    def _source_register(cls, document: ReportDocument) -> str:
        lineage = document.source_lineage
        snapshot_fields = [
            cls._source_field("Source snapshot", lineage.snapshot_ref, code=True, full_width=True),
            cls._source_field("Snapshot captured at", format_timestamp(lineage.captured_at)),
        ]
        if lineage.snapshot_sha256:
            snapshot_fields.append(
                cls._source_field("Snapshot SHA-256", lineage.snapshot_sha256, code=True, full_width=True)
            )
        if lineage.scope_statement:
            snapshot_fields.append(cls._source_field("Source scope", lineage.scope_statement, full_width=True))

        if lineage.sources:
            sources = (
                '<h3 class="source-subheading">Source relationships and scope</h3>'
                '<h3 class="source-subheading">Canonical source references</h3>'
                '<div class="source-record-list">'
                + "".join(cls._source_record(source, index) for index, source in enumerate(lineage.sources, 1))
                + "</div>"
            )
        else:
            sources = (
                '<p class="source-preview-warning">No canonical source references were supplied for this '
                'document. Treat this output as a preview, not as an evidence-substantiated report.</p>'
            )

        method_summary = ""
        if lineage.methods:
            method_items = []
            for method in lineage.methods:
                method_items.append(
                    '<div class="source-method-summary-item">'
                    '<span class="source-method-summary-field"><strong>Engine:</strong>'
                    f'<span>{escape(format_semantic_label(method.method_name))}</span></span>'
                    '<span class="source-method-summary-field"><strong>Version:</strong>'
                    f'<span>{escape(format_semantic_label(method.method_version))}</span></span>'
                    '<span class="source-method-summary-field"><strong>Method reference:</strong>'
                    f'<code>{escape(method.method_ref)}</code></span>'
                    '</div>'
                )
            method_summary = (
                '<div class="source-method-summary"><span class="source-method-summary-label">'
                'GOVERNED METHOD REFERENCES</span>'
                + "".join(method_items)
                + '</div>'
            )

        limits = ""
        if lineage.limitations:
            limits = (
                '<div class="source-limitations-compact"><strong>Known limitations</strong>'
                + " ".join(f'<span>{escape(item)}</span>' for item in lineage.limitations)
                + '</div>'
            )
        return (
            '<section class="source-register" id="source-basis-and-lineage">'
            '<h2 class="section-heading">Source basis and lineage</h2>'
            f'<dl class="source-overview">{"".join(snapshot_fields)}</dl>'
            f'{method_summary}{sources}{limits}'
            '</section>'
        )
