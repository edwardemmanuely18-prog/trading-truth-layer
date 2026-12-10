from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from types import SimpleNamespace

import pytest

from app.services.investigation_center_v2.contracts.report_assembly import (
    ReportAssemblyConflict,
    ReportAssemblyRequest,
    ReportAssemblyValidationError,
    build_report_document,
)
from app.services.investigation_center_v2.contracts.report_generation import ReportGenerationRequest
from app.services.investigation_center_v2.contracts.reporting import sha256_json
from app.services.reporting_v2.contracts.report_blocks import FindingBlock, MarkdownBlock, ParagraphBlock
from app.services.reporting_v2.contracts.report_sections import ReportSection
from app.services.investigation_center_v2.services.report_assembly import (
    ReportAssemblyService,
    ReportAssemblyServiceConflict,
)


def _fixture(audience="INTERNAL_REVIEWER"):
    captured_at = datetime(2026, 11, 12, 0, 0, tzinfo=timezone.utc).isoformat()
    references = [
        {
            "source_domain": "IIS", "object_type": "INVESTIGATION_CASE",
            "canonical_id": "IIS-CASE-001", "source_version": "12",
            "source_snapshot_ref": "a" * 64, "content_sha256": "a" * 64,
            "relationship": "CONTEXTUALIZES", "scope": "Case state at capture",
            "resolution_state": "VERIFIED_AGAINST_IIS_CANONICAL_RECORD",
        },
        {
            "source_domain": "IIS", "object_type": "SCOPE_VERSION",
            "canonical_id": "IIS-SCOPE-001", "source_version": "2",
            "source_snapshot_ref": "b" * 64, "content_sha256": "b" * 64,
            "relationship": "LIMITS", "scope": "Approved scope version 2",
            "resolution_state": "VERIFIED_AGAINST_IIS_CANONICAL_RECORD",
        },
        {
            "source_domain": "IIS", "object_type": "FINDING_VERSION",
            "canonical_id": "IIS-FIND-001", "source_version": "3",
            "source_snapshot_ref": "c" * 64, "content_sha256": "c" * 64,
            "relationship": "SUPPORTS", "scope": "Approved finding version",
            "resolution_state": "VERIFIED_AGAINST_IIS_CANONICAL_RECORD",
        },
    ]
    snapshot = {
        "snapshot_id": "iis-report-source-snapshot:test-001",
        "captured_at": captured_at,
        "workspace_id": 7,
        "investigation_id": "IIS-CASE-001",
        "case_status": "ACTIVE",
        "case_classification": "CONFIDENTIAL",
        "authority_status": "AUTHORIZED",
        "case_composite_snapshot_id": "ucs-snapshot-1",
        "scope_version_id": "IIS-SCOPE-001",
        "scope_version_number": 2,
        "scope_hash": "b" * 64,
        "snapshot_semantics": "IMMUTABLE_SOURCE_REFERENCE_MANIFEST",
        "snapshot_hash_scope": "Snapshot metadata and canonical reference manifest",
        "external_reference_validation": "REMAINS_WITH_EACH_CANONICAL_SOURCE_DOMAIN",
        "references": references,
    }
    snapshot["snapshot_sha256"] = sha256_json(snapshot)
    methodology = {
        "methodology_ref": "IIS-METHOD-001",
        "methodology_name": "Documentary evidence reconciliation",
        "methodology_version": "1.0",
        "description": "Compare source records to the approved mandate and scope.",
        "criteria": ["Exact source version", "Evidence lineage", "Contradiction assessment"],
        "assumptions": ["Source owner records are canonical for their domain"],
        "exclusions": ["No independent legal opinion"],
        "limitations": ["External source payloads are not re-digested by IIS"],
    }
    contract = {
        "report_type": "DETAILED_INVESTIGATION_REPORT",
        "title": "Investigation report — case 001",
        "purpose": "Record the supported investigative assessment for internal review.",
        "audience": audience,
        "disclosure_layer": "INVESTIGATIVE_ASSESSMENT",
        "classification": "CONFIDENTIAL",
        "scope_version_id": "IIS-SCOPE-001",
        "scope_version_number": 2,
        "methodology": methodology,
        "source_references": [
            {
                "source_domain": "IIS", "object_type": "FINDING_VERSION",
                "canonical_id": "IIS-FIND-001", "source_version": "3",
                "source_snapshot_ref": "c" * 64, "content_sha256": "c" * 64,
                "relationship": "SUPPORTS", "scope": "Approved finding version",
            }
        ],
        "layout_id": "institutional_standard",
        "layout_version": "1.0.0",
        "idempotency_key": "report-contract-key-001",
        "source_snapshot": snapshot,
    }
    report = {"report_id": "IIS-RPT-001", "report_type": contract["report_type"]}
    version = {
        "report_id": "IIS-RPT-001",
        "version_number": 1,
        "title": contract["title"],
        "purpose": contract["purpose"],
        "audience": audience,
        "disclosure_layer": contract["disclosure_layer"],
        "classification": contract["classification"],
        "layout_id": contract["layout_id"],
        "layout_version": contract["layout_version"],
        "created_at": datetime(2026, 11, 12, 0, 1, tzinfo=timezone.utc),
        "contract_json": contract,
        "contract_hash": sha256_json(contract),
        "source_snapshot_sha256": snapshot["snapshot_sha256"],
    }
    return report, version, snapshot, methodology


