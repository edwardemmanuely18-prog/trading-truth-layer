from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping

from .identifiers import (
    CanonicalReference,
    ContractValidationError,
    validate_opaque_id,
    validate_positive_integer,
)


class FindingContractError(ValueError):
    """A finding, conclusion or materiality contract is invalid."""


FINDING_OUTCOMES = frozenset({
    "ESTABLISHED_WITHIN_SCOPE",
    "PARTIALLY_ESTABLISHED",
    "NOT_ESTABLISHED",
    "INCONCLUSIVE",
    "UNABLE_TO_ASSESS",
})

FINDING_WORKFLOW_STATES = frozenset({
    "DRAFT", "UNDER_REVIEW", "APPROVED", "SUPERSEDED", "WITHDRAWN",
})

EPISTEMIC_SUPPORT_TYPES = frozenset({
    "OBSERVED", "CALCULATED", "CORROBORATED", "INFERRED", "NOT_ESTABLISHED",
})

EVIDENCE_CONDITIONS = frozenset({
    "COMPLETE", "PARTIAL", "GAP", "CONFLICT", "STALE", "REVISED", "UNAVAILABLE",
})

FINDING_RELATIONSHIP_TYPES = frozenset({
    "SUPPORTS", "CONTRADICTS", "DERIVED_FROM", "LIMITS", "CORROBORATES",
})

MATERIALITY_ASSESSMENTS = frozenset({
    "MATERIAL", "NON_MATERIAL", "UNKNOWN", "NOT_ASSESSED",
})

# The blueprint requires typed findings but does not prescribe a closed taxonomy.
# Keep the type code bounded and canonical rather than inventing a fixed taxonomy.
_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")


_FINDING_FIELDS = frozenset({
    "finding_id", "finding_version", "supersedes_version", "investigation_id",
    "scope_version_id", "scope_version_number", "finding_type", "title",
    "statement", "subject_reference", "scope_statement", "criteria",
    "epistemic_support", "evidence_condition", "outcome", "workflow_status",
    "materiality_assessment", "evidence_relationships", "limitations",
    "unresolved_matters", "claim_verification_reference", "idempotency_key",
})

_CONCLUSION_FIELDS = frozenset({
    "conclusion_id", "conclusion_version", "supersedes_version", "investigation_id",
    "scope_version_id", "scope_version_number", "title", "statement",
    "conclusion_basis", "finding_references", "outcome", "workflow_status",
    "materiality_assessment", "limitations", "unresolved_matters",
    "claim_verification_reference", "idempotency_key",
})

_MATERIALITY_FIELDS = frozenset({
    "assessment_id", "assessment_version", "assessment", "scope_version_id",
    "scope_version_number", "reason_codes", "rationale", "policy_code",
    "policy_version", "assessed_at",
})

_RELATIONSHIP_FIELDS = frozenset({"relationship_type", "canonical_reference", "rationale"})
_REFERENCE_FIELDS = frozenset({"domain", "object_type", "canonical_id", "version", "snapshot_id"})
_SUBJECT_FIELDS = frozenset({"type", "id"})
_FINDING_REFERENCE_FIELDS = frozenset({"finding_id", "finding_version"})


