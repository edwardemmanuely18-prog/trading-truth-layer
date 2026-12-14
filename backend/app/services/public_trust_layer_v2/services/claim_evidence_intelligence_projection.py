from __future__ import annotations

"""Bounded, read-only projection of canonical Claim Evidence Intelligence (CEI) into PTL.

Claim Operations remains the CEI owner. This adapter reads only the latest
source-claim-hash-matched immutable UCS snapshot revision. It never computes
CEI, TVS or TI, never falls back to legacy snapshots, and never exposes the
full UCS bundle or the unbounded CEI relationship graph.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
import re
from typing import Any

from sqlalchemy import String, and_, cast, func, or_, tuple_
from sqlalchemy.orm import Session

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent

SUPPORTED_CEI_SCHEMA_VERSIONS = frozenset({"1.8.0"})
SUMMARY_SECTION_KEYS = (
    "key_findings",
    "strengths",
    "weaknesses_limitations",
    "observed_controls",
    "observed_risks",
    "revalidation_impact",
    "trust_drivers",
    "revalidation_triggers",
    "evidence_timeline",
    "relationship_dependencies",
)

# Only scalar fields are selected for the list/profile summary path. No CEI
# section arrays, Registry object identifiers, graph nodes or full bundle JSON
# are hydrated for a portfolio page.
_SUMMARY_PATHS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cei_schema_version", ("schema_version",)),
    ("cei_claim_id", ("claim", "claim_id")),
    ("cei_claim_version", ("claim", "version_number")),
    ("cei_claim_type", ("claim", "claim_type")),
    ("cei_composite_snapshot_id", ("composite_snapshot_id",)),
    ("cei_materialized_at", ("materialized_at",)),
    ("question_alignment_state", ("questions", "alignment_state")),
    ("effective_question_state", ("questions", "effective_question_state")),
    ("decision_state", ("decision_summary", "state")),
    ("decision_title", ("decision_summary", "title")),
    ("decision_summary", ("decision_summary", "summary")),
    ("applicable_requirement_count", ("decision_summary", "applicable_requirement_count")),
    ("evaluated_applicable_requirement_count", ("decision_summary", "evaluated_applicable_requirement_count")),
    ("requirements_with_evidence_gaps", ("decision_summary", "requirements_with_missing_expected_classes")),
    ("observed_registry_object_count", ("decision_summary", "observed_registry_object_count")),
    ("profile_requirement_count", ("requirement_summary", "profile_requirement_count")),
    ("evaluated_requirement_count", ("requirement_summary", "evaluated_requirement_count")),
    ("revalidation_temporal_state", ("revalidation", "temporal_state")),
    ("revalidation_required", ("revalidation", "revalidation_required")),
) + tuple(
    (f"{section_key}_{field}", ("sections", section_key, field))
    for section_key in SUMMARY_SECTION_KEYS
    for field in ("state", "item_count")
)
SUMMARY_VALUE_LABELS = tuple(label for label, _ in _SUMMARY_PATHS)


def cei_summary_sql_columns(snapshot_model: Any = UCSClaimSnapshotCurrent) -> list[Any]:
    """Return labeled SQL scalar expressions for one compact CEI summary."""
    root = snapshot_model.bundle_json["claim_intelligence"]["claim_evidence_intelligence"]
    expressions: list[Any] = []
    for label, path in _SUMMARY_PATHS:
        expression = root
        for component in path:
            expression = expression[component]
        expressions.append(expression.as_string().label(label))
    return expressions


def _text(value: Any, maximum: int = 1_000) -> str | None:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    return rendered[:maximum]


def _optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return _text(value)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256_RE.fullmatch(value.strip()))


def _cei_upstream_snapshot_identity_matches(
    cei_snapshot_id: Any,
    *,
    revision_composite_snapshot_id: Any,
    claim_id: int,
    version_number: int,
) -> bool:
    """Validate CEI's upstream UCS identity independently of the revision ID.

    The immutable revision writer wraps the original materialization snapshot
    ID in a new ``ucs-v2r`` identity. CEI keeps its upstream ``ucs-v2`` ID.
    These identifiers are distinct by contract: the CEI identity must be a
    structurally valid ``ucs-v2`` ID bound to this exact claim and version.
    A revision-format ``ucs-v2r`` ID is never accepted as the CEI upstream ID,
    even when its text happens to equal the revision's composite ID.
    """
    cei_id = _text(cei_snapshot_id, 512)
    revision_id = _text(revision_composite_snapshot_id, 512)
    if not cei_id or not revision_id:
        return False

    parts = cei_id.split(":", 3)
    prefix = parts[0]

    # The same opaque identifier on both sides is a valid exact linkage for
    # older canonical composite-ID contracts and test fixtures. Do not apply
    # that compatibility rule to either reserved UCS namespace: those IDs
    # carry structured identity and must pass their own namespace contract.
    if cei_id == revision_id and prefix not in {"ucs-v2", "ucs-v2r"}:
        return True

    if len(parts) != 4:
        return False
    _, embedded_claim_id, embedded_version, upstream_reference = parts
    if prefix != "ucs-v2" or not upstream_reference.strip():
        return False
    try:
        return (
            embedded_claim_id == str(int(claim_id))
            and embedded_version == str(int(version_number))
        )
    except (TypeError, ValueError):
        return False


def cei_snapshot_identity_sql_matches(
    *,
    cei_snapshot_id_expression: Any,
    revision_composite_snapshot_id_expression: Any,
    claim_id_expression: Any,
    version_number_expression: Any,
) -> Any:
    """Build the SQL equivalent of the shared CEI upstream-identity contract."""
    upstream_identity = and_(
        func.split_part(cei_snapshot_id_expression, ":", 1) == "ucs-v2",
        func.split_part(cei_snapshot_id_expression, ":", 2) == cast(claim_id_expression, String),
        func.split_part(cei_snapshot_id_expression, ":", 3) == cast(version_number_expression, String),
        func.length(func.btrim(func.split_part(cei_snapshot_id_expression, ":", 4))) > 0,
    )
    # Preserve exact equality for opaque composite IDs used by older
    # canonical snapshot contracts. Reserved UCS namespaces are excluded from
    # this fallback: ``ucs-v2`` must pass the structured claim/version check,
    # and ``ucs-v2r`` is never accepted as a CEI upstream identifier.
    opaque_exact_match = and_(
        cei_snapshot_id_expression == revision_composite_snapshot_id_expression,
        func.length(func.btrim(cei_snapshot_id_expression)) > 0,
        func.split_part(cei_snapshot_id_expression, ":", 1).notin_(("ucs-v2", "ucs-v2r")),
    )
    return or_(upstream_identity, opaque_exact_match)


def _summary_status(
    *,
    claim_id: int,
    version_number: int,
    snapshot_revision_id: Any,
    composite_snapshot_id: Any,
    source_claim_hash: Any,
    canonical_claim_hash: Any,
    canonical_claim_type: Any,
    provenance_status: Any,
    values: Mapping[str, Any],
) -> str:
    if not snapshot_revision_id:
        return "NO_CURRENT_HASH_MATCH"
    if str(provenance_status or "").upper() != "CURRENT_HASH_MATCH":
        return "NO_CURRENT_HASH_MATCH"
    if not _is_sha256(source_claim_hash):
        return "NO_CURRENT_HASH_MATCH"
    if canonical_claim_hash is not None and (
        not _is_sha256(canonical_claim_hash)
        or str(source_claim_hash).casefold() != str(canonical_claim_hash).casefold()
    ):
        return "NO_CURRENT_HASH_MATCH"
    try:
        cei_claim_id = int(values.get("cei_claim_id"))
        cei_version = int(values.get("cei_claim_version"))
    except (TypeError, ValueError):
        return "CEI_NOT_MATERIALIZED" if not values.get("cei_schema_version") else "IDENTITY_MISMATCH"
    if cei_claim_id != claim_id or cei_version != version_number:
        return "IDENTITY_MISMATCH"
    if canonical_claim_type is not None:
        cei_claim_type = _text(values.get("cei_claim_type"))
        if not cei_claim_type or cei_claim_type.casefold() != str(canonical_claim_type).strip().casefold():
            return "IDENTITY_MISMATCH"
    if not _cei_upstream_snapshot_identity_matches(
        values.get("cei_composite_snapshot_id"),
        revision_composite_snapshot_id=composite_snapshot_id,
        claim_id=claim_id,
        version_number=version_number,
    ):
        return "IDENTITY_MISMATCH"
    schema_version = _text(values.get("cei_schema_version"))
    if not schema_version:
        return "CEI_NOT_MATERIALIZED"
    if schema_version not in SUPPORTED_CEI_SCHEMA_VERSIONS:
        return "UNSUPPORTED_CEI_SCHEMA"
    return "CURRENT_HASH_MATCH"


def summary_from_values(
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    snapshot_revision_id: Any = None,
    composite_snapshot_id: Any = None,
    generated_at: Any = None,
    source_claim_hash: Any = None,
    canonical_claim_hash: Any = None,
    canonical_claim_type: Any = None,
    provenance_status: Any = None,
    values: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a UI-safe CEI summary from already-selected scalar fields."""
    raw = dict(values or {})
    status = _summary_status(
        claim_id=claim_id,
        version_number=version_number,
        snapshot_revision_id=snapshot_revision_id,
        composite_snapshot_id=composite_snapshot_id,
        source_claim_hash=source_claim_hash,
        canonical_claim_hash=canonical_claim_hash,
        canonical_claim_type=canonical_claim_type,
        provenance_status=provenance_status,
        values=raw,
    )
    sections: dict[str, dict[str, Any]] = {}
    for section_key in SUMMARY_SECTION_KEYS:
        sections[section_key] = {
            "state": _text(raw.get(f"{section_key}_state")),
            "item_count": _optional_int(raw.get(f"{section_key}_item_count")),
        }

    return {
        "availability": status,
        "authority": "CLAIM_OPERATIONS_CEI",
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "schema_version": _text(raw.get("cei_schema_version")) if status == "CURRENT_HASH_MATCH" else None,
        "decision_state": _text(raw.get("decision_state")) if status == "CURRENT_HASH_MATCH" else None,
        "decision_title": _text(raw.get("decision_title")) if status == "CURRENT_HASH_MATCH" else None,
        "decision_summary": _text(raw.get("decision_summary"), 600) if status == "CURRENT_HASH_MATCH" else None,
        "question_alignment_state": _text(raw.get("question_alignment_state")) if status == "CURRENT_HASH_MATCH" else None,
        "effective_question_state": _text(raw.get("effective_question_state")) if status == "CURRENT_HASH_MATCH" else None,
        "applicable_requirement_count": _optional_int(raw.get("applicable_requirement_count")) if status == "CURRENT_HASH_MATCH" else None,
        "evaluated_applicable_requirement_count": _optional_int(raw.get("evaluated_applicable_requirement_count")) if status == "CURRENT_HASH_MATCH" else None,
        "requirements_with_evidence_gaps": _optional_int(raw.get("requirements_with_evidence_gaps")) if status == "CURRENT_HASH_MATCH" else None,
        "profile_requirement_count": _optional_int(raw.get("profile_requirement_count")) if status == "CURRENT_HASH_MATCH" else None,
        "evaluated_requirement_count": _optional_int(raw.get("evaluated_requirement_count")) if status == "CURRENT_HASH_MATCH" else None,
        "observed_registry_object_count": _optional_int(raw.get("observed_registry_object_count")) if status == "CURRENT_HASH_MATCH" else None,
        "revalidation_temporal_state": _text(raw.get("revalidation_temporal_state")) if status == "CURRENT_HASH_MATCH" else None,
        "revalidation_required": raw.get("revalidation_required") if status == "CURRENT_HASH_MATCH" and isinstance(raw.get("revalidation_required"), bool) else None,
        "sections": sections if status == "CURRENT_HASH_MATCH" else {},
        "snapshot": {
            "snapshot_revision_id": _text(snapshot_revision_id),
            "composite_snapshot_id": _text(composite_snapshot_id),
            "upstream_composite_snapshot_id": _text(raw.get("cei_composite_snapshot_id")) if status == "CURRENT_HASH_MATCH" else None,
            "generated_at": _iso(generated_at),
            "provenance_status": _text(provenance_status),
        } if snapshot_revision_id else None,
        "materialized_at": _text(raw.get("cei_materialized_at")) if status == "CURRENT_HASH_MATCH" else None,
        "notice": (
            "The summary is an exact claim-version CEI projection. Counts describe materialized CEI content and are not a sufficiency score."
            if status == "CURRENT_HASH_MATCH" else
            "No current source-hash-matched CEI projection is available for this exact claim version. This does not establish that no historical CEI materialization exists."
            if status == "NO_CURRENT_HASH_MATCH" else
            "A current canonical snapshot exists, but it does not contain a supported CEI materialization for this claim version."
            if status == "CEI_NOT_MATERIALIZED" else
            "The CEI identity or snapshot linkage did not match the exact claim version. The CEI projection is withheld."
            if status == "IDENTITY_MISMATCH" else
            "The materialized CEI schema version is not supported by this PTL projection. The detailed CEI projection is withheld."
        ),
    }


