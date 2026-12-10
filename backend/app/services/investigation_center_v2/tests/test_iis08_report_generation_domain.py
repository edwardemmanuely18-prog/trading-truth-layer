from __future__ import annotations

import pytest

from app.services.investigation_center_v2.contracts.reporting import sha256_json
from app.services.investigation_center_v2.domain.report_generation import (
    ReportGenerationValidationError, compare_document_sections, source_reference_set,
)


def test_source_reference_set_uses_canonical_source_identity():
    contract = {"source_references": [
        {"source_domain": "IIS", "object_type": "FINDING_VERSION", "canonical_id": "f-1", "source_version": "1"}
    ]}
    result = source_reference_set(contract)
    assert len(result) == 1
    assert next(iter(result.values()))["canonical_id"] == "f-1"


def test_source_reference_set_rejects_incomplete_or_non_list_refs():
    with pytest.raises(ReportGenerationValidationError):
        source_reference_set({"source_references": None})
    with pytest.raises(ReportGenerationValidationError):
        source_reference_set({"source_references": [{"source_domain": "IIS"}]})


def test_document_section_diff_reports_added_removed_and_changed_ids_without_content():
    before = {"sections": [
        {"section_id": "a", "content": "same"},
        {"section_id": "b", "content": "old"},
    ]}
    after = {"sections": [
        {"section_id": "a", "content": "same"},
        {"section_id": "b", "content": "new"},
        {"section_id": "c", "content": "added"},
    ]}
    result = compare_document_sections(before, after)
    assert result["section_ids_added"] == ["c"]
    assert result["section_ids_removed"] == []
    assert result["section_ids_changed"] == ["b"]
    assert "content" not in str(result)
