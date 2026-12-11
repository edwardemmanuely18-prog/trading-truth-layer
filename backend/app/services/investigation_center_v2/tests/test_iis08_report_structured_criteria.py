from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.investigation_center_v2.contracts.report_assembly import build_report_document
from app.services.investigation_center_v2.contracts.reporting import (
    ReportContractValidationError,
    normalize_methodology,
    normalize_report_contract,
    sha256_json,
)
from app.services.reporting_v2.contracts.report_blocks import BulletListBlock, HeadingBlock, ParagraphBlock
from app.services.reporting_v2.contracts.report_sections import ReportSection


def _criterion(question_id: str = "iis-question:question-003", question_code: str = "Q-003", code: str = "AC-001"):
    return {
        "question_id": question_id,
        "question_code": question_code,
        "criterion_code": code,
        "statement": "The system must preserve each independently approved governance decision as a distinct record.",
        "evaluation_method": "Execute controlled synthetic scenarios and inspect the stored decision and linked event records.",
        "acceptance_condition": "Each decision remains independently identifiable with the correct actor, authority and scope references.",
        "failure_condition": "A decision is missing, merged with another decision or bound to an incorrect actor or authority.",
        "evidence_requirements": ["Synthetic scenario and request reference", "Persisted decision and event identifiers"],
    }


def _methodology(criteria):
    return {
        "methodology_ref": "iis-workpaper:methodology-001",
        "methodology_name": "Governance control assessment",
        "methodology_version": "WORKPLAN-3/PRO-003",
        "description": "Execute governed scenarios and inspect exact persisted decisions and provenance.",
        "criteria": criteria,
        "assumptions": ["Synthetic acceptance scenarios are controlled by the test operator."],
        "exclusions": ["No real-world legal validity opinion is provided."],
        "limitations": ["The assessment is limited to the supplied synthetic acceptance evidence."],
    }


def _assembly_fixture(criteria):
    captured_at = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    references = [
        {
            "source_domain": "EVIDENCE_REGISTRY", "object_type": "CANONICAL_EVIDENCE",
            "canonical_id": "registry:evidence-001", "source_version": "2",
            "source_snapshot_ref": "a" * 64, "content_sha256": "b" * 64,
            "relationship": "SUPPORTS", "scope": "Exact synthetic governance test evidence",
        },
        {
            "source_domain": "IIS", "object_type": "FINDING_VERSION",
            "canonical_id": "IIS-FIND-001", "source_version": "3",
            "source_snapshot_ref": "c" * 64, "content_sha256": "d" * 64,
            "relationship": "REFERENCES", "scope": "Approved finding version",
        },
    ]
    snapshot = {
        "snapshot_id": "iis-report-source-snapshot:test-structured-criteria",
        "captured_at": captured_at,
        "workspace_id": 1,
        "investigation_id": "iis:case-001",
        "case_status": "ACTIVE",
        "case_classification": "CONFIDENTIAL",
        "authority_status": "AUTHORIZED",
        "case_composite_snapshot_id": "ucs-snapshot-1",
        "scope_version_id": "iis-scope:scope-003",
        "scope_version_number": 3,
        "scope_hash": "e" * 64,
        "snapshot_semantics": "IMMUTABLE_SOURCE_REFERENCE_MANIFEST",
        "snapshot_hash_scope": "Snapshot metadata and canonical reference manifest",
        "external_reference_validation": "REMAINS_WITH_EACH_CANONICAL_SOURCE_DOMAIN",
        "references": references,
    }
    snapshot["snapshot_sha256"] = sha256_json(snapshot)
    methodology = _methodology(criteria)
    contract = {
        "report_type": "DETAILED_INVESTIGATION_REPORT",
        "title": "Governance assurance report",
        "purpose": "Record the bounded synthetic governance assessment for internal review.",
        "audience": "INTERNAL_REVIEWER",
        "disclosure_layer": "INVESTIGATIVE_ASSESSMENT",
        "classification": "CONFIDENTIAL",
        "scope_version_id": "iis-scope:scope-003",
        "scope_version_number": 3,
        "methodology": methodology,
        "source_references": references,
        "layout_id": "institutional_standard",
        "layout_version": "1.0.0",
        "source_snapshot": snapshot,
    }
    report = {"report_id": "IIS-RPT-STRUCTURED-001", "report_type": contract["report_type"]}
    version = {
        "report_id": report["report_id"],
        "version_number": 1,
        "title": contract["title"],
        "purpose": contract["purpose"],
        "audience": contract["audience"],
        "disclosure_layer": contract["disclosure_layer"],
        "classification": contract["classification"],
        "layout_id": contract["layout_id"],
        "layout_version": contract["layout_version"],
        "created_at": captured_at,
        "contract_json": contract,
        "contract_hash": sha256_json(contract),
        "source_snapshot_sha256": snapshot["snapshot_sha256"],
    }
    return report, version, snapshot, methodology