def load_claim_cei_summaries(
    db: Session,
    *,
    workspace_id: int,
    claim_versions: Sequence[tuple[int, int]],
) -> dict[tuple[int, int], dict[str, Any]]:
    """Load compact, exact-version CEI summaries in one current-snapshot query."""
    identities = tuple(sorted({(int(claim_id), int(version)) for claim_id, version in claim_versions if int(claim_id) > 0 and int(version) > 0}))
    if workspace_id < 1 or not identities:
        return {}

    columns = cei_summary_sql_columns(UCSClaimSnapshotCurrent)
    labels = [label for label, _ in _SUMMARY_PATHS]
    rows = (
        db.query(
            UCSClaimSnapshotCurrent.claim_id,
            UCSClaimSnapshotCurrent.version_number,
            UCSClaimSnapshotCurrent.snapshot_revision_id,
            UCSClaimSnapshotCurrent.composite_snapshot_id,
            UCSClaimSnapshotCurrent.source_claim_hash,
            UCSClaimSnapshotCurrent.provenance_status,
            UCSClaimSnapshotCurrent.generated_at,
            UCSClaim.claim_type.label("canonical_claim_type"),
            UCSClaim.claim_hash.label("canonical_claim_hash"),
            *columns,
        )
        .join(
            UCSClaim,
            and_(
                UCSClaim.workspace_id == UCSClaimSnapshotCurrent.workspace_id,
                UCSClaim.id == UCSClaimSnapshotCurrent.claim_id,
                UCSClaim.version_number == UCSClaimSnapshotCurrent.version_number,
            ),
        )
        .filter(
            UCSClaimSnapshotCurrent.workspace_id == workspace_id,
            tuple_(UCSClaimSnapshotCurrent.claim_id, UCSClaimSnapshotCurrent.version_number).in_(identities),
        )
        .all()
    )

    output: dict[tuple[int, int], dict[str, Any]] = {}
    for row in rows:
        claim_id = int(row[0])
        version = int(row[1])
        canonical_claim_type = row[7]
        canonical_claim_hash = row[8]
        values = {label: row[9 + index] for index, label in enumerate(labels)}
        output[(claim_id, version)] = summary_from_values(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version,
            snapshot_revision_id=row[2],
            composite_snapshot_id=row[3],
            source_claim_hash=row[4],
            canonical_claim_hash=canonical_claim_hash,
            canonical_claim_type=canonical_claim_type,
            provenance_status=row[5],
            generated_at=row[6],
            values=values,
        )

    for claim_id, version in identities:
        output.setdefault((claim_id, version), summary_from_values(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version,
        ))
    return output


