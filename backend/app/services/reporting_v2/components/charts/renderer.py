from __future__ import annotations

from html import escape

from ...contracts.report_blocks import ChartBlock, ChartType
from ...themes.theme import ReportTheme
from ...presentation import format_semantic_label


def render_chart(block: ChartBlock, theme: ReportTheme) -> str:
    width, height = 720, 300
    left, right, top, bottom = 56, 20, 28, 58
    plot_w, plot_h = width - left - right, height - top - bottom
    values = [value for series in block.series for value in series.values]
    low = min(0.0, min(values))
    high = max(0.0, max(values))
    if high == low:
        high = low + 1.0
    spread = high - low
    colors = [theme.accent, theme.success, theme.warning, theme.risk, "#64748B", "#7C3AED", "#0F766E", "#BE185D"]

    def y_coord(value: float) -> float:
        return top + ((high - value) / spread) * plot_h

    grid = []
    for tick in range(5):
        val = high - spread * tick / 4
        y = top + plot_h * tick / 4
        grid.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width-right}" y2="{y:.1f}" stroke="{theme.border}" stroke-width="1"/>'
            f'<text x="{left-10}" y="{y+4:.1f}" text-anchor="end" class="chart-axis-label">{val:,.2f}</text>'
        )
    label_positions = []
    for index, label in enumerate(block.labels):
        x = left + (plot_w * (index + 0.5) / len(block.labels))
        label_positions.append(x)
        grid.append(
            f'<text x="{x:.1f}" y="{height-26}" text-anchor="middle" class="chart-axis-label">{escape(format_semantic_label(label[:24]))}</text>'
        )

    marks = []
    if block.chart_type == ChartType.BAR:
        group_width = plot_w / len(block.labels)
        bar_width = min(34.0, group_width * 0.72 / len(block.series))
        zero_y = y_coord(0.0)
        for series_index, series in enumerate(block.series):
            color = colors[series_index % len(colors)]
            for index, value in enumerate(series.values):
                x = left + group_width * index + group_width / 2
                x += (series_index - (len(block.series) - 1) / 2) * bar_width
                y = y_coord(value)
                rect_y = min(y, zero_y)
                rect_h = max(1.0, abs(zero_y - y))
                marks.append(
                    f'<rect x="{x-bar_width/2:.1f}" y="{rect_y:.1f}" width="{bar_width-2:.1f}" height="{rect_h:.1f}" rx="3" fill="{color}"/>'
                )
    else:
        for series_index, series in enumerate(block.series):
            color = colors[series_index % len(colors)]
            points = " ".join(f"{label_positions[i]:.1f},{y_coord(value):.1f}" for i, value in enumerate(series.values))
            marks.append(f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
            for index, value in enumerate(series.values):
                marks.append(f'<circle cx="{label_positions[index]:.1f}" cy="{y_coord(value):.1f}" r="4" fill="{color}"/>')

    legend = "".join(
        f'<span class="chart-legend-item"><i style="background:{colors[i % len(colors)]}"></i>{escape(format_semantic_label(series.name))}</span>'
        for i, series in enumerate(block.series)
    )
    unit = f'<span class="chart-unit">{escape(block.unit_label)}</span>' if block.unit_label else ""
    note = f'<p class="component-note">{escape(block.note)}</p>' if block.note else ""
    svg = (
        f'<svg class="report-chart-svg" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(block.title)}">'
        f'{"".join(grid)}{"".join(marks)}</svg>'
    )
    return (
        f'<figure class="report-chart"><h3 class="component-title">{escape(format_semantic_label(block.title))}</h3>{unit}{svg}'
        f'<figcaption class="chart-legend">{legend}</figcaption>{note}</figure>'
    )