def test_structured_criteria_preserve_all_governed_fields_and_question_binding():
    payload = normalize_methodology(_methodology([_criterion()]))
    criterion = payload["criteria"][0]
    assert criterion["question_id"] == "iis-question:question-003"
    assert criterion["question_code"] == "Q-003"
    assert criterion["criterion_code"] == "AC-001"
    assert criterion["statement"] == _criterion()["statement"]
    assert criterion["evaluation_method"] == _criterion()["evaluation_method"]
    assert criterion["acceptance_condition"] == _criterion()["acceptance_condition"]
    assert criterion["failure_condition"] == _criterion()["failure_condition"]
    assert criterion["evidence_requirements"] == _criterion()["evidence_requirements"]


def test_complete_report_contract_accepts_structured_criteria_and_retains_long_fields():
    criterion = _criterion()
    criterion["evaluation_method"] = ("Execute the complete controlled test procedure. " + ("Inspect every resulting authorization and event record. " * 30)).strip()
    assert len(criterion["evaluation_method"]) > 1000
    _, version, _, _ = _assembly_fixture([criterion])
    contract = dict(version["contract_json"])
    contract.pop("source_snapshot", None)
    contract["idempotency_key"] = "structured-criteria-contract-test"

    normalized = normalize_report_contract(contract)
    stored = normalized["methodology"]["criteria"][0]
    assert stored["question_id"] == criterion["question_id"]
    assert stored["criterion_code"] == criterion["criterion_code"]
    assert stored["evaluation_method"] == criterion["evaluation_method"]


def test_same_criterion_code_is_allowed_for_different_questions_but_not_repeated_within_one_question():
    first = _criterion("iis-question:question-003", "Q-003", "AC-001")
    second = _criterion("iis-question:question-004", "Q-004", "AC-001")
    normalized = normalize_methodology(_methodology([first, second]))
    assert len(normalized["criteria"]) == 2

    with pytest.raises(ReportContractValidationError, match="duplicate criterion codes"):
        normalize_methodology(_methodology([first, dict(first)]))


def test_structured_criteria_reject_incomplete_or_oversized_fields():
    criterion = _criterion()
    del criterion["failure_condition"]
    with pytest.raises(ReportContractValidationError, match="failure_condition"):
        normalize_methodology(_methodology([criterion]))

    criterion = _criterion()
    criterion["evaluation_method"] = "E" * 8001
    with pytest.raises(ReportContractValidationError, match="evaluation_method"):
        normalize_methodology(_methodology([criterion]))

    criterion = _criterion()
    criterion["evidence_requirements"] = []
    with pytest.raises(ReportContractValidationError, match="evidence_requirements"):
        normalize_methodology(_methodology([criterion]))