_SAFE_ITEM_FIELDS = (
    "title", "display_summary", "summary", "statement", "text", "observation",
    "meaning", "outcome", "state", "status", "materiality", "priority",
    "severity", "epistemic_support", "evidence_condition", "evidence_state",
    "requirement_id", "requirement_code", "requirement_title", "requirement_ids",
    "assessment_state", "applicability_state", "applicability", "next_step",
    "recommendation", "impact", "impact_type", "trigger_type", "trigger_state",
    "event_type", "event_kind", "source_event_time", "source_observed_at",
    "observed_at", "occurred_at", "effective_from", "effective_to",
    "evidence_period_start", "evidence_period_end", "timing_basis",
    "source_label", "source_name", "source_type", "source_system",
    "what_it_establishes", "what_it_does_not_establish", "qualification",
    "limitation", "limitations", "empty_state_explanation",
)


def _safe_item(item: Any) -> dict[str, Any]:
    source = _mapping(item)
    result: dict[str, Any] = {}
    for key in _SAFE_ITEM_FIELDS:
        value = source.get(key)
        if value is None:
            continue
        if isinstance(value, bool | int | float):
            result[key] = value
        elif isinstance(value, str):
            rendered = value.strip()
            if rendered:
                result[key] = rendered[:700]
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            safe_values = [str(value_item).strip()[:240] for value_item in value if isinstance(value_item, (str, int)) and str(value_item).strip()]
            if safe_values:
                result[key] = safe_values[:12]
    # A CEI section item ID is a local CEI identity, not an actor or Registry ID.
    item_id = _text(source.get("item_id") or source.get("finding_id") or source.get("action_id") or source.get("impact_id") or source.get("trigger_id"), 120)
    if item_id:
        result["item_id"] = item_id
    return result


