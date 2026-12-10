from datetime import datetime, timezone

import pytest

from app.services.reporting_v2.contracts import (
    CalloutBlock,
    ChartBlock,
    ChartSeries,
    ChartType,
    FindingBlock,
    HeadingBlock,
    MethodReference,
    MetricGridBlock,
    MetricValue,
    ParagraphBlock,
    ReportDocument,
    ReportMetadata,
    ReportSection,
    SourceLineage,
    SourceReference,
    TableBlock,
    TimelineBlock,
    TimelineEvent,
)


@pytest.fixture
def sample_document():
    metadata = ReportMetadata(
        report_id="RPT-IIS-TEST-0001",
        report_type="investigation_report",
        domain="IIS",
        title="Institutional Investigation Report",
        subtitle="Governed sample document",
        issuer="Trading Truth Layer",
        subject="Sample investigation",
        generated_by="test-suite",
        created_at=datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc),
    )
    lineage = SourceLineage(
        snapshot_ref="snap:iis-case-001:v3",
        sources=(
            SourceReference(
                source_ref="iis:case-001",
                source_domain="IIS",
                object_type="investigation_case",
                source_version="3",
                source_snapshot_ref="iis:case-001:v3",
            ),
            SourceReference(
                source_ref="registry:evidence-001",
                source_domain="Evidence Registry",
                object_type="evidence_record",
                source_version="2",
                source_snapshot_ref="registry:evidence-001:v2",
                scope="evidence record for a defined account and period",
            ),
        ),
        methods=(MethodReference(method_ref="method:review", method_name="Independent review", method_version="1.0"),),
        scope_statement="Test scope only; no live case data.",
        limitations=("Fixture data is synthetic.",),
    )
    sections = (
        ReportSection(
            section_id="executive-summary",
            title="Executive Summary",
            description="Summary of the governed result.",
            blocks=(
                ParagraphBlock(block_id="summary-p1", text="The report uses canonical source references."),
                MetricGridBlock(block_id="metrics", metrics=(MetricValue(label="Findings", value=3), MetricValue(label="Open actions", value=1))),
                CalloutBlock(block_id="limitation-callout", title="Important limitation", text="This is a synthetic test document."),
            ),
        ),
        ReportSection(
            section_id="detail",
            title="Detailed Assessment",
            blocks=(
                HeadingBlock(block_id="subheading", text="Finding detail", level=3),
                FindingBlock(block_id="finding", finding_ref="FND-001", title="Source gap", status="APPROVED", materiality="MODERATE", narrative="A test finding narrative."),
                TableBlock(block_id="table", title="Evidence register", columns=("Reference", "Version"), rows=(("EV-001", "2"),)),
                ChartBlock(block_id="chart", title="Illustrative trend", chart_type=ChartType.LINE, labels=("T1", "T2", "T3"), series=(ChartSeries(name="Series A", values=(1.0, 2.0, 1.5)),)),
                TimelineBlock(block_id="timeline", events=(TimelineEvent(occurred_at=datetime(2026, 1, 1, tzinfo=timezone.utc), title="Case opened"), TimelineEvent(occurred_at=datetime(2026, 1, 2, tzinfo=timezone.utc), title="Evidence received"))),
            ),
        ),
    )
    return ReportDocument(metadata=metadata, source_lineage=lineage, sections=sections)
