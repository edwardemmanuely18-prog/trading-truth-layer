"""PTL claim-specific analytical report modules.

This module converts the bounded, exact-version CEI projection into report sections.
It never calculates scores, infers subject relationships, falls back to historic CEI,
or treats missing projection rows as negative findings.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import re
from typing import Any

from app.services.reporting_v2.contracts.report_blocks import (
    BulletListBlock,
    CalloutBlock,
    ParagraphBlock,
    TableBlock,
)
from app.services.reporting_v2.contracts.report_sections import ReportSection
from app.services.reporting_v2.presentation import format_semantic_label, format_timestamp


# The module registry is deliberately explicit: every canonical claim type has a
# distinct analytical lens and source-section selection. Content is supplied only
# by the exact, current, hash-matched CEI projection.
CLAIM_ANALYTICAL_MODULES: dict[str, dict[str, Any]] = {
    "IDENTITY": {
        "title": "Identity and Legal Existence Analysis",
        "focus": "identity representation, legal identifiers, subject consistency and registry-linked source-reference observations",
        "sources": (
            ("decision_intelligence", "key_findings", "Identity findings"),
            ("decision_intelligence", "supporting_findings", "Supporting identity observations"),
            ("evidence_quality", "weaknesses_limitations", "Identity limitations"),
            ("evidence_quality", "observed_controls", "Observed identity controls"),
            ("continuous_assurance", "relationship_dependencies.evidence_backed_edges", "Registry-linked source-reference observations"),
        ),
    },
    "INFRASTRUCTURE": {
        "title": "Technology and Operational Infrastructure Analysis",
        "focus": "platform and provider infrastructure, operational controls, resilience dependencies and evidence chronology",
        "sources": (
            ("decision_intelligence", "key_findings", "Infrastructure findings"),
            ("evidence_quality", "observed_controls", "Observed infrastructure controls"),
            ("evidence_quality", "observed_risks", "Observed infrastructure risks"),
            ("evidence_quality", "weaknesses_limitations", "Infrastructure limitations"),
            ("continuous_assurance", "evidence_timeline.items", "Infrastructure evidence chronology"),
            ("continuous_assurance", "relationship_dependencies.evidence_backed_edges", "Evidence-backed infrastructure dependencies"),
        ),
    },
    "FINANCIAL": {
        "title": "Financial Position and Reconciliation Analysis",
        "focus": "financial representations, reconciliation signals, observed financial risks and source-period limitations",
        "sources": (
            ("decision_intelligence", "key_findings", "Financial findings"),
            ("decision_intelligence", "supporting_findings", "Supporting financial observations"),
            ("evidence_quality", "observed_risks", "Observed financial risks"),
            ("evidence_quality", "weaknesses_limitations", "Financial limitations"),
            ("continuous_assurance", "evidence_timeline.items", "Financial evidence chronology"),
            ("continuous_assurance", "revalidation_impact", "Financial revalidation impacts"),
        ),
    },
    "TRADING": {
        "title": "Trading Activity and Execution Analysis",
        "focus": "trading activity representations, execution observations, provider evidence and temporal boundaries",
        "sources": (
            ("decision_intelligence", "key_findings", "Trading findings"),
            ("decision_intelligence", "supporting_findings", "Supporting trading observations"),
            ("evidence_quality", "observed_controls", "Observed trading controls"),
            ("evidence_quality", "observed_risks", "Observed trading risks"),
            ("continuous_assurance", "evidence_timeline.items", "Trading evidence chronology"),
            ("continuous_assurance", "relationship_dependencies.evidence_backed_edges", "Evidence-backed trading dependencies"),
        ),
    },
    "RISK": {
        "title": "Risk Exposure and Control Analysis",
        "focus": "observed risks, control evidence, weaknesses, materiality, revalidation triggers and impact",
        "sources": (
            ("decision_intelligence", "key_findings", "Risk findings"),
            ("evidence_quality", "observed_risks", "Observed risk exposures"),
            ("evidence_quality", "observed_controls", "Observed risk controls"),
            ("evidence_quality", "weaknesses_limitations", "Risk limitations"),
            ("continuous_assurance", "revalidation_triggers", "Risk revalidation triggers"),
            ("continuous_assurance", "revalidation_impact", "Revalidation impact"),
        ),
    },
    "GOVERNANCE": {
        "title": "Governance and Decision-Control Analysis",
        "focus": "governance findings, observed controls, accountability boundaries, follow-up actions and change triggers",
        "sources": (
            ("decision_intelligence", "key_findings", "Governance findings"),
            ("evidence_quality", "observed_controls", "Observed governance controls"),
            ("evidence_quality", "weaknesses_limitations", "Governance limitations"),
            ("continuous_assurance", "follow_up_actions.items", "Governance follow-up actions"),
            ("continuous_assurance", "revalidation_triggers", "Governance revalidation triggers"),
            ("continuous_assurance", "relationship_dependencies.evidence_backed_edges", "Evidence-backed governance dependencies"),
        ),
    },
    "DUE_DILIGENCE": {
        "title": "Due-Diligence Requirements and Coverage Analysis",
        "focus": "effective diligence question, applicable requirements, evaluation state, evidence-class gaps and unresolved items",
        "sources": (
            ("decision_intelligence", "key_findings", "Due-diligence findings"),
            ("decision_intelligence", "supporting_findings", "Supporting diligence observations"),
            ("evidence_quality", "weaknesses_limitations", "Due-diligence limitations"),
            ("evidence_quality", "observed_controls", "Observed diligence controls"),
            ("continuous_assurance", "follow_up_actions.items", "Open diligence follow-up actions"),
        ),
    },
    "TRANSPARENCY": {
        "title": "Transparency and Evidence-Provenance Analysis",
        "focus": "question alignment, evidence provenance, observed source chronology, projection boundaries and traceability",
        "sources": (
            ("decision_intelligence", "key_findings", "Transparency findings"),
            ("evidence_quality", "weaknesses_limitations", "Provenance and transparency limitations"),
            ("continuous_assurance", "evidence_timeline.items", "Observed evidence chronology"),
            ("continuous_assurance", "relationship_dependencies.evidence_backed_edges", "Evidence-backed provenance relationships"),
            ("continuous_assurance", "follow_up_actions.items", "Transparency follow-up actions"),
        ),
    },
    "INTEGRITY": {
        "title": "Integrity and Consistency Analysis",
        "focus": "consistency findings, observed conflicts or limitations, provenance controls and revalidation impacts",
        "sources": (
            ("decision_intelligence", "key_findings", "Integrity findings"),
            ("decision_intelligence", "supporting_findings", "Supporting integrity observations"),
            ("evidence_quality", "weaknesses_limitations", "Integrity limitations"),
            ("evidence_quality", "observed_controls", "Observed integrity controls"),
            ("evidence_quality", "observed_risks", "Observed integrity risks"),
            ("continuous_assurance", "evidence_timeline.items", "Integrity evidence chronology"),
        ),
    },
    "COMPLIANCE": {
        "title": "Compliance Requirements and Exceptions Analysis",
        "focus": "applicability, evaluated requirements, missing expected evidence classes, observed controls and revalidation",
        "sources": (
            ("decision_intelligence", "key_findings", "Compliance findings"),
            ("decision_intelligence", "supporting_findings", "Supporting compliance observations"),
            ("evidence_quality", "observed_controls", "Observed compliance controls"),
            ("evidence_quality", "weaknesses_limitations", "Compliance limitations"),
            ("evidence_quality", "observed_risks", "Observed compliance risks"),
            ("continuous_assurance", "revalidation_triggers", "Compliance revalidation triggers"),
        ),
    },
    "REPUTATION": {
        "title": "Reputation and External-Representation Analysis",
        "focus": "reputation-related observations, supporting provenance, observed risks, temporal context and limitations",
        "sources": (
            ("decision_intelligence", "key_findings", "Reputation findings"),
            ("decision_intelligence", "supporting_findings", "Supporting reputation observations"),
            ("evidence_quality", "observed_risks", "Observed reputation risks"),
            ("evidence_quality", "weaknesses_limitations", "Reputation limitations"),
            ("continuous_assurance", "evidence_timeline.items", "Reputation evidence chronology"),
            ("continuous_assurance", "revalidation_impact", "Revalidation impact"),
        ),
    },
    "TRUST_INTELLIGENCE": {
        "title": "Trust Intelligence State and Dependency Analysis",
        "focus": "canonical trust-state dependencies, underlying CEI limitations, revalidation context and trust drivers",
        "sources": (
            ("decision_intelligence", "key_findings", "Trust Intelligence findings"),
            ("continuous_assurance", "trust_drivers", "Canonical trust drivers"),
            ("continuous_assurance", "revalidation", "Revalidation state"),
            ("continuous_assurance", "revalidation_triggers", "Trust-state revalidation triggers"),
            ("continuous_assurance", "relationship_dependencies", "Trust dependency representation"),
            ("evidence_quality", "weaknesses_limitations", "Trust Intelligence limitations"),
        ),
    },
}


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any, fallback: str = "Not supplied", limit: int = 1200, *, depth: int = 0) -> str:
    """Render CEI source values without leaking Python dictionary/list syntax."""
    if value is None or value == "":
        return fallback
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return "Timezone not provided by source"
        return format_timestamp(value)[:limit]
    if depth > 3:
        return "Structured source detail retained in the source projection"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Mapping):
        parts = [
            f"{format_semantic_label(str(key))}: {_text(item, fallback, 350, depth=depth + 1)}"
            for key, item in list(value.items())[:18]
            if item not in (None, "", [], {})
        ]
        return "; ".join(parts)[:limit] if parts else fallback
    if isinstance(value, (list, tuple)):
        parts = [
            _text(item, fallback, 350, depth=depth + 1)
            for item in list(value)[:18]
            if item not in (None, "", [], {})
        ]
        return "; ".join(part for part in parts if part)[:limit] if parts else fallback
    if isinstance(value, str):
        raw = value.strip()
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is not None and parsed.utcoffset() is not None:
                return format_timestamp(parsed)[:limit]
            return "Timezone not provided by source"
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]", raw):
            return "Timezone not provided by source"
        if re.fullmatch(r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*", raw):
            return format_semantic_label(raw)[:limit]
        return raw[:limit] or fallback
    return str(value)[:limit]


def _path_value(root: Mapping[str, Any], path: str) -> Any:
    value: Any = root
    for part in path.split("."):
        value = _mapping(value).get(part) if isinstance(value, Mapping) else None
    return value


def _item_narrative(item: Mapping[str, Any]) -> str:
    preferred = (
        "title", "display_summary", "summary", "statement", "text",
        "observation", "meaning", "outcome", "recommendation", "next_step",
    )
    main = next((str(item[key]).strip() for key in preferred if item.get(key) not in (None, "")), "")
    if not main:
        main = "; ".join(
            f"{key.replace('_', ' ')}: {_text(value, limit=180)}"
            for key, value in item.items()
            if key not in {"item_id", "finding_id", "action_id", "impact_id", "trigger_id", "requirement_id"}
            and value not in (None, "", [], {})
        )
    qualifiers = []
    for key in ("what_it_establishes", "what_it_does_not_establish", "qualification", "limitation", "limitations"):
        value = item.get(key)
        if value not in (None, "", [], {}):
            qualifiers.append(f"{key.replace('_', ' ').title()}: {_text(value, limit=500)}")
    return " ".join([main[:1200], *qualifiers])[:2200] or "The canonical CEI projection supplied a structured item without a narrative field."


def _source_category(group_key: str, path: str) -> str:
    if "observed_controls" in path:
        return "Observed controls"
    if "requirement_assessments" in path:
        return "Requirement assessments"
    if "weaknesses_limitations" in path:
        return "Unresolved evidence gaps"
    if "observed_risks" in path:
        return "Risk signals requiring review"
    if "revalidation" in path or "revalidation_triggers" in path:
        return "Revalidation triggers"
    if "follow_up_actions" in path:
        return "Follow-up actions"
    return "Source-reported indicators"


def _module_source_rows(
    groups: Mapping[str, Any],
    sources: Sequence[tuple[str, str, str]],
) -> dict[str, tuple[tuple[Any, ...], ...]]:
    """Keep unlike CEI observations in separate semantic presentation categories."""
    grouped: dict[str, list[tuple[Any, ...]]] = {}
    for group_key, path, label in sources:
        category = _source_category(group_key, path)
        group = _mapping(groups.get(group_key))
        value = _path_value(group, path)
        if isinstance(value, Mapping):
            items = value.get("items") if isinstance(value.get("items"), list) else []
            state = _text(value.get("state"), "AVAILABLE" if items else "NOT_SUPPLIED", 80)
            empty_reason = _text(value.get("empty_state_explanation"), "No item detail was supplied in this projection.", 700)
            if not items and value.get("summary") not in (None, "", [], {}):
                items = [value.get("summary")]
            elif not items and any(item not in (None, "", [], {}) for key, item in value.items() if key not in {"state", "item_count", "items_truncated", "empty_state_explanation"}):
                items = [value]
        elif isinstance(value, list):
            items, state, empty_reason = value, "AVAILABLE" if value else "NOT_SUPPLIED", "No item detail was supplied in this projection."
        else:
            items, state, empty_reason = [], "NOT_SUPPLIED", "This source section was not supplied by the current CEI projection."
        rows = grouped.setdefault(category, [])
        if not items:
            rows.append((label, state, empty_reason, "Not classified", "No conclusion is inferred from this empty or unavailable projection."))
            continue
        for item in items[:10]:
            item_map = _mapping(item)
            if item_map:
                status = _text(item_map.get("status") or item_map.get("assessment_state") or item_map.get("state"), "Not classified", 80)
                materiality = _text(item_map.get("materiality") or item_map.get("priority") or item_map.get("severity"), "Not classified", 80)
                qualification = _text(item_map.get("what_it_does_not_establish") or item_map.get("limitation"), "Not separately supplied", 500)
                rows.append((label, status, _item_narrative(item_map), materiality, qualification))
            else:
                rows.append((label, "Not classified", _text(item, limit=1200), "Not classified", "No additional qualification was supplied."))
    return {name: tuple(rows) for name, rows in grouped.items()}


def build_claim_analytical_sections(
    context: Mapping[str, Any],
    *,
    prefix: str = "",
) -> list[ReportSection]:
    """Build one specialized module for the exact claim type and CEI version."""
    claim = _mapping(context.get("public_claim"))
    definition = _mapping(claim.get("claim"))
    claim_type = str(definition.get("claim_type") or context.get("claim_type") or "").strip().upper()
    module = CLAIM_ANALYTICAL_MODULES.get(claim_type)
    if module is None:
        return [
            ReportSection(
                section_id=f"{prefix}analytical_module_unmapped",
                title="Claim-specific analytical module",
                blocks=(
                    CalloutBlock(
                        block_id=f"{prefix}analytical_module_unmapped_status",
                        title="Analytical module not mapped",
                        text=f"No PTL analytical module is registered for canonical claim type {claim_type or 'NOT_SUPPLIED'}. No generic substitute or analytical conclusion is generated.",
                        tone="warning",
                    ),
                ),
            )
        ]

    detail = _mapping(context.get("claim_evidence_intelligence_detail"))
    availability = str(detail.get("availability") or "CEI_NOT_AVAILABLE").strip().upper()
    snapshot = _mapping(detail.get("snapshot"))
    source_claim_hash = str(snapshot.get("source_claim_hash") or "").strip().lower()
    canonical_claim_hash = str(context.get("claim_hash") or "").strip().lower()
    if availability == "AVAILABLE" and (
        snapshot.get("provenance_status") != "CURRENT_HASH_MATCH"
        or not re.fullmatch(r"[0-9a-f]{64}", source_claim_hash)
        or not re.fullmatch(r"[0-9a-f]{64}", canonical_claim_hash)
        or source_claim_hash != canonical_claim_hash
    ):
        availability = "NO_CURRENT_HASH_MATCH"
        detail = {
            **detail,
            "notice": (
                "The CEI projection did not reconcile to the selected canonical claim SHA-256. "
                "Analytical conclusions are withheld; no historic or differently versioned CEI data is substituted."
            ),
        }
    groups = _mapping(detail.get("groups"))
    module_id = claim_type.lower()
    sections: list[ReportSection] = [
        ReportSection(
            section_id=f"{prefix}analytical_{module_id}_overview",
            title=module["title"],
            description=f"Claim-specific module focused on {module['focus']}.",
            blocks=(
                ParagraphBlock(
                    block_id=f"{prefix}analytical_{module_id}_focus",
                    text=f"Analytical focus: {module['focus']}. This module is bound to the selected canonical claim version and does not infer a relationship to an institution, fund, strategy or account.",
                ),
                CalloutBlock(
                    block_id=f"{prefix}analytical_{module_id}_availability",
                    title=f"CEI source availability: {format_semantic_label(availability)}",
                    text=(
                        "The current exact-version CEI projection is available. The sections below reproduce bounded CEI outputs and qualifications; they are not a new score, verification decision or evidence-sufficiency determination."
                        if availability == "AVAILABLE"
                        else _text(detail.get("notice"), "No current exact-version CEI projection is available. Analytical conclusions are withheld; historic or draft CEI data is not substituted.") + " No analytical conclusion is inferred from this unavailability."
                    ),
                    tone="information" if availability == "AVAILABLE" else "warning",
                ),
            ),
        )
    ]

    if availability != "AVAILABLE":
        sections.append(
            ReportSection(
                section_id=f"{prefix}analytical_{module_id}_withheld",
                title="Analytical output and materialization boundary",
                blocks=(
                    BulletListBlock(
                        block_id=f"{prefix}analytical_{module_id}_withheld_reasons",
                        items=(
                            f"CEI availability: {availability}",
                            "No historic, legacy, draft or differently versioned CEI projection is used as a substitute.",
                            "Missing materialization is not a negative finding and does not establish that an underlying control, record or evidence source is absent.",
                            "The report can describe the canonical claim, scope, TVS projection and other independently available sources, but this analytical module remains unavailable.",
                        ),
                    ),
                ),
            )
        )
        return sections

    assessment = _mapping(groups.get("assessment"))
    questions = _mapping(assessment.get("questions"))
    decision = _mapping(assessment.get("decision_summary"))
    requirement_summary = _mapping(assessment.get("requirement_summary"))
    requirements = assessment.get("requirement_assessments") if isinstance(assessment.get("requirement_assessments"), list) else []
    question_rows = (
        ("Selected claim ID", _text(context.get("claim_id"))),
        ("Selected claim version", _text(context.get("version_number"))),
        ("Canonical question", _text(questions.get("canonical_question"))),
        ("Submitted question", _text(questions.get("submitted_question"))),
        ("Effective decision question", _text(questions.get("effective_decision_question"))),
        ("Question alignment", _text(questions.get("alignment_state"))),
        ("Effective question state", _text(questions.get("effective_question_state"))),
        ("Alignment limitation", _text(questions.get("alignment_limitation"))),
        ("Decision state", _text(decision.get("state"))),
        ("Decision summary", _text(decision.get("summary"))),
        ("Applicable requirements", _text(decision.get("applicable_requirement_count"))),
        ("Evaluated applicable requirements", _text(decision.get("evaluated_applicable_requirement_count"))),
        ("Requirements with missing expected classes", _text(decision.get("requirements_with_missing_expected_classes"))),
        ("Registry object count", _text(decision.get("observed_registry_object_count"))),
        ("Profile requirements", _text(requirement_summary.get("profile_requirement_count"))),
        ("Evaluated requirements", _text(requirement_summary.get("evaluated_requirement_count"))),
        ("Not evaluated requirements", _text(requirement_summary.get("not_evaluated_requirement_count"))),
    )
    alignment_state = str(questions.get("alignment_state") or "").strip().upper()
    effective_question_state = str(questions.get("effective_question_state") or "").strip().upper()
    decision_state = str(decision.get("state") or "").strip().upper()
    provisional_alignment = (
        "REQUIRES_PROFILE_ALIGNMENT" in alignment_state
        or "PROVISIONAL" in effective_question_state
        or "PROVISIONAL" in decision_state
    )
    assessment_blocks: list[Any] = [
        ParagraphBlock(
            block_id=f"{prefix}analytical_{module_id}_decision",
            text=f"{_text(decision.get('title'), 'Canonical CEI decision summary')}: {_text(decision.get('summary'), 'No decision summary supplied.')}",
        ),
    ]
    if provisional_alignment:
        assessment_blocks.append(CalloutBlock(
            block_id=f"{prefix}analytical_{module_id}_provisional_alignment",
            title="Provisional question alignment — profile alignment required",
            text=(
                "The current CEI decision remains provisional pending the required profile alignment. "
                "Term matching establishes traceable linkage, not semantic equivalence. This state must remain visible "
                "and must not be converted into a final supported/unsupported conclusion or a real-world breach finding."
            ),
            tone="warning",
        ))
    assessment_blocks.extend((
        TableBlock(
            block_id=f"{prefix}analytical_{module_id}_assessment_table",
            title="Canonical CEI assessment projection",
            columns=("Assessment dimension", "Exact-version projection"),
            rows=question_rows,
            note=_text(decision.get("boundary"), "Requirement presence and registry population are context only; they are not evidence-sufficiency scores or proof of satisfaction.", 900),
        ),
        TableBlock(
            block_id=f"{prefix}analytical_{module_id}_requirements",
            title="Bounded requirement assessments",
            columns=("Requirement", "Assessment state", "Applicability", "Evidence-class coverage", "Qualification"),
            rows=tuple(
                (
                    _text(item.get("requirement_title") or item.get("requirement_code") or item.get("requirement_id"), "Requirement not identified", 180),
                    _text(item.get("assessment_state") or item.get("status") or item.get("state"), "NOT_EVALUATED", 80),
                    _text(item.get("applicability_state") or item.get("applicability"), "Not supplied", 100),
                    _text(item.get("evidence_coverage"), "Not supplied", 900),
                    _text(item.get("limitation") or item.get("qualification") or item.get("next_step"), "No qualification supplied", 500),
                )
                for item in requirements[:12]
            ) or (("No requirement rows in projection", "Not supplied", "Not supplied", "Not supplied", "No requirement conclusion is inferred."),),
            note="Requirement assessments are bounded CEI representations. NOT_SUPPORTED is the state of this assessment and is not proof of a real-world breach; an evaluated or observed requirement is not, by itself, proof of satisfaction.",
        ),
    ))
    sections.append(ReportSection(
        section_id=f"{prefix}analytical_{module_id}_assessment",
        title="CEI question, assessment and requirement context",
        blocks=tuple(assessment_blocks),
    ))

    sources = module["sources"]
    source_categories = _module_source_rows(groups, sources)
    source_blocks: list[Any] = [
        CalloutBlock(
            block_id=f"{prefix}analytical_{module_id}_source-category-boundary",
            title="Distinct source and assessment categories",
            text=(
                "Source-reported indicators, observed controls, requirement assessments, unresolved evidence gaps, "
                "risk signals and revalidation triggers are separate categories. A source-reported signal or temporal "
                "reference does not, by itself, establish a breach, loss, cause or control failure."
            ),
            tone="information",
        )
    ]
    category_order = (
        "Source-reported indicators", "Observed controls", "Unresolved evidence gaps",
        "Risk signals requiring review", "Revalidation triggers", "Follow-up actions",
    )
    for category_index, category in enumerate(category_order, start=1):
        rows = source_categories.get(category)
        if not rows:
            continue
        source_blocks.append(TableBlock(
            block_id=f"{prefix}analytical_{module_id}_category_{category_index}",
            title=category,
            columns=("CEI source section", "Source state", "Projected observation", "Materiality / priority", "Qualification"),
            rows=rows,
            note="Only bounded fields from the exact current CEI projection are shown. An observed reference or signal does not establish an actual breach, loss or causal relationship.",
        ))
    if len(source_blocks) == 1:
        source_blocks.append(CalloutBlock(
            block_id=f"{prefix}analytical_{module_id}_no_source_items",
            title="No source-backed detail projected",
            text="The exact current CEI projection supplied no mapped items for the source categories above. No positive or negative conclusion is inferred.",
            tone="information",
        ))
    if claim_type == "IDENTITY":
        source_blocks.append(CalloutBlock(
            block_id=f"{prefix}analytical_{module_id}_identity-reference-boundary",
            title="Registry source-reference boundary",
            text=(
                "A registry-object reference match is a source-reference observation only. It does not independently "
                "establish source authority, a real-world identity relationship or whole-claim evidence sufficiency. "
                "Any identity relationship conclusion requires its own authoritative source and assessment."
            ),
            tone="warning",
        ))
    sections.append(ReportSection(
        section_id=f"{prefix}analytical_{module_id}_findings",
        title=f"{module['title']} — source-backed analytical detail",
        blocks=tuple(source_blocks),
    ))

    snapshot = _mapping(detail.get("snapshot"))
    notices = detail.get("notices") if isinstance(detail.get("notices"), list) else []
    sections.append(
        ReportSection(
            section_id=f"{prefix}analytical_{module_id}_provenance",
            title="Analytical provenance and limitations",
            blocks=(
                TableBlock(
                    block_id=f"{prefix}analytical_{module_id}_provenance_table",
                    columns=("Provenance field", "Canonical value"),
                    rows=(
                        ("Authority", _text(detail.get("authority"), "CLAIM_OPERATIONS_CEI")),
                        ("CEI schema version", _text(snapshot.get("schema_version"))),
                        ("CEI engine version", _text(snapshot.get("engine_version"))),
                        ("Snapshot revision", _text(snapshot.get("snapshot_revision_id"))),
                        ("Composite snapshot", _text(snapshot.get("composite_snapshot_id"))),
                        ("Provenance status", _text(snapshot.get("provenance_status"))),
                        ("Source claim hash", _text(snapshot.get("source_claim_hash"))),
                        ("Materialized at", _text(snapshot.get("materialized_at"))),
                        ("Generated at", _text(snapshot.get("generated_at"))),
                    ),
                    note="The source hash and snapshot identifiers bind the report input to the exact claim version. The renderer does not recalculate CEI.",
                ),
                BulletListBlock(
                    block_id=f"{prefix}analytical_{module_id}_notices",
                    items=tuple(_text(item, limit=1000) for item in notices[:12]) or (
                        "The CEI projection is bounded to the selected exact claim version.",
                        "No CEI score or TI disclosure band is recalculated or inferred by PTL.",
                    ),
                ),
            ),
        )
    )
    return sections


__all__ = ["CLAIM_ANALYTICAL_MODULES", "build_claim_analytical_sections"]