def _safe_section(cei: Mapping[str, Any], section_key: str, *, limit: int = 5) -> dict[str, Any]:
    sections = _mapping(cei.get("sections"))
    raw = sections.get(section_key)
    if not isinstance(raw, Mapping):
        return {
            "state": "NOT_SUPPLIED",
            "item_count": None,
            "items": [],
            "empty_state_explanation": None,
            "items_truncated": False,
        }
    raw_items = raw.get("items") if isinstance(raw.get("items"), list) else []
    safe_items = [_safe_item(item) for item in raw_items[:limit] if isinstance(item, Mapping)]
    try:
        item_count = int(raw.get("item_count")) if raw.get("item_count") is not None else None
    except (TypeError, ValueError):
        item_count = None
    return {
        "state": _text(raw.get("state"), 80) or "NOT_SUPPLIED",
        "item_count": item_count,
        "items": safe_items,
        "empty_state_explanation": _text(raw.get("empty_state_explanation"), 700),
        "items_truncated": bool(item_count is not None and item_count > len(safe_items)),
    }


def _safe_requirement(item: Any) -> dict[str, Any]:
    source = _mapping(item)
    result = _safe_item(source)
    coverage = _mapping(source.get("evidence_coverage"))
    if coverage:
        result["evidence_coverage"] = {
            key: _optional_int(coverage.get(key))
            for key in ("expected_class_count", "observed_class_count", "eligible_class_count")
            if coverage.get(key) is not None
        }
        for key in ("missing_expected_classes", "missing_observed_classes", "missing_eligible_classes"):
            values = coverage.get(key)
            if isinstance(values, list):
                result["evidence_coverage"][key] = [str(value)[:120] for value in values[:12] if value is not None]
        if coverage.get("eligibility_state") is not None:
            result["evidence_coverage"]["eligibility_state"] = _text(coverage.get("eligibility_state"), 80)
    return result