def test_structured_criteria_accept_long_field_content_above_legacy_string_limit():
    criterion = _criterion()
    criterion["evaluation_method"] = ("Execute the complete controlled test procedure. " + ("Inspect every resulting authorization and event record. " * 30)).strip()
    assert len(criterion["evaluation_method"]) > 1000

    normalized = normalize_methodology(_methodology([criterion]))
    assert normalized["criteria"][0]["evaluation_method"] == criterion["evaluation_method"]

    report, version, snapshot, methodology = _assembly_fixture([criterion])
    user_section = ReportSection(
        section_id="investigative-assessment",
        title="Investigative assessment",
        blocks=(ParagraphBlock(block_id="assessment-summary", text="The report records a bounded synthetic software assessment."),),
    )
    document, _ = build_report_document(
        report=report,
        version=version,
        snapshot_value=snapshot,
        methodology_value=methodology,
        section_values=[user_section],
        generated_by="user-1",
    )
    assert any(
        isinstance(block, ParagraphBlock)
        and block.text == f"Evaluation method: {criterion['evaluation_method']}"
        for block in document.sections[0].blocks
    )


def test_legacy_string_criteria_remain_compatible_for_historical_report_versions():
    normalized = normalize_methodology(_methodology(["Exact source version", "Evidence lineage"]))
    assert normalized["criteria"] == ["Exact source version", "Evidence lineage"]


def test_mixed_legacy_and_structured_criteria_are_rejected():
    with pytest.raises(ReportContractValidationError, match="either legacy text entries or structured"):
        normalize_methodology(_methodology(["Legacy criterion", _criterion()]))


def test_pdf_document_assembly_renders_structured_criterion_fields_separately():
    criterion = _criterion()
    report, version, snapshot, methodology = _assembly_fixture([criterion])
    user_section = ReportSection(
        section_id="investigative-assessment",
        title="Investigative assessment",
        blocks=(ParagraphBlock(block_id="assessment-summary", text="The report records a bounded synthetic software assessment."),),
    )
    document, stored = build_report_document(
        report=report,
        version=version,
        snapshot_value=snapshot,
        methodology_value=methodology,
        section_values=[user_section],
        generated_by="user-1",
    )
    blocks = document.sections[0].blocks
    assert any(isinstance(block, HeadingBlock) and block.text == "Q-003 · AC-001" for block in blocks)
    assert any(isinstance(block, ParagraphBlock) and block.text == criterion["statement"] for block in blocks)
    assert any(isinstance(block, ParagraphBlock) and block.text == f"Evaluation method: {criterion['evaluation_method']}" for block in blocks)
    assert any(isinstance(block, ParagraphBlock) and block.text == f"Acceptance condition: {criterion['acceptance_condition']}" for block in blocks)
    assert any(isinstance(block, ParagraphBlock) and block.text == f"Failure condition: {criterion['failure_condition']}" for block in blocks)
    evidence = next(block for block in blocks if isinstance(block, BulletListBlock) and block.block_id == "iis-criterion-001-evidence")
    assert evidence.items == tuple(criterion["evidence_requirements"])
    assert stored["document_sha256"] == sha256_json(document.to_contract_dict())


def test_legacy_criterion_text_still_assembles_as_historical_summary_bullets():
    report, version, snapshot, methodology = _assembly_fixture(["Exact source version", "Evidence lineage"])
    user_section = ReportSection(
        section_id="investigative-assessment",
        title="Investigative assessment",
        blocks=(ParagraphBlock(block_id="assessment-summary", text="The report records a bounded synthetic software assessment."),),
    )
    document, _ = build_report_document(
        report=report,
        version=version,
        snapshot_value=snapshot,
        methodology_value=methodology,
        section_values=[user_section],
        generated_by="user-1",
    )
    legacy = next(block for block in document.sections[0].blocks if block.block_id == "iis-methodology-criteria")
    assert isinstance(legacy, BulletListBlock)
    assert legacy.items == ("Criterion 1: Exact source version", "Criterion 2: Evidence lineage")