def _object(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise FindingContractError(f"{field} must be an object")
    return value


def _reject_extra(value: Mapping[str, Any], allowed: frozenset[str], field: str) -> None:
    extra = set(value) - allowed
    if extra:
        raise FindingContractError(f"Unsupported {field} fields: {sorted(str(item) for item in extra)}")


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise FindingContractError(f"{field} must be text")
    normalized = value.strip()
    if not minimum <= len(normalized) <= maximum:
        raise FindingContractError(f"{field} must contain {minimum} to {maximum} characters")
    return normalized


def _identifier(value: Any, field: str) -> str:
    try:
        return validate_opaque_id(value, field)
    except ContractValidationError as exc:
        raise FindingContractError(str(exc)) from exc


def _positive(value: Any, field: str, *, maximum: int = 2_147_483_647) -> int:
    try:
        result = validate_positive_integer(value, field, maximum=maximum)
    except ContractValidationError as exc:
        raise FindingContractError(str(exc)) from exc
    return int(result)


def _idempotency_key(value: Any) -> str:
    normalized = _identifier(value, "idempotency_key")
    if len(normalized) < 8:
        raise FindingContractError("idempotency_key must contain at least 8 characters")
    return normalized


def _code(value: Any, field: str) -> str:
    normalized = _text(value, field, 2, 64).upper()
    if not _CODE_PATTERN.fullmatch(normalized):
        raise FindingContractError(f"{field} must be an uppercase code using letters, digits and underscores")
    return normalized


def _choice(value: Any, field: str, allowed: frozenset[str]) -> str:
    normalized = _text(value, field, 2, 64).upper()
    if normalized not in allowed:
        raise FindingContractError(f"Unsupported {field}: {normalized}")
    return normalized


def _string_list(
    value: Any,
    field: str,
    *,
    minimum: int = 0,
    maximum: int = 100,
    item_minimum: int = 1,
    item_maximum: int = 2000,
) -> list[str]:
    if value is None:
        value = []
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise FindingContractError(f"{field} must be a list with {minimum} to {maximum} entries")
    result = [_text(item, f"{field} entry", item_minimum, item_maximum) for item in value]
    normalized_keys = [item.casefold() for item in result]
    if len(normalized_keys) != len(set(normalized_keys)):
        raise FindingContractError(f"{field} cannot contain duplicate entries")
    return result


def _timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise FindingContractError(f"{field} must be an ISO-8601 timestamp with timezone")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise FindingContractError(f"{field} must be an ISO-8601 timestamp with timezone") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise FindingContractError(f"{field} must include a timezone offset")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_reference(value: Any, field: str) -> dict[str, str | None]:
    item = _object(value, field)
    _reject_extra(item, _REFERENCE_FIELDS, field)
    try:
        reference = CanonicalReference.from_mapping(dict(item))
    except ContractValidationError as exc:
        raise FindingContractError(f"{field}: {exc}") from exc
    return reference.as_dict()


def _subject_reference(value: Any) -> dict[str, str]:
    item = _object(value, "subject_reference")
    _reject_extra(item, _SUBJECT_FIELDS, "subject_reference")
    return {
        "type": _code(item.get("type"), "subject_reference.type"),
        "id": _identifier(item.get("id"), "subject_reference.id"),
    }


def _normalize_materiality(
    value: Any,
    *,
    scope_version_id: str,
    scope_version_number: int,
) -> dict[str, Any]:
    item = _object(value, "materiality_assessment")
    _reject_extra(item, _MATERIALITY_FIELDS, "materiality_assessment")

    item_scope_id = _identifier(item.get("scope_version_id"), "materiality_assessment.scope_version_id")
    item_scope_number = _positive(item.get("scope_version_number"), "materiality_assessment.scope_version_number")
    if item_scope_id != scope_version_id or item_scope_number != scope_version_number:
        raise FindingContractError("Materiality assessment must use the exact finding/conclusion scope version")

    reason_codes = [_code(code, "materiality_assessment.reason_codes entry") for code in _string_list(
        item.get("reason_codes"), "materiality_assessment.reason_codes", minimum=1, maximum=30,
        item_minimum=2, item_maximum=64,
    )]
    return {
        "assessment_id": _identifier(item.get("assessment_id"), "materiality_assessment.assessment_id"),
        "assessment_version": _positive(item.get("assessment_version"), "materiality_assessment.assessment_version"),
        "assessment": _choice(item.get("assessment"), "materiality_assessment.assessment", MATERIALITY_ASSESSMENTS),
        "scope_version_id": item_scope_id,
        "scope_version_number": item_scope_number,
        "reason_codes": reason_codes,
        "rationale": _text(item.get("rationale"), "materiality_assessment.rationale", 12, 4000),
        "policy_code": _code(item.get("policy_code"), "materiality_assessment.policy_code"),
        "policy_version": _text(item.get("policy_version"), "materiality_assessment.policy_version", 1, 96),
        "assessed_at": _timestamp(item.get("assessed_at"), "materiality_assessment.assessed_at"),
    }


def _normalize_relationships(value: Any) -> list[dict[str, Any]]:
    if value is None:
        value = []
    if not isinstance(value, list) or len(value) > 250:
        raise FindingContractError("evidence_relationships must be a list with at most 250 entries")
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str | None, str | None]] = set()
    for index, raw in enumerate(value):
        item = _object(raw, f"evidence_relationships[{index}]")
        _reject_extra(item, _RELATIONSHIP_FIELDS, f"evidence_relationships[{index}]")
        relationship = _choice(item.get("relationship_type"), "relationship_type", FINDING_RELATIONSHIP_TYPES)
        reference = _canonical_reference(item.get("canonical_reference"), f"evidence_relationships[{index}].canonical_reference")
        identity = (
            relationship, reference["domain"], reference["object_type"], reference["canonical_id"],
            reference["version"], reference["snapshot_id"],
        )
        if identity in seen:
            raise FindingContractError("evidence_relationships cannot repeat the same relationship and canonical reference")
        seen.add(identity)
        result.append({
            "relationship_type": relationship,
            "canonical_reference": reference,
            "rationale": _text(item.get("rationale"), f"evidence_relationships[{index}].rationale", 8, 2000),
        })
    return result


