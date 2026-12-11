"""IIS V2 authoring constraints for the canonical report narrative sections."""
from __future__ import annotations

from collections.abc import Sequence

from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock, ParagraphBlock
from app.services.reporting_v2.contracts.report_sections import ReportSection


REPORT_NARRATIVE_SECTION_LABELS = {
    "executive_summary": "Executive summary",
    "scope_and_methodology": "Scope and assessment",
    "findings_and_analysis": "Findings and analysis",
    "conclusion_and_limitations": "Conclusion",
}
REPORT_NARRATIVE_MIN_CHARACTERS = 12
REPORT_NARRATIVE_MAX_CHARACTERS = 12_000


def validate_iis_narrative_section_lengths(sections: Sequence[ReportSection]) -> None:
    """Validate the four IIS narrative sections using trimmed Unicode code points.

    The rule is specific to the IIS Reporting & Closure authoring contract. It is
    not applied to arbitrary report sections or other V2 report producers.
    """
    for section in sections:
        label = REPORT_NARRATIVE_SECTION_LABELS.get(section.section_id)
        if label is None:
            continue

        narrative_parts: list[str] = []
        for block in section.blocks:
            if isinstance(block, ParagraphBlock):
                narrative_parts.append(block.text)
            elif isinstance(block, MarkdownBlock):
                narrative_parts.append(block.content)
        narrative_text = "\n".join(narrative_parts).strip()
        character_count = len(narrative_text)
        if character_count < REPORT_NARRATIVE_MIN_CHARACTERS:
            raise ValueError(
                f"{label} must contain at least {REPORT_NARRATIVE_MIN_CHARACTERS} characters"
            )
        if character_count > REPORT_NARRATIVE_MAX_CHARACTERS:
            raise ValueError(
                f"{label} must not exceed {REPORT_NARRATIVE_MAX_CHARACTERS:,} characters"
            )
