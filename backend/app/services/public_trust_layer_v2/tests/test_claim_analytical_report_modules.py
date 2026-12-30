from __future__ import annotations

from app.services.public_trust_layer_v2.services.claim_analytical_report_modules import (
    build_claim_analytical_sections,
)
from app.services.reporting_v2.contracts.report_blocks import (
    CalloutBlock,
    TableBlock,
)


def _eligible_compliance_context() -> dict:
    claim_hash = "a" * 64
    return {
        "claim_id": 59,
        "version_number": 1,
        "claim_hash": claim_hash,
        "public_claim": {
            "claim": {
                "claim_id": 59,
                "claim_number": "CLM-059",
                "claim_type": "COMPLIANCE",
                "version": 1,
                "name": "Institutional Regulatory Compliance and Control Assessment",
            }
        },
        "claim_evidence_intelligence_detail": {
            "availability": "AVAILABLE",
            "authority": "CLAIM_OPERATIONS_CEI",
            "snapshot": {
                "schema_version": "1.8.0",
                "engine_version": "1.8.0",
                "snapshot_revision_id": "test-snapshot-revision",
                "composite_snapshot_id": "ucs-v2r:59:1:test",
                "provenance_status": "CURRENT_HASH_MATCH",
                "source_claim_hash": claim_hash,
                "materialized_at": "2026-12-24T14:37:29.355Z",
                "generated_at": "2026-12-24T14:36:35.424833+00:00",
            },
            "groups": {
                "assessment": {
                    "questions": {
                        "canonical_question": "Were applicable obligations met?",
                        "submitted_question": "Did the institution maintain traceable compliance controls?",
                        "effective_decision_question": "Did the institution maintain traceable compliance controls?",
                        "alignment_state": "REQUIRES_PROFILE_ALIGNMENT",
                        "effective_question_state": "PROVISIONAL_PENDING_PROFILE_ALIGNMENT",
                        "alignment_limitation": "Term matching does not prove semantic equivalence.",
                    },
                    "decision_summary": {
                        "state": "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED",
                        "summary": "The assessment remains provisional pending profile alignment.",
                        "applicable_requirement_count": 3,
                        "evaluated_applicable_requirement_count": 3,
                        "requirements_with_missing_expected_classes": 3,
                        "observed_registry_object_count": 68,
                        "boundary": "This is a bounded profile assessment, not whole-claim certification.",
                    },
                    "requirement_summary": {
                        "profile_requirement_count": 3,
                        "evaluated_requirement_count": 3,
                        "not_evaluated_requirement_count": 0,
                    },
                    "requirement_assessments": [{
                        "requirement_title": "Regulatory obligations",
                        "assessment_state": "NOT_SUPPORTED",
                        "applicability_state": "APPLICABLE",
                        "evidence_coverage": "Expected evidence classes are not supported by the mapped population.",
                        "limitation": "Question alignment remains provisional.",
                    }],
                },
                "decision_intelligence": {
                    "key_findings": {
                        "state": "AVAILABLE",
                        "items": [{
                            "title": "Source-reported compliance indicator",
                            "status": "OBSERVED",
                            "narrative": "A source-reported signal requiring review.",
                            "materiality": "NOT_CLASSIFIED",
                            "limitation": "Does not establish a breach.",
                        }],
                    }
                },
                "evidence_quality": {
                    "observed_controls": {
                        "state": "AVAILABLE",
                        "items": [{
                            "title": "Compliance review record",
                            "status": "OBSERVED",
                            "narrative": "A control record is referenced.",
                            "limitation": "Observation does not prove effectiveness.",
                        }],
                    },
                    "weaknesses_limitations": {
                        "state": "AVAILABLE",
                        "items": [{
                            "title": "Missing evidence class",
                            "status": "UNRESOLVED",
                            "narrative": "An expected class has no eligible mapped support.",
                        }],
                    },
                    "observed_risks": {
                        "state": "AVAILABLE",
                        "items": [{
                            "title": "Potential risk signal",
                            "status": "REQUIRES_REVIEW",
                            "narrative": "A source-reported signal requires review.",
                            "limitation": "Not proof of breach or loss.",
                        }],
                    },
                },
                "continuous_assurance": {
                    "revalidation_triggers": {
                        "state": "AVAILABLE",
                        "items": [{
                            "title": "New compliance evidence",
                            "status": "CONFIGURED_NOT_OBSERVED",
                            "narrative": "Configured reassessment condition; no occurrence asserted.",
                        }],
                    }
                },
            },
        },
    }