def project_claim_cei_detail(
    cei_value: Any,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    claim: Mapping[str, Any],
    snapshot_revision_id: Any,
    composite_snapshot_id: Any,
    source_claim_hash: Any,
    generated_at: Any,
) -> dict[str, Any]:
    """Return the four bounded PTL presentation groups for one exact CEI revision."""
    cei = _mapping(cei_value)
    if not cei:
        return {
            "availability": "CEI_NOT_MATERIALIZED",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "groups": {},
            "notice": "A current canonical snapshot exists, but it does not contain CEI for this exact claim version.",
        }

    if not _is_sha256(source_claim_hash):
        return {
            "availability": "NO_CURRENT_HASH_MATCH",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "groups": {},
            "notice": "The current immutable revision does not carry a valid canonical source hash. The CEI detail is withheld.",
        }

    cei_claim = _mapping(cei.get("claim"))
    try:
        identity_matches = int(cei_claim.get("claim_id")) == claim_id and int(cei_claim.get("version_number")) == version_number
    except (TypeError, ValueError):
        identity_matches = False
    expected_claim_type = _text(claim.get("claim_type"))
    if expected_claim_type:
        cei_claim_type = _text(cei_claim.get("claim_type"))
        identity_matches = identity_matches and bool(cei_claim_type) and cei_claim_type.casefold() == expected_claim_type.casefold()
    if not identity_matches or not _cei_upstream_snapshot_identity_matches(
        cei.get("composite_snapshot_id"),
        revision_composite_snapshot_id=composite_snapshot_id,
        claim_id=claim_id,
        version_number=version_number,
    ):
        return {
            "availability": "IDENTITY_MISMATCH",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "groups": {},
            "notice": "The CEI identity or snapshot linkage does not match this exact claim version. The detail has been withheld.",
        }

    schema_version = _text(cei.get("schema_version"))
    if schema_version not in SUPPORTED_CEI_SCHEMA_VERSIONS:
        return {
            "availability": "UNSUPPORTED_CEI_SCHEMA",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "schema_version": schema_version,
            "groups": {},
            "notice": "This CEI schema version is not supported by the PTL projection. The original Claim Operations view remains authoritative.",
        }

    questions = _mapping(cei.get("questions"))
    decision = _mapping(cei.get("decision_summary"))
    requirement_summary = _mapping(cei.get("requirement_summary"))
    raw_requirements = cei.get("requirement_assessments") if isinstance(cei.get("requirement_assessments"), list) else []
    declared_period = _mapping(_mapping(cei.get("scope")).get("declared_period"))
    observed_period = _mapping(_mapping(cei.get("scope")).get("observed_evidence_period"))

    assessment = {
        "questions": {
            "canonical_question": _text(questions.get("canonical_question"), 1_200),
            "submitted_question": _text(questions.get("submitted_question"), 1_200),
            "effective_decision_question": _text(questions.get("effective_decision_question"), 1_200),
            "alignment_state": _text(questions.get("alignment_state"), 100),
            "effective_question_state": _text(questions.get("effective_question_state"), 100),
            "alignment_limitation": _text(questions.get("alignment_limitation"), 700),
        },
        "decision_summary": {
            "state": _text(decision.get("state"), 100),
            "title": _text(decision.get("title"), 160),
            "summary": _text(decision.get("summary"), 1_200),
            "applicable_requirement_count": _optional_int(decision.get("applicable_requirement_count")),
            "evaluated_applicable_requirement_count": _optional_int(decision.get("evaluated_applicable_requirement_count")),
            "requirements_with_missing_expected_classes": _optional_int(decision.get("requirements_with_missing_expected_classes")),
            "observed_registry_object_count": _optional_int(decision.get("observed_registry_object_count")),
            "boundary": "Registry population is context, not an evidence-sufficiency score. Requirement assessment presence is not proof of satisfaction.",
        },
        "requirement_summary": {
            "profile_requirement_count": _optional_int(requirement_summary.get("profile_requirement_count")),
            "evaluated_requirement_count": _optional_int(requirement_summary.get("evaluated_requirement_count")),
            "not_evaluated_requirement_count": _optional_int(requirement_summary.get("not_evaluated_requirement_count")),
            "coverage_semantics": _text(requirement_summary.get("coverage_semantics"), 700),
        },
        "declared_period": {
            "start": _text(declared_period.get("start")),
            "end": _text(declared_period.get("end")),
        } if declared_period else None,
        "observed_evidence_period": {
            "start": _text(observed_period.get("start")),
            "end": _text(observed_period.get("end")),
        } if observed_period else None,
        "requirement_assessments": [_safe_requirement(item) for item in raw_requirements[:12] if isinstance(item, Mapping)],
        "requirement_assessments_truncated": len(raw_requirements) > 12,
    }

    decision_intelligence = {
        "key_findings": _safe_section(cei, "key_findings", limit=5),
        "supporting_findings": _safe_section(cei, "strengths", limit=5),
    }
    evidence_quality = {
        "weaknesses_limitations": _safe_section(cei, "weaknesses_limitations", limit=8),
        "observed_controls": _safe_section(cei, "observed_controls", limit=8),
        "observed_risks": _safe_section(cei, "observed_risks", limit=8),
    }

    revalidation = _mapping(cei.get("revalidation"))
    raw_actions = cei.get("follow_up_actions") if isinstance(cei.get("follow_up_actions"), list) else []
    raw_timeline = _mapping(cei.get("evidence_timeline"))
    timeline_items = raw_timeline.get("items") if isinstance(raw_timeline.get("items"), list) else []
    relationship_root = _mapping(cei.get("relationship_dependencies"))
    graph_summary = _mapping(relationship_root.get("graph_summary"))
    raw_relationship_items = relationship_root.get("evidence_backed_edges")
    if not isinstance(raw_relationship_items, list):
        raw_relationship_items = relationship_root.get("observed_or_materialized_edges")
    if not isinstance(raw_relationship_items, list):
        raw_relationship_items = []

    continuous_assurance = {
        "revalidation": {
            "temporal_state": _text(revalidation.get("temporal_state"), 100),
            "revalidation_required": revalidation.get("revalidation_required") if isinstance(revalidation.get("revalidation_required"), bool) else None,
            "snapshot_comparison_state": _text(_mapping(revalidation.get("snapshot_comparison")).get("state"), 100),
            "boundary": _text(revalidation.get("boundary"), 700),
        },
        "revalidation_impact": _safe_section(cei, "revalidation_impact", limit=5),
        "follow_up_actions": {
            "item_count": len(raw_actions),
            "items": [_safe_item(item) for item in raw_actions[:5] if isinstance(item, Mapping)],
            "items_truncated": len(raw_actions) > 5,
            "authority": "CLAIM_OPERATIONS_CEI_ROOT_FOLLOW_UP_ACTIONS",
        },
        "trust_drivers": _safe_section(cei, "trust_drivers", limit=5),
        "revalidation_triggers": _safe_section(cei, "revalidation_triggers", limit=5),
        "evidence_timeline": {
            "item_count": _optional_int(_mapping(_mapping(cei.get("sections")).get("evidence_timeline")).get("item_count")),
            "summary": _safe_item(_mapping(raw_timeline.get("summary"))),
            "display_timezone": _text(raw_timeline.get("display_timezone"), 80),
            "timezone_policy": _text(raw_timeline.get("timezone_policy"), 300),
            "items": [_safe_item(item) for item in timeline_items[:10] if isinstance(item, Mapping)],
            "items_truncated": len(timeline_items) > 10,
            "boundary": "Chronological proximity does not establish causation.",
        },
        "relationship_dependencies": {
            "section": _safe_section(cei, "relationship_dependencies", limit=5),
            "graph_summary": {
                key: _optional_int(graph_summary.get(key))
                for key in (
                    "node_count", "edge_count", "established_object_linked_edge_count",
                    "unresolved_candidate_edge_count", "conflicted_edge_count",
                    "source_metric_node_count", "omitted_nodes_by_projection_limit",
                    "omitted_edges_by_projection_limit",
                ) if graph_summary.get(key) is not None
            },
            "evidence_backed_edges": [_safe_item(item) for item in raw_relationship_items[:8] if isinstance(item, Mapping)],
            "items_truncated": len(raw_relationship_items) > 8,
            "boundary": _text(relationship_root.get("boundary"), 700),
        },
    }

    return {
        "availability": "AVAILABLE",
        "authority": "CLAIM_OPERATIONS_CEI",
        "workspace_id": workspace_id,
        "claim": {
            "claim_id": claim_id,
            "claim_number": claim.get("claim_number"),
            "name": _text(claim.get("name"), 255),
            "claim_type": _text(claim.get("claim_type"), 64),
            "pillar_number": _optional_int(claim.get("pillar_number")),
            "version_number": version_number,
            "lifecycle": _text(claim.get("lifecycle"), 40),
            "visibility": _text(claim.get("visibility"), 40),
        },
        "snapshot": {
            "snapshot_revision_id": _text(snapshot_revision_id),
            "composite_snapshot_id": _text(composite_snapshot_id),
            "upstream_composite_snapshot_id": _text(cei.get("composite_snapshot_id")),
            "source_claim_hash": _text(source_claim_hash),
            "provenance_status": "CURRENT_HASH_MATCH",
            "generated_at": _iso(generated_at),
            "materialized_at": _text(cei.get("materialized_at")),
            "schema_version": schema_version,
            "engine_version": _text(cei.get("engine_version")),
        },
        "groups": {
            "assessment": assessment,
            "decision_intelligence": decision_intelligence,
            "evidence_quality": evidence_quality,
            "continuous_assurance": continuous_assurance,
        },
        "notices": [
            "This is a claim-version-specific internal CEI projection. Claim lifecycle, visibility, TVS verification and PTL publication are separate governance facts.",
            "A missing evidence class, empty section or unobserved control does not prove that the underlying source record or control does not exist elsewhere.",
            "The CEI assessment is limited to its effective question, declared scope, evaluated requirements and the exact materialized snapshot.",
            "The CEI evidence timeline is not a causal sequence. Relationship candidates and configured graph families do not establish real-world relationships.",
            "Detailed Registry payloads, raw graph nodes/edges, actor identifiers and internal workpapers are not exposed by this PTL projection.",
        ],
    }


