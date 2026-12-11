from __future__ import annotations

from html import escape

from ...contracts.report_blocks import MethodologyBlock
from ...presentation import format_semantic_label


def render_methodology(block: MethodologyBlock) -> str:
    version = ""
    if block.method_ref or block.method_version:
        value = " · ".join(item for item in (block.method_ref, block.method_version) if item)
        version = f'<div class="method-ref">{escape(value)}</div>'
    groups = []
    if block.assumptions:
        groups.append('<h4>Assumptions</h4><ul>' + "".join(f"<li>{escape(x)}</li>" for x in block.assumptions) + "</ul>")
    if block.exclusions:
        groups.append('<h4>Exclusions</h4><ul>' + "".join(f"<li>{escape(x)}</li>" for x in block.exclusions) + "</ul>")
    return (
        f'<section class="methodology-block"><h3 class="component-title">{escape(format_semantic_label(block.title))}</h3>{version}'
        f'<p>{escape(block.description)}</p>{"".join(groups)}</section>'
    )
