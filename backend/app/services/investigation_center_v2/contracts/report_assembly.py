from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.services.investigation_center_v2.contracts.reporting import (
    ReportContractValidationError,
    normalize_methodology,
    sha256_json,
)
from app.services.reporting_v2.contracts.report_blocks import (
    BulletListBlock,
    CalloutBlock,
    FindingBlock,
    HeadingBlock,
    ParagraphBlock,
    MethodologyBlock,
    MarkdownBlock,
)
from app.services.reporting_v2.contracts.report_document import ReportDocument
from app.services.reporting_v2.contracts.report_metadata import ReportAudience, ReportClassification, ReportMetadata
from app.services.reporting_v2.contracts.report_sections import ReportSection
from .report_section_content import validate_iis_narrative_section_lengths
from app.services.reporting_v2.contracts.source_lineage import MethodReference, SourceLineage, SourceReference


class ReportAssemblyValidationError(ValueError):
    """Invalid report assembly request or source contract."""


class ReportAssemblyConflict(RuntimeError):
    """Assembly or rendering conflicts with current governed IIS report state."""


class ReportAssemblyRequest(BaseModel):
    """Strict author-supplied report section contract. Metadata and source lineage are server-owned."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    idempotency_key: str = Field(min_length=8, max_length=256)
    sections: tuple[ReportSection, ...] = Field(min_length=1, max_length=79)

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("idempotency_key must contain at least eight characters")
        return value.strip()

    @model_validator(mode="after")
    def validate_canonical_narrative_section_lengths(self) -> "ReportAssemblyRequest":
        validate_iis_narrative_section_lengths(self.sections)
        return self


def _mapping(value: Any, field: str) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ReportAssemblyValidationError(f"{field} is not valid JSON") from exc
    if not isinstance(value, Mapping):
        raise ReportAssemblyValidationError(f"{field} must be an object")
    return dict(value)


def _aware_datetime(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ReportAssemblyValidationError(f"{field} must be an ISO-8601 timestamp") from exc
    else:
        raise ReportAssemblyValidationError(f"{field} must be a timezone-aware timestamp")
    if result.tzinfo is None or result.utcoffset() is None:
        raise ReportAssemblyValidationError(f"{field} must be timezone-aware")
    return result


def _canonical_source_ref(reference: Mapping[str, Any], index: int) -> str:
    identity = {
        "source_domain": str(reference.get("source_domain") or "").upper(),
        "object_type": str(reference.get("object_type") or "").upper(),
        "canonical_id": str(reference.get("canonical_id") or ""),
        "source_version": str(reference.get("source_version") or ""),
        "source_snapshot_ref": reference.get("source_snapshot_ref"),
        "content_sha256": reference.get("content_sha256"),
    }
    if not identity["source_domain"] or not identity["object_type"] or not identity["canonical_id"] or not identity["source_version"]:
        raise ReportAssemblyValidationError("source snapshot contains an incomplete canonical reference")
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    return f"iis-source-{index:03d}-{digest[:32]}"


def _order_iis_report_sections(
    authored_sections: Sequence[ReportSection],
    methodology_section: ReportSection,
) -> list[ReportSection]:
    """Place server-owned methodology after the executive summary and approved scope.

    Older section contracts without an executive summary retain the historical
    methodology-first order. New requests place the methodology after the
    approved-scope narrative when present, otherwise directly after the summary.
    """
    ordered = list(authored_sections)
    executive_index = next(
        (
            index
            for index, section in enumerate(ordered)
            if section.section_id.casefold() in {"executive_summary", "executive-summary"}
            or section.title.strip().casefold() == "executive summary"
        ),
        None,
    )
    if executive_index is None:
        ordered.insert(0, methodology_section)
    else:
        scope_index = next(
            (
                index
                for index in range(executive_index + 1, len(ordered))
                if ordered[index].section_id.casefold() in {"approved_scope", "scope_and_methodology"}
                or ordered[index].title.strip().casefold() in {"approved scope", "scope and mandate"}
            ),
            None,
        )
        insertion_index = scope_index + 1 if scope_index is not None else executive_index + 1
        ordered.insert(insertion_index, methodology_section)
    return ordered


def build_report_document(
    *,
    report: Mapping[str, Any],
    version: Mapping[str, Any],
    snapshot_value: Any,
    methodology_value: Any,
    section_values: Sequence[ReportSection | Mapping[str, Any]],
    generated_by: str,
) -> tuple[ReportDocument, dict[str, Any]]:
    """Build the Reporting V2 renderer-neutral contract from an immutable IIS-08-02 report version."""
    snapshot = _mapping(snapshot_value, "source_snapshot_json")
    methodology = _mapping(methodology_value, "methodology_json")
    try:
        methodology = normalize_methodology(methodology)
    except ReportContractValidationError as exc:
        raise ReportAssemblyValidationError(f"stored report methodology is invalid: {exc}") from exc
    contract = _mapping(version.get("contract_json"), "contract_json")

    contract_hash = str(version.get("contract_hash") or "").lower()
    snapshot_hash = str(version.get("source_snapshot_sha256") or "").lower()
    if len(contract_hash) != 64 or sha256_json(contract) != contract_hash:
        raise ReportAssemblyValidationError("stored report contract hash does not match the immutable report version")
    snapshot_body = dict(snapshot)
    stated_snapshot_hash = str(snapshot_body.pop("snapshot_sha256", "")).lower()
    if len(snapshot_hash) != 64 or stated_snapshot_hash != snapshot_hash or sha256_json(snapshot_body) != snapshot_hash:
        raise ReportAssemblyValidationError("stored source snapshot hash does not match the immutable report version")
    if str(contract.get("source_snapshot", {}).get("snapshot_sha256") or "").lower() != snapshot_hash:
        raise ReportAssemblyValidationError("report contract and source snapshot hashes are not bound to one another")

    audience = str(version.get("audience") or "").upper()
    if audience not in {"INTERNAL_REVIEWER", "MANAGEMENT"}:
        raise ReportAssemblyConflict(
            "IIS-08-03 rendering is limited to INTERNAL_REVIEWER and MANAGEMENT. "
            "Allocator, authorized-external and public projections require separate disclosure/publication controls."
        )

    classification = str(version.get("classification") or "").upper()
    if classification not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
        raise ReportAssemblyValidationError("unsupported IIS report classification")
    report_type = str(report.get("report_type") or "").upper()
    if not report_type:
        raise ReportAssemblyValidationError("report identity is missing its immutable report type")

    references = snapshot.get("references")
    if not isinstance(references, list) or not references:
        raise ReportAssemblyValidationError("immutable source snapshot contains no canonical references")
    captured_at = _aware_datetime(snapshot.get("captured_at"), "source_snapshot.captured_at")

    source_models: list[SourceReference] = []
    finding_identities: set[tuple[str, str]] = set()
    for index, raw_reference in enumerate(references):
        if not isinstance(raw_reference, Mapping):
            raise ReportAssemblyValidationError("source snapshot references must be objects")
        reference = dict(raw_reference)
        domain = str(reference.get("source_domain") or "").upper()
        object_type = str(reference.get("object_type") or "").upper()
        canonical_id = str(reference.get("canonical_id") or "")
        source_version = str(reference.get("source_version") or "")
        source_models.append(SourceReference(
            source_ref=_canonical_source_ref(reference, index),
            source_domain=domain,
            object_type=object_type,
            source_version=source_version,
            source_snapshot_ref=reference.get("source_snapshot_ref"),
            content_sha256=reference.get("content_sha256"),
            scope=reference.get("scope"),
            relationship=str(reference.get("relationship") or "REFERENCES").upper(),
            captured_at=captured_at,
        ))
        if domain == "IIS" and object_type == "FINDING_VERSION":
            finding_identities.add((canonical_id, source_version))

    sections: list[ReportSection] = []
    for raw_section in section_values:
        try:
            section = raw_section if isinstance(raw_section, ReportSection) else ReportSection.model_validate(raw_section)
        except ValidationError as exc:
            raise ReportAssemblyValidationError(f"invalid report section: {exc}") from exc
        sections.append(section)

    section_ids = [section.section_id for section in sections]
    if len(section_ids) != len(set(section_ids)):
        raise ReportAssemblyValidationError("report section identifiers must be unique")
    if "iis-methodology" in section_ids:
        raise ReportAssemblyValidationError("'iis-methodology' is a reserved server-generated section identifier")

    # IIS narrative text is authored in a multiline field. Findings and Analysis
    # supports Markdown presentation (headings, emphasis, lists and quotations),
    # so convert only its plain paragraph blocks into the shared safe Markdown
    # block. Other report sections retain their existing typed paragraph semantics.
    findings_sections: list[ReportSection] = []
    for section in sections:
        normalized_id = section.section_id.strip().casefold().replace("-", "_")
        normalized_title = " ".join(section.title.strip().casefold().split())
        is_findings_section = (
            normalized_id in {"findings", "findings_analysis", "findings_and_analysis"}
            or normalized_title == "findings and analysis"
        )
        if is_findings_section:
            converted_blocks = tuple(
                MarkdownBlock(block_id=block.block_id, content=block.text)
                if isinstance(block, ParagraphBlock)
                else block
                for block in section.blocks
            )
            section = section.model_copy(update={"blocks": converted_blocks, "page_break_before": True})
        elif (
            normalized_id in {"conclusion", "conclusion_and_limitations", "conclusion_limitations"}
            or normalized_title in {"conclusion", "conclusion and limitations"}
        ):
            # Major closing sections begin at a controlled page boundary so
            # the heading is never stranded under the preceding findings.
            section = section.model_copy(update={"page_break_before": True})
        findings_sections.append(section)

    sections = findings_sections

    for section in sections:
        for block in section.blocks:
            if isinstance(block, FindingBlock):
                finding_ref = block.finding_ref.strip()
                matched = any(
                    finding_ref in {canonical_id, f"{canonical_id}@{source_version}"}
                    for canonical_id, source_version in finding_identities
                )
                if not matched:
                    raise ReportAssemblyValidationError(
                        f"finding block {finding_ref!r} is not bound to an exact approved IIS FINDING_VERSION in this report snapshot"
                    )

    method_ref = str(methodology.get("methodology_ref") or "")
    method_name = str(methodology.get("methodology_name") or "")
    method_version = str(methodology.get("methodology_version") or "")
    method_description = str(methodology.get("description") or "")
    criteria = methodology.get("criteria") or []
    assumptions = methodology.get("assumptions") or []
    exclusions = methodology.get("exclusions") or []
    limitations = methodology.get("limitations") or []
    if not method_ref or not method_name or not method_version or not method_description or not isinstance(criteria, list) or not criteria:
        raise ReportAssemblyValidationError("immutable report methodology contract is incomplete")

    purpose_text = str(version.get("purpose") or "")
    if not purpose_text.strip():
        raise ReportAssemblyValidationError("immutable report purpose is missing")
    methodology_blocks = [
        ParagraphBlock(
            block_id="iis-report-purpose",
            text=f"Report purpose: {purpose_text}",
        ),
        ParagraphBlock(
            block_id="iis-source-assurance",
            text=(
                "Source assurance: IIS-owned references in this report snapshot are revalidated against the exact "
                "canonical IIS records and approved scope. References owned by other TTL domains remain "
                "canonical-reference-only within IIS; their source-domain owners retain authority over their contents."
            ),
        ),
        CalloutBlock(
            block_id="iis-assessment-integrity-boundary",
            title="Assessment integrity boundary",
            text=(
                "An approved methodology or assessment criterion defines what must be evaluated; its presence "
                "does not establish that the procedure was performed or that a control operated effectively. "
                "Report each outcome separately in Findings and Analysis and identify its supporting source "
                "references. Where the required execution or evidential basis is unavailable, classify the "
                "criterion as not assessed rather than inferring a successful result."
            ),
            tone="warning",
        ),
        MethodologyBlock(
            block_id="iis-methodology-description",
            title=method_name,
            method_ref=method_ref,
            method_version=method_version,
            description=method_description,
            assumptions=tuple(str(item) for item in assumptions),
            exclusions=tuple(str(item) for item in exclusions),
        ),
    ]
    if criteria and all(isinstance(item, Mapping) for item in criteria):
        methodology_blocks.append(HeadingBlock(
            block_id="iis-methodology-assessment-criteria",
            text="Approved assessment criteria",
            level=2,
        ))
        for index, criterion in enumerate(criteria, start=1):
            question_label = str(criterion.get("question_code") or "").strip()
            criterion_code = str(criterion.get("criterion_code") or "").strip()
            heading = " · ".join(item for item in (question_label, criterion_code) if item)
            if not heading:
                heading = f"Assessment criterion {index}"
            block_prefix = f"iis-criterion-{index:03d}"
            methodology_blocks.extend((
                HeadingBlock(
                    block_id=f"{block_prefix}-heading",
                    text=heading,
                    level=3,
                ),
                ParagraphBlock(
                    block_id=f"{block_prefix}-statement",
                    text=str(criterion["statement"]),
                ),
                ParagraphBlock(
                    block_id=f"{block_prefix}-evaluation",
                    text=f"Evaluation method: {criterion['evaluation_method']}",
                ),
                ParagraphBlock(
                    block_id=f"{block_prefix}-acceptance",
                    text=f"Acceptance condition: {criterion['acceptance_condition']}",
                ),
                ParagraphBlock(
                    block_id=f"{block_prefix}-failure",
                    text=f"Failure condition: {criterion['failure_condition']}",
                ),
                HeadingBlock(
                    block_id=f"{block_prefix}-evidence-heading",
                    text="Evidence requirements",
                    level=4,
                ),
                BulletListBlock(
                    block_id=f"{block_prefix}-evidence",
                    items=tuple(str(item) for item in criterion["evidence_requirements"]),
                    ordered=False,
                ),
            ))
    else:
        # Historic immutable report versions retain their original summary
        # bullets. New report generations use structured criterion records.
        methodology_blocks.append(BulletListBlock(
            block_id="iis-methodology-criteria",
            items=tuple(f"Criterion {index + 1}: {item}" for index, item in enumerate(criteria)),
            ordered=True,
        ))
    if limitations:
        # Keep approved methodology limitations distinct from findings or
        # assertions that synthetic procedures were executed. The source text
        # remains unchanged and remains bound to the immutable methodology.
        methodology_blocks.extend((
            HeadingBlock(
                block_id="iis-methodology-limitations-heading",
                text="Approved methodology limitations",
                level=2,
            ),
            BulletListBlock(
                block_id="iis-methodology-limitations",
                items=tuple(str(item) for item in limitations),
                ordered=False,
            ),
        ))
    method_section = ReportSection(
        section_id="iis-methodology",
        title="Methodology, criteria and limitations",
        description="Server-derived methodology contract bound to the immutable report version.",
        blocks=tuple(methodology_blocks),
        include_in_contents=True,
    )

    version_number = int(version.get("version_number") or 0)
    if version_number < 1:
        raise ReportAssemblyValidationError("report version number must be positive")
    created_at = _aware_datetime(version.get("created_at"), "report_version.created_at")
    report_id = str(version.get("report_id") or report.get("report_id") or "")
    title = str(version.get("title") or "")
    if not report_id or not title:
        raise ReportAssemblyValidationError("report identity or title is missing")

    method_reference = MethodReference(
        method_ref=method_ref,
        method_name=method_name,
        method_version=method_version,
        description=method_description,
    )
    source_lineage = SourceLineage(
        snapshot_ref=str(snapshot.get("snapshot_id") or ""),
        snapshot_sha256=snapshot_hash,
        captured_at=captured_at,
        sources=tuple(source_models),
        methods=(method_reference,),
        scope_statement=(
            f"Investigation {snapshot.get('investigation_id')} under approved scope "
            f"{snapshot.get('scope_version_id')} version {snapshot.get('scope_version_number')}."
        ),
        # IIS methodology limitations are already rendered in the server-owned
        # methodology section. Repeating the same list in the source register
        # created a second limitations block at the end of the PDF.
        limitations=(),
    )
    try:
        document = ReportDocument(
            metadata=ReportMetadata(
                report_id=report_id,
                report_type=report_type,
                domain="INSTITUTIONAL_INVESTIGATION_CENTRE",
                title=title,
                version=f"{version_number}.0.0",
                issuer="Trading Truth Layer — Institutional Investigation Centre",
                subject=f"Investigation {snapshot.get('investigation_id')}",
                workspace_ref=str(snapshot.get("workspace_id")),
                generated_by=str(generated_by),
                created_at=created_at,
                effective_at=captured_at,
                classification=ReportClassification(classification),
                intended_audience=ReportAudience(audience),
                purpose=purpose_text[:500],
                confidentiality_label=classification,
                tags=("IIS", report_type),
            ),
            source_lineage=source_lineage,
            layout_id=str(version.get("layout_id") or "institutional_standard"),
            layout_version=str(version.get("layout_version") or "1.0.0"),
            sections=tuple(_order_iis_report_sections(sections, method_section)),
            include_cover=True,
            include_contents=True,
            footer_note="INTERNAL REVIEW COPY — NOT AUTHORIZATION FOR EXTERNAL DISCLOSURE OR PUBLICATION",
        )
    except ValidationError as exc:
        raise ReportAssemblyValidationError(f"Reporting V2 document contract validation failed: {exc}") from exc

    from app.services.reporting_v2.validation.document_validator import (
        ReportDocumentValidationError,
        assert_valid_document,
    )
    try:
        assert_valid_document(document)
    except ReportDocumentValidationError as exc:
        raise ReportAssemblyValidationError(f"Reporting V2 cross-contract validation failed: {exc}") from exc

    document_json = document.to_contract_dict()
    document_hash = sha256_json(document_json)
    lineage_summary = {
        "snapshot_id": snapshot["snapshot_id"],
        "source_snapshot_sha256": snapshot_hash,
        "contract_hash": contract_hash,
        "source_count": len(source_models),
        "method_count": 1,
        "audience": audience,
        "classification": classification,
        "section_count": len(document.sections),
    }
    return document, {
        "document_json": document_json,
        "document_sha256": document_hash,
        "contract_hash": contract_hash,
        "source_snapshot_sha256": snapshot_hash,
        "section_count": len(document.sections),
        "lineage_summary": lineage_summary,
    }


__all__ = [
    "ReportAssemblyRequest",
    "ReportAssemblyValidationError",
    "ReportAssemblyConflict",
    "build_report_document",
]