def test_cei_withholds_analytical_output_when_current_hash_does_not_match() -> None:
    context = _eligible_compliance_context()
    context["claim_evidence_intelligence_detail"]["snapshot"]["source_claim_hash"] = "b" * 64

    sections = build_claim_analytical_sections(context, prefix="claim_59_")
    section_ids = {section.section_id for section in sections}

    assert "claim_59_analytical_compliance_withheld" in section_ids
    assert "claim_59_analytical_compliance_assessment" not in section_ids
    assert "claim_59_analytical_compliance_findings" not in section_ids
    overview = next(section for section in sections if section.section_id.endswith("_overview"))
    availability = next(block for block in overview.blocks if isinstance(block, CalloutBlock))
    assert availability.title == "CEI source availability: No current hash-matched snapshot available"
    assert "no historic or differently versioned CEI data is substituted." in availability.text


def test_cei_preserves_provisional_alignment_and_distinct_source_categories() -> None:
    sections = build_claim_analytical_sections(_eligible_compliance_context(), prefix="claim_59_")
    section_ids = {section.section_id for section in sections}

    assert "claim_59_analytical_compliance_assessment" in section_ids
    assert "claim_59_analytical_compliance_findings" in section_ids
    assessment = next(section for section in sections if section.section_id.endswith("_assessment"))
    provisional = [
        block for block in assessment.blocks
        if isinstance(block, CalloutBlock)
        and "Provisional question alignment" in block.title
    ]
    assert len(provisional) == 1
    assert "Term matching establishes traceable linkage, not semantic equivalence" in provisional[0].text

    findings = next(section for section in sections if section.section_id.endswith("_findings"))
    tables = [block for block in findings.blocks if isinstance(block, TableBlock)]
    categories = {block.title for block in tables}
    assert "Source-reported indicators" in categories
    assert "Observed controls" in categories
    assert "Unresolved evidence gaps" in categories
    assert "Risk signals requiring review" in categories
    assert "Revalidation triggers" in categories

    requirements = next(
        block for block in assessment.blocks
        if isinstance(block, TableBlock) and block.title == "Bounded requirement assessments"
    )
    assert "NOT_SUPPORTED is the state of this assessment" in requirements.note
    assert "not proof of a real-world breach" in requirements.note


def test_identity_cei_uses_registry_source_reference_boundary() -> None:
    context = _eligible_compliance_context()
    context["public_claim"]["claim"]["claim_type"] = "IDENTITY"
    sections = build_claim_analytical_sections(context, prefix="claim_50_")
    findings = next(section for section in sections if section.section_id.endswith("_findings"))
    boundary = next(
        block for block in findings.blocks
        if isinstance(block, CalloutBlock)
        and block.title == "Registry source-reference boundary"
    )
    assert "does not independently establish source authority" in boundary.text
    assert "real-world identity relationship" in boundary.text


def test_cei_provenance_keeps_exact_snapshot_and_human_readable_timestamp() -> None:
    sections = build_claim_analytical_sections(_eligible_compliance_context(), prefix="claim_59_")
    provenance = next(section for section in sections if section.section_id.endswith("_provenance"))
    table = next(block for block in provenance.blocks if isinstance(block, TableBlock))
    values = dict(table.rows)

    assert values["Composite snapshot"] == "ucs-v2r:59:1:test"
    assert values["Provenance status"] == "Current source hash verified"
    assert values["Source claim hash"] == "a" * 64
    assert values["Materialized at"] == "24 December 2026, 14:37:29 UTC"
