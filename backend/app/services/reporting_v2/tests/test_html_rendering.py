import pytest

from app.services.reporting_v2.contracts import (
    ReportDocument,
    ReportMetadata,
    ReportSection,
    SourceLineage,
    ParagraphBlock,
    MarkdownBlock,
    TableBlock,
)
from app.services.reporting_v2.renderers import HTMLDocumentRenderer


@pytest.mark.parametrize("layout", ["institutional_standard", "executive_brief", "technical_report", "evidence_report"])
def test_all_layout_families_render(sample_document, layout):
    document = sample_document.model_copy(update={"layout_id": layout})
    html = HTMLDocumentRenderer().render_html(document)
    assert "<!doctype html>" in html.lower()
    assert document.metadata.title in html
    assert "Source basis and lineage" in html
    assert f"layout-{layout}" in html


def test_renderer_escapes_untrusted_text(sample_document):
    metadata = sample_document.metadata.model_copy(update={"title": "<script>alert(1)</script> Report"})
    section = sample_document.sections[0].model_copy(update={
        "blocks": (ParagraphBlock(block_id="p-xss", text='<img src=x onerror="alert(1)">'),)
    })
    document = sample_document.model_copy(update={"metadata": metadata, "sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in html


def test_renderer_emits_canonical_source_references(sample_document):
    html = HTMLDocumentRenderer().render_html(sample_document)
    assert "registry:evidence-001" in html
    assert "registry:evidence-001:v2" in html
    assert "Source SHA-256" in html
    assert "INTENDED AUDIENCE" in html
    assert "Source relationships and scope" in html
    assert "evidence record for a defined account and period" in html
    assert "method:review" in html


def test_renderer_rejects_unavailable_layout_version(sample_document):
    document = sample_document.model_copy(update={"layout_version": "9.9.9"})
    with pytest.raises(ValueError, match="unsupported layout version"):
        HTMLDocumentRenderer().render_html(document)


def test_renderer_supports_appendix_and_methodology_blocks(sample_document):
    from app.services.reporting_v2.contracts import AppendixBlock, MethodologyBlock

    section = sample_document.sections[0].model_copy(update={
        "blocks": (
            MethodologyBlock(block_id="method", title="Method", method_ref="m:1", method_version="2", description="A documented test method.", assumptions=("Assumption A",), exclusions=("Exclusion B",)),
            AppendixBlock(block_id="appendix", title="Appendix A", paragraphs=("Appendix note",), references=("Source reference A",)),
        )
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)
    assert "A documented test method." in html
    assert "Assumption A" in html
    assert "Appendix A" in html
    assert "Source reference A" in html


def test_renderer_leaves_pdf_page_framing_to_the_pdf_margin_layer_and_renders_accessible_navigation(sample_document):
    html = HTMLDocumentRenderer().render_html(sample_document)
    assert 'class="report-page-frame"' not in html
    assert '.report-page-frame' not in html
    assert '.report-endnote { display:none !important; }' in html
    assert 'aria-label="Report contents"' in html
    assert 'class="contents-link"' in html
    assert 'class="contents-leader"' in html
    assert 'meta name="author"' in html


def test_renderer_embeds_verification_qr_only_when_supplied(sample_document):
    html = HTMLDocumentRenderer().render_html(
        sample_document,
        verification_uri="https://ttl.example/workspace/1/reporting-closure?verifyReport=RPT-1&verifyVersion=1&verifyArtifact=ART-1",
        verification_ref="ART-1",
    )
    assert 'class="cover-verification"' in html
    assert 'data:image/svg+xml;base64,' in html
    assert "VERIFY REPORT AUTHENTICITY" in html
    assert "Artifact reference: ART-1" in html
    assert "Open report verification record" in html
    assert "report-artifact-verification" in html
    assert "authoritative report-artifact verification record" in html
    assert "canonical TVS verification" not in html
    assert "authoritative verification record for this report artifact" in html


def test_renderer_uses_tvs_claim_copy_only_when_explicitly_selected(sample_document):
    html = HTMLDocumentRenderer().render_html(
        sample_document,
        verification_uri="https://ttl.example/verify/claim/TVS2-61",
        verification_ref="TVS2-61",
        verification_kind="TVS_CLAIM",
    )
    assert "Canonical TVS verification" in html
    assert "TVS certificate reference: TVS2-61" in html
    assert "Open canonical TVS verification record" in html
    assert "canonical-tvs-verification" in html
    assert "canonical TVS verification record for this exact claim version" in html
    assert "VERIFY REPORT AUTHENTICITY" not in html


def test_renderer_rejects_unknown_verification_kind(sample_document):
    with pytest.raises(ValueError, match="verification_kind must be"):
        HTMLDocumentRenderer().render_html(
            sample_document,
            verification_uri="https://ttl.example/verify",
            verification_ref="REF-1",
            verification_kind="UNKNOWN",
        )


def test_renderer_rejects_partial_verification_inputs(sample_document):
    with pytest.raises(ValueError, match="must be supplied together"):
        HTMLDocumentRenderer().render_html(sample_document, verification_uri="https://ttl.example/verify")


def test_cover_humanizes_domain_and_audience_codes(sample_document):
    metadata = sample_document.metadata.model_copy(update={
        "domain": "INSTITUTIONAL_INVESTIGATION_CENTRE",
    })
    document = sample_document.model_copy(update={"metadata": metadata})
    html = HTMLDocumentRenderer().render_html(document)

    assert '<strong>Institutional Investigation Centre</strong>' in html
    assert '<strong>Internal Reviewer</strong>' in html
    assert "INSTITUTIONAL_INVESTIGATION_CENTRE" not in html
    assert "INTERNAL_REVIEWER" not in html


def test_markdown_block_is_rendered_as_safe_semantic_html(sample_document):
    from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock

    section = sample_document.sections[0].model_copy(update={
        "blocks": (MarkdownBlock(block_id="md-xss", content="# Main heading\n\n**Bold statement** and *emphasis*.\n\n- First item\n- Second item\n\n<script>alert(1)</script>"),)
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)
    assert '<h3 class="markdown-heading markdown-heading-3">Main heading</h3>' in html
    assert "<strong>Bold statement</strong>" in html
    assert "<em>emphasis</em>" in html
    assert '<ul class="markdown-list">' in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_markdown_source_reference_resolves_to_exact_source_register_card(sample_document):
    from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock

    exact_source = sample_document.source_lineage.sources[0].source_ref
    section = sample_document.sections[0].model_copy(update={
        "blocks": (MarkdownBlock(block_id="criterion-with-source", content=f"Evidence reviewed: [[source:{exact_source}]]."),)
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)
    assert f'href="#source-{exact_source}"' in html
    assert f'id="source-{exact_source}"' in html


def test_renderer_rejects_a_markdown_source_citation_outside_the_snapshot(sample_document):
    from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock

    section = sample_document.sections[0].model_copy(update={
        "blocks": (MarkdownBlock(block_id="missing-source", content="Evidence: [[source:iis-source-000-not-in-snapshot]]."),)
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    with pytest.raises(ValueError, match="does not resolve to an exact source reference"):
        HTMLDocumentRenderer().render_html(document)


def test_renderer_suppresses_markdown_heading_duplicate_of_section_title(sample_document):
    from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock

    title = "Findings and Analysis"
    section = sample_document.sections[0].model_copy(update={
        "title": title,
        "blocks": (MarkdownBlock(block_id="duplicate-title", content="# Findings and Analysis\n\nThe evidence remains bounded."),),
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)
    assert html.count(">Findings and Analysis</h2>") == 1
    assert "The evidence remains bounded." in html
    assert ">Findings and Analysis</h3>" not in html


def test_markdown_findings_content_renders_semantic_markup_without_raw_tokens(sample_document):
    section = sample_document.sections[0].model_copy(update={
        "title": "Findings and Analysis",
        "blocks": (MarkdownBlock(
            block_id="findings-markdown",
            content="# Findings and Analysis\n\n## Criterion outcome\n\n**Outcome: Not assessed.**\n\n- Evidence item A\n- Evidence item B",
        ),),
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)

    assert '<h2 class="section-heading">Findings and Analysis</h2>' in html
    assert '<h4 class="markdown-heading markdown-heading-4">Criterion outcome</h4>' in html
    assert '<strong>Outcome: Not assessed.</strong>' in html
    assert '<ul class="markdown-list">' in html
    assert "# Findings and Analysis" not in html
    assert "**Outcome: Not assessed.**" not in html


def test_pdf_frame_is_not_an_html_overlay_and_print_endnote_is_suppressed(sample_document):
    html = HTMLDocumentRenderer().render_html(sample_document)
    assert 'class="report-page-frame"' not in html
    assert ".report-page-frame" not in html
    assert ".report-endnote { display:none !important; }" in html


def test_renderer_formats_source_lineage_timestamps_without_raw_iso_strings(sample_document):
    from datetime import datetime, timezone

    timestamp = datetime(2026, 11, 29, 4, 27, 0, 570206, tzinfo=timezone.utc)
    source = sample_document.source_lineage.sources[0].model_copy(update={"captured_at": timestamp})
    lineage = sample_document.source_lineage.model_copy(update={
        "captured_at": timestamp,
        "sources": (source, *sample_document.source_lineage.sources[1:]),
    })
    document = sample_document.model_copy(update={"source_lineage": lineage})
    html = HTMLDocumentRenderer().render_html(document)
    canonical_contract = document.to_contract_dict()

    assert html.count("29 November 2026, 04:27:00 UTC") == 2
    assert ".570206 UTC" not in html
    assert "2026-11-29T04:27:00.570206+00:00" not in html
    assert document.source_lineage.captured_at.microsecond == 570206
    assert document.source_lineage.sources[0].captured_at.microsecond == 570206
    assert ".570206" in str(canonical_contract["source_lineage"])


def test_renderer_formats_timestamps_in_tables_and_timelines(sample_document):
    from datetime import datetime, timezone
    from app.services.reporting_v2.contracts import TableBlock, TimelineBlock, TimelineEvent

    timestamp = datetime(2026, 11, 29, 4, 27, 0, 570206, tzinfo=timezone.utc)
    section = sample_document.sections[0].model_copy(update={
        "blocks": (
            TableBlock(block_id="timestamp-table", columns=("Captured at",), rows=((timestamp,),)),
            TimelineBlock(block_id="timestamp-timeline", events=(TimelineEvent(occurred_at=timestamp, title="Captured"),)),
        )
    })
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)

    assert html.count("29 November 2026, 04:27:00 UTC") >= 2
    assert ".570206 UTC" not in html
    assert "2026-11-29T04:27:00.570206+00:00" not in html
    assert document.sections[0].blocks[0].rows[0][0].microsecond == 570206
    assert ".570206" in str(document.to_contract_dict()["sections"])


def test_report_typography_has_paragraph_orphan_and_page_break_controls(sample_document):
    html = HTMLDocumentRenderer().render_html(sample_document)
    assert ".report-paragraph,.markdown-content p,.methodology-block p" in html
    assert "break-inside:avoid" in html
    assert ".report-section.page-break-before" in html
    assert "break-before:page" in html
    assert ".report-section > .section-heading" in html
    assert "break-after:avoid" in html



def test_bounded_compact_tables_are_kept_together_without_changing_table_values(sample_document):
    table = TableBlock(
        block_id="compact-evidence",
        title="Evidence basis",
        columns=("Dimension", "Projection"),
        rows=(
            ("Evidence count", 1153),
            ("Evidence type count", 2),
            ("Source count", 25),
            ("Coverage ratio", "Not supplied"),
            ("Condition status", "Not Classified by PTL"),
        ),
        note="Counts are source projections; PTL does not infer completeness.",
    )
    section = ReportSection(section_id="evidence", title="Evidence basis and limitations", blocks=(table,))
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)

    assert '<figure class="report-table keep-together">' in html
    assert "break-inside:avoid" in html
    assert "Counts are source projections; PTL does not infer completeness." in html
    assert table.rows[0] == ("Evidence count", 1153)
    assert table.note == "Counts are source projections; PTL does not infer completeness."


def test_large_tables_remain_fragmentable_and_repeat_their_header(sample_document):
    table = TableBlock(
        block_id="long-register",
        columns=("Reference", "Description"),
        rows=tuple((f"REF-{index:03d}", "A bounded source record description.") for index in range(12)),
        repeat_header=True,
    )
    section = ReportSection(section_id="register", title="Source register", blocks=(table,))
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)

    assert '<figure class="report-table">' in html
    assert 'class="repeat-header"' in html



def test_iis_methodology_criteria_group_evidence_and_use_scoped_pagination_rules(sample_document):
    from app.services.reporting_v2.contracts import BulletListBlock, HeadingBlock

    methodology = ReportSection(
        section_id="iis-methodology",
        title="Methodology, criteria and limitations",
        blocks=(
            HeadingBlock(
                block_id="iis-methodology-assessment-criteria",
                text="Approved assessment criteria",
                level=2,
            ),
            HeadingBlock(
                block_id="iis-criterion-001-heading",
                text="Q-003 · AC-001",
                level=3,
            ),
            ParagraphBlock(
                block_id="iis-criterion-001-statement",
                text="Approval must be performed by an eligible independent actor.",
            ),
            HeadingBlock(
                block_id="iis-criterion-001-evidence-heading",
                text="Evidence requirements",
                level=4,
            ),
            BulletListBlock(
                block_id="iis-criterion-001-evidence",
                items=("Scenario identifier", "Authorization response", "Recorded actor identity"),
            ),
        ),
    )
    document = sample_document.model_copy(update={
        "sections": (*sample_document.sections, methodology),
    })

    html = HTMLDocumentRenderer().render_html(document)

    assert '<div class="iis-assessment-criterion" data-criterion="001">' in html
    assert '<div class="iis-evidence-requirements">' in html
    assert '<h3 class="report-block-heading">Q-003 · AC-001</h3>' in html
    assert '<h4 class="report-block-heading">Evidence requirements</h4>' in html
    assert '<ul class="report-list"><li>Scenario identifier</li>' in html
    assert "#iis-methodology .iis-assessment-criterion" in html
    assert "#iis-methodology .iis-evidence-requirements" in html
    assert "break-inside:avoid" in html
    # Scoping is essential: non-IIS sections retain the shared reporting rhythm.
    assert ".report-paragraph { margin:0 0 4mm;" in html


def test_findings_markdown_spacing_is_compact_without_reducing_font_sizes(sample_document):
    from app.services.reporting_v2.contracts import MarkdownBlock

    findings = ReportSection(
        section_id="findings_analysis",
        title="Findings and Analysis",
        blocks=(MarkdownBlock(
            block_id="findings-content",
            content="## 5.5 Overall analysis\n\nFirst finding paragraph.\n\nSecond finding paragraph.",
        ),),
    )
    document = sample_document.model_copy(update={"sections": (findings,)})
    html = HTMLDocumentRenderer().render_html(document)

    assert '.report-section[id*="finding"] .markdown-content p' in html
    assert 'margin:0 0 2.6mm' in html
    assert 'font:700 13pt/1.25 var(--heading-font)' in html
    assert 'font:700 10.5pt/1.3 var(--heading-font)' in html


def test_cover_timestamp_displays_whole_seconds_while_metadata_keeps_microseconds(sample_document):
    from datetime import datetime, timezone

    timestamp = datetime(2026, 11, 29, 6, 25, 58, 529230, tzinfo=timezone.utc)
    metadata = sample_document.metadata.model_copy(update={"created_at": timestamp})
    document = sample_document.model_copy(update={"metadata": metadata})
    html = HTMLDocumentRenderer().render_html(document)

    assert "29 November 2026, 06:25:58 UTC" in html
    assert ".529230 UTC" not in html
    assert document.metadata.created_at.microsecond == 529230

def test_field_value_tables_keep_long_labels_readable(sample_document):
    table = TableBlock(
        block_id="verification-method-fields",
        columns=("Field", "Value"),
        rows=(("Required reconciliations", "Not supplied"),),
    )
    section = ReportSection(
        section_id="verification-method",
        title="Declared verification method",
        blocks=(table,),
    )
    document = sample_document.model_copy(update={"sections": (section,)})
    html = HTMLDocumentRenderer().render_html(document)

    assert '<figure class="report-table label-value-table keep-together">' in html
    assert '<colgroup><col style="width:28%"><col style="width:72%"></colgroup>' in html
    assert ".report-table.label-value-table table { table-layout:fixed; }" in html
    assert "overflow-wrap:normal; word-break:normal; hyphens:none;" in html
    assert "Required reconciliations" in html
    # The pagination behaviour remains unchanged for bounded compact tables.
    assert ".report-table.keep-together { break-inside:avoid; page-break-inside:avoid; }" in html

def test_source_lineage_method_summary_labels_engine_version_and_reference(sample_document):
    html = HTMLDocumentRenderer().render_html(sample_document)

    assert '<strong>Engine:</strong>' in html
    assert '<strong>Version:</strong>' in html
    assert '<strong>Method reference:</strong>' in html
    assert 'Independent review' in html
    assert '1.0' in html
    assert 'method:review' in html
    assert '.source-method-summary-field { display:inline-flex;' in html