def _section(block=None):
    return ReportSection(
        section_id="assessment",
        title="Investigative assessment",
        blocks=(block or ParagraphBlock(block_id="assessment-p1", text="The record supports the bounded conclusion stated here."),),
    )


def test_builds_renderer_neutral_document_from_exact_immutable_iis_contracts():
    report, version, snapshot, methodology = _fixture()
    document, stored = build_report_document(
        report=report, version=version, snapshot_value=snapshot,
        methodology_value=methodology, section_values=[_section()], generated_by="user-1",
    )
    assert document.metadata.report_id == "IIS-RPT-001"
    assert document.metadata.intended_audience.value == "INTERNAL_REVIEWER"
    assert document.metadata.classification.value == "CONFIDENTIAL"
    assert document.source_lineage.snapshot_ref == snapshot["snapshot_id"]
    assert document.source_lineage.snapshot_sha256 == snapshot["snapshot_sha256"]
    assert len(document.source_lineage.sources) == 3
    assert len(document.source_lineage.methods) == 1
    assert document.sections[0].section_id == "iis-methodology"
    assert stored["contract_hash"] == version["contract_hash"]
    assert stored["source_snapshot_sha256"] == version["source_snapshot_sha256"]
    assert stored["document_sha256"] == sha256_json(document.to_contract_dict())
    assert "NOT AUTHORIZATION FOR EXTERNAL DISCLOSURE" in document.footer_note


def test_findings_narrative_is_promoted_to_safe_markdown_and_lineage_limitations_are_not_repeated():
    report, version, snapshot, methodology = _fixture()
    findings = ReportSection(
        section_id="findings_analysis",
        title="Findings and Analysis",
        blocks=(ParagraphBlock(
            block_id="findings-p1",
            text=(
                "# Findings and Analysis\n\n## Q-003 — Independent approval\n\n"
                "**Outcome: Not assessed.**\n\n- Test execution evidence unavailable"
            ),
        ),),
    )
    document, _ = build_report_document(
        report=report, version=version, snapshot_value=snapshot,
        methodology_value=methodology, section_values=[_section(), findings], generated_by="user-1",
    )

    rendered_findings = next(section for section in document.sections if section.title == "Findings and Analysis")
    assert isinstance(rendered_findings.blocks[0], MarkdownBlock)
    assert rendered_findings.page_break_before is True
    assert document.source_lineage.limitations == ()

    from app.services.reporting_v2.renderers import HTMLDocumentRenderer
    html = HTMLDocumentRenderer().render_html(document)
    assert '<strong>Outcome: Not assessed.</strong>' in html
    assert '<ul class="markdown-list">' in html
    assert "# Findings and Analysis" not in html
    assert "**Outcome: Not assessed.**" not in html
    assert html.count("External source payloads are not re-digested by IIS") == 1


