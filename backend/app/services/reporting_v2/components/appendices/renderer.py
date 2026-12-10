from __future__ import annotations

from html import escape

from ...contracts.report_blocks import AppendixBlock
from ...presentation import format_semantic_label


def render_appendix(block: AppendixBlock) -> str:
    paragraphs = "".join(f"<p>{escape(item)}</p>" for item in block.paragraphs)
    refs = ""
    if block.references:
        refs = '<div class="appendix-references"><h4>References</h4><ul>' + "".join(
            f"<li>{escape(item)}</li>" for item in block.references
        ) + "</ul></div>"
    return f'<section class="appendix-block"><h3>{escape(format_semantic_label(block.title))}</h3>{paragraphs}{refs}</section>'
