"""Cross-contract validation before a document is rendered or stored."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..contracts.report_document import ReportDocument


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str
    severity: Literal["ERROR", "WARNING"]
    path: str


@dataclass(frozen=True, slots=True)
class ValidationResult:
    issues: tuple[ValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not any(issue.severity == "ERROR" for issue in self.issues)

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "ERROR")

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "WARNING")


class ReportDocumentValidationError(ValueError):
    def __init__(self, result: ValidationResult) -> None:
        self.result = result
        details = "; ".join(f"{item.code} at {item.path}: {item.message}" for item in result.errors)
        super().__init__(details or "report document validation failed")


def validate_document(
    document: ReportDocument,
    *,
    require_source_references: bool = False,
) -> ValidationResult:
    """Validate document-wide invariants.

    Preview compatibility is preserved by default: a source-free document is a
    warning. Evidence-grade callers can opt into strict lineage validation, in
    which case the same condition is an error and rendering is blocked.
    """
    issues: list[ValidationIssue] = []
    section_ids = [section.section_id for section in document.sections]
    if len(section_ids) != len(set(section_ids)):
        issues.append(ValidationIssue("DUPLICATE_SECTION_ID", "section identifiers must be unique", "ERROR", "sections"))

    if not document.source_lineage.sources:
        severity: Literal["ERROR", "WARNING"] = "ERROR" if require_source_references else "WARNING"
        message = (
            "evidence-grade rendering requires at least one canonical source reference"
            if require_source_references else
            "no canonical source references were supplied; report may be a design preview rather than an evidentiary report"
        )
        issues.append(ValidationIssue("NO_SOURCE_REFERENCES", message, severity, "source_lineage.sources"))

    source_refs = [source.source_ref for source in document.source_lineage.sources]
    if len(source_refs) != len(set(source_refs)):
        issues.append(ValidationIssue("DUPLICATE_SOURCE_REF", "source references must be unique within a snapshot", "ERROR", "source_lineage.sources"))

    method_refs = [method.method_ref for method in document.source_lineage.methods]
    if len(method_refs) != len(set(method_refs)):
        issues.append(ValidationIssue("DUPLICATE_METHOD_REF", "method references must be unique within a report snapshot", "ERROR", "source_lineage.methods"))

    if document.metadata.intended_audience.value == "PUBLIC" and document.metadata.classification.value != "PUBLIC":
        issues.append(ValidationIssue(
            "PUBLIC_AUDIENCE_CLASSIFICATION_MISMATCH",
            "a public-audience document must be classified PUBLIC before rendering",
            "ERROR",
            "metadata.classification",
        ))

    for index, section in enumerate(document.sections):
        if not section.blocks:
            issues.append(ValidationIssue("EMPTY_SECTION", "sections must contain at least one content block", "ERROR", f"sections[{index}].blocks"))
    return ValidationResult(tuple(issues))


def assert_valid_document(
    document: ReportDocument,
    *,
    require_source_references: bool = False,
) -> ValidationResult:
    result = validate_document(document, require_source_references=require_source_references)
    if not result.is_valid:
        raise ReportDocumentValidationError(result)
    return result


def assert_valid_evidence_document(document: ReportDocument) -> ValidationResult:
    """Require canonical source lineage before an evidence-grade render."""
    return assert_valid_document(document, require_source_references=True)
