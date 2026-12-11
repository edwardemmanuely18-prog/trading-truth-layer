from app.services.reporting_v2.contracts import (
    ReportAudience,
    ReportClassification,
    ReportMetadata,
    ReportSection,
    SourceLineage,
)
from app.services.reporting_v2.validation import assert_valid_document, assert_valid_evidence_document, validate_document
from app.services.reporting_v2.contracts import ParagraphBlock, ReportDocument


def test_valid_document_passes(sample_document):
    result = validate_document(sample_document)
    assert result.is_valid
    assert result.errors == ()


def test_missing_sources_is_warning_not_silent(sample_document):
    document = sample_document.model_copy(update={"source_lineage": SourceLineage(snapshot_ref="snap:preview")})
    result = validate_document(document)
    assert result.is_valid
    assert any(issue.code == "NO_SOURCE_REFERENCES" for issue in result.warnings)


def test_duplicate_section_ids_are_rejected(sample_document):
    duplicated = sample_document.model_copy(update={"sections": (sample_document.sections[0], sample_document.sections[0])})
    result = validate_document(duplicated)
    assert not result.is_valid
    assert "DUPLICATE_SECTION_ID" in {issue.code for issue in result.errors}


def test_public_audience_requires_public_classification(sample_document):
    metadata = sample_document.metadata.model_copy(update={"intended_audience": ReportAudience.PUBLIC})
    document = sample_document.model_copy(update={"metadata": metadata})
    result = validate_document(document)
    assert not result.is_valid
    assert "PUBLIC_AUDIENCE_CLASSIFICATION_MISMATCH" in {issue.code for issue in result.errors}


def test_public_document_can_pass_with_public_classification(sample_document):
    metadata = sample_document.metadata.model_copy(update={
        "intended_audience": ReportAudience.PUBLIC,
        "classification": ReportClassification.PUBLIC,
    })
    document = sample_document.model_copy(update={"metadata": metadata})
    assert_valid_document(document)


def test_source_free_preview_remains_valid_by_default(sample_document):
    document = sample_document.model_copy(update={"source_lineage": SourceLineage(snapshot_ref="snap:preview")})
    result = validate_document(document)
    assert result.is_valid
    assert any(issue.code == "NO_SOURCE_REFERENCES" and issue.severity == "WARNING" for issue in result.warnings)


def test_evidence_grade_validation_rejects_source_free_document(sample_document):
    document = sample_document.model_copy(update={"source_lineage": SourceLineage(snapshot_ref="snap:preview")})
    result = validate_document(document, require_source_references=True)
    assert not result.is_valid
    assert any(issue.code == "NO_SOURCE_REFERENCES" and issue.severity == "ERROR" for issue in result.errors)
    import pytest
    from app.services.reporting_v2.validation import ReportDocumentValidationError
    with pytest.raises(ReportDocumentValidationError, match="evidence-grade rendering requires"):
        assert_valid_evidence_document(document)


def test_duplicate_method_references_are_rejected(sample_document):
    from app.services.reporting_v2.contracts import MethodReference
    duplicate_method = MethodReference(method_ref="method:review", method_name="Duplicate method", method_version="2.0")
    lineage = sample_document.source_lineage.model_copy(update={
        "methods": (sample_document.source_lineage.methods[0], duplicate_method)
    })
    document = sample_document.model_copy(update={"source_lineage": lineage})
    result = validate_document(document)
    assert not result.is_valid
    assert "DUPLICATE_METHOD_REF" in {issue.code for issue in result.errors}