def test_iis_major_findings_and_conclusion_sections_start_on_new_pages():
    report, version, snapshot, methodology = _fixture()
    findings = ReportSection(
        section_id="findings_analysis",
        title="Findings and Analysis",
        blocks=(ParagraphBlock(block_id="findings-p1", text="Bounded findings narrative."),),
    )
    conclusion = ReportSection(
        section_id="conclusion_and_limitations",
        title="Conclusion and Limitations",
        blocks=(ParagraphBlock(block_id="conclusion-p1", text="Bounded conclusion."),),
    )
    document, _ = build_report_document(
        report=report, version=version, snapshot_value=snapshot,
        methodology_value=methodology, section_values=[_section(), findings, conclusion], generated_by="user-1",
    )
    by_title = {section.title: section for section in document.sections}
    assert by_title["Findings and Analysis"].page_break_before is True
    assert by_title["Conclusion and Limitations"].page_break_before is True


def test_finding_block_must_bind_to_exact_finding_id_and_version_in_snapshot():
    report, version, snapshot, methodology = _fixture()
    valid = FindingBlock(
        block_id="finding-1", finding_ref="IIS-FIND-001@3",
        title="Finding", status="APPROVED", materiality="MODERATE",
        narrative="A bounded supported finding statement.",
    )
    document, _ = build_report_document(
        report=report, version=version, snapshot_value=snapshot,
        methodology_value=methodology, section_values=[_section(valid)], generated_by="user-1",
    )
    assert document.sections[1].blocks[0].finding_ref == "IIS-FIND-001@3"

    invalid = FindingBlock(
        block_id="finding-2", finding_ref="IIS-FIND-001@2",
        title="Finding", status="APPROVED", narrative="A bounded supported finding statement.",
    )
    with pytest.raises(ReportAssemblyValidationError, match="not bound to an exact approved IIS FINDING_VERSION"):
        build_report_document(
            report=report, version=version, snapshot_value=snapshot,
            methodology_value=methodology, section_values=[_section(invalid)], generated_by="user-1",
        )


@pytest.mark.parametrize("audience", ["ALLOCATOR", "AUTHORIZED_EXTERNAL", "PUBLIC"])
def test_external_audiences_are_not_renderable_in_iis0803(audience):
    report, version, snapshot, methodology = _fixture(audience)
    with pytest.raises(ReportAssemblyConflict, match="limited to INTERNAL_REVIEWER and MANAGEMENT"):
        build_report_document(
            report=report, version=version, snapshot_value=snapshot,
            methodology_value=methodology, section_values=[_section()], generated_by="user-1",
        )


def test_rejects_tampered_contract_or_source_snapshot_hash():
    report, version, snapshot, methodology = _fixture()
    version["contract_json"] = {**version["contract_json"], "purpose": "tampered"}
    with pytest.raises(ReportAssemblyValidationError, match="contract hash"):
        build_report_document(
            report=report, version=version, snapshot_value=snapshot,
            methodology_value=methodology, section_values=[_section()], generated_by="user-1",
        )


def test_request_contract_is_strict_and_typed():
    payload = ReportAssemblyRequest(
        idempotency_key="assembly-operation-001",
        sections=[_section().model_dump(mode="json")],
    )
    assert payload.sections[0].section_id == "assessment"
    with pytest.raises(Exception):
        ReportAssemblyRequest.model_validate({
            "idempotency_key": "assembly-operation-002",
            "sections": [_section().model_dump(mode="json")],
            "metadata": {"classification": "PUBLIC"},
        })


