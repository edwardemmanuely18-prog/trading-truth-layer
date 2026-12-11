"""Shared institutional page frame and print stylesheet."""
from __future__ import annotations

from abc import ABC, abstractmethod
from html import escape

from ..components.cover.renderer import render_cover
from ..contracts.report_document import ReportDocument
from ..themes.theme import ReportTheme
from ..presentation import format_semantic_label
from ..verification.presentation import VerificationKind


class BaseReportLayout(ABC):
    layout_id: str
    body_class: str = "layout-institutional"
    layout_version: str = "1.0.0"
    description: str = "Shared TTL institutional report layout"

    def render(
        self,
        document: ReportDocument,
        body_html: str,
        theme: ReportTheme,
        *,
        verification_qr_data_uri: str | None = None,
        verification_ref: str | None = None,
        verification_uri: str | None = None,
        verification_kind: VerificationKind = "REPORT_ARTIFACT",
        verification_title: str | None = None,
        verification_description: str | None = None,
    ) -> str:
        cover = render_cover(
            document,
            theme,
            verification_qr_data_uri=verification_qr_data_uri,
            verification_ref=verification_ref,
            verification_uri=verification_uri,
            verification_kind=verification_kind,
            verification_title=verification_title,
            verification_description=verification_description,
        ) if document.include_cover else ""
        contents = self._contents(document) if document.include_contents and len(document.sections) > 1 else ""
        header = (
            f'<header class="screen-header"><span>{escape(theme.brand_name)}</span>'
            f'<span>{escape(format_semantic_label(document.metadata.classification))}</span></header>'
        )
        footer_note = document.footer_note or "This report is a governed presentation of referenced source information."
        return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<meta name="report-id" content="{escape(document.metadata.report_id)}"/>
<meta name="report-version" content="{escape(document.metadata.version)}"/>
<meta name="layout-id" content="{escape(document.layout_id)}"/>
<meta name="layout-version" content="{escape(document.layout_version)}"/>
<meta name="author" content="{escape(document.metadata.issuer or theme.brand_name)}"/>
<meta name="subject" content="{escape(document.metadata.subject or document.metadata.title)}"/>
<meta name="keywords" content="Trading Truth Layer, Institutional Investigation Centre, controlled report artifact"/>
<meta name="classification" content="{escape(format_semantic_label(document.metadata.classification))}"/>
<title>{escape(document.metadata.title)}</title>
<style>{self.stylesheet(theme)}</style>
</head>
<body class="{escape(self.body_class)}">
<div class="report-document">
{header}
{cover}
{contents}
<main class="report-main">{body_html}</main>
<footer class="report-endnote"><span>{escape(footer_note)}</span><span>{escape(format_semantic_label(document.metadata.classification))}</span></footer>
</div>
</body>
</html>'''

    @staticmethod
    def _contents(document: ReportDocument) -> str:
        section_items = "".join(
            f'<li><a class="contents-link" href="#{escape(section.section_id)}" '
            f'aria-label="Go to {escape(section.title)}">'
            f'<span class="contents-title">{escape(section.title)}</span>'
            '<span class="contents-leader" aria-hidden="true"></span>'
            '<span class="contents-destination">p. —</span></a></li>'
            for section in document.sections if section.include_in_contents
        )
        lineage = document.source_lineage
        lineage_present = bool(
            lineage.snapshot_ref or lineage.sources or lineage.methods or lineage.limitations
        )
        lineage_item = (
            '<li><a class="contents-link" href="#source-basis-and-lineage" aria-label="Go to source basis and lineage"><span class="contents-title">Source basis and lineage</span><span class="contents-leader" aria-hidden="true"></span><span class="contents-destination">p. —</span></a></li>'
            if lineage_present else ""
        )
        items = section_items + lineage_item
        if not items:
            return ""
        return f'<nav class="report-contents" aria-label="Report contents"><h2>Contents</h2><p class="contents-instruction">Select a section to navigate directly to its contents. PDF outline bookmarks are also available in compatible readers.</p><ol>{items}</ol></nav>'

    @staticmethod
    def stylesheet(theme: ReportTheme) -> str:
        return f'''