def get_public_claim_cei_detail(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> dict[str, Any]:
    """Read CEI for one exact LOCKED/PUBLIC claim version, only from current hash-matched snapshot."""
    if workspace_id < 1 or claim_id < 1 or version_number < 1:
        raise ValueError("workspace_id, claim_id and version_number must be positive.")
    cei_expression = UCSClaimSnapshotCurrent.bundle_json["claim_intelligence"]["claim_evidence_intelligence"]
    row = (
        db.query(
            UCSClaim.id,
            UCSClaim.claim_number,
            UCSClaim.name,
            UCSClaim.claim_type,
            UCSClaim.pillar_number,
            UCSClaim.version_number,
            UCSClaim.lifecycle,
            UCSClaim.visibility,
            UCSClaim.claim_hash,
            UCSClaimSnapshotCurrent.snapshot_revision_id,
            UCSClaimSnapshotCurrent.composite_snapshot_id,
            UCSClaimSnapshotCurrent.source_claim_hash,
            UCSClaimSnapshotCurrent.generated_at,
            UCSClaimSnapshotCurrent.provenance_status,
            cei_expression.label("claim_evidence_intelligence"),
        )
        .join(
            UCSClaimSnapshotCurrent,
            and_(
                UCSClaimSnapshotCurrent.workspace_id == UCSClaim.workspace_id,
                UCSClaimSnapshotCurrent.claim_id == UCSClaim.id,
                UCSClaimSnapshotCurrent.version_number == UCSClaim.version_number,
            ),
        )
        .filter(
            UCSClaim.workspace_id == workspace_id,
            UCSClaim.id == claim_id,
            UCSClaim.version_number == version_number,
            UCSClaim.lifecycle == "LOCKED",
            UCSClaim.visibility == "PUBLIC",
        )
        .first()
    )

    if row is None:
        claim_exists = (
            db.query(UCSClaim.id)
            .filter(
                UCSClaim.workspace_id == workspace_id,
                UCSClaim.id == claim_id,
                UCSClaim.version_number == version_number,
                UCSClaim.lifecycle == "LOCKED",
                UCSClaim.visibility == "PUBLIC",
            )
            .first()
        )
        status = "NO_CURRENT_HASH_MATCH" if claim_exists else "CLAIM_VERSION_NOT_FOUND"
        return {
            "availability": status,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "groups": {},
            "notice": (
                "No current source-hash-matched immutable CEI snapshot is available for this exact version. Historical CEI availability is not inferred."
                if status == "NO_CURRENT_HASH_MATCH" else
                "The requested claim version does not exist in this workspace."
            ),
        }

    claim_projection = {
        "claim_id": int(row[0]),
        "claim_number": row[1],
        "name": row[2],
        "claim_type": row[3],
        "pillar_number": row[4],
        "lifecycle": row[6],
        "visibility": row[7],
    }
    if (
        str(row[13] or "").upper() != "CURRENT_HASH_MATCH"
        or not _is_sha256(row[8])
        or not _is_sha256(row[11])
        or str(row[8]).casefold() != str(row[11]).casefold()
    ):
        return {
            "availability": "NO_CURRENT_HASH_MATCH",
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "groups": {},
            "notice": "The exact claim source hash does not match a current immutable CEI snapshot. Historical CEI availability is not inferred.",
        }

    return project_claim_cei_detail(
        row[14],
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim=claim_projection,
        snapshot_revision_id=row[9],
        composite_snapshot_id=row[10],
        source_claim_hash=row[11],
        generated_at=row[12],
    )


__all__ = [
    "SUPPORTED_CEI_SCHEMA_VERSIONS",
    "SUMMARY_SECTION_KEYS",
    "SUMMARY_VALUE_LABELS",
    "cei_summary_sql_columns",
    "summary_from_values",
    "cei_snapshot_identity_sql_matches",
    "load_claim_cei_summaries",
    "project_claim_cei_detail",
    "get_public_claim_cei_detail",
]