@pytest.mark.parametrize("section_id", [
    "executive_summary",
    "scope_and_methodology",
    "findings_and_analysis",
    "conclusion_and_limitations",
])
def test_canonical_iis_narrative_sections_enforce_twelve_character_minimum(section_id):
    section = ReportSection(
        section_id=section_id,
        title="Narrative section",
        blocks=(ParagraphBlock(block_id="narrative-p1", text="Too short"),),
    )
    with pytest.raises(Exception, match="at least 12 characters"):
        ReportAssemblyRequest(idempotency_key="assembly-minimum-001", sections=[section])


def test_generation_request_rejects_short_canonical_narrative_before_generation():
    section = ReportSection(
        section_id="findings_and_analysis",
        title="Findings and Analysis",
        blocks=(ParagraphBlock(block_id="findings-short", text="Too short"),),
    )
    with pytest.raises(Exception, match="at least 12 characters"):
        ReportGenerationRequest(
            mode="CREATE",
            generation_reason="Initial governed report generation",
            idempotency_key="generation-minimum-001",
            contract={"audience": "INTERNAL_REVIEWER"},
            sections=[section],
            verification_base_url="http://localhost:3001",
        )


def test_canonical_iis_narrative_sections_accept_exact_minimum_and_maximum():
    minimum = ReportSection(
        section_id="executive_summary",
        title="Executive Summary",
        blocks=(ParagraphBlock(block_id="summary-min", text="123456789012"),),
    )
    maximum = ReportSection(
        section_id="findings_and_analysis",
        title="Findings and Analysis",
        blocks=(ParagraphBlock(block_id="findings-max", text="x" * 12000),),
    )
    payload = ReportAssemblyRequest(
        idempotency_key="assembly-boundaries-001",
        sections=[minimum, maximum],
    )
    assert len(payload.sections) == 2


def test_canonical_iis_narrative_section_enforces_combined_paragraph_maximum():
    section = ReportSection(
        section_id="findings_and_analysis",
        title="Findings and Analysis",
        blocks=(
            ParagraphBlock(block_id="findings-p1", text="x" * 6000),
            ParagraphBlock(block_id="findings-p2", text="y" * 6000),
        ),
    )
    with pytest.raises(Exception, match="must not exceed 12,000 characters"):
        ReportAssemblyRequest(idempotency_key="assembly-aggregate-001", sections=[section])


def test_noncanonical_typed_report_sections_keep_existing_contract_behavior():
    payload = ReportAssemblyRequest(
        idempotency_key="assembly-other-section-001",
        sections=[_section(ParagraphBlock(block_id="assessment-p1", text="Short"))],
    )
    assert payload.sections[0].section_id == "assessment"


class _ArtifactRepository:
    def __init__(self, document_row, artifact_row):
        self.document_row = document_row
        self.artifact_row = artifact_row

    def get_document(self, *args, **kwargs):
        return self.document_row

    def get_artifact_for_document(self, *args, **kwargs):
        return self.artifact_row


class _MemoryStorage:
    def __init__(self, content):
        self.content = content

    def get(self, key):
        if self.content is None:
            raise FileNotFoundError(key)
        return self.content


def _submission_service(content=b"%PDF-1.7\\nreport-pdf"):
    document_json = {"document_id": "doc-1", "sections": [{"section_id": "summary"}]}
    document_hash = sha256_json(document_json)
    contract_hash = "d" * 64
    snapshot_hash = "e" * 64
    content_hash = hashlib.sha256(content).hexdigest()
    document_row = {
        "document_id": "doc-1",
        "document_json": document_json,
        "document_sha256": document_hash,
        "contract_hash": contract_hash,
        "source_snapshot_sha256": snapshot_hash,
    }
    artifact_row = {
        "artifact_id": "art-1",
        "artifact_status": "INTERNAL_REVIEW_COPY",
        "storage_key": "iis-reports/report/v000001/file.pdf",
        "document_sha256": document_hash,
        "contract_hash": contract_hash,
        "source_snapshot_sha256": snapshot_hash,
        "content_sha256": content_hash,
        "byte_length": len(content),
    }
    service = ReportAssemblyService.__new__(ReportAssemblyService)
    # These focused tests exercise persisted-document/PDF byte validation only.
    # Supply the request-session shape used by the runtime resolver; each test
    # explicitly disables AIV2 producer enforcement for this isolated path.
    service.db = SimpleNamespace(info={})
    service.repo = _ArtifactRepository(document_row, artifact_row)
    service.storage = _MemoryStorage(content)
    return service, contract_hash, snapshot_hash


