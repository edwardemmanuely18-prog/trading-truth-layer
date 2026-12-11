from __future__ import annotations

from typing import Any, Mapping

from .identifiers import ContractValidationError, validate_opaque_id


class ActionCompletionContractError(ValueError):
    """Invalid canonical completion-evidence, validation or issue-resolution request."""


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ActionCompletionContractError(f"{field} must be text")
    result = value.strip()
    if not minimum <= len(result) <= maximum:
        raise ActionCompletionContractError(f"{field} must contain {minimum} to {maximum} characters")
    return result


def _id(value: Any, field: str) -> str:
    try:
        return validate_opaque_id(value, field)
    except ContractValidationError as exc:
        raise ActionCompletionContractError(str(exc)) from exc


def _key(value: Any) -> str:
    result = _id(value, "idempotency_key")
    if len(result) < 8:
        raise ActionCompletionContractError("idempotency_key must contain at least 8 characters")
    return result


def _object(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ActionCompletionContractError(f"{field} must be an object")
    return value


def _strict(value: Mapping[str, Any], allowed: set[str], field: str) -> None:
    extra = set(value) - allowed
    if extra:
        raise ActionCompletionContractError(f"Unsupported {field} fields: {sorted(str(x) for x in extra)}")


def normalize_completion_evidence_submission(payload: Mapping[str, Any]) -> dict[str, Any]:
    item = _object(payload, "completion evidence submission")
    _strict(item, {"evidence_link_ids", "submission_rationale", "idempotency_key"}, "completion evidence submission")
    evidence_ids = item.get("evidence_link_ids")
    if not isinstance(evidence_ids, list) or not 1 <= len(evidence_ids) <= 50:
        raise ActionCompletionContractError("evidence_link_ids must contain 1 to 50 canonical IIS evidence-link IDs")
    normalized_ids = [_id(value, "evidence_link_ids entry") for value in evidence_ids]
    if len(set(normalized_ids)) != len(normalized_ids):
        raise ActionCompletionContractError("evidence_link_ids cannot contain duplicates")
    return {
        "evidence_link_ids": normalized_ids,
        "submission_rationale": _text(item.get("submission_rationale"), "submission_rationale", 16, 4000),
        "idempotency_key": _key(item.get("idempotency_key")),
    }


def normalize_completion_validation(payload: Mapping[str, Any]) -> dict[str, Any]:
    item = _object(payload, "completion validation")
    _strict(item, {"submission_id", "decision", "validation_rationale", "idempotency_key"}, "completion validation")
    decision = _text(item.get("decision"), "decision", 5, 32).upper()
    if decision not in {"ACCEPT", "REJECT"}:
        raise ActionCompletionContractError("decision must be ACCEPT or REJECT")
    return {
        "submission_id": _id(item.get("submission_id"), "submission_id"),
        "decision": decision,
        "validation_rationale": _text(item.get("validation_rationale"), "validation_rationale", 16, 4000),
        "idempotency_key": _key(item.get("idempotency_key")),
    }


def normalize_issue_resolution_assessment(payload: Mapping[str, Any]) -> dict[str, Any]:
    item = _object(payload, "issue resolution assessment")
    _strict(item, {"resolution_status", "resolution_rationale", "idempotency_key"}, "issue resolution assessment")
    status = _text(item.get("resolution_status"), "resolution_status", 4, 24).upper()
    if status not in {"RESOLVED", "UNRESOLVED", "NOT_APPLICABLE"}:
        raise ActionCompletionContractError("resolution_status must be RESOLVED, UNRESOLVED or NOT_APPLICABLE")
    return {
        "resolution_status": status,
        "resolution_rationale": _text(item.get("resolution_rationale"), "resolution_rationale", 16, 4000),
        "idempotency_key": _key(item.get("idempotency_key")),
    }


__all__ = [
    "ActionCompletionContractError",
    "normalize_completion_evidence_submission",
    "normalize_completion_validation",
    "normalize_issue_resolution_assessment",
]