:root {{ --ink:{theme.ink}; --muted:{theme.muted}; --accent:{theme.accent}; --accent-soft:{theme.accent_soft};
--border:{theme.border}; --surface:{theme.surface}; --paper:{theme.paper}; --success:{theme.success};
--warning:{theme.warning}; --risk:{theme.risk}; --font:{theme.font_family}; --heading-font:{theme.heading_family}; }}
* {{ box-sizing:border-box; }}
@page {{ size:A4; }}
html,body {{ margin:0; padding:0; background:#e9edf2; color:var(--ink); font-family:var(--font); font-size:10pt; line-height:1.48; }}
.report-document {{ width:210mm; min-height:297mm; margin:18px auto; padding:0; background:var(--paper); box-shadow:0 8px 32px rgba(15,23,42,.10); }}
.screen-header {{ display:flex; justify-content:space-between; padding:11mm 17mm 4mm; color:var(--muted); font-size:7.5pt; letter-spacing:.08em; font-weight:700; }}
.report-cover {{ height:250mm; margin:0; padding:22mm 18mm 18mm; position:relative; display:flex; flex-direction:column; page-break-after:always; break-after:page; background:var(--paper); }}
.cover-brand {{ font-size:11pt; letter-spacing:.16em; font-weight:800; color:var(--ink); }}
.cover-rule {{ height:3px; width:100%; background:var(--accent); margin-top:10mm; }}
.cover-classification {{ margin-top:20mm; color:var(--risk); font-size:8pt; font-weight:800; letter-spacing:.12em; }}
.cover-title-wrap {{ margin-top:15mm; max-width:155mm; }}
.cover-title-wrap h1 {{ margin:0; font-family:var(--heading-font); font-size:30pt; line-height:1.12; letter-spacing:-.035em; }}
.cover-subtitle {{ color:var(--muted); font-size:13pt; line-height:1.4; margin-top:8mm; max-width:145mm; }}
.cover-type {{ margin-top:13mm; color:var(--accent); font-size:9pt; letter-spacing:.10em; font-weight:800; }}
.cover-meta-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:8mm 14mm; margin-top:auto; padding-top:12mm; border-top:1px solid var(--border); }}
.cover-meta-item span {{ display:block; font-size:7pt; letter-spacing:.1em; color:var(--muted); margin-bottom:2mm; }}
.cover-meta-item strong {{ font-size:9pt; font-weight:700; overflow-wrap:anywhere; }}
.cover-bottom {{ margin-top:12mm; color:var(--muted); font-size:7pt; letter-spacing:.06em; }}
.report-contents {{ min-height:180mm; padding:14mm 18mm 18mm; page-break-after:always; break-after:page; }}
.report-contents h2 {{ font:700 20pt var(--heading-font); margin:0 0 12mm; }}
.report-contents ol {{ padding-left:7mm; margin:0; }}
.report-contents li {{ padding:3mm 0; border-bottom:1px solid var(--border); }}
.report-contents a {{ color:var(--ink); text-decoration:none; }}
.report-main {{ padding:8mm 17mm 16mm; }}
.report-section {{ margin:0 0 12mm; orphans:3; widows:3; }}
.report-section > .section-heading {{ break-after:avoid; page-break-after:avoid; }}
.report-section-description {{ break-after:avoid; page-break-after:avoid; }}
.report-paragraph,.markdown-content p,.methodology-block p {{ break-inside:avoid; page-break-inside:avoid; orphans:3; widows:3; }}
.report-section.page-break-before {{ page-break-before:always; break-before:page; }}
.section-heading {{ font:700 19pt/1.2 var(--heading-font); letter-spacing:-.02em; padding-bottom:4mm; margin:0 0 7mm; border-bottom:2px solid var(--accent); }}
.report-section-description {{ color:var(--muted); font-size:9pt; margin:-4mm 0 7mm; }}
.report-block-heading {{ font:700 13pt/1.25 var(--heading-font); margin:7mm 0 3mm; }}
.report-paragraph {{ margin:0 0 4mm; white-space:pre-wrap; overflow-wrap:anywhere; }}
.report-paragraph.emphasis {{ font-weight:700; color:var(--ink); }}
.report-list {{ margin:2mm 0 6mm; padding-left:7mm; }}
.report-list li {{ margin:1.5mm 0; }}
.report-callout {{ border-left:3px solid var(--accent); background:var(--accent-soft); padding:4mm 5mm; margin:5mm 0; break-inside:avoid; }}
.report-callout strong {{ display:block; margin-bottom:1.5mm; }}
.report-callout p {{ margin:0; }}
.report-callout.tone-success {{ border-color:var(--success); }} .report-callout.tone-warning {{ border-color:var(--warning); }} .report-callout.tone-risk {{ border-color:var(--risk); }}
.metric-grid {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:3mm; margin:5mm 0 7mm; }}
.metric-card {{ border:1px solid var(--border); border-radius:2mm; padding:4mm; break-inside:avoid; min-width:0; }}
.metric-label,.metric-note {{ display:block; color:var(--muted); font-size:8pt; }} .metric-value {{ display:block; font:700 19pt var(--heading-font); margin:2mm 0; overflow-wrap:anywhere; }}
.metric-unit {{ font-size:8pt; margin-left:1mm; color:var(--muted); }}
.component-title {{ font:700 11pt var(--heading-font); margin:0 0 3mm; }}
.report-chart,.report-timeline {{ margin:6mm 0; break-inside:avoid; }}
.methodology-block,.appendix-block {{ margin:6mm 0; break-inside:auto; page-break-inside:auto; }}
/* IIS-only criterion rhythm: reclaim vertical space without reducing type size.
   Keep each evidence heading attached to its list and preserve the semantic
   headings used by PDF bookmarks and the document outline. */
