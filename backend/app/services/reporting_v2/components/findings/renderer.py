from __future__ import annotations

from html import escape

from ...contracts.report_blocks import FindingBlock
from ...presentation import format_semantic_label


def render_finding(block: FindingBlock) -> str:
    materiality = (
        f'<span class="finding-tag">{escape(format_semantic_label(block.materiality))}</span>'
        if block.materiality else ""
    )
    limitations = ""
    if block.limitations:
        limitations = '<div class="finding-limitations"><strong>Limitations</strong><ul>' + "".join(
            f"<li>{escape(item)}</li>" for item in block.limitations
        ) + "</ul></div>"
    return (
        '<article class="finding-card">'
        f'<div class="finding-meta"><span>{escape(block.finding_ref)}</span>'
        f'<span>{escape(format_semantic_label(block.status))}</span>{materiality}</div>'
        f'<h3>{escape(format_semantic_label(block.title))}</h3><p>{escape(block.narrative)}</p>{limitations}'
        '</article>'
    )
