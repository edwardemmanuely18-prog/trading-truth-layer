from __future__ import annotations

from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.identifiers import (
    ContractValidationError,
    validate_opaque_id,
    validate_positive_integer,
)


class FindingReviewContractError(ValueError):
    """A review or approval request violates the IIS-07-04 contract."""


REVIEW_DECISIONS = frozenset({"RECOMMEND", "CHALLENGE", "RETURN_FOR_REVISION"})
APPROVAL_DECISIONS = frozenset({"APPROVE", "RETURN_FOR_REVISION", "DECLINE_APPROVAL"})
CHALLENGE_REFERENCE_TYPES = {
    "FINDING": frozenset({"EVIDENCE_RELATIONSHIP"}),
    "CONCLUSION": frozenset({"FINDING_VERSION"}),
}
_ALLOWED_REVIEW_FIELDS = frozenset({
    "review_decision", "rationale", "reviewer_comments", "challenge_references", "idempotency_key"
})
_ALLOWED_APPROVAL_FIELDS = frozenset({"decision", "rationale", "idempotency_key"})


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise FindingReviewContractError(f"{field} must be text")
    result = value.strip()
    if not minimum <= len(result) <= maximum:
        raise FindingReviewContractError(f"{field} must contain {minimum} to {maximum} characters")
    return result


def _opaque(value: Any, field: str) -> str:
    try:
        return validate_opaque_id(value, field)
    except ContractValidationError as exc:
        raise FindingReviewContractError(str(exc)) from exc


def _positive(value: Any, field: str) -> int:
    try:
        return int(validate_positive_integer(value, field))
    except ContractValidationError as exc:
        raise FindingReviewContractError(str(exc)) from exc


def _idempotency_key(value: Any) -> str:
    result = _opaque(value, "idempotency_key")
    if len(result) < 8:
        raise FindingReviewContractError("idempotency_key must contain at least 8 characters")
    return result


def normalize_review_payload(payload: Mapping[str, Any], *, record_type: str) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise FindingReviewContractError("review payload must be an object")
    record_type = str(record_type).strip().upper()
    if record_type not in CHALLENGE_REFERENCE_TYPES:
        raise FindingReviewContractError("record_type must be FINDING or CONCLUSION")
    extra = set(payload) - _ALLOWED_REVIEW_FIELDS
    if extra:
        raise FindingReviewContractError(f"review payload contains unsupported fields: {', '.join(sorted(extra))}")

    decision = _text(payload.get("review_decision"), "review_decision", 2, 32).upper()
    if decision not in REVIEW_DECISIONS:
        raise FindingReviewContractError(f"Unsupported review_decision: {decision}")
    rationale = _text(payload.get("rationale"), "rationale", 16, 5000)

    comments = payload.get("reviewer_comments", [])
    if comments is None:
        comments = []
    if not isinstance(comments, list) or len(comments) > 50:
        raise FindingReviewContractError("reviewer_comments must be a list with at most 50 entries")
    normalized_comments = [_text(item, "reviewer_comments entry", 1, 2000) for item in comments]

    challenges = payload.get("challenge_references", [])
    if challenges is None:
        challenges = []
    if not isinstance(challenges, list) or len(challenges) > 100:
        raise FindingReviewContractError("challenge_references must be a list with at most 100 entries")
    normalized_challenges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int | None]] = set()
    for index, item in enumerate(challenges):
        if not isinstance(item, Mapping):
            raise FindingReviewContractError(f"challenge_references[{index}] must be an object")
        ref_type = _text(item.get("reference_type"), "challenge reference_type", 2, 40).upper()
        if ref_type not in CHALLENGE_REFERENCE_TYPES[record_type]:
            raise FindingReviewContractError(f"Unsupported {record_type.lower()} challenge reference type: {ref_type}")
        expected = {"reference_type", "reference_id"}
        if record_type == "CONCLUSION":
            expected.add("reference_version")
        if set(item) - expected or not expected.issubset(set(item)):
            raise FindingReviewContractError(f"challenge_references[{index}] has missing or unsupported fields")
        ref_id = _opaque(item.get("reference_id"), "challenge reference_id")
        ref_version = _positive(item.get("reference_version"), "challenge reference_version") if record_type == "CONCLUSION" else None
        identity = (ref_type, ref_id, ref_version)
        if identity in seen:
            raise FindingReviewContractError("challenge_references cannot contain duplicates")
        seen.add(identity)
        normalized = {"reference_type": ref_type, "reference_id": ref_id}
        if ref_version is not None:
            normalized["reference_version"] = ref_version
        normalized_challenges.append(normalized)

    if decision == "CHALLENGE" and not normalized_challenges:
        raise FindingReviewContractError("CHALLENGE requires at least one exact challenge reference")

    return {
        "review_decision": decision,
        "rationale": rationale,
        "reviewer_comments": normalized_comments,
        "challenge_references": normalized_challenges,
        "idempotency_key": _idempotency_key(payload.get("idempotency_key")),
    }


def normalize_approval_payload(payload: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(payload, Mapping):
        raise FindingReviewContractError("approval payload must be an object")
    extra = set(payload) - _ALLOWED_APPROVAL_FIELDS
    if extra:
        raise FindingReviewContractError(f"approval payload contains unsupported fields: {', '.join(sorted(extra))}")
    decision = _text(payload.get("decision"), "decision", 2, 32).upper()
    if decision not in APPROVAL_DECISIONS:
        raise FindingReviewContractError(f"Unsupported approval decision: {decision}")
    return {
        "decision": decision,
        "rationale": _text(payload.get("rationale"), "rationale", 16, 5000),
        "idempotency_key": _idempotency_key(payload.get("idempotency_key")),
    }


__all__ = [
    "FindingReviewContractError", "REVIEW_DECISIONS", "APPROVAL_DECISIONS",
    "normalize_review_payload", "normalize_approval_payload",
]
