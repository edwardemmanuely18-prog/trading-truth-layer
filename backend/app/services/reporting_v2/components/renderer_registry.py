"""Dispatches typed report blocks to the reusable HTML component renderers."""
from __future__ import annotations

from html import escape

from ..contracts.report_blocks import (
    AppendixBlock, BulletListBlock, CalloutBlock, ChartBlock, DividerBlock,
    FindingBlock, HeadingBlock, MarkdownBlock, MethodologyBlock, MetricGridBlock, SemanticCodeValue,
    ParagraphBlock, TableBlock, TimelineBlock,
)
from ..themes.theme import ReportTheme
from ..presentation import format_semantic_label
from .appendices.renderer import render_appendix
from .charts.renderer import render_chart
from .findings.renderer import render_finding
from .methodology.renderer import render_methodology
from .markdown.renderer import render_markdown
from .tables.renderer import render_table
from .timelines.renderer import render_timeline


def render_block(block: object, theme: ReportTheme) -> str:
    if isinstance(block, HeadingBlock):
        return f'<h{block.level} class="report-block-heading">{escape(block.text)}</h{block.level}>'
    if isinstance(block, ParagraphBlock):
        css = "report-paragraph emphasis" if block.emphasis else "report-paragraph"
        return f'<p class="{css}">{escape(block.text)}</p>'
    if isinstance(block, MarkdownBlock):
        return render_markdown(block)
    if isinstance(block, BulletListBlock):
        tag = "ol" if block.ordered else "ul"
        items = "".join(f"<li>{escape(item)}</li>" for item in block.items)
        return f'<{tag} class="report-list">{items}</{tag}>'
    if isinstance(block, CalloutBlock):
        return (
            f'<aside class="report-callout tone-{block.tone.value}">'
            f'<strong>{escape(block.title)}</strong><p>{escape(block.text)}</p></aside>'
        )
    if isinstance(block, MetricGridBlock):
        items = []
        for metric in block.metrics:
            unit = f'<span class="metric-unit">{escape(metric.unit)}</span>' if metric.unit else ""
            note = f'<span class="metric-note">{escape(metric.note)}</span>' if metric.note else ""
            raw_value = format_semantic_label(metric.value.code) if isinstance(metric.value, SemanticCodeValue) else str(metric.value)
            value = escape(raw_value)
            items.append(
                f'<div class="metric-card"><span class="metric-label">{escape(metric.label)}</span>'
                f'<strong class="metric-value">{value}{unit}</strong>{note}</div>'
            )
        return f'<div class="metric-grid">{"".join(items)}</div>'
    if isinstance(block, TableBlock):
        return render_table(block)
    if isinstance(block, ChartBlock):
        return render_chart(block, theme)
    if isinstance(block, TimelineBlock):
        return render_timeline(block)
    if isinstance(block, FindingBlock):
        return render_finding(block)
    if isinstance(block, MethodologyBlock):
        return render_methodology(block)
    if isinstance(block, AppendixBlock):
        return render_appendix(block)
    if isinstance(block, DividerBlock):
        return '<hr class="report-divider"/>'
    raise TypeError(f"Unsupported report block type: {type(block).__name__}")
