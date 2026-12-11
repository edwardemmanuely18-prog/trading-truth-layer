from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any

from ...contracts.report_blocks import SemanticCodeValue, TableBlock
from ...presentation import format_semantic_label, format_timestamp


def _cell_text(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, SemanticCodeValue):
        return format_semantic_label(value.code)
    if isinstance(value, datetime):
        return format_timestamp(value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _cell(value: Any) -> str:
    if value is None:
        return '<span class="cell-empty">—</span>'
    return escape(_cell_text(value))


def _is_bounded_compact_table(block: TableBlock) -> bool:
    """Keep short, bounded tables with their heading, header and explanatory note.

    Long analytical tables remain fragmentable and continue to repeat their
    column header. This is a presentation heuristic only; it does not alter the
    renderer-neutral report contract or source values.
    """
    if len(block.rows) > 8 or len(block.columns) > 4:
        return False

    cell_texts = [_cell_text(value) for row in block.rows for value in row]
    if any(len(value) > 96 for value in cell_texts):
        return False
    if sum(len(value) for value in cell_texts) > 480:
        return False
    if block.note and len(block.note) > 280:
        return False
    return True


def render_table(block: TableBlock) -> str:
    title = f'<h3 class="component-title">{escape(format_semantic_label(block.title))}</h3>' if block.title else ""
    header = "".join(f"<th scope=\"col\">{escape(format_semantic_label(col))}</th>" for col in block.columns)
    rows = []
    for row in block.rows:
        cells = "".join(f"<td>{_cell(value)}</td>" for value in row)
        rows.append(f"<tr>{cells}</tr>")
    note = f'<p class="component-note">{escape(block.note)}</p>' if block.note else ""
    table_class = "repeat-header" if block.repeat_header else "no-repeat-header"
    is_field_value_table = (
        len(block.columns) == 2
        and tuple(str(column).strip().casefold() for column in block.columns) == ("field", "value")
    )
    figure_classes = ["report-table"]
    if is_field_value_table:
        figure_classes.append("label-value-table")
    if _is_bounded_compact_table(block):
        figure_classes.append("keep-together")
    figure_class = " ".join(figure_classes)
    column_group = (
        '<colgroup><col style="width:28%"><col style="width:72%"></colgroup>'
        if is_field_value_table else ""
    )
    return (
        f'<figure class="{figure_class}">{title}<table class="{table_class}">{column_group}<thead><tr>{header}</tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>{note}</figure>'
    )
