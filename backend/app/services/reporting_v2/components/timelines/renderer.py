from __future__ import annotations

from html import escape

from ...contracts.report_blocks import TimelineBlock
from ...presentation import format_semantic_label, format_timestamp


def render_timeline(block: TimelineBlock) -> str:
    title = f'<h3 class="component-title">{escape(format_semantic_label(block.title))}</h3>' if block.title else ""
    items = []
    for event in block.events:
        detail = f'<p>{escape(event.detail)}</p>' if event.detail else ""
        state = (
            f'<span class="timeline-state">{escape(format_semantic_label(event.state))}</span>'
            if event.state else ""
        )
        items.append(
            '<li class="timeline-item">'
            f'<div class="timeline-date">{escape(format_timestamp(event.occurred_at))}</div>'
            f'<div class="timeline-content"><strong>{escape(format_semantic_label(event.title))}</strong>{state}{detail}</div>'
            '</li>'
        )
    return f'<section class="report-timeline">{title}<ol>{"".join(items)}</ol></section>'
