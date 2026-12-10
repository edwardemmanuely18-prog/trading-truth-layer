from __future__ import annotations

import pytest

from app.services.investigation_center_v2.contracts.report_generation import ReportGenerationRequest
from app.services.investigation_center_v2.contracts.report_section_content import (
    validate_iis_narrative_section_lengths,
)
from app.services.reporting_v2.contracts.report_blocks import MarkdownBlock, ParagraphBlock
from app.services.reporting_v2.contracts.report_sections import ReportSection


CANONICAL_SECTION_IDS = (
    "executive_summary",
    "scope_and_methodology",
    "findings_and_analysis",
    "conclusion_and_limitations",
)


def _section(section_id: str, *paragraphs: str) -> ReportSection:
    return ReportSection(
        section_id=section_id,
        title="Narrative section",
        blocks=tuple(
            ParagraphBlock(block_id=f"narrative-{index + 1}", text=text)
            for index, text in enumerate(paragraphs)
        ),
    )


@pytest.mark.parametrize("section_id", CANONICAL_SECTION_IDS)
def test_all_canonical_iis_narrative_sections_enforce_minimum(section_id: str) -> None:
    with pytest.raises(ValueError, match="at least 12 characters"):
        validate_iis_narrative_section_lengths([_section(section_id, "Too short")])


@pytest.mark.parametrize("section_id", CANONICAL_SECTION_IDS)
def test_all_canonical_iis_narrative_sections_accept_exact_minimum(section_id: str) -> None:
    validate_iis_narrative_section_lengths([_section(section_id, "123456789012")])


def test_narrative_section_accepts_exact_12000_character_maximum() -> None:
    validate_iis_narrative_section_lengths([_section("findings_and_analysis", "x" * 12000)])


def test_narrative_section_rejects_aggregate_paragraph_content_over_12000() -> None:
    with pytest.raises(ValueError, match="must not exceed 12,000 characters"):
        validate_iis_narrative_section_lengths([
            _section("findings_and_analysis", "x" * 6000, "y" * 6000)
        ])


def test_character_count_uses_unicode_code_points() -> None:
    validate_iis_narrative_section_lengths([
        _section("executive_summary", "😀" * 12)
    ])


def test_noncanonical_sections_are_not_subject_to_the_iis_form_minimum() -> None:
    validate_iis_narrative_section_lengths([_section("assessment", "Short")])


def test_generation_request_rejects_short_narrative_before_generation() -> None:
    with pytest.raises(ValueError, match="at least 12 characters"):
        ReportGenerationRequest(
            mode="CREATE",
            generation_reason="Initial governed report generation",
            idempotency_key="generation-minimum-001",
            contract={"audience": "INTERNAL_REVIEWER"},
            sections=[_section("findings_and_analysis", "Too short")],
            verification_base_url="https://ttl.example",
        )


def test_generation_request_accepts_canonical_narrative_at_boundaries() -> None:
    payload = ReportGenerationRequest(
        mode="CREATE",
        generation_reason="Initial governed report generation",
        idempotency_key="generation-boundaries-001",
        contract={"audience": "INTERNAL_REVIEWER"},
        sections=[
            _section("executive_summary", "123456789012"),
            _section("findings_and_analysis", "x" * 12000),
        ],
        verification_base_url="https://ttl.example",
    )
    assert len(payload.sections) == 2


def _markdown_section(section_id: str, content: str) -> ReportSection:
    return ReportSection(
        section_id=section_id,
        title="Narrative section",
        blocks=(MarkdownBlock(block_id="markdown-narrative", content=content),),
    )


def test_markdown_narrative_blocks_obey_same_iis_character_limits() -> None:
    validate_iis_narrative_section_lengths([
        _markdown_section("executive_summary", "123456789012"),
        _markdown_section("findings_and_analysis", "x" * 12000),
    ])
    with pytest.raises(ValueError, match="at least 12 characters"):
        validate_iis_narrative_section_lengths([
            _markdown_section("findings_and_analysis", "too short")
        ])
    with pytest.raises(Exception, match="at most 12000 characters"):
        _markdown_section("conclusion_and_limitations", "x" * 12001)