def _normalize_claim_verification_reference(value: Any) -> dict[str, str | None] | None:
    if value is None:
        return None
    reference = _canonical_reference(value, "claim_verification_reference")
    if reference["domain"] != "TVS" or reference["object_type"] != "VERIFICATION_CERTIFICATE":
        raise FindingContractError(
            "claim_verification_reference must point to the canonical TVS VERIFICATION_CERTIFICATE"
        )
    if not reference["version"] and not reference["snapshot_id"]:
        raise FindingContractError("claim_verification_reference must identify an exact version or snapshot")
    return reference


def _normalize_version_chain(item: Mapping[str, Any], version_field: str) -> tuple[int, int | None]:
    version = _positive(item.get(version_field), version_field)
    supersedes_raw = item.get("supersedes_version")
    supersedes = _positive(supersedes_raw, "supersedes_version") if supersedes_raw is not None else None
    if version == 1 and supersedes is not None:
        raise FindingContractError("Version 1 cannot supersede an earlier version")
    if version > 1 and supersedes != version - 1:
        raise FindingContractError("A revised record must identify the immediately preceding version")
    return version, supersedes


def normalize_finding(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a versioned finding without creating a verification verdict.

    Workflow status, substantive outcome, epistemic support, evidence condition,
    materiality and TVS claim-verification lineage are deliberately distinct.
    """
    item = _object(payload, "finding")
    _reject_extra(item, _FINDING_FIELDS, "finding")
    finding_version, supersedes_version = _normalize_version_chain(item, "finding_version")
    investigation_id = _identifier(item.get("investigation_id"), "investigation_id")
    scope_version_id = _identifier(item.get("scope_version_id"), "scope_version_id")
    scope_version_number = _positive(item.get("scope_version_number"), "scope_version_number")
    workflow_status = _choice(item.get("workflow_status", "DRAFT"), "workflow_status", FINDING_WORKFLOW_STATES)
    relationships = _normalize_relationships(item.get("evidence_relationships", []))
    if workflow_status in {"UNDER_REVIEW", "APPROVED", "SUPERSEDED"} and not relationships:
        raise FindingContractError(f"{workflow_status} findings require canonical evidence/calculation/event/hypothesis relationships")

    return {
        "finding_id": _identifier(item.get("finding_id"), "finding_id"),
        "finding_version": finding_version,
        "supersedes_version": supersedes_version,
        "investigation_id": investigation_id,
        "scope_version_id": scope_version_id,
        "scope_version_number": scope_version_number,
        "finding_type": _code(item.get("finding_type"), "finding_type"),
        "title": _text(item.get("title"), "title", 5, 240),
        "statement": _text(item.get("statement"), "statement", 24, 10_000),
        "subject_reference": _subject_reference(item.get("subject_reference")),
        "scope_statement": _text(item.get("scope_statement"), "scope_statement", 12, 4000),
        "criteria": _string_list(item.get("criteria"), "criteria", minimum=1, maximum=50, item_minimum=8, item_maximum=2000),
        "epistemic_support": _choice(item.get("epistemic_support"), "epistemic_support", EPISTEMIC_SUPPORT_TYPES),
        "evidence_condition": _choice(item.get("evidence_condition"), "evidence_condition", EVIDENCE_CONDITIONS),
        "outcome": _choice(item.get("outcome"), "outcome", FINDING_OUTCOMES),
        "workflow_status": workflow_status,
        "materiality_assessment": _normalize_materiality(
            item.get("materiality_assessment"),
            scope_version_id=scope_version_id,
            scope_version_number=scope_version_number,
        ),
        "evidence_relationships": relationships,
        "limitations": _string_list(item.get("limitations", []), "limitations", maximum=100, item_maximum=4000),
        "unresolved_matters": _string_list(item.get("unresolved_matters", []), "unresolved_matters", maximum=100, item_maximum=4000),
        "claim_verification_reference": _normalize_claim_verification_reference(item.get("claim_verification_reference")),
        "idempotency_key": _idempotency_key(item.get("idempotency_key")),
    }


def _normalize_finding_references(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= 250:
        raise FindingContractError("finding_references must contain 1 to 250 exact finding versions")
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for index, raw in enumerate(value):
        item = _object(raw, f"finding_references[{index}]")
        _reject_extra(item, _FINDING_REFERENCE_FIELDS, f"finding_references[{index}]")
        reference = {
            "finding_id": _identifier(item.get("finding_id"), f"finding_references[{index}].finding_id"),
            "finding_version": _positive(item.get("finding_version"), f"finding_references[{index}].finding_version"),
        }
        identity = (reference["finding_id"], reference["finding_version"])
        if identity in seen:
            raise FindingContractError("finding_references cannot contain duplicate finding versions")
        seen.add(identity)
        result.append(reference)
    return result


def normalize_conclusion(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a versioned investigation conclusion linked to exact finding versions."""
    item = _object(payload, "conclusion")
    _reject_extra(item, _CONCLUSION_FIELDS, "conclusion")
    conclusion_version, supersedes_version = _normalize_version_chain(item, "conclusion_version")
    investigation_id = _identifier(item.get("investigation_id"), "investigation_id")
    scope_version_id = _identifier(item.get("scope_version_id"), "scope_version_id")
    scope_version_number = _positive(item.get("scope_version_number"), "scope_version_number")
    workflow_status = _choice(item.get("workflow_status", "DRAFT"), "workflow_status", FINDING_WORKFLOW_STATES)
    finding_references = _normalize_finding_references(item.get("finding_references"))

    return {
        "conclusion_id": _identifier(item.get("conclusion_id"), "conclusion_id"),
        "conclusion_version": conclusion_version,
        "supersedes_version": supersedes_version,
        "investigation_id": investigation_id,
        "scope_version_id": scope_version_id,
        "scope_version_number": scope_version_number,
        "title": _text(item.get("title"), "title", 5, 240),
        "statement": _text(item.get("statement"), "statement", 24, 10_000),
        "conclusion_basis": _text(item.get("conclusion_basis"), "conclusion_basis", 16, 8000),
        "finding_references": finding_references,
        "outcome": _choice(item.get("outcome"), "outcome", FINDING_OUTCOMES),
        "workflow_status": workflow_status,
        "materiality_assessment": _normalize_materiality(
            item.get("materiality_assessment"),
            scope_version_id=scope_version_id,
            scope_version_number=scope_version_number,
        ),
        "limitations": _string_list(item.get("limitations", []), "limitations", maximum=100, item_maximum=4000),
        "unresolved_matters": _string_list(item.get("unresolved_matters", []), "unresolved_matters", maximum=100, item_maximum=4000),
        "claim_verification_reference": _normalize_claim_verification_reference(item.get("claim_verification_reference")),
        "idempotency_key": _idempotency_key(item.get("idempotency_key")),
    }


__all__ = [
    "EVIDENCE_CONDITIONS",
    "EPISTEMIC_SUPPORT_TYPES",
    "FINDING_OUTCOMES",
    "FINDING_RELATIONSHIP_TYPES",
    "FINDING_WORKFLOW_STATES",
    "MATERIALITY_ASSESSMENTS",
    "FindingContractError",
    "normalize_conclusion",
    "normalize_finding",
]
