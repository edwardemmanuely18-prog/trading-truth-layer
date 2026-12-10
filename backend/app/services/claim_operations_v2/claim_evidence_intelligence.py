from __future__ import annotations

"""Canonical, question-linked Claim Evidence Intelligence projection.

This module does not acquire evidence, approve source mappings, calculate TVS/TPS/DAS,
adjudicate conflicts, or emit Temporal Trust events. It projects already-materialized
Claim Intelligence state into a typed, auditable contract shared by all claim types.
"""

from datetime import datetime, timezone
from hashlib import sha256
import re
from typing import Any, Mapping, Sequence

from .claim_evidence_intelligence_contracts import (
    ASSESSMENT_CONTRACT_VERSION,
    MATERIAL_FINDING_CONTRACT_VERSION,
    CEI_ACTION_PRIORITY_POLICY_VERSION,
    EVIDENCE_DISPOSITION_CONTRACT_VERSION,
    CEI_CONTINUOUS_ASSURANCE_CONTRACT_VERSION,
    RELATIONSHIP_GRAPH_CONTRACT_VERSION,
    TIMELINE_EVENT_CONTRACT_VERSION,
    RelationshipEdgeRecord,
    RelationshipGraphRecord,
    TimelineEventRecord,
)
from .claim_evidence_intelligence_lenses import LENS_CONTRACT_VERSION, get_claim_type_assessment_lens

CONTRACT_VERSION = "1.8.0"
ENGINE_VERSION = "1.8.0"

SECTION_ORDER: tuple[tuple[str, str], ...] = (
    ("key_findings", "Key Findings"),
    ("strengths", "Supporting Findings"),
    ("evidence_timeline", "Detailed Evidence Timeline"),
    ("weaknesses_limitations", "Weaknesses / Limitations"),
    ("observed_controls", "Observed Controls"),
    ("observed_risks", "Observed Risks"),
    ("trust_drivers", "Trust Drivers"),
    ("revalidation_impact", "Revalidation Impact"),
    ("revalidation_triggers", "Revalidation Triggers"),
    ("relationship_dependencies", "Relationship Dependencies"),
)

EVIDENCE_STATES: frozenset[str] = frozenset(
    {
        "EXPECTED_AND_ACQUIRED",
        "EXPECTED_BUT_NOT_ACQUIRED",
        "EXPECTED_NOT_REPRESENTED",
        "ACQUISITION_ATTEMPTED_BUT_FAILED",
        "SOURCE_EXPLICITLY_REPORTED_UNAVAILABLE",
        "ACQUIRED_BUT_NOT_MAPPED",
        "MAPPED_BUT_INELIGIBLE",
        "ACQUIRED_AND_CONFLICTING",
        "ACQUIRED_BUT_INSUFFICIENT",
        "STALE_OR_SUPERSEDED",
        "NOT_EVALUATED",
        "NOT_APPLICABLE",
        "NOT_DETERMINED",
    }
)


def _normalize_explicit_instant_to_utc(value: Any, supplied_state: Any = None) -> str | None:
    """Normalize only source values that carry an explicit timezone offset.

    Date-only values and timezone-naive timestamps intentionally remain without
    a UTC instant. This helper is used for event, observation and evidence-period
    boundaries so frontend analysis can compare one canonical instant basis.
    """
    rendered = _text(value)
    if not rendered:
        return None
    state = _text(supplied_state).upper()
    if state in {
        "TIMEZONE_NOT_PROVIDED_BY_SOURCE", "DATE_ONLY_NO_INSTANT",
        "UNPARSEABLE_SOURCE_TIME",
    }:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", rendered):
        return None
    if not re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", rendered, re.IGNORECASE):
        return None
    try:
        parsed = datetime.fromisoformat(rendered.replace("Z", "+00:00").replace("z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _read(value: Any, *keys: str, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, Mapping):
        for key in keys:
            candidate = value.get(key)
            if candidate is not None:
                return candidate
        return default
    for key in keys:
        candidate = getattr(value, key, None)
        if candidate is not None:
            return candidate
    return default


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    candidate = getattr(value, "value", value)
    output = str(candidate).strip()
    return output or default


def _seq(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(value)
    return (value,)


def _strs(value: Any) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_text(item) for item in _seq(value) if _text(item)))


def _question_norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _text(value).lower()).strip()


def _stable_id(prefix: str, *parts: Any) -> str:
    encoded = "|".join(_text(part, "") for part in parts)
    return f"{prefix}-{sha256(encoded.encode('utf-8')).hexdigest()[:16].upper()}"


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    method = getattr(value, "to_mapping", None)
    if callable(method):
        result = method()
        return dict(result) if isinstance(result, Mapping) else {}
    if hasattr(value, "__dict__"):
        return dict(vars(value))
    return {}


def _dimension_key(spec: Any) -> str:
    return _text(_read(spec, "key", "dimension"), "UNIDENTIFIED").upper()


def _matched_terms(spec: Any, questions: Mapping[str, str]) -> list[dict[str, str]]:
    terms = _strs(_read(spec, "intent_terms", default=()))
    matches: list[dict[str, str]] = []
    ordered = (
        ("CANONICAL", questions.get("canonical_question", "")),
        ("SUBMITTED", questions.get("submitted_question", "")),
        ("EFFECTIVE", questions.get("effective_decision_question", "")),
        ("PURPOSE", questions.get("purpose", "")),
        ("DECISION_CONTEXT", questions.get("decision_supported", "")),
        ("BUSINESS_CONTEXT", questions.get("business_context", "")),
    )
    for term in terms:
        needle = term.lower().strip()
        if not needle:
            continue
        for question_name, question_text in ordered:
            if question_text and needle in question_text.lower():
                matches.append({"term": term, "matched_in": question_name})
    return matches


def _explicit_requirement_state(evidence: Any, requirement_id: str) -> str | None:
    """Use explicit upstream state if supplied; never infer acquisition failure."""
    for field in ("requirement_states", "evidence_requirement_states", "requirement_dispositions"):
        raw = _read(evidence, field, default=None)
        if isinstance(raw, Mapping):
            item = raw.get(requirement_id)
            if isinstance(item, Mapping):
                state = _text(_read(item, "evidence_state", "state", "disposition")).upper()
            else:
                state = _text(item).upper()
            if state in EVIDENCE_STATES:
                return state
    return None


def _dimension_evidence_state(
    *, spec: Any, assessment: Any | None, evidence: Any, evidence_posture: Mapping[str, Any],
    requirement_id: str,
) -> tuple[str, str]:
    requirement_id = requirement_id or _text(_read(spec, "requirement_id")) or f"CLAIM.{_dimension_key(spec)}"
    explicit = _explicit_requirement_state(evidence, requirement_id)
    if explicit:
        return explicit, "EXPLICIT_UPSTREAM_REQUIREMENT_STATE"
    if assessment is None:
        return "NOT_EVALUATED", "PROFILE_DIMENSION_NOT_EVALUATED_BY_CURRENT_APPLICABILITY_RULE"

    state = _text(_read(assessment, "state", "support_state"), "NOT_EVALUATED").upper()
    observed_types = _strs(_read(assessment, "evidence_refs", default=()))
    expected_types = _strs(_read(assessment, "expected_evidence_refs", default=())) or _strs(
        _read(spec, "evidence_types", default=())
    )
    if state in {"CONFLICTED", "ACQUIRED_AND_CONFLICTING"}:
        return "ACQUIRED_AND_CONFLICTING", "CLAIM_INTELLIGENCE_DIMENSION_STATE"
    if observed_types and state == "SUPPORTED":
        return "EXPECTED_AND_ACQUIRED", "CLAIM_MAPPED_EVIDENCE_CLASS_AND_DIMENSION_STATE"
    if observed_types:
        return "ACQUIRED_BUT_INSUFFICIENT", "CLAIM_MAPPED_EVIDENCE_CLASS_WITH_LIMITED_OR_PARTIAL_SUPPORT"
    if expected_types:
        counts = evidence_posture.get("evidence_type_counts")
        counts = counts if isinstance(counts, Mapping) else {}
        present = any(int(counts.get(str(item).upper(), 0) or 0) > 0 for item in expected_types)
        if present:
            return (
                "ACQUIRED_BUT_NOT_MAPPED",
                "EXPECTED_CLASS_EXISTS_IN_POPULATION_BUT_NOT_IN_DIMENSION_MAPPED_SET",
            )
        return (
            "EXPECTED_NOT_REPRESENTED",
            "NO_QUALIFYING_CLASS_IN_CLAIM_MAPPED_POPULATION; ACQUISITION_STATE_UNKNOWN",
        )
    return "NOT_DETERMINED", "NO_EXPECTED_CLASS_OR_EXPLICIT_REQUIREMENT_STATE"


def _period(scope: Any) -> dict[str, Any]:
    return {
        "start": _read(scope, "period_start", "start", "start_date"),
        "end": _read(scope, "period_end", "end", "end_date"),
        "period_semantics": _read(scope, "period_semantics", "period_type"),
        "cutoff_at": _read(scope, "evidence_cutoff_at", "cutoff_at", "as_of"),
        "generated_at": _read(scope, "generated_at"),
        "resolution_status": _text(_read(scope, "resolution_status", "status"), "NOT_SUPPLIED"),
        "timezone_state": _text(_read(scope, "period_timezone_state"), "NOT_ASSESSED"),
        "display_timezone": _read(scope, "display_timezone"),
    }