def test_submission_requires_pdf_bytes_to_remain_present_and_hash_valid(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    service, contract_hash, snapshot_hash = _submission_service()
    artifact = service.assert_artifact_ready_for_submission(
        workspace_id=7,
        investigation_id="IIS-CASE-001",
        report_id="IIS-RPT-001",
        version_number=1,
        expected_contract_hash=contract_hash,
        expected_source_snapshot_sha256=snapshot_hash,
    )
    assert artifact["artifact_status"] == "INTERNAL_REVIEW_COPY"


def test_submission_blocks_when_pdf_bytes_are_missing(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    service, contract_hash, snapshot_hash = _submission_service()
    service.storage = _MemoryStorage(None)
    with pytest.raises(ReportAssemblyServiceConflict, match="unavailable"):
        service.assert_artifact_ready_for_submission(
            workspace_id=7,
            investigation_id="IIS-CASE-001",
            report_id="IIS-RPT-001",
            version_number=1,
            expected_contract_hash=contract_hash,
            expected_source_snapshot_sha256=snapshot_hash,
        )


def test_submission_blocks_when_pdf_bytes_do_not_match_artifact_hash(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    service, contract_hash, snapshot_hash = _submission_service()
    service.storage = _MemoryStorage(b"%PDF-1.7\\ntampered")
    with pytest.raises(ReportAssemblyServiceConflict, match="byte-level integrity"):
        service.assert_artifact_ready_for_submission(
            workspace_id=7,
            investigation_id="IIS-CASE-001",
            report_id="IIS-RPT-001",
            version_number=1,
            expected_contract_hash=contract_hash,
            expected_source_snapshot_sha256=snapshot_hash,
        )


def test_approved_methodology_limitations_are_labeled_without_rewriting_source_text():
    report, version, snapshot, methodology = _fixture()
    methodology["limitations"] = [
        "Analysis is limited to controlled synthetic IIS-02 acceptance tests and linked evidence; it does not establish real-world legal validity or institutional conduct."
    ]
    # The approved methodology is part of the immutable report contract. Update
    # the fixture's contract hash to represent a separately approved method
    # revision rather than simulating a post-approval mutation.
    version["contract_hash"] = sha256_json(version["contract_json"])
    document, _ = build_report_document(
        report=report,
        version=version,
        snapshot_value=snapshot,
        methodology_value=methodology,
        section_values=[_section()],
        generated_by="user-1",
    )
    method_section = next(section for section in document.sections if section.section_id == "iis-methodology")
    heading_index = next(
        index for index, block in enumerate(method_section.blocks)
        if getattr(block, "block_id", None) == "iis-methodology-limitations-heading"
    )
    limitations_index = next(
        index for index, block in enumerate(method_section.blocks)
        if getattr(block, "block_id", None) == "iis-methodology-limitations"
    )
    assert method_section.blocks[heading_index].text == "Approved methodology limitations"
    assert heading_index < limitations_index
    assert method_section.blocks[limitations_index].items == tuple(methodology["limitations"])

    from app.services.reporting_v2.renderers import HTMLDocumentRenderer
    html = HTMLDocumentRenderer().render_html(document)
    assert "Approved methodology limitations" in html
    assert methodology["limitations"][0] in html