#iis-methodology > .report-block-heading {{ margin:5.2mm 0 2.4mm; }}
#iis-methodology .iis-assessment-criterion {{ margin:0 0 1mm; }}
#iis-methodology .iis-assessment-criterion > .report-block-heading {{ margin:5.2mm 0 2.4mm; break-after:avoid; page-break-after:avoid; }}
#iis-methodology .iis-assessment-criterion > .report-paragraph {{ margin-bottom:3.4mm; }}
#iis-methodology .iis-evidence-requirements {{ margin:0 0 3.5mm; break-inside:avoid; page-break-inside:avoid; }}
#iis-methodology .iis-evidence-requirements > .report-block-heading {{ margin:4.6mm 0 2.2mm; }}
#iis-methodology .iis-evidence-requirements > .report-list {{ margin:1.2mm 0 3.5mm; padding-left:6mm; }}
#iis-methodology .iis-evidence-requirements > .report-list li {{ margin:.9mm 0; }}
.report-table {{ margin:6mm 0; break-inside:auto; page-break-inside:auto; }}
.report-table table {{ width:100%; max-width:100%; border-collapse:collapse; table-layout:auto; font-size:8.2pt; break-inside:auto; page-break-inside:auto; }}
.report-table th {{ background:#edf1f6; color:var(--ink); text-align:left; font-weight:700; }}
.report-table th,.report-table td {{ padding:2.4mm 2.6mm; border:1px solid var(--border); vertical-align:top; overflow-wrap:anywhere; }}
/* Field/value tables reserve a readable label column. This prevents long
   field names from breaking mid-word while leaving all other table layouts intact. */
.report-table.label-value-table table {{ table-layout:fixed; }}
.report-table.label-value-table col:first-child {{ width:28%; }}
.report-table.label-value-table col:nth-child(2) {{ width:72%; }}
.report-table.label-value-table th:first-child,.report-table.label-value-table td:first-child {{ overflow-wrap:normal; word-break:normal; hyphens:none; }}
.report-table.label-value-table th:nth-child(2),.report-table.label-value-table td:nth-child(2) {{ overflow-wrap:anywhere; }}
/* Institutional-standard rhythm: retain the established type scale while
   using available page area more efficiently and keeping compact tables intact. */
.layout-institutional_standard .report-section {{ margin-bottom:7mm; }}
.layout-institutional_standard .section-heading {{ padding-bottom:3mm; margin-bottom:5mm; }}
.layout-institutional_standard .report-block-heading {{ margin:5mm 0 2.5mm; }}
.layout-institutional_standard .report-paragraph {{ margin-bottom:3mm; }}
.layout-institutional_standard .report-list {{ margin:1.5mm 0 4mm; }}
.layout-institutional_standard .report-list li {{ margin:1mm 0; }}
.layout-institutional_standard .report-callout {{ margin:4mm 0; padding:3mm 4mm; }}
.layout-institutional_standard .report-table {{ margin:4mm 0; }}
.layout-institutional_standard .report-table th,.layout-institutional_standard .report-table td {{ padding:1.7mm 2.2mm; }}
.layout-institutional_standard .report-table.keep-together {{ break-inside:avoid; page-break-inside:avoid; }}
.layout-institutional_standard .report-table.keep-together table {{ break-inside:avoid; page-break-inside:avoid; }}
.report-table tbody tr:nth-child(even) {{ background:#fafbfd; }} .cell-empty {{ color:#8993a1; }}
.component-note {{ color:var(--muted); font-size:8pt; margin:2mm 0 0; }}
.report-chart-svg {{ width:100%; height:auto; display:block; overflow:visible; }} .chart-axis-label {{ fill:var(--muted); font-size:10px; }}
.chart-unit {{ color:var(--muted); font-size:8pt; }} .chart-legend {{ display:flex; flex-wrap:wrap; gap:4mm; font-size:8pt; margin-top:2mm; }}
.chart-legend-item {{ display:inline-flex; align-items:center; gap:1.5mm; }} .chart-legend-item i {{ width:8px; height:8px; border-radius:50%; display:inline-block; }}
.report-timeline ol {{ list-style:none; padding:0 0 0 4mm; margin:0; border-left:2px solid var(--border); }}
.timeline-item {{ position:relative; padding:0 0 6mm 6mm; break-inside:avoid; }} .timeline-item:before {{ content:''; position:absolute; left:-5.3mm; top:1mm; width:2.5mm; height:2.5mm; border-radius:50%; background:var(--accent); }}
.timeline-date {{ font-size:7.5pt; color:var(--muted); margin-bottom:1mm; }} .timeline-content strong {{ display:inline-block; }} .timeline-content p {{ margin:1mm 0 0; color:var(--muted); }}
.timeline-state,.finding-tag {{ display:inline-block; margin-left:2mm; padding:.5mm 2mm; border:1px solid var(--border); border-radius:10mm; font-size:7pt; color:var(--muted); }}
.finding-card {{ border:1px solid var(--border); border-radius:2mm; padding:5mm; margin:4mm 0; break-inside:avoid; }} .finding-meta {{ display:flex; gap:2mm; flex-wrap:wrap; font-size:7.5pt; color:var(--muted); }}
.finding-card h3 {{ margin:2mm 0; font:700 12pt var(--heading-font); }} .finding-card p {{ margin:0; }} .finding-limitations {{ margin-top:3mm; font-size:8pt; color:var(--muted); }}
.method-ref {{ color:var(--muted); font-size:8pt; margin-bottom:2mm; }} .methodology-block p {{ margin:0 0 3mm; }} .methodology-block ul {{ margin:1mm 0 3mm; padding-left:6mm; }}
.appendix-block {{ page-break-inside:auto; }} .appendix-block p {{ margin:0 0 3mm; }} .appendix-references {{ font-size:8pt; color:var(--muted); }}
.report-divider {{ border:0; border-top:1px solid var(--border); margin:8mm 0; }}
.source-register {{ margin-top:12mm; padding-top:6mm; border-top:2px solid var(--border); break-before:page; page-break-before:always; }}
.source-overview,.source-record-grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:3mm 5mm; margin:0 0 5mm; }}
.source-field {{ min-width:0; padding:2.5mm 3mm; border:1px solid var(--border); border-radius:1.5mm; background:var(--surface); }}
.source-field dt {{ margin:0 0 1mm; color:var(--muted); font-size:7pt; font-weight:700; text-transform:uppercase; letter-spacing:.06em; }}
.source-field dd {{ margin:0; font-size:8pt; line-height:1.4; overflow-wrap:anywhere; word-break:break-word; }}
.source-field-full {{ grid-column:1 / -1; }}
.source-code dd,.source-reference-value,.source-method code {{ font-family:Consolas,"Courier New",monospace; font-size:7pt; overflow-wrap:anywhere; word-break:break-all; }}
.source-subheading {{ margin:6mm 0 3mm; font:700 11pt var(--heading-font); }}
.source-record-list {{ display:grid; gap:3mm; }}
.source-record {{ min-width:0; padding:3.5mm; border:1px solid var(--border); border-radius:2mm; background:#fff; break-inside:avoid; page-break-inside:avoid; }}
.source-record-heading {{ display:flex; flex-direction:column; gap:1.5mm; margin-bottom:2.5mm; padding-bottom:2mm; border-bottom:1px solid var(--border); }}
.source-record-heading span {{ color:var(--muted); font-size:7pt; font-weight:700; text-transform:uppercase; letter-spacing:.06em; }}
.source-reference-value {{ color:var(--ink); overflow-wrap:anywhere; word-break:break-all; }}
.source-method-list {{ margin:0; padding-left:6mm; }}
.source-method {{ margin:2mm 0; overflow-wrap:anywhere; }}
.source-method-version {{ display:inline-block; margin-left:2mm; color:var(--muted); font-size:8pt; }}
.source-method code {{ display:block; margin-top:1mm; }}
.source-method p {{ margin:1mm 0 0; color:var(--muted); font-size:8pt; }}
.source-limitations {{ font-size:8pt; }}
.source-preview-warning {{ padding:3mm; border:1px solid var(--warning); background:#fff8e6; color:var(--ink); font-size:8pt; }}
/* Controlled contents navigation. Page frames are drawn in the PDF margin layer. */
.report-contents {{ padding:14mm 18mm 18mm; }}
.report-contents li {{ list-style:none; padding:3.2mm 0; border-bottom:1px solid var(--border); break-inside:avoid; }}
.report-contents ol {{ padding:0; margin:0; }}
.contents-instruction {{ color:var(--muted); font-size:8pt; margin:-7mm 0 8mm; }}
.contents-link {{ display:flex; align-items:baseline; gap:2mm; color:var(--ink); text-decoration:none; }}
.contents-title {{ font-weight:650; }}
.contents-leader {{ flex:1; border-bottom:1px dotted #aab4c2; min-width:8mm; transform:translateY(-1mm); }}
.contents-destination {{ color:var(--muted); font-size:7.5pt; white-space:nowrap; }}
.report-cover-with-verification .cover-meta-grid {{ margin-top:6mm; }}
.report-cover-with-verification .cover-verification {{ margin-top:5mm; }}
.cover-verification {{ display:flex; align-items:center; gap:3.5mm; margin-top:5mm; padding:2.5mm; border:0.8pt solid var(--border); border-radius:2mm; background:#f8fafc; break-inside:avoid; }}
.cover-verification-qr {{ width:27mm; height:27mm; object-fit:contain; flex:0 0 27mm; background:white; }}
.cover-verification-copy {{ display:flex; flex-direction:column; gap:1mm; min-width:0; }}
.cover-verification-copy strong {{ font-size:7.5pt; letter-spacing:.08em; }}
.cover-verification-copy span {{ font-size:7pt; color:var(--muted); line-height:1.35; }}
.cover-verification-copy code {{ font-size:6.5pt; overflow-wrap:anywhere; color:var(--ink); }}
.cover-verification-copy a {{ color:var(--accent); font-size:7pt; font-weight:700; overflow-wrap:anywhere; }}
.report-canonical-verification {{ page-break-before:always; break-before:page; margin:0; padding:8mm 0; }}
.report-canonical-verification-card {{ display:grid; grid-template-columns:42mm minmax(0,1fr); gap:8mm; align-items:center; border:1px solid var(--border); border-radius:3mm; padding:8mm; background:#f8fafc; break-inside:avoid; }}
.report-canonical-verification-qr {{ width:40mm; height:40mm; object-fit:contain; background:#fff; }}
.report-canonical-verification-copy h2 {{ margin:0 0 3mm; font:700 16pt var(--heading-font); }}
.report-canonical-verification-copy p {{ margin:2mm 0; font-size:9pt; }}
.report-canonical-verification-copy a {{ display:block; margin-top:3mm; color:var(--accent); font-size:8pt; font-weight:700; overflow-wrap:anywhere; }}
.report-canonical-verification-copy code {{ display:block; margin-top:3mm; font-size:7pt; overflow-wrap:anywhere; color:var(--ink); }}
.report-canonical-verification-note {{ margin-top:5mm; padding:4mm; border-left:3px solid var(--warning); background:#fffaf0; font-size:8pt; }}
.cover-meta-grid {{ gap:4mm 10mm; padding-top:6mm; }}
.cover-bottom {{ margin-top:4mm; font-size:6.6pt; }}
.markdown-content {{ overflow-wrap:anywhere; }}
.markdown-content p {{ margin:0 0 3.5mm; orphans:3; widows:3; }}
.markdown-content h3 {{ font:700 13pt/1.25 var(--heading-font); margin:6mm 0 2.5mm; break-after:avoid; page-break-after:avoid; }}
.markdown-content h4 {{ font:700 10.5pt/1.3 var(--heading-font); margin:4mm 0 2mm; break-after:avoid; page-break-after:avoid; }}
.markdown-content h5 {{ font:700 9.2pt/1.3 var(--heading-font); margin:3.5mm 0 1.8mm; break-after:avoid; page-break-after:avoid; }}
.markdown-content h6 {{ font:700 8.5pt/1.3 var(--heading-font); margin:3mm 0 1.5mm; break-after:avoid; page-break-after:avoid; }}
.source-inline-reference {{ display:inline-block; color:#1d4ed8; font:600 7.2pt Consolas,"Courier New",monospace; text-decoration:none; border-bottom:0.4pt solid #93c5fd; }}
.markdown-content ul,.markdown-content ol {{ margin:1.5mm 0 4mm; padding-left:7mm; }}
.markdown-content li {{ margin:1mm 0; orphans:2; widows:2; }}
.markdown-content blockquote {{ margin:3mm 0; padding:2.5mm 4mm; background:var(--accent-soft); border-left:2.5pt solid var(--accent); color:var(--ink); break-inside:avoid; }}
.markdown-content code {{ font-family:Consolas,monospace; font-size:8.5pt; background:#f1f4f8; padding:.3mm 1mm; }}
.markdown-content hr {{ border:0; border-top:1px solid var(--border); margin:4mm 0; }}
/* Keep long Findings narratives readable while reducing unnecessary vertical whitespace. */
.report-section[id*="finding"] .markdown-content p {{ margin:0 0 2.6mm; }}
.report-section[id*="finding"] .markdown-content h3 {{ margin:4.8mm 0 2mm; }}
.report-section[id*="finding"] .markdown-content h4 {{ margin:3.2mm 0 1.5mm; }}
.report-section[id*="finding"] .markdown-content h5 {{ margin:2.8mm 0 1.3mm; }}
.report-section[id*="finding"] .markdown-content h6 {{ margin:2.2mm 0 1.1mm; }}
.report-section[id*="finding"] .markdown-content ul,.report-section[id*="finding"] .markdown-content ol {{ margin:1mm 0 2.8mm; }}
.report-section[id*="finding"] .markdown-content li {{ margin:.7mm 0; }}
.source-method-summary {{ margin:2mm 0 4mm; padding:2.5mm 3mm; border:1px solid var(--border); background:#f8fafc; break-inside:avoid; }}
.source-method-summary-label {{ display:block; font-size:6.5pt; font-weight:800; letter-spacing:.08em; color:var(--muted); margin-bottom:1mm; }}
.source-method-summary-item {{ display:flex; flex-wrap:wrap; align-items:baseline; gap:2mm; font-size:7.4pt; }}
.source-method-summary-item span {{ color:var(--muted); }} .source-method-summary-field {{ display:inline-flex; align-items:baseline; gap:1mm; }} .source-method-summary-field strong {{ color:var(--ink); font-weight:700; }} .source-method-summary-item code {{ overflow-wrap:anywhere; }}
.source-limitations-compact {{ margin:2mm 0 0; padding:2mm 3mm; border-left:2pt solid var(--warning); background:#fffaf0; font-size:7.3pt; break-inside:avoid; }}
.source-limitations-compact strong {{ margin-right:2mm; }}
.source-limitations-compact span + span:before {{ content:' · '; color:var(--muted); }}
.source-record-list {{ gap:2.5mm; }}
.source-record {{ padding:3mm; }}
.source-record-grid {{ gap:2mm 3mm; }}
.source-field {{ padding:2mm 2.5mm; }}
.source-field dt {{ font-size:6.5pt; }}
.source-field dd {{ font-size:7.2pt; }}
.report-endnote {{ border-top:1px solid var(--border); }}
.report-endnote {{ margin:8mm 17mm 0; padding:4mm 0 10mm; border-top:1px solid var(--border); color:var(--muted); font-size:7.5pt; display:flex; justify-content:space-between; gap:8mm; }}
.layout-executive_brief .report-main {{ padding-top:4mm; }} .layout-executive_brief .section-heading {{ font-size:17pt; }}
.layout-technical_report .report-table table {{ font-size:7.6pt; }} .layout-technical_report .report-chart {{ margin:8mm 0; }}
.layout-evidence_report .report-table table {{ font-size:7.2pt; }} .layout-evidence_report .report-section {{ margin-bottom:8mm; }}
@media screen {{ .report-document {{ overflow:hidden; }} }}
@media print {{ html,body {{ background:#fff; }} .report-document {{ width:auto; min-height:0; margin:0; box-shadow:none; }} .screen-header {{ padding:0 0 4mm; }}
.screen-header {{ display:none; }} .report-main {{ padding:0; }} .report-endnote {{ margin-left:0; margin-right:0; }} .report-cover {{ height:250mm; }} a {{ color:inherit; text-decoration:none; }} .contents-destination {{ color:transparent; }}
.report-table {{ break-inside:auto; page-break-inside:auto; }}
.report-table table {{ break-inside:auto; page-break-inside:auto; }}
.report-table table.repeat-header thead {{ display:table-header-group; }} .report-table table.no-repeat-header thead {{ display:table-row-group; }}
.report-table tbody tr {{ break-inside:avoid; page-break-inside:avoid; }}
.metric-card,.finding-card,.timeline-item {{ break-inside:avoid; }}
.source-register {{ break-before:page; page-break-before:always; }}
.source-record {{ break-inside:avoid; page-break-inside:avoid; }} .source-method-summary,.source-limitations-compact {{ break-inside:avoid; page-break-inside:avoid; }} .report-section {{ orphans:3; widows:3; }} .markdown-content h3,.markdown-content h4,.markdown-content h5,.markdown-content h6 {{ break-after:avoid; page-break-after:avoid; }}
.report-block-heading {{ break-after:avoid; page-break-after:avoid; }}
tfoot {{ display:table-footer-group; }}
.report-endnote {{ display:none !important; }}
}}
'''

    @abstractmethod
    def _layout_contract(self) -> str:
        """Concrete layout metadata; forces each layout to document its intent."""
        raise NotImplementedError
