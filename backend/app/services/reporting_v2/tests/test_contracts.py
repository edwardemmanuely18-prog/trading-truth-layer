from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.services.reporting_v2.contracts import (
    ChartBlock,
    ChartSeries,
    ChartType,
    ReportDocument,
    ReportMetadata,
    ReportSection,
    SourceLineage,
    SourceReference,
    TableBlock,
)


def test_report_document_round_trips_as_json_compatible_contract(sample_document):
    data = sample_document.to_contract_dict()
    rebuilt = ReportDocument.model_validate(data)
    assert rebuilt.metadata.report_id == sample_document.metadata.report_id
    assert rebuilt.source_lineage.snapshot_ref == sample_document.source_lineage.snapshot_ref
    assert rebuilt.layout_id == "institutional_standard"


def test_report_metadata_rejects_naive_timestamps():
    with pytest.raises(ValidationError):
        ReportMetadata(
            report_id="RPT-001",
            report_type="test",
            domain="IIS",
            title="Test report",
            created_at=datetime(2026, 1, 1),
        )


def test_source_reference_hash_must_be_sha256():
    with pytest.raises(ValidationError):
        SourceReference(
            source_ref="registry:e1", source_domain="Registry", object_type="evidence",
            source_version="1", content_sha256="not-a-hash",
        )


def test_table_rejects_mismatched_row_width():
    with pytest.raises(ValidationError):
        TableBlock(block_id="bad-table", columns=("A", "B"), rows=(("only-one",),))


def test_chart_rejects_series_length_mismatch():
    with pytest.raises(ValidationError):
        ChartBlock(block_id="bad-chart", title="Bad chart", chart_type=ChartType.BAR,
                   labels=("A", "B"), series=(ChartSeries(name="X", values=(1.0,)),))


def test_contracts_reject_unknown_fields(sample_document):
    payload = sample_document.to_contract_dict()
    payload["unapproved_extension"] = True
    with pytest.raises(ValidationError):
        ReportDocument.model_validate(payload)


def test_report_document_is_immutable(sample_document):
    with pytest.raises(ValidationError):
        sample_document.layout_id = "executive_brief"


def test_report_identity_and_version_are_path_safe():
    with pytest.raises(ValidationError):
        ReportMetadata(report_id="bad/id", report_type="test", domain="IIS", title="Test report")
    with pytest.raises(ValidationError):
        ReportMetadata(report_id="CON", report_type="test", domain="IIS", title="Test report")
    with pytest.raises(ValidationError):
        ReportMetadata(report_id="RPT-001", report_type="test", domain="IIS", title="Test report", version="1.0.")

def _report_sections(count: int) -> list[dict]:
    from app.services.reporting_v2.contracts import ParagraphBlock

    return [
        ReportSection(
            section_id=f"allocator-section-{index:03d}",
            title=f"Allocator section {index}",
            blocks=(
                ParagraphBlock(
                    block_id=f"allocator-block-{index:03d}",
                    text="Bounded allocator due-diligence section content.",
                ),
            ),
        ).model_dump()
        for index in range(count)
    ]


def test_report_document_accepts_allocator_report_section_capacity(sample_document):
    payload = sample_document.to_contract_dict()

    # 132 matches the production failure; 320 is the documented hard bound.
    for count in (132, 320):
        payload["sections"] = _report_sections(count)
        document = ReportDocument.model_validate(payload)
        assert len(document.sections) == count


def test_report_document_rejects_sections_above_allocator_capacity(sample_document):
    payload = sample_document.to_contract_dict()
    payload["sections"] = _report_sections(321)

    with pytest.raises(ValidationError, match="at most 320 items"):
        ReportDocument.model_validate(payload)