def _finding_evidence_basis(
    finding: Mapping[str, Any], registry_ids: set[str], dimension: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Separate semantic evidence-class references from exact Registry object IDs.

    ``ClaimFinding.evidence_basis`` and ``FindingLineage.evidence_refs`` are
    semantic evidence-class references in the canonical CIL contract. They must
    not be diagnosed as unresolved Registry IDs merely because their values do
    not equal an object identifier. Exact object references are accepted only
    from explicitly object-scoped fields, with a narrow backwards-compatible
    exact-match check for legacy tokens that equal a current Registry ID.
    """
    lineage = finding.get("lineage") if isinstance(finding.get("lineage"), Mapping) else {}
    dimension_map = _mapping(dimension)
    provided_tokens = _strs(finding.get("evidence_basis"))
    if not provided_tokens:
        provided_tokens = _strs(_read(lineage, "evidence_refs", default=()))

    object_reference_fields = (
        "matched_registry_object_ids",
        "registry_object_ids",
        "registry_evidence_ids",
        "registry_evidence_refs",
        "evidence_object_ids",
        "source_registry_object_ids",
    )
    explicit_object_tokens: list[str] = []
    for source in (finding, lineage, dimension_map):
        for field in object_reference_fields:
            explicit_object_tokens.extend(_strs(_read(source, field, default=())))
    # Compatibility: a legacy evidence_basis token that exactly equals an
    # observed Registry object ID is still a valid exact reference.
    exact_legacy_tokens = [token for token in provided_tokens if token in registry_ids]
    explicit_object_tokens.extend(exact_legacy_tokens)
    explicit_object_tokens = list(dict.fromkeys(explicit_object_tokens))
    matched_ids = [token for token in explicit_object_tokens if token in registry_ids]
    unresolved_object_tokens = [token for token in explicit_object_tokens if token not in registry_ids]

    def semantic_values(*fields: str) -> tuple[str, ...]:
        values: list[str] = []
        for source in (dimension_map,):
            for field in fields:
                values.extend(_strs(_read(source, field, default=())))
        return tuple(dict.fromkeys(values))

    expected_classes = semantic_values("expected_evidence_refs", "expected_evidence_types")
    observed_classes = semantic_values("observed_evidence_refs", "evidence_refs", "observed_evidence_types")
    eligible_classes = semantic_values("eligible_evidence_refs", "eligible_evidence_types")
    excluded_classes = semantic_values("excluded_evidence_refs", "excluded_evidence_types")
    semantic_tokens = tuple(token for token in provided_tokens if token not in registry_ids)
    semantic_classes = tuple(dict.fromkeys((*semantic_tokens, *observed_classes)))
    analytical_refs = _strs(finding.get("analytical_basis")) or _strs(_read(lineage, "analytic_refs", default=()))
    reasoning_refs = _strs(finding.get("reasoning_basis")) or _strs(_read(lineage, "reasoning_refs", default=()))
    verification_refs = _strs(_read(lineage, "verification_refs", default=()))

    if unresolved_object_tokens and matched_ids:
        granularity = "MIXED_RESOLVED_AND_UNRESOLVED_REGISTRY_OBJECT_REFERENCES"
        qualification = (
            "Some explicit Registry object references did not resolve in the observed-scope population: "
            + ", ".join(unresolved_object_tokens) + ". Matched references remain available separately."
        )
        reference_note = "The projection contains both matched and unresolved explicit Registry object references. Matched links are retained; unresolved references require reconciliation."
    elif unresolved_object_tokens:
        granularity = "EXPLICIT_REGISTRY_OBJECT_REFERENCES_UNRESOLVED"
        qualification = (
            "Explicit Registry object reference(s) did not resolve in the observed-scope population: "
            + ", ".join(unresolved_object_tokens) + "."
        )
        reference_note = "The unresolved values were supplied through object-reference fields, so they are treated as explicit record-level references rather than semantic class names."
    elif matched_ids and semantic_tokens:
        granularity = "MIXED_SEMANTIC_AND_OBJECT_REFERENCES"
        qualification = None
        reference_note = "Both semantic evidence classes and exact Registry object references are present. Exact object links are listed separately."
    elif matched_ids:
        granularity = "REGISTRY_OBJECT_IDS_MATCHED"
        qualification = None
        reference_note = "One or more exact Registry object references matched the observed-scope population. A match establishes linkage, not authenticity or sufficiency."
    elif semantic_classes:
        granularity = "SEMANTIC_EVIDENCE_CLASSES_ONLY"
        qualification = None
        reference_note = "The supplied references identify semantic evidence classes, not Registry object IDs. No object-level reference was exposed for this finding; this is not an unresolved-ID error."
    elif analytical_refs or reasoning_refs or verification_refs:
        granularity = "SUBSYSTEM_REFERENCE_TOKENS_ONLY"
        qualification = None
        reference_note = "Analytical, reasoning or verification references are present, but no exact Registry object reference was exposed."
    else:
        granularity = "NO_EXPLICIT_EVIDENCE_REFERENCE"
        qualification = "No semantic evidence-class or exact Registry object reference was supplied for this finding."
        reference_note = "The current projection does not expose a direct evidence reference for this finding."

    return {
        "provided_reference_tokens": list(provided_tokens),
        "semantic_evidence_classes": list(semantic_classes),
        "expected_evidence_classes": list(expected_classes),
        "observed_evidence_classes": list(observed_classes),
        "eligible_evidence_classes": list(eligible_classes),
        "excluded_evidence_classes": list(excluded_classes),
        "explicit_registry_object_reference_tokens": explicit_object_tokens,
        "unresolved_object_reference_tokens": unresolved_object_tokens,
        "matched_registry_object_ids": matched_ids,
        "observed_evidence_types": list(observed_classes),
        "analytical_refs": list(analytical_refs),
        "reasoning_refs": list(reasoning_refs),
        "verification_refs": list(verification_refs),
        "reference_granularity": granularity,
        "reference_note": reference_note,
        "scope_registry_population_count": len(registry_ids),
        "qualification": qualification,
    }


def _evidence_state_for_finding(
    finding: Mapping[str, Any], dimension: Mapping[str, Any] | None, evidence_basis: Mapping[str, Any],
) -> str:
    explicit = _text(finding.get("evidence_state")).upper()
    if explicit in EVIDENCE_STATES:
        return explicit
    if dimension:
        state = _text(dimension.get("evidence_state")).upper()
        if state in EVIDENCE_STATES:
            return state
    if evidence_basis.get("matched_registry_object_ids"):
        return "EXPECTED_AND_ACQUIRED"
    if evidence_basis.get("provided_reference_tokens"):
        return "NOT_DETERMINED"
    return "NOT_EVALUATED"


def _requirement_interpretation(
    *,
    title: str,
    assessment_state: str,
    evidence_state: str,
    expected_types: Sequence[str],
    observed_types: Sequence[str],
    verification_band: str,
    alignment_pending: bool,
    recommendation: Any = None,
    limitations: Sequence[str] = (),
    evidence_coverage: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a conservative, structured interpretation without recalculating upstream outputs."""
    expected = list(_strs(expected_types))
    observed = list(_strs(observed_types))
    missing = [kind for kind in expected if not any(kind.casefold() == value.casefold() for value in observed)]
    state = _text(assessment_state, "NOT_EVALUATED").upper()
    evidence = _text(evidence_state, "NOT_DETERMINED").upper()
    coverage = evidence_coverage if isinstance(evidence_coverage, Mapping) else {}
    eligibility_state = _text(coverage.get("eligibility_state"), "NOT_ESTABLISHED").upper()
    eligible_count_raw = coverage.get("eligible_expected_class_count", coverage.get("eligible_class_count"))
    try:
        eligible_count = int(eligible_count_raw) if eligible_count_raw is not None else None
    except (TypeError, ValueError):
        eligible_count = None
    eligibility_unknown = eligibility_state in {"NOT_ESTABLISHED", "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_EVALUATED"} or eligible_count is None
    limited_bands = {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED", "NOT_AVAILABLE"}

    if expected and eligibility_state == "ESTABLISHED" and eligible_count == 0 and state in {"SUPPORTED", "SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED"}:
        conclusion = f"The upstream assessment does not establish direct support for {title}: no required evidence class is eligible in the current mapped population."
        next_step = _text(recommendation) or "Acquire or map required Registry evidence, resolve eligibility and scope limitations, then reassess this dimension."
        interpretation_state = "ASSESSMENT_ELIGIBILITY_RECONCILIATION_REQUIRED"
    elif expected and eligibility_unknown and state in {"SUPPORTED", "SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED"}:
        conclusion = f"The upstream assessment for {title} remains provisional because class-level eligibility is not established in the current projection."
        next_step = _text(recommendation) or "Establish eligible Registry counts by required evidence class before stronger reliance."
        interpretation_state = "ELIGIBILITY_RECONCILIATION_REQUIRED"
    elif state == "CONFLICTED":
        conclusion = f"The current assessment identifies conflicting evidence for {title}."
        next_step = "Reconcile the conflicting source records and their effective periods before stronger reliance."
        interpretation_state = "CONFLICT_REQUIRES_RECONCILIATION"
    elif evidence in {"ACQUIRED_AND_CONFLICTING", "ACQUIRED_BUT_INSUFFICIENT", "MAPPED_BUT_INELIGIBLE", "STALE_OR_SUPERSEDED"} and state == "SUPPORTED":
        conclusion = (
            f"The upstream assessment marks {title} as supported, but the explicit evidence state is {evidence.replace('_', ' ').lower()}; "
            "the assessment/evidence-state mismatch requires reconciliation before stronger reliance."
        )
        next_step = "Reconcile the requirement assessment with the explicit evidence state and its supporting records."
        interpretation_state = "ASSESSMENT_EVIDENCE_STATE_RECONCILIATION_REQUIRED"
    elif state in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED"}:
        conclusion = f"The current assessment supports {title} only with limitations."
        next_step = _text(recommendation) or "Resolve the documented limitation or keep reliance bounded to the supported sub-assertion."
        interpretation_state = "SUPPORT_BOUNDED_BY_LIMITATIONS"
    elif state == "SUPPORTED":
        if missing:
            conclusion = f"The upstream assessment marks {title} as supported, but one or more expected evidence classes are not represented in the claim-mapped population."
            next_step = "Reconcile the support state against the missing expected classes before treating coverage as complete."
            interpretation_state = "ASSESSMENT_COVERAGE_RECONCILIATION_REQUIRED"
        elif _text(verification_band).upper() in limited_bands:
            conclusion = f"The upstream assessment marks {title} as supported; the authoritative verification posture remains {_text(verification_band).upper()}."
            next_step = _text(recommendation) or "Review the verification limitations before relying on this dimension."
            interpretation_state = "SUPPORT_WITH_VERIFICATION_LIMITATION"
        else:
            conclusion = f"The current profile assessment supports {title} within the evaluated requirement and evidence scope."
            next_step = _text(recommendation) or "Retain the claim-version and evidence lineage used for this assessment."
            interpretation_state = "SUPPORTED_WITHIN_EVALUATED_SCOPE"
    elif state == "NOT_SUPPORTED":
        conclusion = f"The current assessment does not establish {title}; this is not, by itself, proof that the underlying assertion is false."
        next_step = _text(recommendation) or "Obtain or evaluate qualifying evidence, or document why the requirement is not applicable."
        interpretation_state = "REQUIREMENT_NOT_ESTABLISHED"
    elif state == "NOT_EVALUATED":
        conclusion = f"{title} was not evaluated under the current profile applicability and assessment rules."
        next_step = _text(recommendation) or "Confirm requirement applicability and the evidence contract before relying on this dimension."
        interpretation_state = "NOT_EVALUATED"
    else:
        conclusion = f"The current assessment state for {title} is {state}; no stronger conclusion is inferred by this projection."
        next_step = _text(recommendation) or "Review the upstream assessment and its documented basis."
        interpretation_state = "UPSTREAM_STATE_REQUIRES_REVIEW"

    if missing:
        boundary = (
            "Expected classes not represented in the claim-mapped population: " + ", ".join(missing)
            + ". This does not establish that such records do not exist outside that population."
        )
    elif expected:
        boundary = (
            f"All {len(expected)} declared evidence classes are represented in the claim-mapped population; "
            "class presence alone does not prove the underlying attribute, relationship, authority or control."
        )
    else:
        boundary = "The profile does not declare expected evidence classes for this requirement; coverage cannot be evaluated against a class contract."

    if alignment_pending:
        boundary += " Submitted-question alignment is pending, so this is not a complete evaluation of every clause in the submitted question."

    if limitations:
        qualification = " ".join(_strs(limitations))
    else:
        qualification = None

    return {
        "interpretation_state": interpretation_state,
        "conclusion": conclusion,
        "evidence_boundary": boundary,
        "next_step": next_step,
        "limitations_summary": qualification,
        "assessment_state_is_upstream_authoritative": True,
        "source_of_interpretation": "CLAIM_EVIDENCE_INTELLIGENCE_V1_6",
    }



def _normalised_assessment_outcome(
    applicability_state: Any,
    assessment_state: Any,
    interpretation_state: Any = None,
) -> str:
    """Map upstream states to a scoped CEI outcome without recalculating them."""
    applicability = _text(applicability_state, "UNRESOLVED").upper()
    state = _text(assessment_state, "NOT_EVALUATED").upper()
    interpretation = _text(interpretation_state).upper()
    if applicability in {"NOT_APPLICABLE", "NOT_REQUIRED"}:
        return "NOT_APPLICABLE"
    if applicability in {"NOT_EVALUATED_REVIEW_REQUIRED", "UNRESOLVED"}:
        return "UNABLE_TO_ASSESS"
    if state in {"NOT_EVALUATED", "NOT_ASSESSED", "UNAVAILABLE", "NOT_AVAILABLE", "UNKNOWN"}:
        return "UNABLE_TO_ASSESS"
    if state in {"CONFLICTED", "CONTRADICTED"}:
        return "CONFLICTED" if state == "CONFLICTED" else "CONTRADICTED"
    if state == "NOT_SUPPORTED":
        return "NOT_ESTABLISHED"
    if state in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "LIMITED", "INSUFFICIENT"}:
        return "PARTIALLY_SUPPORTED"
    if state == "SUPPORTED":
        if any(token in interpretation for token in (
            "RECONCILIATION_REQUIRED", "ELIGIBILITY_RECONCILIATION", "SUPPORT_WITH_VERIFICATION_LIMITATION"
        )):
            return "PARTIALLY_SUPPORTED"
        return "SUPPORTED_WITHIN_SCOPE"
    return "UNABLE_TO_ASSESS"


def _compact_summary(value: Any, *, max_chars: int = 260) -> str:
    """Create a UI summary without changing the retained source narrative."""
    text = _text(value)
    if len(text) <= max_chars:
        return text
    # Prefer a complete first sentence when it is not itself excessively long.
    sentence = re.search(r"^(.{40,}?)(?:[.!?])(?:\s|$)", text, flags=re.DOTALL)
    if sentence and len(sentence.group(1)) + 1 <= max_chars:
        return sentence.group(1).rstrip() + text[len(sentence.group(1)):len(sentence.group(1)) + 1]
    clipped = text[:max_chars - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (clipped or text[:max_chars - 1]).rstrip() + "…"


def _optional_count(source_values: Sequence[Any], *keys: str) -> int | None:
    """Read a count only when an authoritative source actually supplied one."""
    for source in source_values:
        raw = _read(source, *keys, default=None)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            value = int(raw)
        except (TypeError, ValueError):
            continue
        return max(0, value)
    return None


def _material_finding_contract(
    item: Mapping[str, Any],
    *,
    claim_ref: str,
    effective_question_ref: str,
    claim_type: str,
    version_number: int | None,
    snapshot_id: str | None,
    section_key: str,
    requirement_by_id: Mapping[str, Mapping[str, Any]],
    generated_at: str | None,
) -> dict[str, Any]:
    """Build a consistent five-part, evidence-bounded contract for each CEI item."""
    requirement_ids = list(_strs(item.get("requirement_ids")))
    linked = [requirement_by_id[value] for value in requirement_ids if value in requirement_by_id]
    unresolved_requirement_ids = [value for value in requirement_ids if value not in requirement_by_id]
    basis = item.get("evidence_basis_detail") if isinstance(item.get("evidence_basis_detail"), Mapping) else {}
    provided_tokens = list(_strs(
        _read(basis, "provided_reference_tokens", default=item.get("evidence_basis", ()))
    ))
    matched_ids = list(dict.fromkeys(
        _strs(item.get("matched_registry_object_ids"))
        + _strs(_read(basis, "matched_registry_object_ids", default=()))
    ))
    analytic_refs = list(dict.fromkeys(
        _strs(item.get("analytical_refs"))
        + _strs(item.get("analytical_basis"))
        + _strs(_read(basis, "analytical_refs", default=()))
    ))
    reasoning_refs = list(dict.fromkeys(
        _strs(item.get("reasoning_refs"))
        + _strs(item.get("reasoning_basis"))
        + _strs(_read(basis, "reasoning_refs", default=()))
    ))
    verification_refs = list(dict.fromkeys(
        _strs(item.get("verification_refs"))
        + _strs(_read(basis, "verification_refs", default=()))
    ))
    evidence_state = _text(item.get("evidence_state"), _text(_read(basis, "evidence_state"), "NOT_DETERMINED")).upper()
    if evidence_state not in EVIDENCE_STATES and evidence_state not in {"MIXED", "SOURCE_REPORTED", "CONFIGURED_NOT_OBSERVED"}:
        evidence_state = "NOT_DETERMINED"
    linkage_state = _text(item.get("requirement_linkage_state"))
    if not linkage_state:
        if unresolved_requirement_ids:
            linkage_state = "EXPLICIT_REQUIREMENT_REFERENCE_UNRESOLVED"
        elif item.get("section_source") == "EXISTING_CIL_RULE_OUTPUT" and requirement_ids:
            linkage_state = "TEXT_MATCH_CANDIDATE_REQUIRES_REVIEW"
        elif requirement_ids:
            linkage_state = "REQUIREMENT_LINKED"
        else:
            linkage_state = "REQUIREMENT_LINKAGE_NOT_ESTABLISHED"
    state_candidates = [_text(req.get("assessment_state"), "NOT_EVALUATED").upper() for req in linked]
    if len(set(state_candidates)) == 1 and state_candidates:
        dimension_state = state_candidates[0]
    elif state_candidates:
        dimension_state = "MIXED_REQUIREMENT_STATES"
    else:
        dimension_state = _text(item.get("status"), "NOT_EVALUATED").upper()
    if len(linked) == 1:
        interpretation = linked[0].get("interpretation") if isinstance(linked[0].get("interpretation"), Mapping) else {}
        outcome = _normalised_assessment_outcome(
            linked[0].get("applicability_state"), linked[0].get("assessment_state"), interpretation.get("interpretation_state")
        )
    elif linked:
        outcomes = {
            _normalised_assessment_outcome(
                req.get("applicability_state"), req.get("assessment_state"),
                _read(req.get("interpretation"), "interpretation_state"),
            ) for req in linked
        }
        outcome = next(iter(outcomes)) if len(outcomes) == 1 else "MIXED_REQUIREMENT_OUTCOMES"
    else:
        outcome = _normalised_assessment_outcome(None, item.get("status"), None)
    limitation_values: list[str] = []
    for raw in (item.get("limitations"), item.get("limitation"), item.get("qualification"), item.get("uncertainty")):
        if isinstance(raw, (list, tuple, set, frozenset)):
            limitation_values.extend(_strs(raw))
        elif _text(raw):
            limitation_values.append(_text(raw))
    limitation_values = list(dict.fromkeys(limitation_values))
    observation = _text(
        _read(item, "raw_rule_observation", "observation", "text", "display_summary", "meaning", "title"),
        "Observation not supplied by the current projection.",
    )
    summary = _text(_read(item, "display_summary", "summary")) or _compact_summary(observation)
    recommendation = _text(_read(item, "recommended_next_step", "recommendation", "required_action")) or None
    consequence = _text(_read(item, "decision_implication", "potential_consequence", "verification_impact", "trust_impact")) or None
    revalidation_conditions: list[str] = []
    for field in ("trigger_conditions", "trigger_condition", "revalidation_conditions", "revalidation_impact"):
        value = item.get(field)
        if isinstance(value, (list, tuple, set, frozenset)):
            revalidation_conditions.extend(_strs(value))
        elif _text(value):
            revalidation_conditions.append(_text(value))
    revalidation_conditions = list(dict.fromkeys(revalidation_conditions))
    unresolved_object_refs = list(_strs(_read(basis, "unresolved_object_reference_tokens", default=())))
    semantic_classes = list(_strs(_read(basis, "semantic_evidence_classes", default=())))
    evidence_lineage_state = (
        "MIXED_RESOLVED_AND_UNRESOLVED_REGISTRY_OBJECT_LINEAGE" if matched_ids and unresolved_object_refs else
        "EXACT_REGISTRY_OBJECT_LINEAGE_MATCHED" if matched_ids else
        "EXPLICIT_REGISTRY_OBJECT_REFERENCE_UNRESOLVED" if unresolved_object_refs else
        "SEMANTIC_EVIDENCE_CLASS_LINEAGE_ONLY" if semantic_classes else
        "SUBSYSTEM_REFERENCE_ONLY" if analytic_refs or reasoning_refs or verification_refs else
        "NO_EXPLICIT_EVIDENCE_LINEAGE"
    )
    materiality = _text(item.get("materiality"), "NOT_ASSESSED").upper()
    impact_state = _text(item.get("impact_state"), "").upper()
    valid_impact_states = {
        "NO_MATERIAL_IMPACT_IDENTIFIED", "POTENTIAL_IMPACT", "CONFIRMED_IMPACT",
        "UNABLE_TO_DETERMINE", "NOT_EVALUATED",
    }
    if section_key == "revalidation_impact":
        explicit_event_refs = list(_strs(item.get("observed_temporal_event_refs")))
        has_explicit_change_context = bool(
            _text(item.get("detected_change_ref")) or _text(item.get("detected_at"))
            or _text(item.get("baseline_snapshot_id")) or _text(item.get("current_conclusion"))
        )
        if impact_state not in valid_impact_states:
            if explicit_event_refs or has_explicit_change_context:
                impact_state = "POTENTIAL_IMPACT"
            elif _text(item.get("status")).upper() == "REASSESSMENT_REQUIRED":
                impact_state = "UNABLE_TO_DETERMINE"
            else:
                impact_state = "NOT_EVALUATED"
        # Never upgrade to CONFIRMED_IMPACT from text presence alone. It must be
        # explicitly supplied by the owner evaluating the prior/current baseline.
        if _text(item.get("impact_state")).upper() == "CONFIRMED_IMPACT":
            impact_state = "CONFIRMED_IMPACT"
    return {
        "contract_version": MATERIAL_FINDING_CONTRACT_VERSION,
        "finding_id": _text(_read(item, "finding_id", "item_id", "impact_id", "trigger_id", "dependency_id")) or _stable_id("CILFC", claim_ref, section_key, observation),
        "finding_kind": section_key.upper(),
        "claim_ref": claim_ref,
        "claim_type": claim_type,
        "claim_version": version_number,
        "snapshot_id": snapshot_id,
        "effective_question_ref": effective_question_ref,
        "requirement_ids": requirement_ids,
        "unresolved_requirement_reference_tokens": unresolved_requirement_ids,
        "requirement_linkage_state": linkage_state,
        "observation": {
            "summary": summary,
            "source_text": observation,
            "source_kind": _text(item.get("section_source"), "MATERIALIZED_CEI_ITEM"),
            "observed_state": _text(item.get("status"), "NOT_DETERMINED").upper(),
            "observed_at": _read(item, "observed_at", "source_observed_at", "generated_at") or generated_at,
        },
        "evidence_basis": {
            "evidence_state": evidence_state,
            "requirement_dispositions": [
                {"requirement_id": req.get("requirement_id"), "disposition": dict(req.get("evidence_disposition", {}))}
                for req in linked if isinstance(req.get("evidence_disposition"), Mapping)
            ],
            "matched_registry_object_ids": matched_ids,
            "provided_reference_tokens": provided_tokens,
            "semantic_evidence_classes": list(_strs(_read(basis, "semantic_evidence_classes", default=()))),
            "expected_evidence_classes": list(_strs(_read(basis, "expected_evidence_classes", default=()))),
            "observed_evidence_classes": list(_strs(_read(basis, "observed_evidence_classes", default=()))),
            "eligible_evidence_classes": list(_strs(_read(basis, "eligible_evidence_classes", default=()))),
            "excluded_evidence_classes": list(_strs(_read(basis, "excluded_evidence_classes", default=()))),
            "explicit_registry_object_reference_tokens": list(_strs(_read(basis, "explicit_registry_object_reference_tokens", default=()))),
            "unresolved_object_reference_tokens": unresolved_object_refs,
            "reference_granularity": _text(_read(basis, "reference_granularity"), "NO_EXPLICIT_EVIDENCE_REFERENCE"),
            "reference_note": _text(_read(basis, "reference_note")) or None,
            "analytical_refs": analytic_refs,
            "reasoning_refs": reasoning_refs,
            "verification_refs": verification_refs,
            "lineage_state": evidence_lineage_state,
            "qualification": _text(_read(basis, "qualification")) or _text(item.get("qualification")) or None,
            "scope_registry_population_count": _read(basis, "scope_registry_population_count"),
        },
        "evaluation": {
            "outcome": outcome,
            "upstream_assessment_states": state_candidates,
            "decision_impact": _text(item.get("decision_impact"), "NOT_ASSESSED").upper(),
            "reliance_impact": _text(item.get("reliance_impact"), "NOT_ASSESSED").upper(),
            "materiality": materiality,
            "requirements": [{
                "requirement_id": req.get("requirement_id"),
                "title": req.get("title"),
                "applicability_state": req.get("applicability_state"),
                "assessment_state": req.get("assessment_state"),
                "evidence_state": req.get("evidence_state"),
            } for req in linked],
            "question_alignment_state": _text(item.get("question_alignment_state"), "NOT_SUPPLIED"),
            "interpretation_basis": "UPSTREAM_PROFILE_ASSESSMENT_AND_MATERIALIZED_EVIDENCE_LINEAGE",
        },
        "limitation_and_uncertainty": {
            "items": limitation_values,
            "summary": " ".join(limitation_values) if limitation_values else None,
            "uncertainty_state": "EXPLICIT_LIMITATION_RECORDED" if limitation_values else "NO_STRUCTURED_LIMITATION_SUPPLIED",
            "boundary": _text(_read(basis, "qualification")) or _text(_read(basis, "reference_note")) or _text(item.get("reliance_boundary")) or None,
        },
        "consequence": {
            "decision_or_reliance_implication": consequence,
            "potential_consequence": _text(item.get("potential_consequence")) or None,
            "supported_by_projection": bool(consequence or item.get("potential_consequence")),
        },
        "next_action": {
            "action": recommendation,
            "status": "ACTION_SUPPLIED" if recommendation else "NO_ACTION_SUPPLIED",
            "category": _text(item.get("action_category")) or None,
            "linkage_state": _text(item.get("linkage_state"), linkage_state),
            "target": item.get("action_target"),
            "target_requirement_ids": list(_strs(item.get("target_requirement_ids", requirement_ids))),
            "rationale": _text(item.get("rationale")) or None,
            "expected_outcome": _text(item.get("expected_outcome")) or None,
            "acceptance_criteria": item.get("acceptance_criteria"),
            "governed_priority": _text(item.get("governed_priority")) or None,
            "priority_policy_version": _text(item.get("priority_policy_version")) or None,
            "priority_state": _text(item.get("priority_state"), "NOT_PRIORITIZED_BY_GOVERNED_POLICY"),
            "priority_factors": _mapping(item.get("priority_factors")),
            "responsible_party": _text(item.get("responsible_party")) or None,
            "workflow_status": _text(item.get("workflow_status")) or None,
            "due_at": _read(item, "due_at"),
            "dependency_ids": list(_strs(item.get("dependency_ids"))),
            "source_finding_ids": list(_strs(item.get("finding_ids", item.get("source_finding_ids", ())))),
            "unresolved_finding_reference_tokens": list(_strs(item.get("unresolved_finding_reference_tokens", ()))),
            "prior_action_ids": list(_strs(item.get("prior_action_ids", ()))),
            "action_deduplication_key": _text(item.get("action_deduplication_key")) or None,
            "deduplication_scope": _text(item.get("deduplication_scope"), "NOT_SUPPLIED"),
            "action_readiness": _mapping(item.get("action_readiness")),
            "closure_evidence_refs": list(_strs(item.get("closure_evidence_refs", ()))),
            "reassessment_required_before_resolution": _read(item, "reassessment_required_before_resolution"),
            "is_lifecycle_authorization": False,
        },
        "revalidation": {
            "impact_state": impact_state if section_key == "revalidation_impact" else None,
            "impact_basis": _text(item.get("impact_basis")) or (
                "EXPLICIT_OWNER_SUPPLIED_IMPACT_STATE" if _text(item.get("impact_state")) else
                "EXPLICIT_EVENT_OR_BASELINE_REFERENCE; IMPACT REMAINS POTENTIAL" if section_key == "revalidation_impact" and (item.get("observed_temporal_event_refs") or item.get("detected_change_ref") or item.get("baseline_snapshot_id")) else
                "TEMPORAL_TRUST_REVALIDATION_FLAG_WITHOUT_EVENT_LEVEL_CHANGE" if section_key == "revalidation_impact" and _text(item.get("status")).upper() == "REASSESSMENT_REQUIRED" else
                "NO_IMPACT_EVALUATION_SUPPLIED" if section_key == "revalidation_impact" else None
            ),
            "conditions": revalidation_conditions,
            "observed_event_refs": list(_strs(item.get("observed_temporal_event_refs"))),
            "event_state": _text(item.get("trigger_event_state"), _text(item.get("event_state"), "NOT_SUPPLIED")),
            "baseline_snapshot_id": _text(item.get("baseline_snapshot_id")) or None,
            "detected_change_ref": _text(item.get("detected_change_ref")) or None,
            "impact_state_origin": (
                "EXPLICIT_SOURCE_STATE" if _text(item.get("impact_state")).upper() in valid_impact_states else
                "CONSERVATIVE_EVENT_CONTEXT_FALLBACK" if section_key == "revalidation_impact" and (
                    item.get("observed_temporal_event_refs") or item.get("detected_change_ref") or item.get("baseline_snapshot_id") or item.get("detected_at") or item.get("effective_at") or item.get("baseline_conclusion") or item.get("current_conclusion")
                ) else "NOT_EVALUATED_OR_STATE_NOT_SUPPLIED"
            ),
            "impact_evaluation_state": (
                "STATE_SUPPLIED_BY_OWNER_PROJECTION" if _text(item.get("impact_state")).upper() in valid_impact_states else
                "CANDIDATE_REQUIRES_IMPACT_EVALUATION" if section_key == "revalidation_impact" and (
                    item.get("observed_temporal_event_refs") or item.get("detected_change_ref") or item.get("baseline_snapshot_id") or item.get("detected_at") or item.get("effective_at") or item.get("baseline_conclusion") or item.get("current_conclusion")
                ) else "NOT_EVALUATED"
            ),
            "impact_scope_state": (
                "AFFECTED_SCOPE_EXPLICITLY_LINKED" if (
                    requirement_ids or item.get("affected_requirement_ids") or item.get("affected_finding_ids") or item.get("affected_claim_refs") or item.get("affected_dependencies")
                ) else "AFFECTED_SCOPE_REFERENCE_UNRESOLVED" if item.get("unresolved_requirement_reference_tokens") or item.get("unresolved_finding_reference_tokens") else "AFFECTED_SCOPE_NOT_ESTABLISHED"
            ),
            "baseline_conclusion": item.get("baseline_conclusion"),
            "current_conclusion": item.get("current_conclusion"),
            "dependency_linkage_state": (
                "EXPLICIT_DEPENDENCY_REFERENCES_SUPPLIED" if item.get("affected_dependencies") or item.get("affected_claim_refs") or item.get("affected_finding_ids")
                else "DOWNSTREAM_DEPENDENCY_LINKAGE_NOT_EXPOSED"
            ),
            "effective_at": _read(item, "effective_at"),
            "detected_at": _read(item, "detected_at"),
            "affected_period": _read(item, "affected_period"),
            "affected_claim_refs": list(_strs(item.get("affected_claim_refs"))),
            "affected_finding_ids": list(_strs(item.get("affected_finding_ids"))),
            "affected_dependencies": _read(item, "affected_dependencies"),
            "historical_snapshot_mutated": False,
        },
        "lineage": {
            "rule_id": _text(_read(item.get("lineage"), "rule_id")) or None,
            "methodology_version": _text(item.get("methodology_version")) or None,
            "mapping_versions": list(_strs(item.get("mapping_versions"))),
            "source_finding_ids": list(_strs(item.get("finding_ids", item.get("source_finding_ids", ())))),
            "unresolved_finding_reference_tokens": list(_strs(item.get("unresolved_finding_reference_tokens", ()))),
            "source_snapshot_id": snapshot_id,
            "generated_at": _read(item, "generated_at") or generated_at,
        },
    }


def _enrich_claim_evidence_intelligence(
    payload: dict[str, Any],
    *,
    claim_type: str,
    claim_id: int | None,
    version_number: int | None,
    intent: Any,
    profile: Any,
    requirements: Sequence[Mapping[str, Any]],
    finding_records: Sequence[dict[str, Any]],
    sections: Mapping[str, Any],
    evidence: Any,
    evidence_posture: Mapping[str, Any],
    observed_scope: Any,
    declared_scope: Any,
    verification_posture: Mapping[str, Any],
    reasoning_posture: Mapping[str, Any],
    temporal_posture: Mapping[str, Any],
    trust_contribution: Mapping[str, Any],
    generated_at: str | None,
) -> None:
    """Attach the shared assessment envelope and common finding contract."""
    claim = payload.get("claim") if isinstance(payload.get("claim"), Mapping) else {}
    questions = payload.get("questions") if isinstance(payload.get("questions"), Mapping) else {}
    decision_summary = payload.get("decision_summary") if isinstance(payload.get("decision_summary"), Mapping) else {}
    profile_payload = payload.get("profile") if isinstance(payload.get("profile"), Mapping) else {}
    section_map = payload.get("sections") if isinstance(payload.get("sections"), Mapping) else {}
    claim_ref = _text(claim.get("claim_ref"), f"CLAIM:{claim_id if claim_id is not None else 'UNIDENTIFIED'}:V{version_number if version_number is not None else 'UNIDENTIFIED'}")
    effective_ref = _text(questions.get("effective_decision_question_ref"))
    snapshot_id = _text(payload.get("composite_snapshot_id")) or None
    requirement_by_id = {
        _text(req.get("requirement_id")): req for req in requirements if _text(req.get("requirement_id"))
    }
    # Every requirement receives an explicit outcome contract after its existing
    # interpretation has been computed by the authoritative upstream projection.
    for req in requirements:
        interpretation = req.get("interpretation") if isinstance(req.get("interpretation"), Mapping) else {}
        outcome = _normalised_assessment_outcome(
            req.get("applicability_state"), req.get("assessment_state"), interpretation.get("interpretation_state")
        )
        coverage = req.get("evidence_coverage") if isinstance(req.get("evidence_coverage"), Mapping) else {}
        req["assessment_result"] = {
            "outcome": outcome,
            "upstream_state": _text(req.get("assessment_state"), "NOT_EVALUATED").upper(),
            "is_upstream_state_preserved": True,
            "conclusion": _text(interpretation.get("conclusion"), "No requirement-level interpretation was supplied."),
            "evidence_boundary": _text(interpretation.get("evidence_boundary"), "No evidence boundary was supplied."),
            "next_step": _text(interpretation.get("next_step")) or _text(req.get("recommendation")) or None,
        }
        req["applicability_basis"] = {
            "rule": req.get("applicability"),
            "state": req.get("applicability_state"),
            "core_requirement": bool(req.get("core_requirement")),
            "configured_intent_terms": list(_strs(req.get("applicability_terms"))),
            "matched_question_terms": list(req.get("matched_question_terms", ())),
            "method": "PROFILE_CORE_RULE_OR_DETERMINISTIC_INTENT_TERM_MATCH",
            "boundary": "A term match is a review linkage, not proof of semantic equivalence or evidence sufficiency.",
        }
        req["evidence_state_detail"] = {
            "state": req.get("evidence_state"),
            "basis": req.get("evidence_state_basis"),
            "qualification": req.get("evidence_state_qualification"),
            "eligibility_state": coverage.get("eligibility_state", "NOT_ESTABLISHED"),
            "observed_classes": list(_strs(coverage.get("observed_classes", req.get("observed_evidence_types", ())))),
            "eligible_class_count": coverage.get("eligible_class_count"),
            "matched_registry_object_ids": list(_strs(req.get("matched_registry_object_ids", ()))),
            "unresolved_registry_object_reference_tokens": list(_strs(req.get("unresolved_registry_object_reference_tokens", ()))),
            "evidence_lineage_state": req.get("evidence_lineage_state", "NO_EXPLICIT_EVIDENCE_LINEAGE_SUPPLIED"),
            "evidence_disposition": req.get("evidence_disposition", {}),
            "missing_observed_classes": list(_strs(coverage.get("missing_observed_classes", ()))),
            "missing_eligible_classes": list(_strs(coverage.get("missing_eligible_classes", ()))) if isinstance(coverage.get("missing_eligible_classes"), (list, tuple, set)) else None,
            "acquisition_outcome": "NOT_EXPOSED_BY_CURRENT_PROJECTION",
            "boundary": "An absent mapped class is not proof that acquisition failed or that a source record does not exist elsewhere.",
        }
        req["question_to_evidence_map"] = {
            "effective_question_ref": effective_ref,
            "effective_question": questions.get("effective_decision_question"),
            "requirement_id": req.get("requirement_id"),
            "requirement_title": req.get("title"),
            "question_linkage": req.get("applicability_basis"),
            "expected_evidence_classes": list(_strs(req.get("expected_evidence_types", ()))),
            "observed_evidence_classes": list(_strs(req.get("observed_evidence_types", ()))),
            "evidence_state": req.get("evidence_state"),
            "assessment_outcome": outcome,
            "evidence_coverage": dict(coverage),
            "evidence_disposition": dict(req.get("evidence_disposition", {})),
            "matched_registry_object_ids": list(_strs(req.get("matched_registry_object_ids", ()))),
            "unresolved_registry_object_reference_tokens": list(_strs(req.get("unresolved_registry_object_reference_tokens", ()))),
            "evidence_lineage_state": req.get("evidence_lineage_state", "NO_EXPLICIT_EVIDENCE_LINEAGE_SUPPLIED"),
            "analytical_refs": list(_strs(req.get("analytical_refs", ()))),
            "verification_refs": list(_strs(req.get("verification_refs", ()))),
            "lineage_limit": "The map is limited to requirement and evidence references supplied by the materialized projection.",
        }

    # Reuse the same contract on raw finding records and on section-specific items.
    for finding in finding_records:
        finding["finding_contract"] = _material_finding_contract(
            finding,
            claim_ref=claim_ref,
            effective_question_ref=effective_ref,
            claim_type=claim_type,
            version_number=version_number,
            snapshot_id=snapshot_id,
            section_key="material_finding",
            requirement_by_id=requirement_by_id,
            generated_at=generated_at,
        )
    section_item_count = 0
    section_contract_violations = 0
    linkage_candidate_count = 0
    for section_key, section in section_map.items():
        if not isinstance(section, dict):
            continue
        items = section.get("items") if isinstance(section.get("items"), list) else []
        status_counts: dict[str, int] = {}
        lineage_count = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            item["finding_contract"] = _material_finding_contract(
                item,
                claim_ref=claim_ref,
                effective_question_ref=effective_ref,
                claim_type=claim_type,
                version_number=version_number,
                snapshot_id=snapshot_id,
                section_key=str(section_key),
                requirement_by_id=requirement_by_id,
                generated_at=generated_at,
            )
            section_item_count += 1
            status = _text(item.get("status"), "NOT_DETERMINED").upper()
            status_counts[status] = status_counts.get(status, 0) + 1
            fc = item.get("finding_contract", {})
            if isinstance(fc, Mapping) and _read(_read(fc, "evidence_basis"), "matched_registry_object_ids", default=()):
                lineage_count += 1
            if isinstance(fc, Mapping) and _text(_read(fc, "requirement_linkage_state")).startswith("TEXT_MATCH_CANDIDATE"):
                linkage_candidate_count += 1
            # Preserve the full narrative; the visible summary is explicitly a
            # presentation summary and never replaces the audit/source text.
            current_summary = _text(item.get("display_summary"))
            raw_narrative = _text(_read(item, "text", "observation", "meaning", "title"))
            if raw_narrative and (not current_summary or current_summary == raw_narrative) and len(raw_narrative) > 260:
                item["display_summary"] = _compact_summary(raw_narrative)
                item["display_summary_is_compacted"] = True
        section["summary"] = {
            "item_count": len(items),
            "status_counts": status_counts,
            "items_with_exact_registry_lineage": lineage_count,
            "items_without_exact_registry_lineage": max(0, len(items) - lineage_count),
            "empty_state": section.get("empty_state_explanation") if not items else None,
            "meaning": "Counts describe materialized CEI items and traceability; they are not an evidence-sufficiency score.",
        }
        if len(items) != int(section.get("item_count", len(items)) or 0):
            section_contract_violations += 1

    follow_up_items = payload.get("follow_up_actions") if isinstance(payload.get("follow_up_actions"), list) else []
    for action in follow_up_items:
        if isinstance(action, dict):
            action["finding_contract"] = _material_finding_contract(
                action,
                claim_ref=claim_ref,
                effective_question_ref=effective_ref,
                claim_type=claim_type,
                version_number=version_number,
                snapshot_id=snapshot_id,
                section_key="follow_up_actions",
                requirement_by_id=requirement_by_id,
                generated_at=generated_at,
            )

    # The profile-specific lens uses the same 12 claim-type profiles as Claim
    # Intelligence. Its prompts are explicitly marked guidance-only, never findings.
    lens = get_claim_type_assessment_lens(claim_type)
    contract = _read(profile, "contract")
    profile_version = _text(_read(contract, "contract_version"), "UNVERSIONED")
    declared_period = _period(declared_scope)
    observed_period = _period(observed_scope)
    source_population = {
        "registry_objects_in_observed_scope": len(set(_strs(_read(observed_scope, "registry_evidence_ids", default=())))),
        "registered_objects": _optional_count((evidence, evidence_posture), "evidence_count", "registered_object_count", "total_registered_evidence"),
        "mapped_objects": _optional_count((evidence, evidence_posture), "mapped_count", "mapped_objects"),
        "eligible_objects": _optional_count((evidence, evidence_posture), "eligible_count", "eligible_objects"),
        "mapped_but_excluded_objects": _optional_count((evidence, evidence_posture), "mapped_excluded_count", "mapped_but_excluded_count"),
        "unmapped_objects": _optional_count((evidence, evidence_posture), "unmapped_count", "unmapped_objects"),
        "population_counts_are_sufficiency": False,
    }
    requirements_contract = []
    for req in requirements:
        coverage = req.get("evidence_coverage") if isinstance(req.get("evidence_coverage"), Mapping) else {}
        spec = next((spec for spec in (_read(contract, "decision_dimensions", default=()) or ()) if _dimension_key(spec) == _text(req.get("dimension_key")).upper()), None)
        requirements_contract.append({
            "requirement_id": req.get("requirement_id"),
            "title": req.get("title"),
            "assertion_or_criterion": req.get("description"),
            "applicability": req.get("applicability_basis"),
            "applicability_state": req.get("applicability_state"),
            "assessment_result": req.get("assessment_result"),
            "expected_evidence_classes": list(_strs(req.get("expected_evidence_types", ()))),
            "accepted_source_classes": list(_strs(_read(spec, "acceptable_sources", "accepted_sources", default=()))),
            "source_acceptance_state": "PROFILE_DECLARED" if _strs(_read(spec, "acceptable_sources", "accepted_sources", default=())) else "NOT_EXPOSED_BY_PROFILE",
            "observed_evidence_classes": list(_strs(req.get("observed_evidence_types", ()))),
            "evidence_state_detail": req.get("evidence_state_detail"),
            "evidence_coverage": dict(coverage),
            "evidence_disposition": dict(req.get("evidence_disposition", {})),
            "matched_registry_object_ids": list(_strs(req.get("matched_registry_object_ids", ()))),
            "unresolved_registry_object_reference_tokens": list(_strs(req.get("unresolved_registry_object_reference_tokens", ()))),
            "evidence_lineage_state": req.get("evidence_lineage_state", "NO_EXPLICIT_EVIDENCE_LINEAGE_SUPPLIED"),
            "corroboration_rules": list(_strs(_read(spec, "corroboration_rules", default=()))),
            "minimum_granularity": _read(spec, "minimum_granularity"),
            "methodology_refs": list(_strs(_read(spec, "methodology_refs", "methodology_versions", default=()))),
            "requirement_contract_boundary": "An unspecified source, corroboration or granularity rule is not inferred by CEI.",
        })
    evaluation_summary = {
        "outcome": decision_summary.get("state", "INSUFFICIENT_ASSESSMENT"),
        "summary": decision_summary.get("summary"),
        "applicable_requirements": decision_summary.get("applicable_requirement_count", 0),
        "evaluated_applicable_requirements": decision_summary.get("evaluated_applicable_requirement_count", 0),
        "state_counts": dict(decision_summary.get("assessment_state_counts", {})) if isinstance(decision_summary.get("assessment_state_counts"), Mapping) else {},
        "requirements_with_evidence_gaps": decision_summary.get("requirements_with_missing_expected_classes", 0),
        "supported_state_reconciliation_required": decision_summary.get("supported_state_coverage_reconciliation_count", 0),
        "open_conflicts": decision_summary.get("open_conflict_count", 0),
        "verification_state": decision_summary.get("verification_state"),
        "verification_band": decision_summary.get("verification_band"),
        "source_population": source_population,
        "historical_snapshot_mutation": False,
    }
    payload["assessment_contract"] = {
        "contract_version": ASSESSMENT_CONTRACT_VERSION,
        "assessment_id": _stable_id("CILASSESS", claim_ref, snapshot_id, _text(payload.get("schema_version"))),
        "assessment_target": {
            "claim_ref": claim_ref,
            "claim_type": claim_type,
            "claim_version": version_number,
            "claim_name": _read(intent, "claim_name"),
            "canonical_question": questions.get("canonical_question"),
            "submitted_question": questions.get("submitted_question"),
            "effective_question": questions.get("effective_decision_question"),
            "question_alignment_state": questions.get("alignment_state"),
            "question_alignment_limitation": questions.get("alignment_limitation"),
            "question_ref": effective_ref,
        },
        "intended_reliance": {
            "purpose": _read(intent, "purpose"),
            "decision_supported": _read(intent, "decision_supported"),
            "business_context": _read(intent, "business_context"),
            "reliance_class": _read(intent, "reliance_class"),
            "intended_consumers": list(_strs(_read(intent, "intended_consumers", default=()))),
            "permitted_use": list(_strs(_read(intent, "permitted_use", default=()))),
            "reliance_limitations": list(_strs(_read(intent, "reliance_limitations", default=()))),
            "state": "AUTHORED_RELIANCE_CONTEXT" if any(_read(intent, key) for key in ("purpose", "decision_supported", "reliance_class")) else "NOT_SUPPLIED",
        },
        "subject_and_scope": {
            "declared_scope": _mapping(declared_scope),
            "declared_period": declared_period,
            "observed_evidence_scope": _mapping(observed_scope),
            "observed_evidence_period": observed_period,
            "source_population": source_population,
            "scope_and_population_are_distinct": True,
        },
        "assessment_criteria": {
            "profile_id": profile_payload.get("profile_id"),
            "profile_version": profile_version,
            "assessment_contract_version": ASSESSMENT_CONTRACT_VERSION,
            "decision_dimensions": list(profile_payload.get("requirement_ids", ())),
            "analytics_families": list(_strs(_read(contract, "analytics_families", default=()))),
            "finding_signals": list(_strs(_read(contract, "finding_signals", default=()))),
            "interpretation_rules": list(_strs(_read(contract, "interpretation_rules", default=()))),
            "explicit_methodology_versions": list(_strs(_read(contract, "methodology_versions", default=()))),
            "profile_specific_lens": lens,
            "criteria_boundary": "Profile descriptions and review lenses are criteria context; they are not evidence that a criterion passed.",
        },
        "evidence_contract": {
            "requirement_count": len(requirements_contract),
            "requirements": requirements_contract,
            "evidence_population_states": dict(payload.get("decision_summary", {}).get("evidence_state_counts", {})),
            "state_vocabulary": sorted(EVIDENCE_STATES),
            "mapping_and_eligibility_are_distinct": True,
            "acquisition_outcome_not_inferred_from_absence": True,
        },
        "evaluation_summary": evaluation_summary,
        "follow_up_action_count": len(follow_up_items),
        "follow_up_action_linkage_summary": {
            "explicit_requirement_linked": sum(1 for item in follow_up_items if isinstance(item, Mapping) and item.get("requirement_ids")),
            "requires_linkage_review": sum(1 for item in follow_up_items if isinstance(item, Mapping) and not item.get("requirement_ids")),
            "actions_requiring_specification": sum(1 for item in follow_up_items if isinstance(item, Mapping) and _read(item.get("action_readiness"), "state") == "ACTION_REQUIRES_SPECIFICATION"),
            "actions_with_explicit_source_finding_links": sum(1 for item in follow_up_items if isinstance(item, Mapping) and item.get("finding_ids")),
            "actions_are_not_lifecycle_authorizations": True,
            "persistent_cross_snapshot_action_lookup": "NOT_PERFORMED_BY_CEI_PROJECTION",
        },
        "continuous_assurance_contract_version": CEI_CONTINUOUS_ASSURANCE_CONTRACT_VERSION,
        "requirement_lineage_summary": {
            "requirement_count": len(requirements_contract),
            "requirements_with_exact_object_lineage": sum(1 for req in requirements_contract if req.get("matched_registry_object_ids")),
            "requirements_with_unresolved_object_references": sum(1 for req in requirements_contract if req.get("unresolved_registry_object_reference_tokens")),
            "requirements_with_class_or_analytic_lineage_only": sum(1 for req in requirements_contract if not req.get("matched_registry_object_ids") and req.get("evidence_lineage_state") == "CLASS_LEVEL_OR_ANALYTICAL_LINEAGE_ONLY"),
            "requirements_without_explicit_evidence_lineage": sum(1 for req in requirements_contract if req.get("evidence_lineage_state") == "NO_EXPLICIT_EVIDENCE_LINEAGE_SUPPLIED"),
            "exact_object_lineage_is_not_sufficiency": True,
        },
        "boundaries": [
            "CEI projects authoritative materialized Registry, analytics, reasoning, TVS and Temporal Trust state; it does not recalculate those systems.",
            "Observed population counts do not establish sufficiency or the truth of the claim assertion.",
            "An absent mapped class is not proof that acquisition failed or that the source record does not exist elsewhere.",
            "A configured trigger is not an observed event.",
            "Historical assessment snapshots are not mutated by this projection.",
        ],
    }
    payload["finding_contract_version"] = MATERIAL_FINDING_CONTRACT_VERSION
    payload["lens_contract_version"] = LENS_CONTRACT_VERSION
    payload["quality_checks"].update({
        "assessment_contract_materialized": bool(payload.get("assessment_contract", {}).get("contract_version")),
        "assessment_contract_has_profile_specific_lens": lens.get("state") == "PROFILE_GUIDANCE_AVAILABLE",
        "all_requirements_have_explicit_assessment_result": all(isinstance(req.get("assessment_result"), Mapping) for req in requirements),
        "all_requirements_have_question_to_evidence_map": all(isinstance(req.get("question_to_evidence_map"), Mapping) for req in requirements),
        "all_finding_records_have_material_finding_contract": all(isinstance(item.get("finding_contract"), Mapping) for item in finding_records),
        "all_section_items_have_material_finding_contract": all(
            isinstance(item.get("finding_contract"), Mapping)
            for section in section_map.values() if isinstance(section, Mapping)
            for item in section.get("items", ()) if isinstance(item, Mapping)
        ),
        "all_follow_up_actions_have_material_finding_contract": all(
            isinstance(item.get("finding_contract"), Mapping)
            for item in follow_up_items if isinstance(item, Mapping)
        ),
        "follow_up_actions_are_not_lifecycle_authorizations": all(
            item.get("historical_snapshot_mutated") is False
            and item.get("action_boundary")
            for item in follow_up_items if isinstance(item, Mapping)
        ),
        "items_with_candidate_text_linkage_requiring_review": linkage_candidate_count,
        "requirements_with_evidence_disposition_contract": sum(1 for req in requirements if isinstance(req.get("evidence_disposition"), Mapping)),
        "all_requirements_have_evidence_disposition_contract": all(isinstance(req.get("evidence_disposition"), Mapping) for req in requirements),
        "revalidation_impacts_preserve_history": all(
            _read(_read(item.get("finding_contract"), "revalidation"), "historical_snapshot_mutated") is False
            for item in section_map.get("revalidation_impact", {}).get("items", ()) if isinstance(item, Mapping)
        ),
        "follow_up_actions_are_not_workflow_authorization": all(
            _read(_read(item.get("finding_contract"), "next_action"), "is_lifecycle_authorization") is False
            for item in follow_up_items if isinstance(item, Mapping)
        ),
        "follow_up_actions_with_specification_gaps": sum(
            1 for item in follow_up_items if isinstance(item, Mapping)
            and _read(item.get("action_readiness"), "state") == "ACTION_REQUIRES_SPECIFICATION"
        ),
        "section_item_count_contract_mismatches": section_contract_violations,
        "history_preserved": True,
    })

def build_claim_evidence_intelligence(
    *,
    claim_type: str,
    claim_id: int | None,
    version_number: int | None,
    intent: Any,
    profile: Any,
    dimensions: Sequence[Any],
    findings: Sequence[Any],
    strengths: Sequence[str],
    limitations: Sequence[str],
    observed_risks: Sequence[str],
    observed_controls: Sequence[str],
    recommendations: Sequence[str],
    revalidation_implications: Sequence[str],
    relationships: Sequence[Mapping[str, Any]],
    evidence: Any,
    evidence_posture: Mapping[str, Any],
    verification_posture: Mapping[str, Any],
    reasoning_posture: Mapping[str, Any],
    temporal_posture: Mapping[str, Any],
    temporal_state: Any = None,
    trust_contribution: Mapping[str, Any],
    declared_scope: Any,
    observed_scope: Any,
    generated_at: str | None,
    snapshot_id: str | None = None,
    source_metric_inventory: Mapping[str, Any] | None = None,
    revalidation_plan: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build the canonical question-to-evidence intelligence model.

    The current CIL assessments remain authoritative inputs. This function adds
    stable requirement/question lineage and explicit state distinctions rather
    than recalculating subsystem metrics or manufacturing evidence.
    """
    claim_type = _text(claim_type, "UNKNOWN").upper()
    claim_ref = f"CLAIM:{claim_id if claim_id is not None else 'UNIDENTIFIED'}:V{version_number if version_number is not None else 'UNIDENTIFIED'}"
    canonical_question = _text(_read(intent, "canonical_question")) or _text(_read(intent, "institutional_question"), "Canonical question unavailable.")
    submitted_question = _text(_read(intent, "submitted_question"))
    effective_question = _text(_read(intent, "effective_decision_question")) or submitted_question or canonical_question
    alignment_state = _text(_read(intent, "question_alignment_state"), "QUESTION_ALIGNMENT_NOT_ASSESSED")
    canonical_ref = f"{claim_ref}:QUESTION:CANONICAL"
    submitted_ref = f"{claim_ref}:QUESTION:SUBMITTED" if submitted_question else None
    effective_ref = f"{claim_ref}:QUESTION:EFFECTIVE"
    question_refs = [canonical_ref] + ([submitted_ref] if submitted_ref else []) + [effective_ref]
    questions = {
        "canonical_question": canonical_question,
        "submitted_question": submitted_question or None,
        "effective_decision_question": effective_question,
        "canonical_question_ref": canonical_ref,
        "submitted_question_ref": submitted_ref,
        "effective_decision_question_ref": effective_ref,
        "alignment_state": alignment_state,
        "effective_question_state": (
            "EXPLICITLY_GOVERNED"
            if alignment_state == "EXPLICIT_EFFECTIVE_DECISION_QUESTION" else
            "ALIGNED_WITH_CANONICAL"
            if alignment_state == "SUBMITTED_QUESTION_ALIGNS_WITH_CANONICAL" else
            "PROVISIONAL_PENDING_PROFILE_ALIGNMENT"
            if submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT" else
            "CANONICAL_FALLBACK"
            if not submitted_question else
            "AUTHORING_CONTRACT_UNAVAILABLE"
        ),
        "authoring_contract_status": _text(_read(intent, "authoring_contract_status"), "NOT_SUPPLIED"),
        "alignment_method": "GOVERNED_EFFECTIVE_QUESTION_OR_EXPLICIT_PROVISIONAL_SUBMITTED_QUESTION",
        "evaluation_boundary": (
            "The profile assessments describe only the declared profile requirements. Because submitted-question alignment is pending, they must not be represented as a complete evaluation of every clause in the submitted question."
            if submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT" else
            "The profile assessments describe the current governed requirements and do not expand beyond the evidence and scope actually evaluated."
        ),
        "alignment_limitation": (
            "The authoring contract could not be read; the canonical TTL question remains available, but the submitted question and its alignment cannot be assessed."
            if alignment_state == "AUTHORING_CONTRACT_READ_FAILED" else
            "No authoring contract was found for this claim version; the canonical TTL question remains available, but a submitted question could not be established."
            if alignment_state == "AUTHORING_CONTRACT_NOT_FOUND" else
            "The configured persistence adapter does not support authoring-contract reads; the canonical TTL question remains available, but the submitted question could not be established."
            if alignment_state == "AUTHORING_CONTRACT_UNSUPPORTED" else
            "Term matching provides traceable rule linkage but does not prove semantic equivalence between the submitted and canonical questions."
            if submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT" else None
        ),
    }

    question_search = {
        "canonical_question": canonical_question,
        "submitted_question": submitted_question,
        "effective_decision_question": effective_question,
        "purpose": _text(_read(intent, "purpose")),
        "decision_supported": _text(_read(intent, "decision_supported")),
        "business_context": _text(_read(intent, "business_context")),
    }
    specs = tuple(_read(_read(profile, "contract"), "decision_dimensions", default=()) or ())
    assessment_by_key = {
        _text(_read(item, "dimension", "id")).upper(): item
        for item in dimensions
    }
    registry_ids = set(_strs(_read(observed_scope, "registry_evidence_ids", default=())))
    metric_inventory = _mapping(source_metric_inventory)
    metric_inventory_items = [
        _mapping(item) for item in _seq(_read(metric_inventory, "items", default=()))
        if isinstance(item, Mapping)
    ]
    snapshot_id = _text(snapshot_id) or None
    snapshot_context = "CANONICAL_COMPOSITE_SNAPSHOT" if snapshot_id else "SNAPSHOT_ID_NOT_SUPPLIED"
    counts = evidence_posture.get("evidence_type_counts")
    counts = counts if isinstance(counts, Mapping) else {}
    verification_state = _text(verification_posture.get("state"), "NOT_AVAILABLE").upper()
    verification_band = _text(verification_posture.get("band"), "NOT_AVAILABLE").upper()
    limiting_bands = {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED", "NOT_AVAILABLE"}
    open_conflicts = int(reasoning_posture.get("open_conflicts", 0) or 0)

    requirement_assessments: list[dict[str, Any]] = []
    requirement_by_dimension: dict[str, dict[str, Any]] = {}
    for spec in specs:
        key = _dimension_key(spec)
        requirement_id = f"CIL.{claim_type}.{key}"
        assessment = assessment_by_key.get(key)
        assessment_mapping = _mapping(assessment) if assessment is not None else {}
        terms = _matched_terms(spec, question_search)
        core = bool(_read(spec, "core", default=False))
        evaluated = assessment is not None
        if core:
            applicability = "CORE_REQUIREMENT"
            applicability_state = "APPLICABLE"
        elif terms:
            applicability = "QUESTION_TERM_MATCH"
            applicability_state = "APPLICABLE"
        elif not _strs(_read(spec, "intent_terms", default=())):
            applicability = "PROFILE_DEFAULT"
            applicability_state = "APPLICABLE"
        else:
            applicability = "NO_PROFILE_TERM_MATCH"
            applicability_state = "NOT_EVALUATED_REVIEW_REQUIRED"

        dimension_state = _text(_read(assessment, "state"), "NOT_EVALUATED").upper()
        observed_types = _strs(_read(assessment, "evidence_refs", default=()))
        expected_types = _strs(_read(spec, "evidence_types", default=()))
        analytic_refs = _strs(_read(assessment, "analytic_refs", default=()))
        if not expected_types:
            expected_types = _strs(_read(spec, "evidence_types", default=()))
        if not evaluated:
            evidence_state, state_basis = "NOT_EVALUATED", "DIMENSION_NOT_ASSESSED_BY_CURRENT_RULE_APPLICABILITY"
        else:
            evidence_state, state_basis = _dimension_evidence_state(
                spec=spec, assessment=assessment, evidence=evidence, evidence_posture=evidence_posture,
                requirement_id=requirement_id,
            )

        exact_object_tokens = list(_strs(_read(
            assessment,
            "matched_registry_object_ids", "registry_object_ids", "registry_evidence_ids",
            default=(),
        )))
        exact_object_refs = [value for value in exact_object_tokens if value in registry_ids]
        unresolved_exact_object_tokens = [value for value in exact_object_tokens if value not in registry_ids]
        requirement = {
            "requirement_id": requirement_id,
            "claim_type": claim_type,
            "dimension_key": key,
            "matched_registry_object_ids": exact_object_refs,
            "unresolved_registry_object_reference_tokens": unresolved_exact_object_tokens,
            "evidence_lineage_state": (
                "EXACT_OBJECT_LINEAGE_MATCHED" if exact_object_refs else
                "EXPLICIT_OBJECT_REFERENCE_UNRESOLVED" if unresolved_exact_object_tokens else
                "CLASS_LEVEL_OR_ANALYTICAL_LINEAGE_ONLY" if observed_types or analytic_refs or _strs(_read(assessment, "verification_refs", default=())) else
                "NO_EXPLICIT_EVIDENCE_LINEAGE_SUPPLIED"
            ),
            "title": _text(_read(spec, "title"), key.replace("_", " ").title()),
            "description": _text(_read(spec, "description")),
            "requirement_version": CONTRACT_VERSION,
            "core_requirement": core,
            "applicability": applicability,
            "applicability_state": applicability_state,
            "applicability_terms": list(_strs(_read(spec, "intent_terms", default=()))),
            "matched_question_terms": terms,
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "assessment_state": dimension_state,
            "evidence_state": evidence_state,
            "evidence_state_basis": state_basis,
            "evidence_state_qualification": (
                "No matching expected class is represented in the current claim-mapped population. The projection does not establish whether acquisition was attempted or whether matching source records exist elsewhere."
                if evidence_state == "EXPECTED_NOT_REPRESENTED" else
                "The upstream state says expected evidence was not acquired; verify its acquisition basis before treating that as a confirmed process failure."
                if evidence_state == "EXPECTED_BUT_NOT_ACQUIRED" else None
            ),
            "expected_evidence_types": list(expected_types),
            "observed_evidence_types": list(observed_types),
            "expected_evidence_counts": {str(name): int(counts.get(str(name).upper(), 0) or 0) for name in expected_types},
            "analytical_refs": list(analytic_refs),
            "verification_refs": list(_strs(_read(assessment, "verification_refs", default=()))),
            "decision_impact": _text(_read(assessment, "decision_impact"), "NOT_ASSESSED"),
            "reliance_impact": _text(_read(assessment, "reliance_impact"), "NOT_ASSESSED"),
            "materiality": _text(_read(spec, "materiality_weight"), "MODERATE").upper(),
            "limitations": list(_strs(_read(assessment, "limitations", default=()))),
            "recommendation": _read(assessment, "recommendation"),
            "generated_at": _read(assessment, "generated_at") or generated_at,
        }
        represented_expected = [
            kind for kind in expected_types
            if any(kind.casefold() == value.casefold() for value in observed_types)
        ]
        missing_expected = [kind for kind in expected_types if not any(kind.casefold() == value.casefold() for value in represented_expected)]
        canonical_coverage = assessment_mapping.get("evidence_coverage")
        canonical_coverage = dict(canonical_coverage) if isinstance(canonical_coverage, Mapping) else {}
        coverage_expected_count = canonical_coverage.get("expected_class_count", len(expected_types))
        coverage_observed_count = canonical_coverage.get(
            "observed_expected_class_count", canonical_coverage.get("represented_class_count", len(represented_expected))
        )
        coverage_eligible_count = canonical_coverage.get(
            "eligible_expected_class_count", canonical_coverage.get("eligible_class_count")
        )
        coverage_eligibility_state = _text(
            canonical_coverage.get("eligibility_state", _read(assessment, "evidence_eligibility_state")),
            "NOT_ESTABLISHED",
        ).upper()
        coverage_missing_observed = _strs(
            canonical_coverage.get("missing_observed_classes", canonical_coverage.get("missing_expected_classes", missing_expected))
        )
        coverage_missing_eligible = canonical_coverage.get("missing_eligible_classes")
        coverage_class_details = canonical_coverage.get("class_details")
        if not isinstance(coverage_class_details, (list, tuple)):
            # Backward-compatible display contract: unknown eligibility remains unknown,
            # never translated to an eligible count of zero.
            eligible_names = _strs(canonical_coverage.get("eligible_classes", ()))
            class_detail_rows = []
            for class_name in expected_types:
                is_observed = any(class_name.casefold() == value.casefold() for value in observed_types)
                is_eligible = any(class_name.casefold() == value.casefold() for value in eligible_names)
                known = coverage_eligibility_state == "ESTABLISHED" and coverage_eligible_count is not None
                class_detail_rows.append({
                    "class_name": class_name,
                    "evidence_class": class_name,
                    "observed": is_observed,
                    "eligible": is_eligible if known else None,
                    "excluded": (is_observed and not is_eligible) if known else None,
                    "state": "NOT_REPRESENTED" if not is_observed else "ELIGIBLE" if is_eligible and known else "OBSERVED_NOT_ELIGIBLE" if known else "ELIGIBILITY_UNKNOWN",
                })
            coverage_class_details = class_detail_rows
        requirement["evidence_coverage"] = {
            **canonical_coverage,
            "expected_class_count": int(coverage_expected_count or 0),
            "represented_class_count": int(coverage_observed_count or 0),
            "observed_expected_class_count": int(coverage_observed_count or 0),
            "eligible_class_count": int(coverage_eligible_count) if coverage_eligible_count is not None else None,
            "eligible_expected_class_count": int(coverage_eligible_count) if coverage_eligible_count is not None else None,
            "eligibility_state": coverage_eligibility_state,
            "missing_expected_classes": list(coverage_missing_observed),
            "missing_observed_classes": list(coverage_missing_observed),
            "missing_eligible_classes": list(coverage_missing_eligible) if isinstance(coverage_missing_eligible, (list, tuple, set)) else None,
            "expected_classes": list(canonical_coverage.get("expected_classes") or expected_types),
            "observed_classes": list(canonical_coverage.get("observed_classes") or observed_types),
            "class_details": list(coverage_class_details),
            "coverage_ratio": canonical_coverage.get("observed_coverage_ratio", canonical_coverage.get("coverage_ratio", (len(represented_expected) / len(expected_types)) if expected_types else None)),
            "observed_coverage_ratio": canonical_coverage.get("observed_coverage_ratio", (len(represented_expected) / len(expected_types)) if expected_types else None),
            "eligible_coverage_ratio": canonical_coverage.get("eligible_coverage_ratio"),
            "expected_class_population_counts": {
                str(name): int(counts.get(str(name).upper(), 0) or 0) for name in expected_types
            },
            "observed_scope_registry_object_count": len(registry_ids),
            "interpretation_boundary": "CLASS_REPRESENTATION_IS_NOT_EVIDENCE_SUFFICIENCY",
        }
        coverage_details = requirement["evidence_coverage"].get("class_details", ())
        coverage_details = [row for row in coverage_details if isinstance(row, Mapping)] if isinstance(coverage_details, (list, tuple)) else []
        expected_names = list(_strs(requirement["evidence_coverage"].get("expected_classes", expected_types)))
        observed_names = list(_strs(requirement["evidence_coverage"].get("observed_classes", observed_types)))
        def _class_names(predicate: Any) -> list[str]:
            return list(dict.fromkeys(
                _text(_read(row, "class_name", "evidence_class", "name"))
                for row in coverage_details
                if _text(_read(row, "class_name", "evidence_class", "name")) and predicate(row)
            ))
        eligible_names = _class_names(lambda row: _read(row, "eligible") is True or _text(_read(row, "state")).upper() == "ELIGIBLE")
        not_represented_names = _class_names(lambda row: _read(row, "observed") is False or _text(_read(row, "state")).upper() == "NOT_REPRESENTED")
        observed_not_eligible_names = _class_names(lambda row: _read(row, "eligible") is False or bool(_read(row, "excluded")) or "NOT_ELIGIBLE" in _text(_read(row, "state")).upper() or "EXCLUDED" in _text(_read(row, "state")).upper())
        eligibility_unknown_names = _class_names(lambda row: _read(row, "observed") is True and _read(row, "eligible") is None and not ("CONFLICT" in _text(_read(row, "state")).upper() or "STALE" in _text(_read(row, "state")).upper() or "INSUFFICIENT" in _text(_read(row, "state")).upper()))
        conflicted_names = list(dict.fromkeys(
            list(_strs(requirement["evidence_coverage"].get("conflicted_classes", ())))
            + _class_names(lambda row: "CONFLICT" in _text(_read(row, "state")).upper())
        ))
        stale_names = list(dict.fromkeys(
            list(_strs(requirement["evidence_coverage"].get("stale_classes", ())))
            + _class_names(lambda row: "STALE" in _text(_read(row, "state")).upper() or "SUPERSEDED" in _text(_read(row, "state")).upper())
        ))
        insufficient_names = list(dict.fromkeys(
            list(_strs(requirement["evidence_coverage"].get("insufficient_classes", ())))
            + _class_names(lambda row: "INSUFFICIENT" in _text(_read(row, "state")).upper())
        ))
        requirement["evidence_disposition"] = {
            "contract_version": EVIDENCE_DISPOSITION_CONTRACT_VERSION,
            "requirement_id": requirement_id,
            "expected_classes": expected_names,
            "observed_classes": observed_names,
            "eligible_classes": eligible_names,
            "not_represented_classes": not_represented_names,
            "observed_not_eligible_classes": observed_not_eligible_names,
            "eligibility_unknown_classes": eligibility_unknown_names,
            "conflicted_classes": conflicted_names,
            "stale_classes": stale_names,
            "insufficient_classes": insufficient_names,
            "mapping_state": _text(requirement["evidence_coverage"].get("mapping_state"), "NOT_EXPOSED_BY_CURRENT_PROJECTION"),
            "eligibility_state": coverage_eligibility_state,
            "acquisition_state": _text(requirement["evidence_coverage"].get("acquisition_outcome"), "NOT_EXPOSED_BY_CURRENT_PROJECTION"),
            "source_basis": "UPSTREAM_EVIDENCE_COVERAGE_CLASS_DETAILS" if coverage_details else "CLASS_DISPOSITION_DETAILS_NOT_EXPOSED_BY_CURRENT_PROJECTION",
            "population_counts_are_sufficiency": False,
        }
        requirement["interpretation"] = _requirement_interpretation(
            title=requirement["title"],
            assessment_state=dimension_state,
            evidence_state=evidence_state,
            expected_types=expected_types,
            observed_types=observed_types,
            verification_band=verification_band,
            alignment_pending=bool(submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT"),
            recommendation=requirement.get("recommendation"),
            limitations=requirement.get("limitations", ()),
            evidence_coverage=requirement.get("evidence_coverage"),
        )

        # Missing structured limitation reasons are surfaced honestly rather than
        # replaced with a fabricated root cause. Verification posture is cited only
        # when the authoritative TVS state explicitly limits reliance.
        if dimension_state in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED", "NOT_SUPPORTED"} and not requirement["limitations"]:
            if verification_band in limiting_bands:
                requirement["limitations"] = [
                    f"The upstream dimension is {dimension_state} and TVS reports {verification_band}; the current source projection does not expose a more specific structured reason for this requirement. Object-level relationship, corroboration and requirement details must be reviewed before stronger reliance."
                ]
            else:
                requirement["limitations"] = [
                    f"The upstream dimension is {dimension_state}, but no structured limitation reason was supplied for this requirement. The reason remains unresolved; do not infer an underlying breach or false assertion."
                ]
        requirement["interpretation"] = _requirement_interpretation(
            title=requirement["title"],
            assessment_state=dimension_state,
            evidence_state=evidence_state,
            expected_types=expected_types,
            observed_types=observed_types,
            verification_band=verification_band,
            alignment_pending=bool(submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT"),
            recommendation=requirement.get("recommendation"),
            limitations=requirement.get("limitations", ()),
            evidence_coverage=requirement.get("evidence_coverage"),
        )
        requirement_assessments.append(requirement)
        requirement_by_dimension[key] = requirement

    def _question_evaluation_for_requirement(requirement: Mapping[str, Any]) -> str:
        title = _text(requirement.get("title"), "Claim requirement")
        assessment_state = _text(requirement.get("assessment_state"), "NOT_EVALUATED").upper()
        evidence_state = _text(requirement.get("evidence_state"), "NOT_DETERMINED").upper()
        expected = list(_strs(requirement.get("expected_evidence_types")))
        observed = list(_strs(requirement.get("observed_evidence_types")))
        coverage_detail = requirement.get("evidence_coverage") if isinstance(requirement.get("evidence_coverage"), Mapping) else {}
        missing_classes = list(_strs(coverage_detail.get("missing_observed_classes", coverage_detail.get("missing_expected_classes", ()))))
        expected_count = int(coverage_detail.get("expected_class_count", len(expected)) or 0)
        observed_count = int(coverage_detail.get("observed_expected_class_count", coverage_detail.get("represented_class_count", max(0, expected_count - len(missing_classes)))) or 0)
        eligible_count_raw = coverage_detail.get("eligible_expected_class_count", coverage_detail.get("eligible_class_count"))
        eligibility_state = _text(coverage_detail.get("eligibility_state"), "NOT_ESTABLISHED").upper()
        if expected_count:
            coverage = f"Observed representation: {observed_count} of {expected_count} expected evidence classes."
            if eligible_count_raw is None or eligibility_state in {"NOT_ESTABLISHED", "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_EVALUATED"}:
                coverage += " Class-level eligibility is not established."
            else:
                coverage += f" Eligible representation: {int(eligible_count_raw or 0)} of {expected_count} expected classes."
        else:
            coverage = "The profile did not declare expected evidence classes for this dimension."
        parts = [f"Question dimension: {title}. Current profile assessment: {assessment_state}; evidence state: {evidence_state}.", coverage]
        parts.append(f"Observed mapped evidence classes: {', '.join(observed) if observed else 'none represented'}. Expected classes: {', '.join(expected) if expected else 'not declared'}.")
        if missing_classes:
            parts.append(
                f"Not represented in the claim-mapped population: {', '.join(missing_classes)}. This does not establish that acquisition failed or that no such source record exists outside the mapped population."
            )
        missing_eligible = coverage_detail.get("missing_eligible_classes")
        if isinstance(missing_eligible, (list, tuple, set)) and missing_eligible:
            parts.append("Expected classes without eligible supporting records: " + ", ".join(_strs(missing_eligible)) + ".")
        if observed and expected:
            parts.append("Class presence alone does not prove the underlying attribute, relationship, authority or control.")
        if verification_band in limiting_bands:
            parts.append(f"The authoritative TVS verification band is {verification_band}; this projection does not recalculate that score or remove its limitations.")
        if submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT":
            parts.append("Submitted-question alignment remains pending; this is a profile-dimension assessment, not a definitive answer to every clause in the submitted question.")
        if assessment_state in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED"}:
            parts.append("Reliance on this dimension remains bounded until the upstream limitation and any necessary object-level or relationship evidence are resolved.")
        elif assessment_state == "CONFLICTED":
            parts.append("The reported conflict requires reconciliation; the current projection does not decide which conflicting representation is correct.")
        elif assessment_state in {"NOT_SUPPORTED", "NOT_EVALUATED"}:
            parts.append("The current assessment does not establish the required conclusion; do not interpret this state as proof that the assertion is false.")
        return " ".join(parts)

    finding_records: list[dict[str, Any]] = []
    for source_finding in findings:
        raw = _mapping(source_finding)
        lineage = raw.get("lineage") if isinstance(raw.get("lineage"), Mapping) else {}
        rule_id = _text(_read(lineage, "rule_id"), _text(raw.get("finding_type"), "CIL.FINDING"))
        dimension_name = _text(raw.get("decision_dimension")).upper()
        linked_requirement = requirement_by_dimension.get(dimension_name)
        # A controlled label fallback matches a declared dimension title only;
        # it does not semantically invent a relationship.
        if linked_requirement is None and dimension_name:
            for item in requirement_assessments:
                if _text(item.get("title")).upper() == dimension_name:
                    linked_requirement = item
                    break
        linked_dimension_obj = assessment_by_key.get(_text(linked_requirement.get("dimension_key")).upper()) if linked_requirement else None
        evidence_basis = _finding_evidence_basis(raw, registry_ids, linked_dimension_obj)
        finding_id = _stable_id(
            "CILF", claim_type, claim_id, version_number, rule_id,
            raw.get("finding_type"), raw.get("title"), dimension_name,
        )
        requirement_ids = [linked_requirement["requirement_id"]] if linked_requirement else []
        associated_limitations = list(linked_requirement.get("limitations", ())) if linked_requirement else []
        state = _evidence_state_for_finding(raw, linked_requirement, evidence_basis)
        note = None
        if not requirement_ids:
            note = "This finding is not mapped to a single declared decision dimension; it remains linked to the effective claim question but needs explicit requirement linkage before a definitive requirement-level conclusion."
        elif evidence_basis.get("reference_granularity") in {
            "EXPLICIT_REGISTRY_OBJECT_REFERENCES_UNRESOLVED",
            "MIXED_RESOLVED_AND_UNRESOLVED_REGISTRY_OBJECT_REFERENCES",
        }:
            note = evidence_basis.get("qualification")
        elif evidence_basis.get("reference_granularity") == "SEMANTIC_EVIDENCE_CLASSES_ONLY":
            note = "The finding is linked to semantic evidence classes. Those class references are not Registry object IDs; object-level record lineage was not exposed by this projection."
        elif evidence_basis.get("reference_granularity") not in {"REGISTRY_OBJECT_IDS_MATCHED", "MIXED_SEMANTIC_AND_OBJECT_REFERENCES"}:
            note = "Question and requirement linkage is present, but the current projection does not expose exact object-level Registry references for this finding."
        evaluation = {
            "effective_decision_question": effective_question,
            "effective_question_ref": effective_ref,
            "requirement_ids": requirement_ids,
            "dimension_key": linked_requirement.get("dimension_key") if linked_requirement else None,
            "dimension_state": linked_requirement.get("assessment_state") if linked_requirement else "NOT_LINKED",
            "decision_impact": _text(raw.get("decision_impact"), "NOT_ASSESSED"),
            "reliance_impact": _text(raw.get("reliance_impact"), "NOT_ASSESSED"),
            "question_alignment_state": alignment_state,
        }
        structured = {
            **raw,
            "finding_id": finding_id,
            "finding_schema_version": CONTRACT_VERSION,
            "claim_ref": claim_ref,
            "claim_type": claim_type,
            "question_refs": list(question_refs),
            "canonical_question_ref": canonical_ref,
            "submitted_question_ref": submitted_ref,
            "effective_question_ref": effective_ref,
            "question_alignment_state": alignment_state,
            "requirement_ids": requirement_ids,
            "requirement_linkage_state": "LINKED_TO_REQUIREMENT" if requirement_ids else "REQUIREMENT_LINKAGE_REQUIRED",
            "finding_scope": "SINGLE_PROFILE_REQUIREMENT" if requirement_ids else "CLAIM_QUESTION_REVIEW_CANDIDATE",
            "display_title": (
                f"Requirement assessment: {_text(linked_requirement.get('title'), _text(raw.get('title'), 'Claim finding'))}"
                if linked_requirement else _text(raw.get("title"), "Claim finding")
            ),
            "claim_question_evaluation": _question_evaluation_for_requirement(linked_requirement) if linked_requirement else None,
            "raw_rule_observation": _text(raw.get("observation"), _text(raw.get("title"), "Finding observation not supplied.")),
            "display_summary": (
                _text(_read(linked_requirement.get("interpretation") if linked_requirement else None, "conclusion"))
                if linked_requirement else
                _text(raw.get("observation"), _text(raw.get("title"), "Finding observation not supplied."))
            ),
            "decision_implication": _text(raw.get("verification_impact")) or _text(raw.get("trust_impact")) or None,
            "recommended_next_step": _read(raw, "recommendation"),
            "evidence_state": state,
            "evidence_basis_detail": evidence_basis,
            "five_part_reasoning": {
                "observation": _text(raw.get("observation"), _text(raw.get("title"), "Observation not supplied.")),
                "evidence_basis": evidence_basis,
                "evaluation_against_claim": evaluation,
                "limitation_and_uncertainty": {
                    "limitations": associated_limitations,
                    "interpretation": _read(raw, "interpretation"),
                    "traceability_note": note,
                    "evidence_state": state,
                },
                "consequence_and_next_step": {
                    "verification_impact": raw.get("verification_impact"),
                    "trust_impact": raw.get("trust_impact"),
                    "revalidation_impact": raw.get("revalidation_impact"),
                    "recommendation": raw.get("recommendation"),
                },
            },
        }
        finding_records.append(structured)

    finding_by_id = {item["finding_id"]: item for item in finding_records}
    dimension_items: list[dict[str, Any]] = []
    for requirement in requirement_assessments:
        key = _text(requirement.get("dimension_key")).upper()
        assessment = assessment_by_key.get(key)
        if assessment is None:
            continue
        state = _text(requirement.get("assessment_state"), "NOT_EVALUATED").upper()
        evidence_state = _text(requirement.get("evidence_state"), "NOT_EVALUATED").upper()
        text = _text(_read(assessment, "observation"), f"No observation was materialized for {requirement.get('title')}.")
        dimension_items.append({
            "item_id": _stable_id("CILQ", claim_ref, key, state, text),
            "title": requirement.get("title"),
            "text": text,
            "claim_question_evaluation": _question_evaluation_for_requirement(requirement),
            "status": state,
            "evidence_state": evidence_state,
            "section_source": "DECISION_DIMENSION_ASSESSMENT",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": [requirement["requirement_id"]],
            "observed_evidence_types": list(requirement.get("observed_evidence_types", ())),
            "expected_evidence_types": list(requirement.get("expected_evidence_types", ())),
            "analytical_refs": list(requirement.get("analytical_refs", ())),
            "limitations": list(requirement.get("limitations", ())),
            "decision_impact": requirement.get("decision_impact"),
            "reliance_impact": requirement.get("reliance_impact"),
            "recommendation": requirement.get("recommendation"),
            "question_term_matches": list(requirement.get("matched_question_terms", ())),
            "traceability_state": "QUESTION_AND_REQUIREMENT_LINKED",
        })

    def _narrative_items(
        section: str, texts: Sequence[Any], *, materiality: str = "MODERATE",
        default_state: str = "MATERIALIZED_CANDIDATE", filter_evidence: bool = False,
    ) -> list[dict[str, Any]]:
        """Project narrative or structured section records without inventing lineage.

        Exact requirement/finding/object identifiers supplied by the owning projection
        are preserved. Text similarity is retained only as a candidate association and
        never promoted to a canonical relationship.
        """
        result: list[dict[str, Any]] = []
        known_requirements = {
            _text(req.get("requirement_id")): req
            for req in requirement_assessments if _text(req.get("requirement_id"))
        }
        known_findings = {
            _text(item.get("finding_id")): item
            for item in finding_records if _text(item.get("finding_id"))
        }
        for index, raw_value in enumerate(texts):
            raw_text = _read(
                raw_value, "text", "observation", "summary", "description", "message", "detail", "finding"
            )
            if raw_text is None:
                raw_text = _read(raw_value, "title", "name", "label") if isinstance(raw_value, Mapping) else raw_value
            text = _text(raw_text)
            if not text:
                continue

            title_value = _read(raw_value, "title", "name", "label") if not isinstance(raw_value, str) else None
            title = _text(title_value) or section.replace("_", " ").title()
            explicit_req_tokens = list(dict.fromkeys(
                list(_strs(_read(raw_value, "requirement_ids", default=())))
                + list(_strs(_read(raw_value, "affected_requirement_ids", default=())))
                + list(_strs(_read(raw_value, "requirement_id", default=())))
            ))
            explicit_req_ids = [value for value in explicit_req_tokens if value in known_requirements]
            explicit_req_unknown = [value for value in explicit_req_tokens if value not in known_requirements]
            linked_requirements = [known_requirements[value] for value in explicit_req_ids]

            # Candidate matches are useful for review but must not manufacture a binding.
            text_norm = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
            candidate_req_ids: list[str] = []
            if not explicit_req_ids:
                for req in requirement_assessments:
                    key = _text(req.get("dimension_key")).lower().replace("_", " ").strip()
                    req_title = _text(req.get("title")).lower().strip()
                    if (key and key in text_norm) or (req_title and req_title in text_norm):
                        candidate_id = _text(req.get("requirement_id"))
                        if candidate_id and candidate_id not in candidate_req_ids:
                            candidate_req_ids.append(candidate_id)

            explicit_finding_ids = list(dict.fromkeys(_strs(_read(raw_value, "finding_ids", default=()))))
            if _read(raw_value, "finding_id") is not None:
                explicit_finding_ids = list(dict.fromkeys(explicit_finding_ids + _strs(_read(raw_value, "finding_id"))))
            matched_findings = [known_findings[value] for value in explicit_finding_ids if value in known_findings]
            provided_object_ids = list(dict.fromkeys(
                _strs(_read(raw_value, "matched_registry_object_ids", "registry_object_ids", default=()))
                + _strs(_read(raw_value, "matched_registry_object_id", "registry_object_id", default=()))
            ))
            if not provided_object_ids:
                # If an explicitly linked finding provides exact object lineage, carry
                # that lineage forward; never use title/paragraph similarity for this.
                provided_object_ids = list(dict.fromkeys(
                    obj_id for found in matched_findings
                    for obj_id in _strs(_read(_read(found, "evidence_basis_detail"), "matched_registry_object_ids", default=()))
                ))
            direct_ids = [object_id for object_id in provided_object_ids if object_id in registry_ids]
            unresolved_object_reference_tokens = [object_id for object_id in provided_object_ids if object_id not in registry_ids]
            observed_classes = list(dict.fromkeys(
                list(_strs(_read(raw_value, "observed_evidence_types", "evidence_classes", default=())))
                + [evidence_type for req in linked_requirements for evidence_type in _strs(req.get("observed_evidence_types", ()))]
            ))
            if filter_evidence and not direct_ids and not observed_classes and not linked_requirements:
                continue

            if explicit_req_ids:
                linkage_state = "EXPLICIT_REQUIREMENT_BINDING"
            elif explicit_req_unknown:
                linkage_state = "EXPLICIT_REQUIREMENT_REFERENCE_UNRESOLVED"
            elif candidate_req_ids:
                linkage_state = "TEXT_MATCH_CANDIDATE_REQUIRES_REVIEW"
            else:
                linkage_state = "REQUIREMENT_LINKAGE_NOT_ESTABLISHED"

            explicit_questions = _strs(_read(raw_value, "question_refs", "question_ids", default=()))
            item = {
                "item_id": _text(_read(raw_value, "item_id", "finding_id", "risk_id", "control_id")) or _stable_id("CILS", claim_ref, section, index, text),
                "title": title,
                "text": text,
                "display_summary": _text(_read(raw_value, "display_summary", "short_summary")) or _compact_summary(text),
                "status": _text(_read(raw_value, "status", "state"), default_state).upper(),
                "materiality": _text(_read(raw_value, "materiality"), materiality).upper(),
                "section_source": _text(_read(raw_value, "section_source", "source_kind"), "EXISTING_CIL_RULE_OUTPUT"),
                "question_refs": explicit_questions or list(question_refs),
                "effective_question_ref": _text(_read(raw_value, "effective_question_ref"), effective_ref),
                "requirement_ids": explicit_req_ids,
                "candidate_requirement_ids": candidate_req_ids,
                "unresolved_requirement_reference_tokens": explicit_req_unknown,
                "requirement_linkage_state": linkage_state,
                "finding_ids": [value for value in explicit_finding_ids if value in known_findings],
                "unresolved_finding_reference_tokens": [value for value in explicit_finding_ids if value not in known_findings],
                "matched_registry_object_ids": direct_ids,
                "provided_object_reference_tokens": provided_object_ids,
                "unresolved_object_reference_tokens": unresolved_object_reference_tokens,
                "observed_evidence_types": observed_classes,
                "traceability_state": (
                    "OBJECT_LINEAGE_MATCHED" if direct_ids else
                    "EXPLICIT_REQUIREMENT_LINKED_CLASS_LEVEL_ONLY" if explicit_req_ids and observed_classes else
                    "TEXT_MATCH_CANDIDATE_REQUIRES_REVIEW" if candidate_req_ids else
                    "QUESTION_LINKED_BUT_REQUIREMENT_OR_OBJECT_LINEAGE_UNRESOLVED"
                ),
                "limitation": _text(_read(raw_value, "limitation", "qualification", "uncertainty")) or (
                    None if direct_ids else
                    "The supplied object reference did not resolve to an object in the current claim-scoped Registry population."
                    if unresolved_object_reference_tokens else
                    "No exact object-level Registry reference was supplied by the current projection."
                ),
                "section_evidence_assurance": (
                    "OBJECT_LEVEL_LINEAGE_MATCHED" if direct_ids else
                    "REQUIREMENT_LINKED_CLASS_LEVEL_ONLY" if explicit_req_ids and observed_classes else
                    "CANDIDATE_TEXT_ASSOCIATION_REQUIRES_REVIEW" if candidate_req_ids else
                    "OBJECT_LEVEL_LINEAGE_UNRESOLVED"
                ),
                "recommended_next_step": _text(_read(raw_value, "recommended_next_step", "recommendation", "next_action")) or (_text(linked_requirements[0].get("recommendation")) if linked_requirements and linked_requirements[0].get("recommendation") else None),
                "potential_consequence": _text(_read(raw_value, "potential_consequence", "consequence")) or None,
                "uncertainty": _text(_read(raw_value, "uncertainty", "qualification", "limitation")) or None,
                "what_it_supports": _text(_read(raw_value, "what_it_supports", "supported_proposition")) or None,
                "source_authority": _text(_read(raw_value, "source_authority", "source_system", "provider")) or None,
                "assessment_state": _text(_read(raw_value, "assessment_state", "evaluation_state")) or None,
                "impact_scope": _text(_read(raw_value, "impact_scope", "reassessment_scope")) or None,
                "trigger_conditions": list(_strs(_read(raw_value, "trigger_conditions", "revalidation_conditions", default=()))),
                "observed_temporal_event_refs": list(_strs(_read(raw_value, "observed_temporal_event_refs", "temporal_event_refs", default=()))),
                "source_ref": _text(_read(raw_value, "source_ref", "source_id", "registry_object_id")) or None,
                "methodology_version": _text(_read(raw_value, "methodology_version", "method_version")) or None,
            }
            # Carry only governed structured fields from the owning projection.
            # Text similarity is retained as a review candidate and must never
            # create canonical requirement/relationship linkage.
            structured_fields = {
                "action_category": ("action_category", "category", "action_type"),
                "action_target": ("action_target", "target", "target_scope", "target_component"),
                "target_requirement_ids": ("target_requirement_ids", "requirement_ids", "affected_requirement_ids"),
                "expected_outcome": ("expected_outcome", "desired_outcome", "resolution_outcome"),
                "acceptance_criteria": ("acceptance_criteria", "completion_criteria", "closure_criteria"),
                "governed_priority": ("governed_priority", "priority", "action_priority"),
                "priority_factors": ("priority_factors", "governed_priority_factors"),
                "responsible_party": ("responsible_party", "owner", "assigned_to", "responsible_role"),
                "rationale": ("rationale", "action_rationale", "why_required"),
                "workflow_status": ("workflow_status", "action_status", "task_status"),
                "dependency_ids": ("dependency_ids", "depends_on", "action_dependencies"),
                "due_at": ("due_at", "due_date", "deadline"),
                "effective_at": ("effective_at", "effective_from", "valid_from"),
                "detected_at": ("detected_at", "first_detected_at", "observed_at", "source_observed_at"),
                "baseline_snapshot_id": ("baseline_snapshot_id", "prior_snapshot_id", "previous_snapshot_id"),
                "detected_change_ref": ("detected_change_ref", "change_event_id", "observed_event_id"),
                "affected_claim_refs": ("affected_claim_refs", "dependent_claim_refs", "downstream_claim_refs"),
                "affected_finding_ids": ("affected_finding_ids", "prior_finding_ids", "finding_ids"),
                "affected_period": ("affected_period", "period", "reporting_period"),
                "impact_state": ("impact_state", "revalidation_impact_state"),
                "impact_basis": ("impact_basis", "change_basis", "impact_evaluation_basis"),
                "baseline_conclusion": ("baseline_conclusion", "prior_conclusion", "previous_conclusion"),
                "current_conclusion": ("current_conclusion", "revised_conclusion"),
                "affected_dependencies": ("affected_dependencies", "dependency_refs", "downstream_dependencies"),
                "source_status": ("status", "state"),
                "methodology_version": ("methodology_version", "method_version"),
                "calculation_refs": ("calculation_refs", "analytical_refs", "metric_refs"),
                "evidence_refs": ("evidence_refs", "source_refs", "registry_refs"),
                "prior_action_ids": ("prior_action_ids", "existing_action_ids", "supersedes_action_ids"),
                "closure_evidence_refs": ("closure_evidence_refs", "completion_evidence_refs", "resolution_evidence_refs"),
                "reassessment_required_before_resolution": ("reassessment_required_before_resolution", "requires_reassessment_before_closure"),
                "source_finding_ids": ("source_finding_ids", "supporting_finding_ids", "origin_finding_ids"),
            }
            for target_field, source_names in structured_fields.items():
                supplied = _read(raw_value, *source_names, default=None)
                if supplied is not None:
                    item[target_field] = supplied

            # Carry a bounded set of structured control facets when supplied by the
            # source projection. Missing facets are left absent and are handled as
            # NOT_DETERMINED later; no stage is inferred from narrative wording.
            raw_control_assurance = _read(raw_value, "control_assurance", "assurance_dimensions")
            if isinstance(raw_control_assurance, Mapping):
                item["source_control_assurance"] = dict(raw_control_assurance)
            result.append(item)
        return result

    # Key findings and limitations use the canonical finding and requirement records.
    key_findings = sorted(
        finding_records,
        key=lambda item: (
            {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "LOW": 3}.get(_text(item.get("materiality")).upper(), 4),
            _text(item.get("finding_type")),
        ),
    )

    finding_evidence_by_requirement: dict[str, list[str]] = {}
    for finding in finding_records:
        matched_refs = _strs(_read(_read(finding, "evidence_basis_detail"), "matched_registry_object_ids", default=()))
        for requirement_id in _strs(_read(finding, "requirement_ids", default=())):
            current = finding_evidence_by_requirement.setdefault(requirement_id, [])
            current.extend(ref for ref in matched_refs if ref not in current)

    strengths_items: list[dict[str, Any]] = []
    for requirement in requirement_assessments:
        if requirement.get("assessment_state") != "SUPPORTED":
            continue
        if not requirement.get("observed_evidence_types") and not requirement.get("analytical_refs"):
            continue
        strength_text = (
            f"{requirement.get('title')}: the current materialized assessment is SUPPORTED for this decision dimension. "
            f"Observed evidence classes: {', '.join(requirement.get('observed_evidence_types') or []) or 'none directly represented'}; "
            f"analytical outputs: {', '.join(requirement.get('analytical_refs') or []) or 'none'}. "
            "This supports only the named dimension and does not independently establish the entire claim assertion."
        )
        strength_registry_ids = list(finding_evidence_by_requirement.get(_text(requirement.get("requirement_id")), ()))
        strengths_items.append({
            "item_id": _stable_id("CILS", claim_ref, "strength", requirement.get("requirement_id")),
            "title": requirement.get("title"),
            "text": strength_text,
            "display_summary": f"{requirement.get('title')}: supported within the currently evaluated requirement scope.",
            "what_it_supports": f"The upstream profile assessment is SUPPORTED for {requirement.get('title')}.",
            "evidence_class_summary": {
                "expected": list(requirement.get("expected_evidence_types", ())),
                "observed": list(requirement.get("observed_evidence_types", ())),
                "matched_registry_object_ids": strength_registry_ids,
            },
            "reliance_boundary": (
                "The linked Registry references provide object-level traceability, but do not independently establish the entire claim assertion."
                if strength_registry_ids else
                "Evidence-class presence and an upstream supported state do not independently establish the entire claim assertion; object-level corroboration is not exposed for this strength item."
            ),
            "status": "SUPPORT_WITHIN_DIMENSION",
            "materiality": requirement.get("materiality"),
            "section_source": "QUESTION_LINKED_REQUIREMENT_ASSESSMENT",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": [requirement["requirement_id"]],
            "observed_evidence_types": list(requirement.get("observed_evidence_types", ())),
            "analytical_refs": list(requirement.get("analytical_refs", ())),
            "matched_registry_object_ids": strength_registry_ids,
            "traceability_state": "OBJECT_LINEAGE_MATCHED" if strength_registry_ids else "REQUIREMENT_LINKED_CLASS_LEVEL_ONLY",
            "limitation": (
                "Object-level lineage is present but does not independently prove sufficiency or the whole claim assertion."
                if strength_registry_ids else
                "The current CIL model exposes evidence classes/analytical references here but no mapped object-level reference for this dimension; this is not an independent corroboration finding."
            ),
        })

    limitation_candidates: list[dict[str, Any]] = []
    for requirement in requirement_assessments:
        state = _text(requirement.get("assessment_state")).upper()
        reasons = list(requirement.get("limitations", ()))
        coverage = requirement.get("evidence_coverage") if isinstance(requirement.get("evidence_coverage"), Mapping) else {}
        missing = list(_strs(coverage.get("missing_observed_classes", coverage.get("missing_expected_classes", ()))))
        missing_eligible_raw = coverage.get("missing_eligible_classes")
        missing_eligible = list(_strs(missing_eligible_raw)) if isinstance(missing_eligible_raw, (list, tuple, set)) else None
        eligibility_state = _text(coverage.get("eligibility_state"), "NOT_ESTABLISHED").upper()
        eligibility_unknown = eligibility_state in {"NOT_ESTABLISHED", "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_EVALUATED"}
        if state in {"SUPPORTED", "NOT_EVALUATED"} and not reasons and not missing and not (missing_eligible or eligibility_unknown):
            continue
        represented = int(coverage.get("represented_class_count", coverage.get("observed_expected_class_count", 0)) or 0)
        eligible_count = coverage.get("eligible_class_count", coverage.get("eligible_expected_class_count"))
        expected_count = int(coverage.get("expected_class_count", 0) or 0)
        parts = [f"{requirement.get('title')}: {state.replace('_', ' ').lower()}."]
        if expected_count:
            parts.append(f"Observed representation: {represented} of {expected_count} expected evidence classes.")
            if eligible_count is None or eligibility_unknown:
                parts.append("Eligible class coverage is not established by the current projection.")
            else:
                parts.append(f"Eligible representation: {int(eligible_count or 0)} of {expected_count} expected evidence classes.")
        if missing:
            parts.append(
                "Expected classes not represented in the claim-mapped population: " + ", ".join(missing)
                + ". This does not establish that acquisition failed or that such source records do not exist outside the mapped population."
            )
        if missing_eligible:
            parts.append("Expected classes without eligible supporting records: " + ", ".join(missing_eligible) + ".")
        if eligibility_unknown and expected_count:
            parts.append("The current projection does not establish class-level eligibility; do not treat unknown eligibility as zero or positive support.")
        if not expected_count:
            parts.append("The profile does not declare expected evidence classes for this requirement; class coverage cannot be reconciled.")
        if state == "SUPPORTED" and (missing or missing_eligible or eligibility_unknown):
            parts.append("The upstream assessment state and evidence-class coverage require reconciliation before the result is treated as supported.")
        if reasons:
            parts.append("Limitation detail: " + "; ".join(_strs(reasons)))
        interpretation = requirement.get("interpretation") if isinstance(requirement.get("interpretation"), Mapping) else {}
        next_step = _text(requirement.get("recommendation")) or _text(interpretation.get("next_step")) or None
        limitation_candidates.append({
            "item_id": _stable_id("CILS", claim_ref, "limitation", requirement.get("requirement_id")),
            "title": requirement.get("title"),
            "text": " ".join(parts),
            "display_summary": " ".join(parts[:2]),
            "claim_question_evaluation": _question_evaluation_for_requirement(requirement),
            "status": state,
            "section_source": "QUESTION_LINKED_REQUIREMENT_ASSESSMENT",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": [requirement["requirement_id"]],
            "evidence_state": requirement.get("evidence_state"),
            "expected_evidence_types": list(requirement.get("expected_evidence_types", ())),
            "observed_evidence_types": list(requirement.get("observed_evidence_types", ())),
            "missing_expected_classes": missing,
            "missing_observed_classes": missing,
            "missing_eligible_classes": missing_eligible,
            "evidence_coverage": dict(coverage),
            "limitations": reasons,
            "recommendation": next_step,
            "interpretation": dict(interpretation),
            "affected_requirements": [{
                "requirement_id": requirement.get("requirement_id"),
                "title": requirement.get("title"),
                "assessment_state": state,
                "evidence_state": requirement.get("evidence_state"),
                "missing_expected_classes": missing,
                "missing_observed_classes": missing,
                "missing_eligible_classes": missing_eligible,
                "evidence_coverage": dict(coverage),
                "recommendation": next_step,
            }],
            "traceability_state": "QUESTION_AND_REQUIREMENT_LINKED",
        })

    # Group repeated gaps by root cause while preserving per-requirement detail.
    # This reduces repeated cards without merging different evidence requirements.
    grouped_limitations: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for item in limitation_candidates:
        missing = tuple(sorted(_text(x).upper() for x in item.get("missing_observed_classes", item.get("missing_expected_classes", ()))))
        missing_eligible_raw = item.get("missing_eligible_classes")
        missing_eligible = tuple(sorted(_text(x).upper() for x in missing_eligible_raw)) if isinstance(missing_eligible_raw, (list, tuple, set)) else ()
        reasons = tuple(sorted(re.sub(r"[^a-z0-9]+", " ", _text(x).lower()).strip() for x in item.get("limitations", ()) if _text(x)))
        if missing:
            cause = ("MISSING_OBSERVED_CLASSES", *missing)
        elif missing_eligible:
            cause = ("MISSING_ELIGIBLE_CLASSES", *missing_eligible)
        elif reasons:
            cause = ("STRUCTURED_LIMITATION", *reasons)
        else:
            cause = ("ASSESSMENT_STATE", _text(item.get("status")).upper(), _text(item.get("evidence_state")).upper())
        grouped_limitations.setdefault(cause, []).append(item)

    limitations_items: list[dict[str, Any]] = []
    for cause, group in grouped_limitations.items():
        if len(group) == 1:
            limitations_items.append(group[0])
            continue
        affected: list[dict[str, Any]] = []
        for item in group:
            affected.extend(item.get("affected_requirements", ()))
        requirement_ids = list(dict.fromkeys(
            requirement_id for item in group for requirement_id in item.get("requirement_ids", ())
        ))
        missing_observed_classes = list(cause[1:]) if cause and cause[0] == "MISSING_OBSERVED_CLASSES" else []
        missing_eligible_classes = list(cause[1:]) if cause and cause[0] == "MISSING_ELIGIBLE_CLASSES" else []
        titles = list(dict.fromkeys(_text(item.get("title")) for item in group if _text(item.get("title"))))
        if missing_observed_classes:
            title = "Shared evidence representation gap: " + ", ".join(missing_observed_classes)
            reason = "Expected evidence classes not represented in the mapped population: " + ", ".join(missing_observed_classes) + "."
        elif missing_eligible_classes:
            title = "Shared evidence eligibility gap: " + ", ".join(missing_eligible_classes)
            reason = "Expected evidence classes without eligible supporting records: " + ", ".join(missing_eligible_classes) + "."
        else:
            title = f"Shared limitation across {len(requirement_ids)} requirements"
            reason = _text(group[0].get("limitations", [""])[0] if group[0].get("limitations") else "A common structured limitation was reported.")
        text = (
            f"{reason} The same underlying gap affects {len(requirement_ids)} claim requirements: "
            + "; ".join(titles)
            + ". This describes the currently assessed claim-mapped population; it does not by itself establish that the underlying assertion is false or that source records do not exist elsewhere."
        )
        limitations_items.append({
            "item_id": _stable_id("CILSG", claim_ref, *cause, *requirement_ids),
            "title": title,
            "text": text,
            "display_summary": text,
            "status": "GROUPED_SHARED_LIMITATION",
            "section_source": "GROUPED_QUESTION_LINKED_REQUIREMENT_ASSESSMENTS",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": requirement_ids,
            "evidence_state": group[0].get("evidence_state") if len({x.get("evidence_state") for x in group}) == 1 else "MIXED",
            "missing_expected_classes": missing_observed_classes,
            "missing_observed_classes": missing_observed_classes,
            "missing_eligible_classes": missing_eligible_classes,
            "limitations": list(dict.fromkeys(value for item in group for value in item.get("limitations", ()))),
            "recommendation": "Review each affected requirement's assessment and take the specific follow-up recorded for that requirement.",
            "affected_requirements": affected,
            "claim_question_evaluations": [{
                "requirement_id": item["requirement_ids"][0],
                "title": item.get("title"),
                "evaluation": item.get("claim_question_evaluation"),
            } for item in group],
            "traceability_state": "GROUPED_REQUIREMENT_LINKAGE_PRESERVED",
            "root_cause_key": list(cause),
        })

    # Legacy narratives already represented by a requirement are suppressed. Truly
    # unlinked narratives remain visible but explicitly require reconciliation.
    seen_limitation_keys = {
        (tuple(item.get("requirement_ids", ())), re.sub(r"[^a-z0-9]+", " ", _text(item.get("text")).lower()).strip())
        for item in limitations_items
    }
    for item in _narrative_items("weaknesses_limitations", limitations):
        linked_ids = tuple(item.get("requirement_ids", ()))
        if linked_ids:
            continue
        norm = re.sub(r"[^a-z0-9]+", " ", _text(item.get("text")).lower()).strip()
        key = (linked_ids, norm)
        if not norm or key in seen_limitation_keys:
            continue
        seen_limitation_keys.add(key)
        item["status"] = "EXISTING_RULE_OUTPUT_REQUIRES_RECONCILIATION"
        item["display_summary"] = _text(item.get("text"))
        item["recommendation"] = "Trace this narrative to a governed requirement, finding and object-level evidence before treating it as a definitive conclusion."
        limitations_items.append(item)

    risk_items = _narrative_items("observed_risks", observed_risks, default_state="MATERIALIZED_RISK_SIGNAL")
    for item in risk_items:
        if item.get("requirement_ids") or item.get("finding_ids") or item.get("matched_registry_object_ids"):
            item["risk_assurance"] = "EVIDENCE_LINKED_SIGNAL"
        elif item.get("candidate_requirement_ids"):
            item["risk_assurance"] = "CANDIDATE_TEXT_ASSOCIATION_REQUIRES_REVIEW"
        else:
            item["risk_assurance"] = "UNVERIFIED_NARRATIVE_SIGNAL"
        # Preserve a source-supplied potential consequence; its presence is not
        # itself proof that the adverse outcome occurred.
        item["potential_consequence"] = _text(item.get("potential_consequence")) or None
        item["uncertainty"] = _text(item.get("qualification")) or _text(item.get("limitation")) or "The current projection does not supply a structured uncertainty assessment for this signal."
        item["recommended_next_step"] = "Validate the signal against its source records and link it to a governed requirement before treating it as a proven breach, loss or adverse outcome."
        if not item.get("requirement_ids") and not item.get("finding_ids") and not item.get("matched_registry_object_ids"):
            item["status"] = "RISK_SIGNAL_LINEAGE_REVIEW_REQUIRED"
            item["qualification"] = "A narrative risk signal exists but the current projection did not map it to a requirement or object-level Registry reference. It must not be treated as a proven breach or loss."
            item["uncertainty"] = item["qualification"]

    control_items = _narrative_items("observed_controls", observed_controls, default_state="CONTROL_OBSERVATION_CANDIDATE")
    for item in control_items:
        text_lower = _text(item.get("text")).lower()
        if "source-reported" in text_lower or "not independently verified" in text_lower:
            item["status"] = "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"
        elif not item.get("matched_registry_object_ids"):
            item["status"] = "CONTROL_EVIDENCE_LINKAGE_REVIEW_REQUIRED"
            item["qualification"] = "This text alone does not establish that a control was implemented, operated, tested or effective."
        source_control_assurance = item.get("source_control_assurance") if isinstance(item.get("source_control_assurance"), Mapping) else {}
        item["control_assurance"] = {
            "design": _text(source_control_assurance.get("design"), "NOT_DETERMINED_FROM_CURRENT_PROJECTION"),
            "implementation": _text(source_control_assurance.get("implementation"), "NOT_DETERMINED_FROM_CURRENT_PROJECTION"),
            "operation": _text(source_control_assurance.get("operation"), "NOT_DETERMINED_FROM_CURRENT_PROJECTION"),
            "testing": _text(source_control_assurance.get("testing"), "NOT_DETERMINED_FROM_CURRENT_PROJECTION"),
            "effectiveness": _text(source_control_assurance.get("effectiveness"), "NOT_DETERMINED_FROM_CURRENT_PROJECTION"),
            "evidence_linkage": "OBJECT_LEVEL_LINEAGE_MATCHED" if item.get("matched_registry_object_ids") else "NOT_OBJECT_LEVEL_MATCHED",
        }
        item["control_assurance"]["evidence_linkage"] = (
            "OBJECT_LEVEL_LINEAGE_MATCHED" if item.get("matched_registry_object_ids") else
            "REQUIREMENT_LINKED_WITHOUT_OBJECT_LINEAGE" if item.get("requirement_ids") else
            "NOT_OBJECT_LEVEL_MATCHED"
        )
        item["recommended_next_step"] = item.get("recommended_next_step") or "Identify whether the underlying evidence addresses control design, implementation, operation, testing, exception handling, remediation or effectiveness; do not infer effectiveness from a policy or category label."

    def _derive_governed_action_priority(factors_value: Any) -> tuple[str | None, dict[str, Any], str]:
        """Classify priority only when all five policy inputs are explicitly supplied.

        Policy v1.0.0: reliance significance, uncertainty, temporal urgency, dependency
        blocking and resolution feasibility. Missing factors cause no priority assignment.
        The internal ordinal threshold is disclosed in the implementation report and the
        returned factor record; it is never presented as a trust score.
        """
        factors = _mapping(factors_value)
        normalized = {str(key): _text(value).upper().replace(" ", "_") for key, value in factors.items()}
        required_factors = {
            "reliance_significance": {"CRITICAL": 3, "HIGH": 2, "NORMAL": 1, "LOW": 0},
            "uncertainty": {"CONTRADICTED": 3, "CONFLICTED": 3, "UNABLE_TO_ASSESS": 2, "NOT_ESTABLISHED": 2, "PARTIALLY_SUPPORTED": 1, "SUPPORTED_WITHIN_SCOPE": 0},
            "temporal_urgency": {"IMMEDIATE": 3, "NEAR_TERM": 2, "ROUTINE": 1, "NOT_URGENT": 0},
            "dependency_impact": {"BLOCKING": 2, "NON_BLOCKING": 0},
            "resolution_feasibility": {"ACTIONABLE": 1, "COMPLEX": 0},
        }
        if not normalized or any(key not in normalized or normalized[key] not in levels for key, levels in required_factors.items()):
            return None, {
                "policy_version": CEI_ACTION_PRIORITY_POLICY_VERSION,
                "state": "INSUFFICIENT_GOVERNED_PRIORITY_INPUTS",
                "required_factors": list(required_factors),
                "supplied_factors": normalized,
            }, "NOT_PRIORITIZED_INSUFFICIENT_POLICY_INPUTS"
        score = sum(required_factors[key][normalized[key]] for key in required_factors)
        # Boundaries are explicit policy, not model-generated urgency: >=9 Critical,
        # >=7 High, >=4 Normal, else Low. Missing inputs never default to a lower priority.
        priority = "CRITICAL" if score >= 9 else "HIGH" if score >= 7 else "NORMAL" if score >= 4 else "LOW"
        return priority, {
            "policy_version": CEI_ACTION_PRIORITY_POLICY_VERSION,
            "state": "DERIVED_FROM_ALL_REQUIRED_GOVERNED_FACTORS",
            "factors": normalized,
            "priority_band": priority,
            "rule": "CRITICAL>=9; HIGH>=7; NORMAL>=4; LOW<4 after all five factors are explicitly supplied",
        }, "DERIVED_BY_CEI_ACTION_PRIORITY_POLICY_V1"

    follow_up_actions: list[dict[str, Any]] = []
    seen_action_keys: set[tuple[Any, ...]] = set()
    for item in _narrative_items("follow_up_actions", recommendations, default_state="ACTION_CANDIDATE_REQUIRES_REVIEW"):
        action_text = _text(item.get("text"))
        normalized_action = re.sub(r"[^a-z0-9]+", " ", action_text.lower()).strip()
        action_category_for_key = _text(item.get("action_category"), "ACTION_CATEGORY_NOT_CLASSIFIED").upper()
        action_target_for_key = _text(item.get("action_target"))
        action_key = (tuple(item.get("requirement_ids", ())), action_category_for_key, action_target_for_key, normalized_action)
        if not action_text or action_key in seen_action_keys:
            continue
        seen_action_keys.add(action_key)
        item["action_id"] = _text(item.get("item_id"))
        # Stable across versions of the same claim when a durable claim ID exists;
        # when no durable claim ID is supplied, the key is scoped to this claim ref.
        action_dedup_scope = f"{claim_type}:{claim_id}" if claim_id is not None else claim_ref
        item["action_deduplication_key"] = _stable_id(
            "CILACT", action_dedup_scope, tuple(item.get("requirement_ids", ())), action_category_for_key,
            action_target_for_key, normalized_action,
        )
        item["deduplication_scope"] = "SAME_CLAIM_REQUIREMENT_CATEGORY_AND_NORMALIZED_ACTION"
        item["deduplication_state"] = "KEY_MATERIALIZED_CROSS_SNAPSHOT_LOOKUP_NOT_PERFORMED"
        item["prior_action_ids"] = list(_strs(item.get("prior_action_ids", ())))
        item["closure_evidence_refs"] = list(_strs(item.get("closure_evidence_refs", ())))
        readiness_gaps: list[str] = []
        if not item.get("finding_ids") and not _text(item.get("rationale")):
            readiness_gaps.append("SOURCE_FINDING_OR_EXPLICIT_RATIONALE")
        if not (item.get("action_target") or item.get("target_requirement_ids") or item.get("requirement_ids")):
            readiness_gaps.append("EXACT_ACTION_TARGET")
        if not _text(item.get("expected_outcome")):
            readiness_gaps.append("EXPECTED_OUTCOME")
        if item.get("acceptance_criteria") in (None, "", []):
            readiness_gaps.append("TESTABLE_ACCEPTANCE_CRITERIA")
        item["action_readiness"] = {
            "state": "ACTION_SPECIFICATION_COMPLETE" if not readiness_gaps else "ACTION_REQUIRES_SPECIFICATION",
            "gaps": readiness_gaps,
            "source_finding_linkage_state": "EXPLICIT_SOURCE_FINDING_LINK" if item.get("finding_ids") else "SOURCE_FINDING_LINK_NOT_SUPPLIED",
            "completion_evidence_state": "EXPLICITLY_SUPPLIED" if item["closure_evidence_refs"] else "NOT_SUPPLIED",
            "reassessment_before_resolution": item.get("reassessment_required_before_resolution"),
            "persistent_cross_snapshot_deduplication": "NOT_PERFORMED_BY_CEI_PROJECTION",
        }
        item["linkage_state"] = "ACTION_LINKED_TO_REQUIREMENT" if item.get("requirement_ids") else "ACTION_CANDIDATE_REQUIRES_REVIEW"
        # Preserve the legacy status for existing consumers, but keep it explicitly
        # separate from real workflow status/assignment information.
        item["status"] = item["linkage_state"]
        item["action_basis"] = "EXPLICIT_REQUIREMENT_BINDING" if item.get("requirement_ids") else "NARRATIVE_WITHOUT_EXACT_REQUIREMENT_BINDING"
        item["action_category"] = _text(item.get("action_category"), "ACTION_CATEGORY_NOT_CLASSIFIED")
        item["target_requirement_ids"] = list(_strs(item.get("target_requirement_ids", item.get("requirement_ids", ()))))
        item["expected_outcome_state"] = "SUPPLIED" if _text(item.get("expected_outcome")) else "NOT_SUPPLIED"
        item["acceptance_criteria_state"] = "SUPPLIED" if item.get("acceptance_criteria") not in (None, "", []) else "NOT_SUPPLIED"
        if _text(item.get("governed_priority")):
            item["priority_state"] = "OWNER_SUPPLIED"
            item["priority_policy_version"] = _text(item.get("priority_policy_version")) or None
            item["priority_explanation"] = _text(item.get("priority_explanation")) or "Priority supplied by the owning projection."
        else:
            derived_priority, priority_basis, priority_state = _derive_governed_action_priority(item.get("priority_factors"))
            item["priority_state"] = priority_state
            item["priority_policy_version"] = CEI_ACTION_PRIORITY_POLICY_VERSION if derived_priority else None
            item["priority_factors"] = priority_basis
            item["priority_explanation"] = "Priority derived only from the complete set of explicitly supplied governed factors." if derived_priority else "No priority was assigned because required governed factors were not supplied."
            if derived_priority:
                item["governed_priority"] = derived_priority
        item["assignment_state"] = "OWNER_SUPPLIED" if _text(item.get("responsible_party")) else "UNASSIGNED_OR_NOT_SUPPLIED"
        item["workflow_status_state"] = "OWNER_SUPPLIED" if _text(item.get("workflow_status")) else "NOT_SUPPLIED"
        item["dependency_ids"] = list(_strs(item.get("dependency_ids", ())))
        item["historical_snapshot_mutated"] = False
        item["action_boundary"] = "A recommended action is follow-up guidance, not proof that a control failed or that a lifecycle transition is authorized. Action priority, ownership, due date, workflow status and closure are shown only when supplied by an authorized workflow source."
        follow_up_actions.append(item)

    configured_triggers: list[dict[str, Any]] = []
    profile_contract = _read(profile, "contract")
    configured_trigger_bindings = _read(
        profile_contract, "revalidation_trigger_bindings",
        default=_read(profile, "revalidation_trigger_bindings", default={}),
    )
    known_requirement_ids = {str(req.get("requirement_id")) for req in requirement_assessments if req.get("requirement_id")}
    for trigger in _strs(_read(profile_contract, "revalidation_triggers", default=())):
        trigger_key = trigger.upper()
        # Never infer requirement linkage by substring/title similarity. Profiles currently
        # declare trigger names, not a governed trigger-to-requirement mapping.
        # A future explicit binding may be supplied as {trigger_key: [requirement_id, ...]}.
        binding_value = None
        if isinstance(configured_trigger_bindings, Mapping):
            binding_value = configured_trigger_bindings.get(trigger) or configured_trigger_bindings.get(trigger_key)
        related = [value for value in _strs(binding_value) if value in known_requirement_ids]
        linkage_state = "EXPLICIT_PROFILE_BINDING" if related else "UNMAPPED_REQUIRES_PROFILE_BINDING"
        configured_triggers.append({
            "trigger_id": f"CIL.{claim_type}.TRIGGER.{trigger_key}",
            "trigger": trigger,
            "status": "CONFIGURED_NOT_OBSERVED",
            "display_summary": f"Configured reassessment condition: {trigger.replace('_', ' ').lower()}. No occurrence is asserted by this rule declaration.",
            "trigger_condition": trigger,
            "trigger_event_state": "NOT_OBSERVED_IN_SUPPLIED_TEMPORAL_EVENT_SET",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": related,
            "requirement_linkage_state": linkage_state,
            "source": "CLAIM_INTELLIGENCE_PROFILE",
            "observed_event_ref": None,
            "meaning": "A configured rule for future reassessment; not evidence that the trigger occurred.",
        })

    observed_event_source = _read(temporal_state, "observed_events", "events", "change_events", default=None)
    # Only an explicit event list supplied by the Temporal Trust owner may be
    # displayed as observed. Revalidation reasons/configuration are not events.
    if not isinstance(observed_event_source, (list, tuple)):
        observed_event_source = ()
    observed_events = []
    for event in observed_event_source:
        raw = _mapping(event)
        observed_events.append({
            **raw,
            "event_id": _text(raw.get("event_id", raw.get("id"))) or _stable_id("CILE", claim_ref, raw.get("event_type"), raw.get("occurred_at")),
            "status": "OBSERVED_EVENT_EXPLICITLY_SUPPLIED",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
        })

    # Detailed timeline: project only eligible Registry observations supplied by
    # ObservedEvidenceScope plus explicit events supplied by Temporal Trust.
    # A lifecycle timestamp is not promoted to event time, and timezone-naive
    # source values are never silently interpreted as UTC.
    def timestamp_state(value: Any, supplied_state: Any = None) -> str:
        state = _text(supplied_state).upper()
        if state in {
            "EXPLICIT_TIMEZONE", "TIMEZONE_NOT_PROVIDED_BY_SOURCE",
            "DATE_ONLY_NO_INSTANT", "UNPARSEABLE_SOURCE_TIME", "NOT_SUPPLIED",
        }:
            return state
        rendered = _text(value)
        if not rendered:
            return "NOT_SUPPLIED"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", rendered):
            return "DATE_ONLY_NO_INSTANT"
        if re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", rendered, re.IGNORECASE):
            return "EXPLICIT_TIMEZONE"
        if re.search(r"\d{2}:\d{2}", rendered):
            return "TIMEZONE_NOT_PROVIDED_BY_SOURCE"
        return "UNPARSEABLE_SOURCE_TIME"

    known_requirement_ids = {
        _text(item.get("requirement_id")) for item in requirement_assessments
        if _text(item.get("requirement_id"))
    }
    metric_requirement_map: dict[str, list[str]] = {}
    for metric in metric_inventory_items:
        evidence_id = _text(metric.get("evidence_id"))
        if not evidence_id:
            continue
        matched = [
            req_id for req_id in _strs(metric.get("matched_requirements", ()))
            if req_id in known_requirement_ids
        ]
        if matched:
            metric_requirement_map[evidence_id] = list(dict.fromkeys(
                [*metric_requirement_map.get(evidence_id, ()), *matched]
            ))

    timeline_items: list[TimelineEventRecord] = []
    timeline_by_registry_id: dict[str, dict[str, Any]] = {}
    raw_timeline_events = _read(observed_scope, "timeline_events", default=())
    for raw_event_value in _seq(raw_timeline_events):
        raw_event = _mapping(raw_event_value)
        registry_object_id = _text(_read(raw_event, "registry_object_id", "canonical_evidence_id")) or None
        exact_registry_match = bool(registry_object_id and registry_object_id in registry_ids)
        event_id = _text(_read(raw_event, "event_id")) or _stable_id(
            "CIL-TIMELINE", claim_ref, registry_object_id, _read(raw_event, "source_event_time"),
        )
        source_event_time = _read(raw_event, "source_event_time")
        source_observed_at = _read(raw_event, "source_observed_at")
        period_start_value = _read(raw_event, "evidence_period_start")
        period_end_value = _read(raw_event, "evidence_period_end")
        supplied_temporal_basis = _text(_read(raw_event, "temporal_basis")).upper()
        temporal_basis = supplied_temporal_basis or (
            "SOURCE_REPORTED_PERIOD" if period_start_value is not None and period_end_value is not None
            else "SOURCE_EVENT_TIME" if source_event_time is not None
            else "SOURCE_OBSERVATION_TIME" if source_observed_at is not None
            else "SOURCE_REPORTED_PERIOD"
        )
        source_metric_key = _text(_read(raw_event, "source_metric_key")) or None
        metric_parts: list[str] = []
        if source_metric_key:
            metric_rendered = f"Metric: {source_metric_key.replace('_', ' ').strip().title()}"
            metric_value = _text(_read(raw_event, "source_metric_value"))
            metric_unit = _text(_read(raw_event, "source_metric_unit"))
            if metric_value:
                metric_rendered += f" · reported value {metric_value}"
            if metric_unit:
                metric_rendered += f" {metric_unit}"
            metric_parts.append(metric_rendered)
        source_label = _text(_read(raw_event, "source_system_id")) or "Source not identified in projection"
        summary_parts = [
            f"{_text(_read(raw_event, 'title'), 'Evidence observation')} from {source_label}.",
            "Timing basis: source event time." if temporal_basis == "SOURCE_EVENT_TIME" else
            "Timing basis: source observation time." if temporal_basis == "SOURCE_OBSERVATION_TIME" else
            "Timing basis: source-reported evidence period.",
        ] + metric_parts
        item = {
            "composite_snapshot_id": snapshot_id,
            "item_id": event_id,
            "event_id": event_id,
            "registry_object_id": registry_object_id if exact_registry_match else None,
            "provided_registry_object_id": registry_object_id,
            "title": _text(_read(raw_event, "title"), "Evidence observation"),
            "text": " ".join(summary_parts),
            "display_summary": " ".join(summary_parts),
            "status": "ELIGIBLE_REGISTRY_EVIDENCE" if exact_registry_match else "EVIDENCE_REFERENCE_UNRESOLVED",
            "event_kind": _text(_read(raw_event, "category"), "SOURCE_EVIDENCE_OBSERVATION"),
            "evidence_type": _text(_read(raw_event, "evidence_type"), "UNKNOWN"),
            "source_system_id": _text(_read(raw_event, "source_system_id")) or None,
            "source_connection_id": _text(_read(raw_event, "source_connection_id")) or None,
            "source_schema_version": _text(_read(raw_event, "source_schema_version")) or None,
            "source_event_time": _text(source_event_time) or None,
            "source_event_time_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "source_event_time_utc") or source_event_time,
                _read(raw_event, "source_event_timezone_state"),
            ),
            "source_event_timezone_state": timestamp_state(
                source_event_time, _read(raw_event, "source_event_timezone_state")
            ),
            "source_observed_at": _text(source_observed_at) or None,
            "source_observed_at_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "source_observed_at_utc") or source_observed_at,
                _read(raw_event, "source_observation_timezone_state"),
            ),
            "source_observation_timezone_state": timestamp_state(
                source_observed_at, _read(raw_event, "source_observation_timezone_state")
            ),
            "evidence_period_start": _text(period_start_value) or None,
            "evidence_period_start_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "evidence_period_start_utc", "period_start_utc") or period_start_value,
                _read(raw_event, "evidence_period_start_timezone_state", "period_start_timezone_state"),
            ),
            "evidence_period_start_timezone_state": timestamp_state(
                period_start_value, _read(raw_event, "evidence_period_start_timezone_state")
            ),
            "evidence_period_end": _text(period_end_value) or None,
            "evidence_period_end_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "evidence_period_end_utc", "period_end_utc") or period_end_value,
                _read(raw_event, "evidence_period_end_timezone_state", "period_end_timezone_state"),
            ),
            "evidence_period_end_timezone_state": timestamp_state(
                period_end_value, _read(raw_event, "evidence_period_end_timezone_state")
            ),
            "ingested_at": _text(_read(raw_event, "ingested_at")) or None,
            "temporal_basis": temporal_basis,
            "temporal_confidence": _text(_read(raw_event, "temporal_confidence"), "NOT_ASSESSED"),
            "eligibility_state": _text(_read(raw_event, "eligibility_state"), "NOT_ASSESSED"),
            "source_metric": ({
                "key": source_metric_key,
                "value": _read(raw_event, "source_metric_value"),
                "unit": _read(raw_event, "source_metric_unit"),
                "quantity_dimension": _read(raw_event, "source_metric_dimension"),
            } if source_metric_key else None),
            "claim_period_start": _read(raw_event, "claim_period_start"),
            "claim_period_end": _read(raw_event, "claim_period_end"),
            "display_timezone": _read(raw_event, "display_timezone") or _read(observed_scope, "display_timezone"),
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": list(metric_requirement_map.get(registry_object_id or "", ())) if exact_registry_match else [],
            "matched_registry_object_ids": [registry_object_id] if exact_registry_match else [],
            "lineage_state": "EXACT_REGISTRY_OBJECT_LINKED" if exact_registry_match else "REGISTRY_OBJECT_ID_NOT_IN_ELIGIBLE_SCOPE",
            "qualification": (
                "This timeline entry is linked to an eligible Registry object. Chronological proximity alone does not establish causation."
                if exact_registry_match else
                "The projected event did not resolve to an object in the current eligible Registry scope; it is not counted as traceable evidence."
            ),
        }
        timeline_items.append(item)
        if exact_registry_match and registry_object_id:
            timeline_by_registry_id[registry_object_id] = item

    # Temporal Trust events remain a separate source of observed change events;
    # do not synthesize them from revalidation rules or Registry ingestion dates.
    existing_timeline_event_ids = {item["event_id"] for item in timeline_items}
    for raw_event_value in observed_events:
        raw_event = _mapping(raw_event_value)
        time_value = _read(raw_event, "occurred_at", "event_time", "effective_at", "observed_at")
        period_start_value = _read(raw_event, "period_start", "evidence_period_start")
        period_end_value = _read(raw_event, "period_end", "evidence_period_end")
        if time_value is None and period_start_value is None and period_end_value is None:
            continue
        event_id = _text(_read(raw_event, "event_id")) or _stable_id(
            "CIL-TEMPORAL-EVENT", claim_ref, _read(raw_event, "event_type"), time_value
        )
        if event_id in existing_timeline_event_ids:
            continue
        refs = _strs(_read(raw_event, "registry_object_ids", "matched_registry_object_ids", "evidence_refs", default=()))
        exact_refs = [ref for ref in refs if ref in registry_ids]
        event_title = _text(_read(raw_event, "title", "event_type", "type"), "Observed temporal event")
        source_label = _text(_read(raw_event, "source", "source_system_id")) or "Temporal Trust"
        explicit_requirement_refs = [
            ref for ref in _strs(_read(raw_event, "requirement_ids", default=()))
            if ref in known_requirement_ids
        ]
        if not explicit_requirement_refs:
            explicit_requirement_refs = list(dict.fromkeys(
                requirement_id for evidence_ref in exact_refs
                for requirement_id in metric_requirement_map.get(evidence_ref, ())
            ))
        timeline_items.append({
            "composite_snapshot_id": snapshot_id,
            "item_id": event_id,
            "event_id": event_id,
            "registry_object_id": exact_refs[0] if len(exact_refs) == 1 else None,
            "title": event_title,
            "text": f"{event_title} was explicitly supplied by {source_label}. Its relationship to claim evidence is limited to the references shown.",
            "display_summary": f"{event_title} · Observed event from {source_label}.",
            "status": "OBSERVED_TEMPORAL_TRUST_EVENT",
            "event_kind": _text(_read(raw_event, "event_type", "type"), "OBSERVED_EVENT"),
            "source_system_id": _text(_read(raw_event, "source_system_id", "source")) or None,
            "source_event_time": _text(time_value) or None,
            "source_event_time_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "occurred_at_utc", "event_time_utc", "effective_at_utc") or time_value,
                timestamp_state(time_value),
            ),
            "source_event_timezone_state": timestamp_state(time_value),
            "source_observed_at": _text(_read(raw_event, "observed_at")) or None,
            "source_observed_at_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "observed_at_utc") or _read(raw_event, "observed_at"),
                timestamp_state(_read(raw_event, "observed_at")),
            ),
            "source_observation_timezone_state": timestamp_state(_read(raw_event, "observed_at")),
            "evidence_period_start": _text(period_start_value) or None,
            "evidence_period_start_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "period_start_utc", "evidence_period_start_utc") or period_start_value,
                timestamp_state(period_start_value),
            ),
            "evidence_period_start_timezone_state": timestamp_state(period_start_value),
            "evidence_period_end": _text(period_end_value) or None,
            "evidence_period_end_utc": _normalize_explicit_instant_to_utc(
                _read(raw_event, "period_end_utc", "evidence_period_end_utc") or period_end_value,
                timestamp_state(period_end_value),
            ),
            "evidence_period_end_timezone_state": timestamp_state(period_end_value),
            "temporal_basis": "TEMPORAL_TRUST_EVENT",
            "temporal_confidence": "EXPLICIT_TEMPORAL_TRUST_EVENT",
            "eligibility_state": "EVENT_OBSERVATION_NOT_EVIDENCE_ELIGIBILITY",
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "requirement_ids": explicit_requirement_refs,
            "matched_registry_object_ids": exact_refs,
            "lineage_state": "EXACT_REGISTRY_OBJECT_LINKED" if exact_refs else "EVENT_WITHOUT_MATCHED_REGISTRY_OBJECT_REFERENCE",
            "qualification": "An explicit Temporal Trust event is an event observation, not automatically evidence that a claim requirement is satisfied.",
            "display_timezone": _read(observed_scope, "display_timezone"),
        })
        existing_timeline_event_ids.add(event_id)

    timeline_items.sort(key=lambda item: (
        0 if item.get("source_event_time_utc") or item.get("source_observed_at_utc") else 1,
        _text(item.get("source_event_time_utc") or item.get("source_observed_at_utc") or item.get("evidence_period_start") or item.get("source_event_time") or item.get("source_observed_at")),
        _text(item.get("event_id")),
    ))
    raw_timeline_summary = _mapping(_read(observed_scope, "timeline_summary", default={}))
    timeline_summary = {
        **raw_timeline_summary,
        "composite_snapshot_id": snapshot_id,
        "snapshot_context": snapshot_context,
        "event_count": len(timeline_items),
        "registry_evidence_event_count": sum(1 for item in timeline_items if item.get("status") == "ELIGIBLE_REGISTRY_EVIDENCE"),
        "temporal_trust_event_count": sum(1 for item in timeline_items if item.get("status") == "OBSERVED_TEMPORAL_TRUST_EVENT"),
        "unresolved_registry_reference_count": sum(1 for item in timeline_items if item.get("status") == "EVIDENCE_REFERENCE_UNRESOLVED"),
        "timezone_not_provided_count": sum(
            1 for item in timeline_items
            if any(item.get(key) == "TIMEZONE_NOT_PROVIDED_BY_SOURCE" for key in (
                "source_event_timezone_state", "source_observation_timezone_state",
                "evidence_period_start_timezone_state", "evidence_period_end_timezone_state",
            ))
        ),
        "date_only_temporal_value_count": sum(
            1 for item in timeline_items
            if any(item.get(key) == "DATE_ONLY_NO_INSTANT" for key in (
                "source_event_timezone_state", "source_observation_timezone_state",
                "evidence_period_start_timezone_state", "evidence_period_end_timezone_state",
            ))
        ),
        "lifecycle_timestamps_are_not_event_time": True,
    }

    impact_items: list[dict[str, Any]] = []
    if bool(temporal_posture.get("revalidation_required")):
        affected = [req for req in requirement_assessments if req.get("assessment_state") in {"CONFLICTED", "SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "NOT_SUPPORTED"}]
        for req in affected:
            impact_items.append({
                "impact_id": _stable_id("CILRI", claim_ref, req.get("requirement_id")),
                "title": req.get("title"),
                "text": (
                    f"Temporal Trust reports revalidation is required. Reassess the prior conclusion for {req.get('title')} "
                    "against the updated dependency state; the claim as a whole is not assumed invalidated."
                ),
                "status": "REASSESSMENT_REQUIRED",
                "display_summary": f"Reassess the prior {req.get('title')} conclusion against the current dependency state.",
                "affected_prior_conclusion": {
                    "requirement_id": req.get("requirement_id"),
                    "title": req.get("title"),
                    "prior_assessment_state": req.get("assessment_state"),
                    "historical_snapshot_mutated": False,
                },
                "question_refs": list(question_refs),
                "effective_question_ref": effective_ref,
                "requirement_ids": [req["requirement_id"]],
                "temporal_state": temporal_posture.get("current_state"),
                "temporal_reasons": list(_strs(temporal_posture.get("reasons", ()))),
                "observed_temporal_event_refs": [item.get("event_id") for item in observed_events if item.get("event_id")],
                "affected_period": dict(_period(observed_scope)),
                "reassessment_scope": "TARGETED_TO_AFFECTED_REQUIREMENT_UNLESS_DEPENDENCY_ANALYSIS_EXPANDS_SCOPE",
                "historical_effect": "NOT_INFERRED_FROM_CURRENT_STATE",
            })

    # When Temporal Trust has not reported an event-driven revalidation requirement,
    # still expose the dimension-specific assessment plan as conditional guidance.
    # It is not an assertion that a trigger occurred or that a historical snapshot changed.
    if not bool(temporal_posture.get("revalidation_required")):
        for plan_item in revalidation_plan if isinstance(revalidation_plan, (list, tuple)) else ():
            if not isinstance(plan_item, Mapping):
                continue
            requirement_id = _text(plan_item.get("affected_dimension"))
            matched_requirement = next((req for req in requirement_assessments if _text(req.get("dimension_key")).upper() == requirement_id.upper()), None)
            if matched_requirement is None:
                # Accept canonical requirement IDs when the profile mapping uses IDs directly.
                matched_requirement = next((req for req in requirement_assessments if _text(req.get("requirement_id")).upper() == requirement_id.upper()), None)
            details = list(plan_item.get("trigger_details", ())) if isinstance(plan_item.get("trigger_details"), (list, tuple)) else []
            conditions = list(_strs(plan_item.get("trigger_conditions", ())))
            if not details and not conditions:
                continue
            coverage_value = plan_item.get("evidence_class_coverage")
            plan_coverage = coverage_value if isinstance(coverage_value, Mapping) else {}
            eligibility_state = _text(
                plan_coverage.get("eligibility_state"),
                _text(plan_item.get("eligibility_state"), "NOT_ESTABLISHED"),
            ).upper()
            missing_observed = list(_strs(
                plan_item.get("missing_observed_evidence_classes")
                or plan_coverage.get("missing_observed_classes", ())
            ))
            # Do not use the legacy `missing_evidence_classes` field as an
            # eligibility claim: older projections used it for observed-class
            # gaps when class-level eligibility was unknown. Only the explicit
            # coverage contract can establish which expected classes lack
            # eligible support.
            missing_eligible_raw = plan_coverage.get("missing_eligible_classes")
            if missing_eligible_raw is None:
                missing_eligible = None
            elif isinstance(missing_eligible_raw, (list, tuple, set)):
                missing_eligible = list(_strs(missing_eligible_raw))
            else:
                missing_eligible = None
            observed_not_eligible = list(_strs(plan_item.get("observed_but_not_eligible_classes", ())))
            title = _text(plan_item.get("title"), _text(matched_requirement.get("title") if matched_requirement else None, "Decision dimension"))
            required_action = _text(plan_item.get("required_action"))
            summary_parts = []
            if missing_observed:
                summary_parts.append("not represented in the mapped population: " + ", ".join(missing_observed))
            if observed_not_eligible:
                summary_parts.append("observed but not eligible: " + ", ".join(observed_not_eligible))
            if missing_eligible:
                summary_parts.append("without eligible support: " + ", ".join(missing_eligible))
            if missing_eligible is None or eligibility_state not in {"ESTABLISHED", "ASSESSED", "COMPLETE"}:
                summary_parts.append("class-level eligibility is not established")
            summary = f"Current evidence conditions for {title} define a conditional reassessment plan"
            if summary_parts:
                summary += " (" + "; ".join(dict.fromkeys(summary_parts)) + ")"
            summary += ". These are conditions for future reassessment; this projection does not assert that a trigger event occurred."
            impact_items.append({
                "impact_id": _stable_id("CILRPLAN", claim_ref, plan_item.get("id"), snapshot_id),
                "title": title,
                "text": summary,
                "status": "CONDITION_BASED_REASSESSMENT_PLAN",
                "display_summary": summary,
                "requirement_ids": [matched_requirement["requirement_id"]] if matched_requirement and matched_requirement.get("requirement_id") else [],
                "affected_prior_conclusion": {
                    "requirement_id": matched_requirement.get("requirement_id") if matched_requirement else None,
                    "title": title,
                    "current_assessment_state": plan_item.get("current_assessment"),
                    "historical_snapshot_mutated": False,
                },
                "condition_type": "CONDITION_BASED_REASSESSMENT_PLAN",
                "trigger_conditions": conditions,
                "trigger_details": details,
                "required_action": required_action or f"Reassess {title} when the documented evidence or eligibility condition changes.",
                "missing_observed_evidence_classes": missing_observed,
                "missing_eligible_evidence_classes": missing_eligible,
                "observed_but_not_eligible_classes": observed_not_eligible,
                "eligibility_state": eligibility_state,
                "evidence_class_coverage": dict(plan_coverage),
                "question_refs": list(question_refs),
                "effective_question_ref": effective_ref,
                "temporal_event_state": "NO_EVENT_ASSERTED",
                "historical_snapshot_mutated": False,
                "affected_period": dict(_period(observed_scope)),
                "reassessment_scope": "TARGETED_TO_THIS_DECISION_DIMENSION",
                "meaning": "A condition-based reassessment plan derived from the current assessment gaps; it is not evidence that a trigger occurred.",
            })

    # Preserve source-supplied revalidation implications as structured, bounded
    # impact candidates. Text alone cannot establish that a temporal event occurred
    # or that a prior conclusion is confirmed as impacted.
    for supplied_impact in _narrative_items(
        "revalidation_impact", revalidation_implications,
        default_state="REVALIDATION_IMPLICATION_CANDIDATE",
    ):
        supplied_event_refs = list(_strs(supplied_impact.get("observed_temporal_event_refs", ())))
        supplied_impact["impact_id"] = _text(supplied_impact.get("item_id"))
        supplied_impact["event_state"] = (
            "EXPLICIT_EVENT_REFERENCE_SUPPLIED" if supplied_event_refs
            else "NO_OBSERVED_EVENT_REFERENCE_SUPPLIED"
        )
        supplied_impact["temporal_event_state"] = (
            "EVENT_REFERENCE_SUPPLIED_FOR_REVIEW" if supplied_event_refs else "NO_EVENT_ASSERTED"
        )
        supplied_impact["historical_snapshot_mutated"] = False
        supplied_impact["affected_prior_conclusion"] = supplied_impact.get("affected_prior_conclusion") or {
            "requirement_ids": list(_strs(supplied_impact.get("requirement_ids", ()))),
            "historical_snapshot_mutated": False,
            "prior_impact_confirmed": False,
        }
        supplied_impact["reassessment_scope"] = _text(
            supplied_impact.get("reassessment_scope", supplied_impact.get("impact_scope")),
            "TARGETED_TO_EXPLICITLY_LINKED_REQUIREMENTS_WHERE_RESOLVED",
        )
        supplied_impact["impact_basis"] = _text(supplied_impact.get("impact_basis")) or (
            "EXPLICIT_EVENT_REFERENCE_SUPPLIED_BUT_IMPACT_NOT_CONFIRMED" if supplied_event_refs
            else "SOURCE_SUPPLIED_REVALIDATION_CONDITION_WITHOUT_OBSERVED_EVENT"
        )
        explicit_impact_state = _text(supplied_impact.get("impact_state")).upper()
        supplied_impact["impact_state_origin"] = (
            "EXPLICIT_SOURCE_STATE" if explicit_impact_state in {
                "NO_MATERIAL_IMPACT_IDENTIFIED", "POTENTIAL_IMPACT", "CONFIRMED_IMPACT", "UNABLE_TO_DETERMINE", "NOT_EVALUATED"
            } else "CONSERVATIVE_EVENT_CONTEXT_FALLBACK" if (supplied_event_refs or supplied_impact.get("detected_change_ref") or supplied_impact.get("baseline_snapshot_id") or supplied_impact.get("detected_at") or supplied_impact.get("effective_at") or supplied_impact.get("baseline_conclusion") or supplied_impact.get("current_conclusion"))
            else "NOT_EVALUATED_OR_STATE_NOT_SUPPLIED"
        )
        supplied_impact["impact_evaluation_state"] = (
            "STATE_SUPPLIED_BY_OWNER_PROJECTION" if explicit_impact_state in {
                "NO_MATERIAL_IMPACT_IDENTIFIED", "POTENTIAL_IMPACT", "CONFIRMED_IMPACT", "UNABLE_TO_DETERMINE", "NOT_EVALUATED"
            } else "CANDIDATE_REQUIRES_IMPACT_EVALUATION" if (supplied_event_refs or supplied_impact.get("detected_change_ref") or supplied_impact.get("baseline_snapshot_id") or supplied_impact.get("detected_at") or supplied_impact.get("effective_at") or supplied_impact.get("baseline_conclusion") or supplied_impact.get("current_conclusion"))
            else "NOT_EVALUATED"
        )
        supplied_impact["impact_scope_state"] = (
            "AFFECTED_SCOPE_EXPLICITLY_LINKED" if (
                supplied_impact.get("requirement_ids") or supplied_impact.get("affected_requirement_ids") or supplied_impact.get("affected_finding_ids") or supplied_impact.get("affected_claim_refs") or supplied_impact.get("affected_dependencies")
            ) else "AFFECTED_SCOPE_NOT_ESTABLISHED"
        )
        supplied_impact["dependency_linkage_state"] = (
            "EXPLICIT_DEPENDENCY_REFERENCES_SUPPLIED" if supplied_impact.get("affected_dependencies") or supplied_impact.get("affected_claim_refs") or supplied_impact.get("affected_finding_ids")
            else "DOWNSTREAM_DEPENDENCY_LINKAGE_NOT_EXPOSED"
        )
        supplied_impact["qualification"] = _text(supplied_impact.get("qualification")) or (
            "An explicit event reference is available for review; it does not by itself confirm material impact on the prior conclusion."
            if supplied_event_refs else
            "This is a revalidation implication or configured condition, not evidence that a trigger occurred or that a historical conclusion changed."
        )
        impact_items.append(supplied_impact)

    # Trust drivers require direct lineage to the observed Registry population.
    # Aggregate counts, profile declarations and evidence-class presence alone do
    # not qualify as trust drivers.
    direct_ids_by_requirement: dict[str, list[str]] = {}
    for finding in finding_records:
        if not finding.get("requirement_ids"):
            continue
        matched = _read(finding.get("evidence_basis_detail"), "matched_registry_object_ids", default=())
        if not matched:
            continue
        for requirement_id in finding["requirement_ids"]:
            bucket = direct_ids_by_requirement.setdefault(requirement_id, [])
            for object_id in matched:
                if object_id not in bucket:
                    bucket.append(object_id)

    trust_drivers: list[dict[str, Any]] = []
    if verification_band not in limiting_bands and open_conflicts == 0:
        for req in requirement_assessments:
            if req.get("assessment_state") != "SUPPORTED":
                continue
            object_ids = direct_ids_by_requirement.get(_text(req.get("requirement_id")), [])
            if not object_ids:
                continue
            trust_drivers.append({
                "driver_id": _stable_id("CILTD", claim_ref, req.get("requirement_id")),
                "title": f"Traceable evidence for {req.get('title')}",
                "text": (
                    f"The current assessment marks {req.get('title')} as supported and links it to {len(object_ids)} Registry object(s) in the observed-scope population. "
                    "This supports traceability for the named dimension; source authority and independence require their own evidence."
                ),
                "status": "OBJECT_LINEAGE_BACKED_DIMENSION_DRIVER",
                "display_summary": f"{req.get('title')}: object-level Registry references support traceability for this assessed dimension.",
                "trust_driver_basis": {
                    "property": "OBJECT_LEVEL_TRACEABILITY",
                    "matched_registry_object_count": len(object_ids),
                    "matched_registry_object_ids": list(object_ids),
                    "not_established_by_this_driver": ["SOURCE_AUTHORITY", "INDEPENDENT_CORROBORATION", "WHOLE_CLAIM_SUFFICIENCY"],
                },
                "question_refs": list(question_refs),
                "effective_question_ref": effective_ref,
                "requirement_ids": [req["requirement_id"]],
                "observed_evidence_types": list(req.get("observed_evidence_types", ())),
                "analytical_refs": list(req.get("analytical_refs", ())),
                "matched_registry_object_ids": object_ids,
                "qualification": "Object-level linkage supports traceability only. It does not independently prove source authority, independent corroboration, or the whole claim assertion.",
            })

    # Only evidence-backed relationship edges belong in the observed dependency
    # list. Unmatched legacy graph edges remain counted as candidates, not rendered
    # as twenty nearly-identical pseudo-relationships.
    dependency_items: list[dict[str, Any]] = []
    declared_relationship_items: list[dict[str, Any]] = []
    relationship_candidates: list[dict[str, Any]] = []
    subsystem_dependency_count = 0
    explicit_analytical_link_count = 0
    candidate_analytical_link_count = 0
    configured_analytical_gap_count = 0
    source_metric_context_link_count = 0
    decision_assessment_link_count = 0
    seen_relationship_keys: set[tuple[str, str, str, tuple[str, ...]]] = set()
    for edge in relationships:
        raw = _mapping(edge)
        source = _text(raw.get("source"), "SOURCE")
        relation = _text(raw.get("relationship"), "RELATED_TO")
        target = _text(raw.get("target"), "TARGET")
        refs = _strs(raw.get("evidence_basis"))
        exact_ids = tuple(ref for ref in refs if ref in registry_ids)
        basis = _text(raw.get("basis"), "UNSPECIFIED")
        group = _text(raw.get("relationship_group")).upper()
        basis_kind = _text(raw.get("basis_kind")).upper()
        state = _text(raw.get("state"), "NOT_ESTABLISHED").upper()

        # Ownership / calculation-pipeline links are architecture context, not
        # unresolved real-world dependencies. Keep their count, not as lineage
        # failures.
        if group == "PROCESSING_LINEAGE":
            subsystem_dependency_count += 1
            continue

        # The governed question-to-requirement projection below already emits
        # this contract relationship. Re-counting its absent Registry IDs as
        # unresolved entity lineage was a source of noisy candidate totals.
        if group == "DECISION_ASSESSMENT" or basis_kind == "DECISION_DIMENSION_ASSESSMENT":
            decision_assessment_link_count += 1
            continue

        # Analytical bindings, legacy candidates, configured gaps and declared
        # source context are valid typed relationships even when they have no
        # Registry object edge. Keep them visible with an honest non-object
        # lineage state instead of either hiding them or labelling them as
        # object-level dependencies.
        typed_non_object_group = group in {
            "ANALYTICAL_INPUT", "ANALYTICAL_CANDIDATE", "ANALYTICAL_INPUT_GAP", "SOURCE_METRIC_CONTEXT"
        }
        if typed_non_object_group:
            association_basis = _text(raw.get("association_basis") or raw.get("basis"), "NOT_ESTABLISHED").upper()
            if group == "ANALYTICAL_INPUT" and state == "ESTABLISHED" and association_basis in {
                "EXPLICIT_PROFILE_METRIC_KEY", "EXPLICIT_OUTPUT_DIMENSION_MAPPING"
            } and _text(raw.get("output_state")).upper() == "COMPUTED":
                evidence_state = "EXPLICIT_PROFILE_ANALYTICAL_BINDING"
                display_group = "DECLARED_ANALYTICAL_DEPENDENCY"
                explicit_analytical_link_count += 1
                boundary = "An exact profile/engine binding establishes which output informs this decision dimension; it does not establish that the metric's inputs, population, period, verification or evidence are sufficient."
            elif group == "ANALYTICAL_CANDIDATE":
                evidence_state = "CANDIDATE_NOT_ESTABLISHED"
                display_group = "ANALYTICAL_CANDIDATE"
                candidate_analytical_link_count += 1
                boundary = "A legacy semantic-term association is a candidate only. Bind the decision dimension to an exact governed output key before treating it as an established dependency."
            elif group == "ANALYTICAL_INPUT_GAP":
                evidence_state = "CONFIGURED_OUTPUT_NOT_COMPUTED"
                display_group = "ANALYTICAL_INPUT_GAP"
                configured_analytical_gap_count += 1
                boundary = "The output association is configured, but this edge does not establish that the requested output was computed or supports the decision."
            else:
                evidence_state = "SOURCE_REPORTED_CONTEXT_ONLY"
                display_group = "SOURCE_METRIC_CONTEXT"
                source_metric_context_link_count += 1
                boundary = "A source-submitted observation can provide context, but this mapping does not make it a TTL-computed result or prove independent verification, eligibility or sufficiency."
            relation_item = {
                **raw,
                "dependency_id": _stable_id("CILDECL", claim_ref, source, relation, target, basis, state),
                "title": _text(raw.get("relationship_label"), f"{source} {relation.replace('_', ' ').lower()} {target}"),
                "source": source,
                "relationship": relation,
                "target": target,
                "dependency_kind": display_group,
                "relationship_group": display_group,
                "display_summary": _text(raw.get("what_it_establishes"), f"{source} {relation.replace('_', ' ').lower()} {target}") + " " + boundary,
                "question_refs": list(question_refs),
                "effective_question_ref": effective_ref,
                "matched_registry_object_ids": list(exact_ids),
                "provided_reference_tokens": list(refs),
                "reference_resolution_state": "EXACT_REGISTRY_OBJECTS_MATCHED" if exact_ids else (raw.get("reference_resolution_state") or "NO_CANONICAL_REGISTRY_REFERENCE_RESOLVED"),
                "relationship_evidence_state": evidence_state,
                "basis": basis,
                "qualification": boundary,
                "object_level_lineage_established": False,
            }
            declared_relationship_items.append(relation_item)
            # Preserve unresolved reference tokens as distinct diagnostics. Do not
            # treat semantic class labels as Registry IDs, and do not lose a
            # source/metric context link merely because its evidence token failed
            # to resolve. Each unresolved token remains a candidate, not lineage.
            semantic_classes = set(_strs(raw.get("evidence_class_basis")))
            for reference_token in refs:
                if reference_token in registry_ids or reference_token in semantic_classes:
                    continue
                candidate_key = (source.strip().lower(), "declares input reference", reference_token.strip().lower(), ())
                if not any((x["source"].lower(), x["relationship"].lower(), x["target"].lower(), ()) == candidate_key for x in relationship_candidates):
                    relationship_candidates.append({
                        "source": source,
                        "relationship": "DECLARES_INPUT_REFERENCE",
                        "target": reference_token,
                        "basis": basis,
                        "basis_kind": basis_kind or None,
                        "provided_reference_tokens": [reference_token],
                        "reference_resolution_state": "REFERENCE_NOT_RESOLVED_TO_CANONICAL_REGISTRY_OBJECT",
                        "relationship_evidence_state": "NOT_ESTABLISHED_BY_OBJECT_LEVEL_LINEAGE",
                        "what_it_does_not_establish": "The analytical/source-context association is represented separately, but this input token did not resolve to a canonical Registry object in the current claim scope.",
                    })
            continue

        key = (source.strip().lower(), relation.strip().lower(), target.strip().lower(), exact_ids)
        if not exact_ids:
            candidate_key = (source.strip().lower(), relation.strip().lower(), target.strip().lower(), ())
            if not any((x["source"].lower(), x["relationship"].lower(), x["target"].lower(), ()) == candidate_key for x in relationship_candidates):
                relationship_candidates.append({
                    "source": source,
                    "relationship": relation,
                    "target": target,
                    "basis": basis,
                    "basis_kind": basis_kind or None,
                    "provided_reference_tokens": list(refs),
                    "reference_resolution_state": raw.get("reference_resolution_state"),
                    "relationship_evidence_state": "NOT_ESTABLISHED_BY_OBJECT_LEVEL_LINEAGE",
                    "what_it_does_not_establish": _text(raw.get("what_it_does_not_establish"), "The provided reference did not resolve to a canonical Registry object in the current claim scope."),
                })
            continue
        if key in seen_relationship_keys:
            continue
        seen_relationship_keys.add(key)
        dependency_items.append({
            **raw,
            "dependency_id": _stable_id("CILDEP", claim_ref, source, relation, target, basis, *exact_ids),
            "title": f"{source} {relation.replace('_', ' ').lower()} {target}",
            "source": source,
            "relationship": relation,
            "target": target,
            "dependency_kind": "EVIDENCE_BACKED_CLAIM_RELATIONSHIP",
            "display_summary": f"{source} {relation.replace('_', ' ').lower()} {target}; object-level lineage is matched, but relationship meaning and temporal validity still require source interpretation.",
            "relationship_summary": {
                "source_entity": source,
                "relationship_type": relation,
                "target_entity": target,
                "matched_registry_object_ids": list(exact_ids),
                "basis": basis,
                "effective_from": raw.get("effective_from", raw.get("period_start")),
                "effective_to": raw.get("effective_to", raw.get("period_end")),
            },
            "question_refs": list(question_refs),
            "effective_question_ref": effective_ref,
            "matched_registry_object_ids": list(exact_ids),
            "relationship_evidence_state": "OBJECT_LEVEL_EVIDENCE_LINKED",
            "basis": basis,
            "qualification": "Object-level lineage is present; the meaning and temporal validity of the relationship still depend on the source record and applicable profile rule.",
        })

    configured_relationship_families = []
    seen_families: set[str] = set()
    for family in _strs(_read(_read(profile, "contract"), "relationship_families", default=())):
        family_norm = re.sub(r"[^a-z0-9]+", " ", family.lower()).strip()
        if not family_norm or family_norm in seen_families:
            continue
        seen_families.add(family_norm)
        configured_relationship_families.append({
            "relationship_family_id": f"CIL.{claim_type}.RELATIONSHIP.{_stable_id('F', family)[2:]}",
            "relationship_family": family,
            "title": family.replace("_", " ").replace("-", " ").title(),
            "status": "CONFIGURED_NOT_OBSERVED",
            "question_refs": list(question_refs),
            "meaning": f"The {claim_type.title().replace('_', ' ')} profile calls for this dependency family to be evaluated. No evidence-backed real-world edge is established by the family declaration alone.",
        })

    sections: dict[str, Any] = {}
    values: dict[str, tuple[list[dict[str, Any]], str]] = {
        "key_findings": (key_findings, "No finding record was materialized. This does not prove the assertion is false or true."),
        "strengths": (strengths_items, "No requirement met the current support gate for a supporting finding. This does not establish that supportive evidence is absent; review the requirement assessments and mapped evidence population."),
        "evidence_timeline": (timeline_items, "No eligible Registry record with explicit event/observation time or an evidence period, and no explicit Temporal Trust event, was supplied. This is not proof that no event occurred."),
        "weaknesses_limitations": (limitations_items, "No structured limitation was emitted by this projection. This is not a completeness conclusion; check requirement applicability, evidence representation, eligibility, conflicts, freshness and upstream limitations."),
        "observed_risks": (risk_items, "No adverse signal met the current evidence and classification threshold. Missing evidence or an unresolved limitation is not, by itself, an observed risk event."),
        "observed_controls": (control_items, "No control observation met the current evidence-linkage threshold. This does not mean the institution has no controls; control design, implementation, operation, testing and effectiveness are not inferred from policy declarations."),
        "revalidation_impact": (impact_items, "No explicit Temporal Trust impact assessment was supplied for this projection. Configured revalidation conditions are not evidence that a change occurred or affected a prior conclusion."),
        "trust_drivers": (trust_drivers, "No dimension-level driver met the current evidence, verification and conflict guards. This is not a finding that trust is absent; profile declarations and aggregate Registry counts alone cannot establish trust."),
        "revalidation_triggers": (configured_triggers, "No revalidation trigger was configured by the active claim profile. A trigger configuration is distinct from an observed event and does not itself establish impact."),
        "relationship_dependencies": (dependency_items + declared_relationship_items + [{"item_id": item["relationship_family_id"], "title": item["title"], "text": item["meaning"], **item} for item in configured_relationship_families], "No evidence-backed relationship edge, explicit analytical binding, source-context link or configured relationship family was supplied."),
    }
    for key, title in SECTION_ORDER:
        items, empty_state = values[key]
        section_descriptions = {
            "key_findings": "Prioritized requirement-linked conclusions. Each item states what its named requirement establishes, contradicts or leaves unresolved; a requirement finding is not automatically a verdict on the whole claim.",
            "strengths": "Only dimensions that pass the current support gate, with the exact supported proposition, observed evidence classes, available object lineage and explicit reliance boundary.",
            "evidence_timeline": "Chronological Registry observations and explicit Temporal Trust events. Event time, observation time, evidence periods and ingestion time remain distinct; sequence alone does not establish causation.",
            "weaknesses_limitations": "Root-cause grouped constraints, preserving requirement-level impact and distinguishing missing representation, unknown eligibility, ineligibility, conflict, staleness and insufficiency.",
            "observed_risks": "Adverse signals supported by the evaluated evidence, with signal class, source basis, uncertainty and potential consequence. A gap or unsupported assertion alone is not a confirmed risk event.",
            "observed_controls": "Control observations classified across design, implementation, operation, testing and effectiveness; only the stages actually supported by evidence are described as established.",
            "revalidation_impact": "Previously assessed conclusions and their explicit baseline/current-state impact evidence. Candidate changes, configured conditions and confirmed impact remain separate states.",
            "trust_drivers": "Evidence and process characteristics that pass the current verification/conflict guard, with exact support basis and bounded reliance. Aggregate population counts do not qualify.",
            "revalidation_triggers": "Configured reassessment rules, their source and their event-observation status. Configuration must never be presented as an event that has occurred.",
            "relationship_dependencies": "Object-lineage-backed relationships plus distinct configured dependency families; profile families are not observed real-world edges.",
        }
        section_purpose = {
            "key_findings": "Prioritized outcomes: what the assessed evidence supports, contradicts or leaves unresolved.",
            "strengths": "Claim-specific propositions supported within a named requirement, with reliance boundaries and direct evidence links where available.",
            "evidence_timeline": "Traceable sequence of eligible evidence observations and explicitly supplied temporal events, with timezone quality and coverage limitations.",
            "weaknesses_limitations": "Root-cause grouped limitations with the affected requirements preserved individually.",
            "observed_risks": "Evidenced adverse signals and their uncertainty; unsupported text remains a review candidate.",
            "observed_controls": "Control evidence classified by what is actually established; design and operating effectiveness are not presumed.",
            "revalidation_impact": "Previously assessed requirements that may need targeted reassessment; no historical snapshot is changed.",
            "trust_drivers": "Evidence and process properties that support bounded reliance, with explicit non-claims.",
            "revalidation_triggers": "Configured conditions separated from observed temporal events.",
            "relationship_dependencies": "Object-lineage-backed relationships separated from configured families and unresolved candidates.",
        }
        sections[key] = {
            "section_schema_version": CONTRACT_VERSION,
            "section_key": key,
            "title": title,
            "description": section_descriptions[key],
            "purpose": section_purpose[key],
            "display_variant": key,
            "state": "MATERIALIZED" if items else "NO_QUALIFYING_ITEMS",
            "item_count": len(items),
            "items": items,
            "empty_state_explanation": None if items else empty_state,
            **({
                "timeline_summary": timeline_summary,
                "composite_snapshot_id": snapshot_id,
                "snapshot_context": snapshot_context,
                "display_timezone": _read(observed_scope, "display_timezone"),
                "declared_period": _period(declared_scope),
                "observed_evidence_period": _period(observed_scope),
                "temporal_semantics": {
                    "source_event_time": "Time the source says an event occurred or took effect.",
                    "source_observation_time": "Time the source observed or reported the state.",
                    "evidence_period": "Interval represented by a record or metric.",
                    "ingested_at": "When TTL received or registered the record; never substituted for event time.",
                    "unknown_timezone": "TIMEZONE_NOT_PROVIDED_BY_SOURCE must not be silently interpreted as UTC or workspace-local time.",
                },
            } if key == "evidence_timeline" else {}),
            **({
                "evidence_backed_edge_count": len(dependency_items),
                "explicit_analytical_link_count": explicit_analytical_link_count,
                "candidate_analytical_link_count": candidate_analytical_link_count,
                "configured_analytical_gap_count": configured_analytical_gap_count,
                "source_metric_context_link_count": source_metric_context_link_count,
                "decision_assessment_link_count": decision_assessment_link_count,
                "unresolved_candidate_edge_count": len(relationship_candidates),
                "subsystem_dependency_count": subsystem_dependency_count,
                "configured_family_count": len(configured_relationship_families),
                "display_boundary": "Object-level dependencies, explicit analytical bindings, source-reported context and unresolved Registry references are separate relationship states; only exact Registry IDs count as object-level lineage.",
            } if key == "relationship_dependencies" else {}),
        }

    # Canonical claim graph. Edges use stable internal node IDs and record their
    # establishment basis. Profile declarations are not treated as observed
    # relationships, and candidate edges stay explicitly unresolved.
    graph_node_limit = 2500
    graph_edge_limit = 5000
    graph_nodes_by_id: dict[str, dict[str, Any]] = {}
    graph_edges: list[RelationshipEdgeRecord] = []
    graph_omitted_nodes = 0
    graph_omitted_edges = 0

    def add_graph_node(
        node_id: str, node_type: str, label: str, *, status: str = "OBSERVED_OR_DECLARED",
        registry_object_id: str | None = None, detail: Mapping[str, Any] | None = None,
    ) -> bool:
        nonlocal graph_omitted_nodes
        if node_id in graph_nodes_by_id:
            return True
        if len(graph_nodes_by_id) >= graph_node_limit:
            graph_omitted_nodes += 1
            return False
        node = {
            "node_id": node_id, "node_type": node_type, "label": label, "status": status,
            "claim_ref": claim_ref, "question_refs": list(question_refs),
            "composite_snapshot_id": snapshot_id,
        }
        if registry_object_id and registry_object_id in registry_ids:
            node["registry_object_id"] = registry_object_id
        if detail:
            node["detail"] = dict(detail)
        graph_nodes_by_id[node_id] = node
        return True

    def add_graph_edge(
        source_node_id: str, target_node_id: str, relationship_type: str, *,
        status: str, basis: str, registry_object_ids: Sequence[str] = (),
        qualification: str | None = None, edge_id: str | None = None,
    ) -> None:
        nonlocal graph_omitted_edges
        if source_node_id not in graph_nodes_by_id or target_node_id not in graph_nodes_by_id:
            return
        if len(graph_edges) >= graph_edge_limit:
            graph_omitted_edges += 1
            return
        exact_ids = list(dict.fromkeys(ref for ref in registry_object_ids if ref in registry_ids))
        graph_edges.append({
            "edge_id": edge_id or _stable_id("CILG", claim_ref, source_node_id, target_node_id, relationship_type, basis, *exact_ids),
            "source_node_id": source_node_id,
            "target_node_id": target_node_id,
            "relationship_type": relationship_type,
            "status": status,
            "basis": basis,
            "matched_registry_object_ids": exact_ids,
            "qualification": qualification,
            "claim_ref": claim_ref,
            "question_refs": list(question_refs),
            "composite_snapshot_id": snapshot_id,
        })

    claim_node_id = claim_ref
    add_graph_node(claim_node_id, "CLAIM", f"{claim_type.replace('_', ' ').title()} claim", detail={
        "claim_id": claim_id, "version_number": version_number,
        "composite_snapshot_id": snapshot_id, "snapshot_context": snapshot_context,
    })
    add_graph_node(effective_ref, "DECISION_QUESTION", effective_question, status="EFFECTIVE_QUESTION")
    if snapshot_id:
        snapshot_node_id = f"SNAPSHOT:{snapshot_id}"
        add_graph_node(
            snapshot_node_id, "ASSESSMENT_SNAPSHOT", "Materialized claim assessment snapshot",
            status="CANONICAL_MATERIALIZED_SNAPSHOT",
            detail={"composite_snapshot_id": snapshot_id, "claim_id": claim_id, "version_number": version_number},
        )
        add_graph_edge(
            claim_node_id, snapshot_node_id, "MATERIALIZED_AS", status="EXACT_SNAPSHOT_CONTEXT",
            basis="CLAIM_MATERIALIZATION_CANONICAL_COMPOSITE_SNAPSHOT_ID",
            qualification="This node identifies the exact materialized claim snapshot used to build the projection.",
        )
    add_graph_edge(
        claim_node_id, effective_ref, "HAS_EFFECTIVE_QUESTION", status="DECLARED_CLAIM_CONTEXT",
        basis="CLAIM_INTELLIGENCE_QUESTION_CONTRACT",
        qualification="This edge describes the claim's governed question, not an evidence-supported factual relationship.",
    )

    requirement_nodes: dict[str, str] = {}
    for requirement in requirement_assessments:
        requirement_id = _text(requirement.get("requirement_id"))
        if not requirement_id:
            continue
        requirement_nodes[requirement_id] = requirement_id
        add_graph_node(
            requirement_id, "REQUIREMENT", _text(requirement.get("title"), requirement_id),
            status=_text(requirement.get("assessment_state"), "NOT_EVALUATED"),
            detail={
                "applicability_state": requirement.get("applicability_state"),
                "evidence_state": requirement.get("evidence_state"),
                "expected_evidence_types": requirement.get("expected_evidence_types", []),
                "observed_evidence_types": requirement.get("observed_evidence_types", []),
            },
        )
        add_graph_edge(
            effective_ref, requirement_id, "ASSESSES_REQUIREMENT", status="PROFILE_REQUIREMENT_LINK",
            basis="VERSIONED_CLAIM_TYPE_PROFILE",
            qualification="The profile declares this requirement for evaluation; this edge does not show that the requirement is satisfied.",
        )

    # Source metric nodes are projected only from the existing governed inventory.
    # A disclosed source-reported value is not promoted to independent verification,
    # and an exact Registry ID is not considered an established metric link if scope state conflicts.
    source_metric_node_by_evidence_id: dict[str, str] = {}
    source_metric_nodes_by_native_key: dict[str, list[str]] = {}
    source_metric_node_by_explicit_ref: dict[str, str] = {}
    source_metric_registry_link_count = 0
    source_metric_unresolved_reference_count = 0
    source_metric_conflicted_count = 0
    for metric in metric_inventory_items[:1000]:
        evidence_id = _text(metric.get("evidence_id"))
        native_key = _text(metric.get("native_key"))
        source_system = _text(metric.get("source_system_id"))
        period_start = _text(metric.get("period_start"))
        period_end = _text(metric.get("period_end"))
        scope_eligible = metric.get("scope_eligible") is True
        value_disclosed = metric.get("value_disclosed") is True
        exact_registry_match = bool(evidence_id and evidence_id in registry_ids)
        scope_conflict = exact_registry_match and not scope_eligible
        if scope_conflict:
            metric_status = "CONFLICTED_SCOPE_STATE"
            source_metric_conflicted_count += 1
        elif exact_registry_match and scope_eligible:
            metric_status = _text(metric.get("claim_disposition"), "SOURCE_REPORTED_METRIC")
        elif evidence_id:
            metric_status = "REGISTRY_REFERENCE_NOT_IN_ELIGIBLE_SCOPE"
            source_metric_unresolved_reference_count += 1
        else:
            metric_status = "REGISTRY_REFERENCE_NOT_SUPPLIED"
            source_metric_unresolved_reference_count += 1
        metric_identity = evidence_id or _stable_id(
            "CIL-SOURCE-METRIC", claim_ref, native_key, source_system,
            metric.get("source_schema_version"), period_start, period_end, metric.get("reported_at"),
        )
        metric_node_id = f"SOURCE_METRIC:{metric_identity}"
        metric_label = _text(metric.get("label"), native_key.replace("_", " ").title() if native_key else "Source-reported metric")
        metric_detail = {
            "evidence_id": evidence_id or None,
            "native_key": native_key or None,
            "source_system_id": metric.get("source_system_id"),
            "source_adapter_family": metric.get("source_adapter_family"),
            "source_schema_version": metric.get("source_schema_version"),
            "source_environment": metric.get("source_environment"),
            "source_reported_value": metric.get("source_reported_value") if value_disclosed else None,
            "value_disclosed": value_disclosed,
            "source_reported_unit": metric.get("source_reported_unit"),
            "source_reported_currency": metric.get("source_reported_currency"),
            "quantity_dimension": metric.get("quantity_dimension"),
            "metric_definition_id": metric.get("metric_definition_id"),
            "period_semantics": metric.get("period_semantics"),
            "period_start": metric.get("period_start"),
            "period_end": metric.get("period_end"),
            "reported_at": metric.get("reported_at"),
            "methodology_name": metric.get("methodology_name"),
            "methodology_version": metric.get("methodology_version"),
            "input_basis": metric.get("input_basis"),
            "input_references": list(_strs(metric.get("input_references", ()))),
            "scope_status": metric.get("scope_status"),
            "scope_eligible": scope_eligible,
            "mapping_status": metric.get("mapping_status"),
            "mapping_reason": metric.get("mapping_reason"),
            "mapping_version": metric.get("mapping_version"),
            "mapping_fingerprint": metric.get("mapping_fingerprint"),
            "claim_disposition": metric.get("claim_disposition"),
            "eligible_for_claim": metric.get("eligible_for_claim") is True,
            "matched_requirements": list(_strs(metric.get("matched_requirements", ()))),
            "exclusion_reasons": list(_strs(metric.get("exclusion_reasons", ()))),
            "source_reported_not_independently_verified": metric.get("source_reported_not_independently_verified") is True,
            "linkage_state": (
                "EXACT_REGISTRY_OBJECT_LINKED" if exact_registry_match and scope_eligible else
                "CONFLICTED_REGISTRY_AND_SCOPE_STATE" if scope_conflict else
                "REGISTRY_REFERENCE_NOT_IN_ELIGIBLE_SCOPE" if evidence_id else
                "REGISTRY_REFERENCE_NOT_SUPPLIED"
            ),
        }
        add_graph_node(
            metric_node_id, "SOURCE_METRIC", metric_label, status=metric_status,
            registry_object_id=evidence_id if exact_registry_match and scope_eligible else None,
            detail=metric_detail,
        )
        if evidence_id:
            source_metric_node_by_evidence_id[evidence_id] = metric_node_id
            source_metric_node_by_explicit_ref[evidence_id] = metric_node_id
        if native_key:
            source_metric_nodes_by_native_key.setdefault(native_key, []).append(metric_node_id)
            source_metric_node_by_explicit_ref[metric_node_id] = metric_node_id
            source_metric_node_by_explicit_ref[native_key] = metric_node_id if len(source_metric_nodes_by_native_key[native_key]) == 1 else ""
        if exact_registry_match and scope_eligible:
            evidence_node_id = f"REGISTRY:{evidence_id}"
            if evidence_node_id not in graph_nodes_by_id:
                timeline_item = timeline_by_registry_id.get(evidence_id, {})
                add_graph_node(
                    evidence_node_id, "REGISTRY_EVIDENCE", _text(timeline_item.get("title"), "Registry evidence record"),
                    status="IN_ELIGIBLE_OBSERVED_SCOPE", registry_object_id=evidence_id,
                    detail={"evidence_type": timeline_item.get("evidence_type")},
                )
            add_graph_edge(
                evidence_node_id, metric_node_id, "REPORTS_METRIC", status="EXACT_OBJECT_LINEAGE",
                basis="SOURCE_METRIC_INVENTORY_EXACT_EVIDENCE_ID",
                registry_object_ids=(evidence_id,),
                qualification="The metric inventory and eligible Registry scope share this exact evidence identifier. The reported metric remains source-reported unless independently verified.",
            )
            source_metric_registry_link_count += 1
        elif scope_conflict:
            # Exact identifiers with contradictory scope state must not be represented as established lineage.
            source_node_id = f"REGISTRY:{evidence_id}"
            if source_node_id not in graph_nodes_by_id:
                add_graph_node(source_node_id, "REGISTRY_EVIDENCE", "Registry evidence with conflicting scope state", status="SCOPE_STATE_CONFLICT", registry_object_id=evidence_id)
            add_graph_edge(
                metric_node_id, source_node_id, "REFERENCES_REGISTRY_OBJECT", status="CONFLICTED_STATE_RECONCILIATION_REQUIRED",
                basis="EXACT_EVIDENCE_ID_WITH_CONFLICTING_SCOPE_ELIGIBILITY",
                qualification="The inventory and eligible scope disagree about scope eligibility. This is surfaced as a conflict, not treated as eligible metric lineage.",
            )

    # Follow explicit source-metric input references only. Unknown references remain visible as unresolved candidates.
    for metric in metric_inventory_items[:1000]:
        evidence_id = _text(metric.get("evidence_id"))
        metric_node_id = source_metric_node_by_evidence_id.get(evidence_id) if evidence_id else None
        if not metric_node_id:
            native_key = _text(metric.get("native_key"))
            matches = source_metric_nodes_by_native_key.get(native_key, ())
            metric_node_id = matches[0] if len(matches) == 1 else None
        if not metric_node_id:
            continue
        for input_ref in _strs(metric.get("input_references", ())):
            if input_ref in source_metric_node_by_evidence_id:
                input_node_id = source_metric_node_by_evidence_id[input_ref]
                add_graph_edge(
                    metric_node_id, input_node_id, "DERIVED_FROM", status="EXACT_OBJECT_LINEAGE",
                    basis="EXPLICIT_SOURCE_METRIC_INPUT_REFERENCE",
                    registry_object_ids=(input_ref,) if input_ref in registry_ids else (),
                    qualification="Direction is from the reported result toward its explicitly declared input. The edge records source-declared derivation, not independent validation.",
                )
            elif input_ref in registry_ids:
                input_node_id = f"REGISTRY:{input_ref}"
                if input_node_id not in graph_nodes_by_id:
                    timeline_item = timeline_by_registry_id.get(input_ref, {})
                    add_graph_node(input_node_id, "REGISTRY_EVIDENCE", _text(timeline_item.get("title"), "Registry evidence record"), status="IN_ELIGIBLE_OBSERVED_SCOPE", registry_object_id=input_ref)
                add_graph_edge(
                    metric_node_id, input_node_id, "DERIVED_FROM", status="EXACT_OBJECT_LINEAGE",
                    basis="EXPLICIT_SOURCE_METRIC_INPUT_REFERENCE",
                    registry_object_ids=(input_ref,),
                    qualification="Direction is from the reported result toward its explicitly declared Registry input. The source-declared relationship is not independent validation.",
                )
            elif input_ref in source_metric_node_by_explicit_ref and source_metric_node_by_explicit_ref[input_ref]:
                input_node_id = source_metric_node_by_explicit_ref[input_ref]
                if input_node_id != metric_node_id:
                    add_graph_edge(
                        metric_node_id, input_node_id, "DERIVED_FROM", status="EXPLICIT_INPUT_REFERENCE_MATCHED",
                        basis="EXPLICIT_SOURCE_METRIC_INPUT_REFERENCE",
                        qualification="The source inventory explicitly named this metric input. The relationship is source-declared and is not independently verified.",
                    )
            else:
                unresolved_id = f"METRIC_INPUT_CANDIDATE:{_stable_id('CILMI', claim_ref, metric_node_id, input_ref)}"
                add_graph_node(unresolved_id, "UNRESOLVED_RELATIONSHIP_ENDPOINT", input_ref, status="EXPLICIT_METRIC_INPUT_REFERENCE_UNRESOLVED", detail={"input_reference": input_ref})
                add_graph_edge(
                    metric_node_id, unresolved_id, "DERIVED_FROM", status="UNRESOLVED_CANDIDATE_NOT_ESTABLISHED",
                    basis="EXPLICIT_SOURCE_METRIC_INPUT_REFERENCE_NOT_RESOLVED",
                    qualification="The source explicitly names this input, but it does not resolve to an exact Registry object or unique metric in this claim projection.",
                )

    for finding in finding_records:
        finding_id = _text(finding.get("finding_id"))
        if not finding_id:
            continue
        add_graph_node(
            finding_id, "KEY_FINDING", _text(finding.get("title"), "Claim finding"),
            status=_text(finding.get("status"), "NOT_DETERMINED"),
            detail={
                "materiality": finding.get("materiality"),
                "finding_type": finding.get("finding_type"),
                "evidence_reference_granularity": _read(_read(finding, "evidence_basis_detail"), "reference_granularity"),
            },
        )
        for requirement_id in _strs(finding.get("requirement_ids", ())):
            if requirement_id in requirement_nodes:
                add_graph_edge(
                    requirement_id, finding_id, "HAS_FINDING", status="EXPLICIT_REQUIREMENT_LINKAGE",
                    basis="FINDING_REQUIREMENT_IDS",
                    qualification="The finding is explicitly linked to this requirement in the materialized CIL projection.",
                )
        explicit_metric_refs = _strs(finding.get("analytical_refs", finding.get("metric_refs", ())))
        for metric_ref in explicit_metric_refs:
            metric_node_id = source_metric_node_by_evidence_id.get(metric_ref)
            if not metric_node_id:
                metric_node_id = source_metric_node_by_explicit_ref.get(metric_ref)
            if metric_node_id:
                add_graph_edge(
                    finding_id, metric_node_id, "DERIVED_FROM", status="EXPLICIT_INPUT_REFERENCE_MATCHED",
                    basis="FINDING_EXPLICIT_ANALYTICAL_REFERENCE",
                    qualification="The finding explicitly references this metric. This linkage records the declared analytical basis and does not independently validate the metric.",
                )
            else:
                unresolved_id = f"FINDING_METRIC_CANDIDATE:{_stable_id('CILFMR', claim_ref, finding_id, metric_ref)}"
                add_graph_node(unresolved_id, "UNRESOLVED_RELATIONSHIP_ENDPOINT", metric_ref, status="EXPLICIT_ANALYTICAL_REFERENCE_UNRESOLVED", detail={"analytical_reference": metric_ref})
                add_graph_edge(
                    finding_id, unresolved_id, "DERIVED_FROM", status="UNRESOLVED_CANDIDATE_NOT_ESTABLISHED",
                    basis="FINDING_EXPLICIT_ANALYTICAL_REFERENCE_NOT_RESOLVED",
                    qualification="The finding names this analytical reference, but it does not resolve to an exact source-metric record in the current projection.",
                )
        basis_detail = finding.get("evidence_basis_detail") if isinstance(finding.get("evidence_basis_detail"), Mapping) else {}
        exact_ids = [ref for ref in _strs(basis_detail.get("matched_registry_object_ids", ())) if ref in registry_ids]
        for registry_object_id in exact_ids:
            timeline_item = timeline_by_registry_id.get(registry_object_id, {})
            evidence_node_id = f"REGISTRY:{registry_object_id}"
            if add_graph_node(
                evidence_node_id, "REGISTRY_EVIDENCE", _text(timeline_item.get("title"), "Registry evidence record"),
                status="IN_ELIGIBLE_OBSERVED_SCOPE", registry_object_id=registry_object_id,
                detail={"evidence_type": timeline_item.get("evidence_type")},
            ):
                add_graph_edge(
                    evidence_node_id, finding_id, "EVIDENCE_BASIS_FOR", status="OBJECT_LEVEL_REFERENCE_MATCHED",
                    basis="EXACT_REGISTRY_OBJECT_ID_MATCH", registry_object_ids=(registry_object_id,),
                    qualification="An exact object reference is present in the finding's evidence basis. This alone does not prove evidence sufficiency, causation or independent corroboration.",
                )

    # Timeline nodes share exact Registry IDs with the evidence graph. Events
    # without an exact Registry object match remain visible in the timeline but
    # do not create an evidence lineage edge. Cap graph expansion independently.
    for timeline_item in timeline_items[:500]:
        event_id = _text(timeline_item.get("event_id"))
        if not event_id:
            continue
        event_node_id = f"EVENT:{event_id}"
        if not add_graph_node(
            event_node_id, "TIMELINE_EVENT", _text(timeline_item.get("title"), "Timeline observation"),
            status=_text(timeline_item.get("status"), "NOT_DETERMINED"),
            registry_object_id=_text(timeline_item.get("registry_object_id")) or None,
            detail={
                "temporal_basis": timeline_item.get("temporal_basis"),
                "source_event_time": timeline_item.get("source_event_time"),
                "source_observed_at": timeline_item.get("source_observed_at"),
                "evidence_period_start": timeline_item.get("evidence_period_start"),
                "evidence_period_end": timeline_item.get("evidence_period_end"),
                "timezone_state": timeline_item.get("source_event_timezone_state"),
                "event_id": event_id,
                "requirement_ids": list(_strs(timeline_item.get("requirement_ids", ()))),
            },
        ):
            continue
        for requirement_id in _strs(timeline_item.get("requirement_ids", ())):
            if requirement_id in requirement_nodes:
                add_graph_edge(
                    event_node_id, requirement_id, "OBSERVED_AT", status="EXPLICIT_REQUIREMENT_LINKAGE",
                    basis="TIMELINE_EXPLICIT_REQUIREMENT_IDS",
                    registry_object_ids=_strs(timeline_item.get("matched_registry_object_ids", ())),
                    qualification="The timeline event carries an explicit claim-requirement reference; this does not imply that the requirement is satisfied.",
                )
        registry_object_id = _text(timeline_item.get("registry_object_id"))
        if registry_object_id and registry_object_id in registry_ids:
            evidence_node_id = f"REGISTRY:{registry_object_id}"
            if evidence_node_id not in graph_nodes_by_id:
                add_graph_node(
                    evidence_node_id, "REGISTRY_EVIDENCE", _text(timeline_item.get("title"), "Registry evidence record"),
                    status="IN_ELIGIBLE_OBSERVED_SCOPE", registry_object_id=registry_object_id,
                    detail={"evidence_type": timeline_item.get("evidence_type")},
                )
            add_graph_edge(
                evidence_node_id, event_node_id, "OBSERVED_AS", status="EXACT_OBJECT_LINEAGE",
                basis="TIMELINE_EVENT_REGISTRY_OBJECT_ID", registry_object_ids=(registry_object_id,),
                qualification="The timeline event is a projection of this Registry object; chronology alone does not establish a causal relationship.",
            )

    # The graph includes the major intelligence section objects as first-class nodes.
    # Each relationship below is added only from explicit requirement/finding references.
    section_node_specs = (
        (strengths_items, "SUPPORTING_FINDING", "item_id", "title"),
        (limitations_items, "LIMITATION", "item_id", "title"),
        (risk_items, "OBSERVED_RISK", "item_id", "title"),
        (control_items, "OBSERVED_CONTROL", "item_id", "title"),
        (configured_triggers, "REVALIDATION_TRIGGER", "trigger_id", "trigger"),
        (dimension_items, "DECISION_DIMENSION", "item_id", "title"),
    )
    for items, node_type, id_key, label_key in section_node_specs:
        for item in items:
            item_id = _text(item.get(id_key))
            if not item_id:
                continue
            node_id = f"{node_type}:{item_id}"
            add_graph_node(
                node_id, node_type, _text(item.get(label_key), node_type.replace("_", " ").title()),
                status=_text(item.get("status"), "NOT_DETERMINED"),
                detail={
                    "item_id": item_id,
                    "requirement_ids": list(_strs(item.get("requirement_ids", ()))),
                    "finding_ids": list(_strs(item.get("finding_ids", ()))),
                    "matched_registry_object_ids": list(_strs(item.get("matched_registry_object_ids", ()))),
                    "qualification": item.get("qualification"),
                },
            )
            for requirement_id in _strs(item.get("requirement_ids", ())):
                if requirement_id in requirement_nodes:
                    add_graph_edge(
                        node_id, requirement_id, "DEPENDS_ON", status="EXPLICIT_REQUIREMENT_LINKAGE",
                        basis=f"{node_type}_REQUIREMENT_IDS",
                        registry_object_ids=_strs(item.get("matched_registry_object_ids", ())),
                        qualification="The section item explicitly references this requirement; this does not imply the item or requirement is independently verified.",
                    )
            for finding_id in _strs(item.get("finding_ids", ())):
                if finding_id in finding_by_id:
                    add_graph_edge(
                        node_id, finding_id, "DEPENDS_ON", status="EXPLICIT_FINDING_LINKAGE",
                        basis=f"{node_type}_FINDING_IDS",
                        registry_object_ids=_strs(item.get("matched_registry_object_ids", ())),
                        qualification="The section item explicitly references this finding.",
                    )
            for registry_id in _strs(item.get("matched_registry_object_ids", ())):
                if registry_id in registry_ids:
                    evidence_node_id = f"REGISTRY:{registry_id}"
                    if evidence_node_id not in graph_nodes_by_id:
                        add_graph_node(evidence_node_id, "REGISTRY_EVIDENCE", "Registry evidence record", status="IN_ELIGIBLE_OBSERVED_SCOPE", registry_object_id=registry_id)
                    add_graph_edge(
                        node_id, evidence_node_id, "DERIVED_FROM", status="EXACT_OBJECT_LINEAGE",
                        basis=f"{node_type}_EXACT_REGISTRY_OBJECT_IDS",
                        registry_object_ids=(registry_id,),
                        qualification="The section item carries an explicit matched Registry object reference; causal or sufficiency claims are not inferred.",
                    )

    # Display declared analytical dependencies as a different graph edge class
    # from object-level Registry lineage. This preserves explicit calculation
    # ownership / decision bindings without claiming that they are Registry evidence.
    for relation_item in declared_relationship_items:
        group = _text(relation_item.get("relationship_group")).upper()
        source_ref = _text(relation_item.get("source"))
        target_ref = _text(relation_item.get("target"))
        source_label = _text(relation_item.get("source_label"), source_ref)
        target_label = _text(relation_item.get("target_label"), target_ref)
        provenance = _text(relation_item.get("provenance_type")).upper()
        if source_ref.startswith("ANALYTIC:"):
            metric_key = source_ref[len("ANALYTIC:"):]
            if provenance == "SOURCE_SUBMITTED" or group == "SOURCE_METRIC_CONTEXT":
                # Reuse the canonical source-metric inventory node when the
                # metric key resolves; never render a submitted observation as
                # a TTL analytical output. Composite metric keys use the
                # catalog's source_metric::<native-key>::<evidence-id> form.
                source_node_id = None
                metric_parts = metric_key.split("::", 2)
                if len(metric_parts) == 3 and metric_parts[2]:
                    source_node_id = source_metric_node_by_evidence_id.get(metric_parts[2])
                if not source_node_id and len(metric_parts) >= 2:
                    native_key = metric_parts[1]
                    native_matches = source_metric_nodes_by_native_key.get(native_key, ())
                    if len(native_matches) == 1:
                        source_node_id = native_matches[0]
                if source_node_id is None:
                    source_node_id = f"SOURCE_METRIC_CONTEXT:{metric_key}"
                    add_graph_node(
                        source_node_id, "SOURCE_METRIC",
                        source_label if source_label != source_ref else metric_key.replace("_", " ").title(),
                        status="SOURCE_REPORTED_CONTEXT_ONLY",
                        detail={
                            "metric_key": metric_key,
                            "owner_system": relation_item.get("owner_system"),
                            "provenance_type": "SOURCE_SUBMITTED",
                            "value": relation_item.get("value"),
                            "unit": relation_item.get("unit"),
                            "measurement_period": relation_item.get("measurement_period"),
                            "methodology": relation_item.get("methodology"),
                            "methodology_version": relation_item.get("methodology_version"),
                            "independently_verified": relation_item.get("independently_verified"),
                            "qualification": relation_item.get("qualification"),
                        },
                    )
            else:
                source_node_id = f"ANALYTIC_OUTPUT:{metric_key}"
                add_graph_node(
                    source_node_id,
                    "ANALYTICAL_OUTPUT",
                    source_label if source_label != source_ref else metric_key.replace("_", " ").title(),
                    status=_text(relation_item.get("output_state") or relation_item.get("state"), "NOT_DETERMINED"),
                    detail={
                        "metric_key": metric_key,
                        "owner_system": relation_item.get("owner_system"),
                        "provenance_type": provenance or "UNCLASSIFIED",
                        "value": relation_item.get("value"),
                        "unit": relation_item.get("unit"),
                        "measurement_period": relation_item.get("measurement_period"),
                        "methodology": relation_item.get("methodology"),
                        "methodology_version": relation_item.get("methodology_version"),
                        "independently_verified": relation_item.get("independently_verified"),
                        "qualification": relation_item.get("qualification"),
                    },
                )
        else:
            source_node_id = f"RELATIONSHIP_SOURCE:{_stable_id('SRC', claim_ref, source_ref)}"
            add_graph_node(source_node_id, "SOURCE_RELATIONSHIP_ENDPOINT", source_label, status="DECLARED_SOURCE_CONTEXT")

        dimension_token = target_ref[len("DECISION:"):] if target_ref.startswith("DECISION:") else ""
        normalized_dimension_token = re.sub(r"[^A-Z0-9]+", "_", dimension_token.upper()).strip("_")
        requirement = requirement_by_dimension.get(normalized_dimension_token)
        if requirement:
            target_node_id = requirement["requirement_id"]
            target_label = _text(requirement.get("title"), target_label)
            if target_node_id not in graph_nodes_by_id:
                add_graph_node(target_node_id, "REQUIREMENT", target_label, status=_text(requirement.get("assessment_state"), "NOT_EVALUATED"), detail={"dimension_key": normalized_dimension_token})
        else:
            target_node_id = f"DECISION_DIMENSION:{normalized_dimension_token or _stable_id('DIM', claim_ref, target_ref)}"
            add_graph_node(target_node_id, "DECISION_DIMENSION", target_label or dimension_token or "Decision dimension", status="LINK_TARGET_NOT_MAPPED_TO_REQUIREMENT")

        # A typed metric-to-decision binding and its Registry inputs are two
        # separate edges. This preserves decision context even when no exact
        # object IDs resolve, and makes verified object-level inputs navigable
        # when exact IDs are available in the same snapshot.
        if source_ref.startswith("ANALYTIC:") and provenance != "SOURCE_SUBMITTED" and group != "SOURCE_METRIC_CONTEXT":
            for registry_object_id in _strs(relation_item.get("matched_registry_object_ids", ())):
                if registry_object_id not in registry_ids:
                    continue
                evidence_node_id = f"REGISTRY:{registry_object_id}"
                if evidence_node_id not in graph_nodes_by_id:
                    timeline_item = timeline_by_registry_id.get(registry_object_id, {})
                    add_graph_node(
                        evidence_node_id, "REGISTRY_EVIDENCE",
                        _text(timeline_item.get("title"), "Registry evidence record"),
                        status="IN_ELIGIBLE_OBSERVED_SCOPE", registry_object_id=registry_object_id,
                        detail={"evidence_type": timeline_item.get("evidence_type")},
                    )
                add_graph_edge(
                    source_node_id, evidence_node_id, "DERIVED_FROM",
                    status="DECLARED_INPUT_REFERENCE_MATCHED",
                    basis="ANALYTICAL_OUTPUT_EXPLICIT_REGISTRY_EVIDENCE_REFS",
                    registry_object_ids=(registry_object_id,),
                    qualification="The analytical output explicitly lists this canonical Registry object as an input reference. The reference resolves, but the source-declared input relationship is not independently validated and does not establish calculation correctness or decision sufficiency.",
                )

        if group == "DECLARED_ANALYTICAL_DEPENDENCY":
            graph_relation = "INFORMS_REQUIREMENT"
            graph_state = "EXPLICIT_PROFILE_ANALYTIC_BINDING"
            graph_basis = _text(relation_item.get("association_basis"), "EXPLICIT_PROFILE_METRIC_KEY")
        elif group == "ANALYTICAL_CANDIDATE":
            graph_relation = "CANDIDATE_ANALYTIC_ASSOCIATION"
            graph_state = "CANDIDATE_NOT_ESTABLISHED"
            graph_basis = _text(relation_item.get("association_basis") or relation_item.get("basis"), "LEGACY_SEMANTIC_TERM_MATCH")
        elif group == "ANALYTICAL_INPUT_GAP":
            graph_relation = "CONFIGURED_ANALYTICAL_INPUT"
            graph_state = "CONFIGURED_OUTPUT_NOT_COMPUTED"
            graph_basis = _text(relation_item.get("association_basis") or relation_item.get("basis"), "ANALYTICAL_OUTPUT_STATE")
        else:
            graph_relation = "SOURCE_REPORTED_CONTEXT_FOR_REQUIREMENT"
            graph_state = "SOURCE_REPORTED_CONTEXT_ONLY"
            graph_basis = _text(relation_item.get("association_basis") or relation_item.get("basis"), "EXPLICIT_SOURCE_MAPPING")
        add_graph_edge(
            source_node_id,
            target_node_id,
            graph_relation,
            status=graph_state,
            basis=graph_basis,
            qualification=_text(relation_item.get("qualification"), "This relationship has no object-level Registry evidence basis and is not a claim of evidence sufficiency."),
            edge_id=_text(relation_item.get("dependency_id")) or None,
        )

    for dependency in dependency_items:
        source_label = _text(dependency.get("source"), "Source")
        target_label = _text(dependency.get("target"), "Target")
        source_node_id = f"ENTITY:{_stable_id('N', claim_ref, source_label)}"
        target_node_id = f"ENTITY:{_stable_id('N', claim_ref, target_label)}"
        add_graph_node(source_node_id, "ENTITY_OR_RELATIONSHIP_ENDPOINT", source_label, status="SOURCE_LABEL_FROM_LINKED_RELATIONSHIP")
        add_graph_node(target_node_id, "ENTITY_OR_RELATIONSHIP_ENDPOINT", target_label, status="SOURCE_LABEL_FROM_LINKED_RELATIONSHIP")
        add_graph_edge(
            source_node_id, target_node_id, _text(dependency.get("relationship"), "RELATED_TO"),
            status="OBJECT_LEVEL_EVIDENCE_LINKED_REQUIRES_SEMANTIC_REVIEW",
            basis=_text(dependency.get("basis"), "UNSPECIFIED"),
            registry_object_ids=_strs(dependency.get("matched_registry_object_ids", ())),
            qualification=_text(dependency.get("qualification")),
            edge_id=_text(dependency.get("dependency_id")) or None,
        )

    for candidate in relationship_candidates:
        source_label = _text(candidate.get("source"), "Unresolved source")
        target_label = _text(candidate.get("target"), "Unresolved target")
        source_node_id = f"CANDIDATE:{_stable_id('N', claim_ref, source_label)}"
        target_node_id = f"CANDIDATE:{_stable_id('N', claim_ref, target_label)}"
        add_graph_node(source_node_id, "UNRESOLVED_RELATIONSHIP_ENDPOINT", source_label, status="CANDIDATE_NOT_ESTABLISHED")
        add_graph_node(target_node_id, "UNRESOLVED_RELATIONSHIP_ENDPOINT", target_label, status="CANDIDATE_NOT_ESTABLISHED")
        add_graph_edge(
            source_node_id, target_node_id, _text(candidate.get("relationship"), "RELATED_TO"),
            status="UNRESOLVED_CANDIDATE_NOT_ESTABLISHED", basis="UNMATCHED_OR_NON_REGISTRY_EVIDENCE_REFERENCE",
            qualification="Candidate relationship only; the endpoint relationship is not established because its evidence basis did not resolve to an exact Registry object ID.",
        )

    relationship_graph: RelationshipGraphRecord = {
        "schema_version": RELATIONSHIP_GRAPH_CONTRACT_VERSION,
        "claim_ref": claim_ref,
        "version_number": version_number,
        "composite_snapshot_id": snapshot_id,
        "snapshot_context": snapshot_context,
        "nodes": list(graph_nodes_by_id.values()),
        "edges": graph_edges,
        "summary": {
            "node_count": len(graph_nodes_by_id),
            "edge_count": len(graph_edges),
            "node_limit": graph_node_limit,
            "edge_limit": graph_edge_limit,
            "omitted_nodes_by_projection_limit": graph_omitted_nodes,
            "omitted_edges_by_projection_limit": graph_omitted_edges,
            "established_object_linked_edge_count": sum(1 for edge in graph_edges if edge["status"] in {"OBJECT_LEVEL_REFERENCE_MATCHED", "EXACT_OBJECT_LINEAGE", "OBJECT_LEVEL_EVIDENCE_LINKED_REQUIRES_SEMANTIC_REVIEW"}),
            "unresolved_candidate_edge_count": sum(1 for edge in graph_edges if edge["status"] == "UNRESOLVED_CANDIDATE_NOT_ESTABLISHED"),
            "conflicted_edge_count": sum(1 for edge in graph_edges if "CONFLICTED" in str(edge.get("status", ""))),
            "source_metric_node_count": sum(1 for node in graph_nodes_by_id.values() if node.get("node_type") == "SOURCE_METRIC"),
            "source_metric_registry_link_count": source_metric_registry_link_count,
            "source_metric_unresolved_reference_count": source_metric_unresolved_reference_count,
            "source_metric_conflicted_count": source_metric_conflicted_count,
            "explicit_profile_analytical_binding_count": explicit_analytical_link_count,
            "candidate_analytical_association_count": candidate_analytical_link_count,
            "configured_analytical_gap_count": configured_analytical_gap_count,
            "source_metric_context_link_count": source_metric_context_link_count,
            "decision_assessment_link_count": decision_assessment_link_count,
            "declared_analytical_dependency_item_count": explicit_analytical_link_count + candidate_analytical_link_count + configured_analytical_gap_count + source_metric_context_link_count,
            "declared_metric_input_reference_count": sum(1 for edge in graph_edges if edge["status"] == "DECLARED_INPUT_REFERENCE_MATCHED"),
            "nodes_without_snapshot_id": sum(1 for node in graph_nodes_by_id.values() if not node.get("composite_snapshot_id")),
            "edges_without_snapshot_id": sum(1 for edge in graph_edges if not edge.get("composite_snapshot_id")),
            "configured_profile_families_are_not_edges": True,
            "unmatched_edges_rendered_as_established": False,
        },
        "boundary": "GRAPH_EDGES_DISTINGUISH_DECLARED_LINKAGE_OBJECT_REFERENCES_AND_UNRESOLVED_CANDIDATES; OBJECT_REFERENCE_ALONE_DOES_NOT_PROVE_CAUSATION_OR_SUFFICIENCY",
    }
    sections["relationship_dependencies"]["graph"] = relationship_graph
    sections["relationship_dependencies"]["graph_summary"] = relationship_graph["summary"]
    sections["evidence_timeline"]["graph_crosslink_summary"] = {
        "timeline_event_count": len(timeline_items),
        "events_with_exact_registry_object_reference": sum(1 for item in timeline_items if item.get("registry_object_id") in registry_ids),
        "graph_event_nodes_emitted": sum(1 for node in graph_nodes_by_id.values() if node.get("node_type") == "TIMELINE_EVENT"),
        "shared_snapshot_context": relationship_graph["snapshot_context"],
        "composite_snapshot_id": snapshot_id,
        "timeline_events_with_snapshot_id": sum(1 for item in timeline_items if bool(item.get("composite_snapshot_id"))),
        "graph_nodes_with_snapshot_id": sum(1 for node in graph_nodes_by_id.values() if bool(node.get("composite_snapshot_id"))),
        "graph_edges_with_snapshot_id": sum(1 for edge in graph_edges if bool(edge.get("composite_snapshot_id"))),
    }

    matched_question_requirement_count = sum(
        1 for req in requirement_assessments
        if req.get("applicability_state") == "APPLICABLE"
        and (req.get("core_requirement") or req.get("matched_question_terms"))
    )
    evaluated_requirement_count = sum(1 for req in requirement_assessments if req.get("assessment_state") != "NOT_EVALUATED")
    all_section_items = [item for section in sections.values() for item in section.get("items", ())]
    applicable_requirements = [item for item in requirement_assessments if item.get("applicability_state") == "APPLICABLE"]
    applicable_evaluated = [item for item in applicable_requirements if item.get("assessment_state") != "NOT_EVALUATED"]
    state_counts: dict[str, int] = {}
    for item in requirement_assessments:
        state_key = _text(item.get("assessment_state"), "NOT_EVALUATED").upper()
        state_counts[state_key] = state_counts.get(state_key, 0) + 1
    evidence_state_counts: dict[str, int] = {}
    for item in requirement_assessments:
        state_key = _text(item.get("evidence_state"), "NOT_DETERMINED").upper()
        evidence_state_counts[state_key] = evidence_state_counts.get(state_key, 0) + 1
    supported_count = sum(1 for item in applicable_requirements if item.get("assessment_state") == "SUPPORTED")
    limited_count = sum(1 for item in applicable_requirements if item.get("assessment_state") in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED"})
    conflicted_count = sum(1 for item in applicable_requirements if item.get("assessment_state") == "CONFLICTED")
    not_supported_count = sum(1 for item in applicable_requirements if item.get("assessment_state") == "NOT_SUPPORTED")
    not_evaluated_count = sum(1 for item in applicable_requirements if item.get("assessment_state") == "NOT_EVALUATED")
    def _requirement_has_evidence_gap(item: Mapping[str, Any]) -> bool:
        coverage = item.get("evidence_coverage") if isinstance(item.get("evidence_coverage"), Mapping) else {}
        missing_observed = coverage.get("missing_observed_classes", coverage.get("missing_expected_classes", ()))
        missing_eligible = coverage.get("missing_eligible_classes")
        return bool(missing_observed) or (isinstance(missing_eligible, (list, tuple, set)) and bool(missing_eligible))

    class_gap_count = sum(1 for item in applicable_requirements if _requirement_has_evidence_gap(item))
    eligibility_unknown_count = sum(
        1 for item in applicable_requirements
        if int((item.get("evidence_coverage") or {}).get("expected_class_count", 0) or 0) > 0
        and _text((item.get("evidence_coverage") or {}).get("eligibility_state"), "NOT_ESTABLISHED").upper()
        in {"NOT_ESTABLISHED", "UNKNOWN", "UNAVAILABLE", "NOT_SUPPLIED", "NOT_EVALUATED"}
    )
    reconciliation_count = sum(
        1 for item in applicable_requirements
        if item.get("assessment_state") == "SUPPORTED"
        and item.get("interpretation", {}).get("interpretation_state") in {
            "ASSESSMENT_COVERAGE_RECONCILIATION_REQUIRED", "ASSESSMENT_ELIGIBILITY_RECONCILIATION_REQUIRED", "ELIGIBILITY_RECONCILIATION_REQUIRED"
        }
    )
    alignment_is_pending = bool(submitted_question and alignment_state == "REQUIRES_PROFILE_ALIGNMENT")
    if alignment_is_pending:
        decision_state = "PROVISIONAL_PROFILE_ALIGNMENT_REQUIRED"
    elif conflicted_count:
        decision_state = "CONFLICTS_REQUIRE_RECONCILIATION"
    elif not applicable_evaluated:
        decision_state = "INSUFFICIENT_ASSESSMENT"
    elif verification_band in limiting_bands or limited_count or class_gap_count or reconciliation_count:
        decision_state = "LIMITED_RELIANCE"
    elif supported_count == len(applicable_requirements) and applicable_requirements and not open_conflicts:
        decision_state = "SUPPORTED_WITHIN_EVALUATED_PROFILE"
    elif not_supported_count or not_evaluated_count:
        decision_state = "MIXED_OR_INCOMPLETE_PROFILE_OUTCOMES"
    else:
        decision_state = "MIXED_PROFILE_OUTCOMES"
    synthesis = (
        f"The current assessment is {decision_state.replace('_', ' ').lower()}. "
        f"{len(applicable_evaluated)} of {len(applicable_requirements)} applicable profile requirements have an assessment: "
        f"{supported_count} supported, {limited_count} supported with limitations or partially supported, "
        f"{conflicted_count} conflicted, {not_supported_count} not supported, and {not_evaluated_count} not evaluated. "
        f"{class_gap_count} applicable requirements have an evidence-class gap: one or more expected classes are absent from the mapped population or lack eligible support. "
        f"Class-level eligibility is not established for {eligibility_unknown_count} applicable requirement(s). "
        f"The observed-scope Registry population contains {len(registry_ids)} object(s). "
        "These figures describe profile assessment and population coverage; they do not independently certify the entire claim or prove that unrepresented source records do not exist."
    )
    decision_summary = {
        "state": decision_state,
        "title": decision_state.replace("_", " ").title(),
        "summary": synthesis,
        "effective_question": effective_question,
        "question_alignment_state": alignment_state,
        "applicable_requirement_count": len(applicable_requirements),
        "evaluated_applicable_requirement_count": len(applicable_evaluated),
        "assessment_state_counts": {
            "supported": supported_count,
            "supported_with_limitations_or_partial": limited_count,
            "conflicted": conflicted_count,
            "not_supported": not_supported_count,
            "not_evaluated": not_evaluated_count,
        },
        "profile_assessment_state_counts": state_counts,
        "evidence_state_counts": evidence_state_counts,
        "requirements_with_missing_expected_classes": class_gap_count,
        "supported_state_coverage_reconciliation_count": reconciliation_count,
        "observed_registry_object_count": len(registry_ids),
        "verification_state": verification_state,
        "verification_band": verification_band,
        "open_conflict_count": open_conflicts,
        "claim_scope": _period(declared_scope),
        "observed_evidence_period": _period(observed_scope),
        "boundary": "SYNTHESIS_ONLY_UPSTREAM_TVS_TPS_DAS_AND_TEMPORAL_TRUST_OUTPUTS_REMAIN_AUTHORITATIVE",
        "historical_snapshot_mutation": False,
    }
    payload = {
        "schema_version": CONTRACT_VERSION,
        "engine_version": ENGINE_VERSION,
        "composite_snapshot_id": snapshot_id,
        "snapshot_context": snapshot_context,
        "source_metric_inventory": {
            "contract_version": _text(metric_inventory.get("contract_version")) or None,
            "claim_type": _text(metric_inventory.get("claim_type")) or None,
            "summary": _mapping(metric_inventory.get("summary")),
            "item_count": len(metric_inventory_items),
        },
        "timeline_contract_version": TIMELINE_EVENT_CONTRACT_VERSION,
        "relationship_graph_contract_version": RELATIONSHIP_GRAPH_CONTRACT_VERSION,
        "materialized_at": generated_at,
        "claim": {
            "claim_ref": claim_ref,
            "claim_id": claim_id,
            "version_number": version_number,
            "claim_type": claim_type,
            "profile_id": f"CIL_PROFILE_{claim_type}",
            "profile_version": _text(_read(_read(profile, "contract"), "contract_version"), "UNVERSIONED"),
        },
        "questions": questions,
        "decision_summary": decision_summary,
        "scope": {
            "declared_scope": _mapping(declared_scope),
            "declared_period": _period(declared_scope),
            "observed_evidence_scope": _mapping(observed_scope),
            "observed_evidence_period": _period(observed_scope),
            "observed_registry_object_count": len(registry_ids),
            "scope_semantics": "DECLARED_SCOPE_AND_OBSERVED_EVIDENCE_SCOPE_ARE_DISTINCT",
        },
        "profile": {
            "profile_id": f"CIL_PROFILE_{claim_type}",
            "profile_version": _text(_read(_read(profile, "contract"), "contract_version"), "UNVERSIONED"),
            "analytics_families": list(_strs(_read(_read(profile, "contract"), "analytics_families", default=()))),
            "finding_signals": list(_strs(_read(_read(profile, "contract"), "finding_signals", default=()))),
            "decision_dimension_count": len(specs),
            "requirement_ids": [item["requirement_id"] for item in requirement_assessments],
        },
        "requirement_assessments": requirement_assessments,
        "requirement_summary": {
            "profile_requirement_count": len(requirement_assessments),
            "question_linked_or_core_count": matched_question_requirement_count,
            "evaluated_requirement_count": evaluated_requirement_count,
            "not_evaluated_requirement_count": len(requirement_assessments) - evaluated_requirement_count,
            "applicability_method": "CORE_PROFILE_DIMENSIONS_PLUS_DETERMINISTIC_INTENT_TERM_MATCH",
            "applicability_limit": "Non-core requirements without term matches are not assumed irrelevant; they remain visible as not evaluated and require profile/question review.",
            "coverage_semantics": "Evaluated requirement count measures presence of a dimension assessment, not proof that the requirement is satisfied or that every clause of the submitted question is covered.",
        },
        "findings": finding_records,
        # Follow-up actions are a root contract collection, not a fifth CEI section.
        "follow_up_actions": follow_up_actions,
        "evidence_timeline": {
            "composite_snapshot_id": snapshot_id,
            "snapshot_context": snapshot_context,
            "items": timeline_items,
            "summary": timeline_summary,
            "declared_period": _period(declared_scope),
            "observed_evidence_period": _period(observed_scope),
            "display_timezone": _read(observed_scope, "display_timezone"),
            "timezone_policy": "DO_NOT_INFER_TIMEZONE_FOR_NAIVE_SOURCE_TIMESTAMPS",
        },
        "sections": sections,
        "revalidation": {
            "snapshot_comparison": {
                "state": "NO_COMPARABLE_PRIOR_SNAPSHOT_SUPPLIED",
                "current_snapshot_id": snapshot_id,
                "prior_snapshot_id": None,
                "message": "No prior materialized assessment was supplied to this projection; no claim that nothing changed is made.",
            },
            "configured_triggers": configured_triggers,
            "observed_events": observed_events,
            "impact_assessments": impact_items,
            "temporal_state": _text(temporal_posture.get("current_state"), "NOT_MATERIALIZED"),
            "revalidation_required": bool(temporal_posture.get("revalidation_required")),
            "boundary": "CONFIGURED_TRIGGER_IS_NOT_AN_OBSERVED_EVENT",
        },
        "relationship_dependencies": {
            "evidence_backed_edges": dependency_items,
            "observed_or_materialized_edges": dependency_items,
            "declared_analytical_and_source_context_relationships": declared_relationship_items,
            "explicit_analytical_link_count": explicit_analytical_link_count,
            "candidate_analytical_link_count": candidate_analytical_link_count,
            "configured_analytical_gap_count": configured_analytical_gap_count,
            "source_metric_context_link_count": source_metric_context_link_count,
            "unresolved_candidates": relationship_candidates,
            "unresolved_candidate_count": len(relationship_candidates),
            "subsystem_dependency_count": subsystem_dependency_count,
            "configured_profile_families": configured_relationship_families,
            "graph": relationship_graph,
            "graph_summary": relationship_graph["summary"],
            "boundary": "CONFIGURED_FAMILIES_AND_UNMATCHED_GRAPH_EDGES_DO_NOT_ESTABLISH_REAL_WORLD_RELATIONSHIPS",
        },
        "subsystem_posture": {
            "evidence_posture": dict(evidence_posture),
            "verification_posture": dict(verification_posture),
            "reasoning_posture": dict(reasoning_posture),
            "temporal_posture": dict(temporal_posture),
            "trust_contribution": dict(trust_contribution),
            "source_ownership": {
                "verification_score": "TVS",
                "performance_metrics": "TPS",
                "domain_analytics": "DAS",
                "source_registry": "EVIDENCE_REGISTRY",
                "temporal_events": "TEMPORAL_TRUST",
                "claim_level_interpretation": "CLAIM_INTELLIGENCE",
            },
        },
        "quality_checks": {
            "all_findings_link_to_effective_question": all(effective_ref in item.get("question_refs", ()) for item in finding_records),
            "all_findings_link_to_claim_version": all(item.get("claim_ref") == claim_ref for item in finding_records),
            "all_section_items_link_to_effective_question": all(effective_ref in item.get("question_refs", ()) for item in all_section_items),
            "section_items_without_requirement_linkage": sum(1 for item in all_section_items if not item.get("requirement_ids")),
            "findings_without_requirement_linkage": sum(1 for item in finding_records if not item.get("requirement_ids")),
            "findings_without_object_level_evidence_match": sum(1 for item in finding_records if not item.get("evidence_basis_detail", {}).get("matched_registry_object_ids")),
            "applicable_requirements_with_missing_expected_classes": class_gap_count,
            "supported_state_coverage_reconciliation_required": reconciliation_count,
            "grouped_limitation_card_count": sum(1 for item in limitations_items if item.get("status") == "GROUPED_SHARED_LIMITATION"),
            "unsupported_risk_narratives_require_review": sum(1 for item in risk_items if item.get("status") == "RISK_SIGNAL_LINEAGE_REVIEW_REQUIRED"),
            "configured_triggers_marked_not_observed": all(item.get("status") == "CONFIGURED_NOT_OBSERVED" for item in configured_triggers),
            "trust_drivers_have_object_level_lineage": all(bool(item.get("matched_registry_object_ids")) for item in trust_drivers),
            "relationship_items_are_evidence_backed_or_explicitly_classified": all(
                item.get("relationship_evidence_state") in {
                    "OBJECT_LEVEL_EVIDENCE_LINKED", "EXPLICIT_PROFILE_ANALYTICAL_BINDING",
                    "CANDIDATE_NOT_ESTABLISHED", "CONFIGURED_OUTPUT_NOT_COMPUTED",
                    "SOURCE_REPORTED_CONTEXT_ONLY",
                } or item.get("status") == "CONFIGURED_NOT_OBSERVED"
                for item in sections["relationship_dependencies"]["items"]
            ),
            "relationship_items_have_explicit_lineage_boundary": all(
                bool(item.get("qualification") or item.get("meaning") or item.get("what_it_does_not_establish"))
                for item in sections["relationship_dependencies"]["items"]
            ),
            "unmatched_relationship_candidates_rendered_as_established": False,
            "timeline_lifecycle_timestamps_used_as_event_time": False,
            "timeline_events_with_exact_registry_lineage": sum(1 for item in timeline_items if item.get("registry_object_id") in registry_ids),
            "timeline_timezone_not_provided_count": timeline_summary.get("timezone_not_provided_count", 0),
            "relationship_graph_has_bounded_projection": graph_omitted_nodes == 0 and graph_omitted_edges == 0,
            "snapshot_id_propagated_to_graph_and_timeline": (
                not snapshot_id or (
                    all(item.get("composite_snapshot_id") == snapshot_id for item in timeline_items)
                    and all(node.get("composite_snapshot_id") == snapshot_id for node in graph_nodes_by_id.values())
                    and all(edge.get("composite_snapshot_id") == snapshot_id for edge in graph_edges)
                )
            ),
            "source_metric_edges_require_exact_inventory_or_registry_refs": all(
                edge.get("basis") not in {"SOURCE_METRIC_INVENTORY_EXACT_EVIDENCE_ID", "EXPLICIT_SOURCE_METRIC_INPUT_REFERENCE", "EXPLICIT_SOURCE_METRIC_INPUT_REFERENCE_NOT_RESOLVED"}
                or bool(edge.get("matched_registry_object_ids"))
                or edge.get("status") == "EXPLICIT_INPUT_REFERENCE_MATCHED"
                or edge.get("status") == "UNRESOLVED_CANDIDATE_NOT_ESTABLISHED"
                for edge in graph_edges
            ),
            "historical_snapshot_mutation": False,
        },
    }


    _enrich_claim_evidence_intelligence(
        payload,
        claim_type=claim_type,
        claim_id=claim_id,
        version_number=version_number,
        intent=intent,
        profile=profile,
        requirements=requirement_assessments,
        finding_records=finding_records,
        sections=sections,
        evidence=evidence,
        evidence_posture=evidence_posture,
        observed_scope=observed_scope,
        declared_scope=declared_scope,
        verification_posture=verification_posture,
        reasoning_posture=reasoning_posture,
        temporal_posture=temporal_posture,
        trust_contribution=trust_contribution,
        generated_at=generated_at,
    )
    return payload


def merge_downstream_claim_finding_candidates(
    claim_evidence_intelligence: Mapping[str, Any],
    *,
    observed_risks: Sequence[Any] = (),
    observed_controls: Sequence[Any] = (),
) -> dict[str, Any]:
    """Merge post-compose claim findings into CEI as explicitly unverified candidates.

    Downstream materialization runs after ClaimIntelligenceEngine.compose. It may
    therefore add claim-type-specific risk/control narratives after the original
    CEI sections have already been built. This projection restores that handoff,
    without promoting narrative-only outputs to confirmed findings or controls.

    Exact requirement and Registry-object lineage is not present in the downstream
    string projections, so appended items deliberately carry no such links and
    remain in review-required states. Supporting Findings and Trust Drivers are
    untouched: their independent requirement, verification, conflict and object-
    lineage gates remain authoritative.
    """
    if not isinstance(claim_evidence_intelligence, Mapping):
        return {}

    payload = dict(claim_evidence_intelligence)
    raw_sections = payload.get("sections")
    if not isinstance(raw_sections, Mapping):
        return payload
    sections: dict[str, Any] = {
        str(key): dict(value) if isinstance(value, Mapping) else value
        for key, value in raw_sections.items()
    }
    payload["sections"] = sections

    claim = payload.get("claim") if isinstance(payload.get("claim"), Mapping) else {}
    questions = payload.get("questions") if isinstance(payload.get("questions"), Mapping) else {}
    claim_ref = _text(claim.get("claim_ref"), "CLAIM:UNIDENTIFIED:VUNIDENTIFIED")
    claim_type = _text(claim.get("claim_type"), "UNKNOWN").upper()
    version_number = claim.get("version_number")
    snapshot_id = _text(payload.get("composite_snapshot_id")) or None
    generated_at = _text(payload.get("materialized_at")) or None
    effective_ref = _text(questions.get("effective_decision_question_ref"))
    question_refs = list(dict.fromkeys(
        _text(questions.get(key))
        for key in ("canonical_question_ref", "submitted_question_ref", "effective_decision_question_ref")
        if _text(questions.get(key))
    ))
    requirements = [
        dict(item) for item in payload.get("requirement_assessments", ())
        if isinstance(item, Mapping)
    ]
    requirement_by_id = {
        _text(item.get("requirement_id")): item
        for item in requirements if _text(item.get("requirement_id"))
    }

    added_counts = {"observed_risks": 0, "observed_controls": 0}
    section_specs = (
        (
            "observed_risks", observed_risks,
            "RISK_SIGNAL_LINEAGE_REVIEW_REQUIRED",
            "A downstream claim rule emitted this risk narrative, but the current projection did not attach an exact requirement or Registry-object reference. Treat it as a review candidate, not a proven breach, loss or adverse event.",
            "Validate the signal against its underlying source records and establish exact requirement and Registry-object linkage before treating it as an evidenced adverse outcome.",
        ),
        (
            "observed_controls", observed_controls,
            "CONTROL_EVIDENCE_LINKAGE_REVIEW_REQUIRED",
            "The downstream projection supplied a control-related narrative without exact Registry-object lineage. This text alone does not establish control design, implementation, operation, testing or effectiveness.",
            "Identify the exact Registry objects and determine which control stages they evidence; do not infer implementation, operation, testing or effectiveness from record/category presence.",
        ),
    )

    for section_key, raw_candidates, review_status, qualification, next_step in section_specs:
        section_value = sections.get(section_key)
        if not isinstance(section_value, Mapping):
            continue
        section = dict(section_value)
        items = [dict(item) if isinstance(item, Mapping) else item for item in section.get("items", ())]
        seen_text = {
            re.sub(r"[^a-z0-9]+", " ", _text(_read(item, "text", "observation", "title")).lower()).strip()
            for item in items if isinstance(item, Mapping)
        }
        for raw in raw_candidates or ():
            raw_text = _read(raw, "text", "observation", "summary", "description", "message", "detail", "finding")
            if raw_text is None:
                raw_text = _read(raw, "title", "name", "label") if isinstance(raw, Mapping) else raw
            text = _text(raw_text)
            normalized_text = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
            if not normalized_text or normalized_text in seen_text:
                continue
            seen_text.add(normalized_text)

            candidate_requirement_ids: list[str] = []
            for requirement in requirements:
                dimension_key = _text(requirement.get("dimension_key")).lower().replace("_", " ").strip()
                requirement_title = _text(requirement.get("title")).lower().strip()
                if (dimension_key and dimension_key in normalized_text) or (
                    requirement_title and requirement_title in normalized_text
                ):
                    requirement_id = _text(requirement.get("requirement_id"))
                    if requirement_id and requirement_id not in candidate_requirement_ids:
                        candidate_requirement_ids.append(requirement_id)

            title = _text(_read(raw, "title", "name", "label")) or (
                "Downstream risk candidate" if section_key == "observed_risks"
                else "Downstream control candidate"
            )
            item = {
                "item_id": _stable_id("CILSD", claim_ref, section_key, normalized_text),
                "title": title,
                "text": text,
                "display_summary": _compact_summary(text),
                "status": review_status,
                "materiality": "NOT_ASSESSED",
                "section_source": "DOWNSTREAM_CLAIM_FINDINGS",
                "claim_ref": claim_ref,
                "claim_type": claim_type,
                "claim_version": version_number,
                "composite_snapshot_id": snapshot_id,
                "question_refs": question_refs,
                "effective_question_ref": effective_ref,
                "requirement_ids": [],
                "candidate_requirement_ids": candidate_requirement_ids,
                "requirement_linkage_state": (
                    "TEXT_MATCH_CANDIDATE_REQUIRES_REVIEW" if candidate_requirement_ids
                    else "REQUIREMENT_LINKAGE_NOT_ESTABLISHED"
                ),
                "finding_ids": [],
                "matched_registry_object_ids": [],
                "observed_evidence_types": [],
                "traceability_state": (
                    "TEXT_MATCH_CANDIDATE_REQUIRES_REVIEW" if candidate_requirement_ids
                    else "QUESTION_LINKED_BUT_REQUIREMENT_OR_OBJECT_LINEAGE_UNRESOLVED"
                ),
                "section_evidence_assurance": "OBJECT_LEVEL_LINEAGE_UNRESOLVED",
                "limitation": qualification,
                "qualification": qualification,
                "uncertainty": qualification,
                "recommended_next_step": next_step,
                "source_ref": None,
            }
            if section_key == "observed_risks":
                item["risk_assurance"] = (
                    "CANDIDATE_TEXT_ASSOCIATION_REQUIRES_REVIEW" if candidate_requirement_ids
                    else "UNVERIFIED_NARRATIVE_SIGNAL"
                )
                item["potential_consequence"] = None
            else:
                item["control_assurance"] = {
                    "design": "NOT_DETERMINED_FROM_CURRENT_PROJECTION",
                    "implementation": "NOT_DETERMINED_FROM_CURRENT_PROJECTION",
                    "operation": "NOT_DETERMINED_FROM_CURRENT_PROJECTION",
                    "testing": "NOT_DETERMINED_FROM_CURRENT_PROJECTION",
                    "effectiveness": "NOT_DETERMINED_FROM_CURRENT_PROJECTION",
                    "evidence_linkage": "NOT_OBJECT_LEVEL_MATCHED",
                }
            item["finding_contract"] = _material_finding_contract(
                item,
                claim_ref=claim_ref,
                effective_question_ref=effective_ref,
                claim_type=claim_type,
                version_number=version_number,
                snapshot_id=snapshot_id,
                section_key=section_key,
                requirement_by_id=requirement_by_id,
                generated_at=generated_at,
            )
            items.append(item)
            added_counts[section_key] += 1

        section["items"] = items
        section["item_count"] = len(items)
        section["state"] = "MATERIALIZED" if items else "NO_QUALIFYING_ITEMS"
        section["empty_state_explanation"] = None if items else section.get("empty_state_explanation")
        status_counts: dict[str, int] = {}
        lineage_count = 0
        for item in items:
            if not isinstance(item, Mapping):
                continue
            status = _text(item.get("status"), "NOT_DETERMINED").upper()
            status_counts[status] = status_counts.get(status, 0) + 1
            basis = _read(_read(item, "finding_contract"), "evidence_basis", default={})
            if _read(basis, "matched_registry_object_ids", default=()):
                lineage_count += 1
        old_summary = section.get("summary") if isinstance(section.get("summary"), Mapping) else {}
        section["summary"] = {
            **dict(old_summary),
            "item_count": len(items),
            "status_counts": status_counts,
            "items_with_exact_registry_lineage": lineage_count,
            "items_without_exact_registry_lineage": max(0, len(items) - lineage_count),
            "empty_state": section.get("empty_state_explanation") if not items else None,
            "meaning": "Counts describe materialized CEI items and traceability; they are not an evidence-sufficiency score.",
        }
        sections[section_key] = section

    quality = dict(payload.get("quality_checks") or {})
    all_items = [
        item for section in sections.values() if isinstance(section, Mapping)
        for item in section.get("items", ()) if isinstance(item, Mapping)
    ]
    risk_items = sections.get("observed_risks", {}).get("items", ()) if isinstance(sections.get("observed_risks"), Mapping) else ()
    quality.update({
        "downstream_claim_findings_projection_applied": True,
        "downstream_risk_candidates_added": added_counts["observed_risks"],
        "downstream_control_candidates_added": added_counts["observed_controls"],
        "downstream_candidates_are_not_proven_events_or_controls": True,
        "all_section_items_link_to_effective_question": all(
            not effective_ref or effective_ref in item.get("question_refs", ()) for item in all_items
        ),
        "section_items_without_requirement_linkage": sum(1 for item in all_items if not item.get("requirement_ids")),
        "unsupported_risk_narratives_require_review": sum(
            1 for item in risk_items if isinstance(item, Mapping)
            and item.get("status") == "RISK_SIGNAL_LINEAGE_REVIEW_REQUIRED"
        ),
        "all_section_items_have_material_finding_contract": all(
            isinstance(item.get("finding_contract"), Mapping) for item in all_items
        ),
        "section_item_count_contract_mismatches": sum(
            1 for section in sections.values() if isinstance(section, Mapping)
            and int(section.get("item_count", 0) or 0) != len(section.get("items", ()))
        ),
    })
    payload["quality_checks"] = quality
    return payload


__all__ = ["CONTRACT_VERSION", "ENGINE_VERSION", "SECTION_ORDER", "EVIDENCE_STATES", "build_claim_evidence_intelligence", "merge_downstream_claim_finding_candidates"]
