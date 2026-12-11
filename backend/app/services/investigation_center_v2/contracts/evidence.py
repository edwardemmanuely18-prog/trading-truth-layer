from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import NAMESPACE_URL, uuid5

from app.services.investigation_center_v2.contracts.derived_artifact_types import normalize_derived_artifact_type


class EvidenceValidationError(ValueError):
    pass


RELATIONSHIP_TYPES = frozenset({
    "REQUIRED_FOR", "RELEVANT_TO", "SUPPORTS", "CONTRADICTS",
    "DERIVED_FROM", "LIMITS", "CORROBORATES", "SUPERSEDES",
})
TARGET_TYPES = frozenset({"QUESTION", "HYPOTHESIS", "CLAIM_REQUIREMENT", "FINDING"})
REQUIREMENT_STATES = frozenset({
    "OPEN", "REQUESTED", "EVIDENCE_LINKED", "PARTIAL", "UNAVAILABLE",
    "NOT_REQUIRED", "CANCELLED",
})
INDEPENDENCE_STATES = frozenset({"NOT_ASSESSED", "INDEPENDENT", "DEPENDENT", "SHARED_SOURCE", "UNKNOWN"})
ACQUISITION_STATES = frozenset({"READY_FOR_IEC", "SUBMITTED", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED"})
PRESERVATION_ACTIONS = frozenset({
    "PRESERVATION_INSTRUCTION", "ACCESS_RESTRICTION", "COPY_VERIFICATION",
    "CUSTODY_TRANSFER", "RETENTION_REVIEW", "HOLD_RELEASE",
})
PRESERVATION_STATES = frozenset({"REQUESTED", "RECORDED", "VERIFIED", "NOT_APPLIED", "RELEASED"})
DERIVED_REQUEST_STATES = frozenset({"DRAFT", "READY_FOR_REGISTRY", "REGISTERED", "REJECTED", "FAILED"})
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{2,255}$")


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise EvidenceValidationError(f"{field} must be text")
    result = value.strip()
    if not minimum <= len(result) <= maximum:
        raise EvidenceValidationError(f"{field} must contain {minimum} to {maximum} characters")
    return result


def _id(value: Any, field: str) -> str:
    result = _text(value, field, 3, 256)
    if not _ID_RE.fullmatch(result):
        raise EvidenceValidationError(f"{field} contains unsupported identifier characters")
    return result


def _string_list(value: Any, field: str, *, maximum: int = 100, minimum: int = 0) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise EvidenceValidationError(f"{field} must be a list with {minimum} to {maximum} items")
    result = []
    for item in value:
        normalized = _text(item, field, 1, 256)
        if normalized not in result:
            result.append(normalized)
    return result


def _aware_datetime(value: Any, field: str) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise EvidenceValidationError(f"{field} must be an ISO-8601 timestamp") from exc
    else:
        raise EvidenceValidationError(f"{field} must be an ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise EvidenceValidationError(f"{field} must include a timezone offset")
    return parsed.astimezone(timezone.utc).isoformat()


def normalize_evidence_requirement(payload: Mapping[str, Any], approved_scope: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {
        "requirement_code", "title", "purpose", "evidence_family", "record_types",
        "required_fields", "scope", "question_id", "hypothesis_id",
        "claim_requirement_ref", "minimum_coverage_ratio", "minimum_independent_sources",
        "independence_expectation", "limitations", "next_action", "idempotency_key",
    }
    extra = set(payload) - allowed
    if extra:
        raise EvidenceValidationError(f"Unsupported evidence requirement fields: {sorted(extra)}")

    question_id = payload.get("question_id")
    hypothesis_id = payload.get("hypothesis_id")
    claim_requirement_ref = payload.get("claim_requirement_ref")
    if not any((question_id, hypothesis_id, claim_requirement_ref)):
        raise EvidenceValidationError("Evidence requirement must link to a question, hypothesis or canonical claim requirement")

    scope = payload.get("scope") or {}
    if not isinstance(scope, Mapping):
        raise EvidenceValidationError("scope must be an object")
    extras = set(scope) - {"included_subjects", "jurisdictions", "time_window"}
    if extras:
        raise EvidenceValidationError(f"Unsupported evidence scope fields: {sorted(extras)}")

    approved_subjects = approved_scope.get("included_subjects") or []
    requested_subjects = scope.get("included_subjects", approved_subjects)
    if not isinstance(requested_subjects, list) or not requested_subjects:
        raise EvidenceValidationError("Evidence scope must contain at least one included subject")
    approved_subject_keys = {
        (str(item.get("type", "")).upper(), str(item.get("id", "")))
        for item in approved_subjects if isinstance(item, Mapping)
    }
    normalized_subjects = []
    for item in requested_subjects:
        if not isinstance(item, Mapping):
            raise EvidenceValidationError("Each included subject must be an object")
        subject_type = _text(item.get("type"), "scope.included_subjects.type", 2, 64).upper()
        subject_id = _id(item.get("id"), "scope.included_subjects.id")
        if (subject_type, subject_id) not in approved_subject_keys:
            raise EvidenceValidationError("Evidence subject scope exceeds the approved investigation scope")
        normalized_subjects.append({"type": subject_type, "id": subject_id})

    approved_jurisdictions = {str(v).upper() for v in approved_scope.get("jurisdictions", [])}
    jurisdictions = [str(v).upper() for v in scope.get("jurisdictions", list(approved_jurisdictions))]
    if not jurisdictions or any(v not in approved_jurisdictions for v in jurisdictions):
        raise EvidenceValidationError("Evidence jurisdiction scope must be a non-empty subset of approved jurisdictions")

    approved_window = approved_scope.get("time_window") or {}
    requested_window = scope.get("time_window") or approved_window
    if not isinstance(requested_window, Mapping):
        raise EvidenceValidationError("scope.time_window must be an object")
    start = _aware_datetime(requested_window.get("start_at"), "scope.time_window.start_at")
    end = _aware_datetime(requested_window.get("end_at"), "scope.time_window.end_at")
    approved_start = _aware_datetime(approved_window.get("start_at"), "approved_scope.time_window.start_at")
    approved_end = _aware_datetime(approved_window.get("end_at"), "approved_scope.time_window.end_at")
    start_dt, end_dt = datetime.fromisoformat(start), datetime.fromisoformat(end)
    if start_dt >= end_dt:
        raise EvidenceValidationError("Evidence time window end must be later than start")
    if start_dt < datetime.fromisoformat(approved_start) or end_dt > datetime.fromisoformat(approved_end):
        raise EvidenceValidationError("Evidence time window exceeds the approved investigation scope")

    try:
        raw_coverage = payload.get("minimum_coverage_ratio", 1.0)
        raw_independent_sources = payload.get("minimum_independent_sources", 1)
        if isinstance(raw_coverage, bool) or isinstance(raw_independent_sources, bool):
            raise TypeError("boolean values are not valid thresholds")
        coverage = float(raw_coverage)
        independent_sources = int(raw_independent_sources)
    except (TypeError, ValueError) as exc:
        raise EvidenceValidationError("Coverage and independent source thresholds must be numeric") from exc
    if not 0 <= coverage <= 1 or not 1 <= independent_sources <= 100:
        raise EvidenceValidationError("Coverage must be in [0,1] and minimum independent sources in [1,100]")

    return {
        # Derive a stable code from the idempotency key. A random code here
        # would make a legitimate retry hash differently and defeat the
        # service's idempotency contract.
        "requirement_code": _text(
            payload.get("requirement_code") or f"ER-{uuid5(NAMESPACE_URL, 'ttl:iis:evidence-requirement:' + str(payload.get('idempotency_key') or '')).hex[:20].upper()}",
            "requirement_code", 2, 48,
        ).upper(),
        "title": _text(payload.get("title"), "title", 5, 240),
        "purpose": _text(payload.get("purpose"), "purpose", 12, 4000),
        "evidence_family": _text(payload.get("evidence_family"), "evidence_family", 2, 96).upper(),
        "record_types": _string_list(payload.get("record_types", []), "record_types"),
        "required_fields": _string_list(payload.get("required_fields", []), "required_fields"),
        "scope": {"included_subjects": normalized_subjects, "jurisdictions": jurisdictions,
                  "time_window": {"start_at": start, "end_at": end}},
        "question_id": _id(question_id, "question_id") if question_id else None,
        "hypothesis_id": _id(hypothesis_id, "hypothesis_id") if hypothesis_id else None,
        "claim_requirement_ref": _id(claim_requirement_ref, "claim_requirement_ref") if claim_requirement_ref else None,
        "minimum_coverage_ratio": coverage,
        "minimum_independent_sources": independent_sources,
        "independence_expectation": _text(payload.get("independence_expectation", "NOT_SPECIFIED"), "independence_expectation", 3, 256),
        "limitations": _string_list(payload.get("limitations", []), "limitations"),
        "next_action": _text(payload.get("next_action", "Identify eligible canonical evidence"), "next_action", 5, 1000),
        "idempotency_key": _id(payload.get("idempotency_key"), "idempotency_key"),
    }


def normalize_evidence_link(payload: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {"canonical_evidence_id", "expected_evidence_version", "relationship_type", "target_type", "target_id",
               "independence_status", "independence_basis", "dependency_group", "relevance_rationale"}
    extra = set(payload) - allowed
    if extra:
        raise EvidenceValidationError(f"Unsupported evidence link fields: {sorted(extra)}")
    relationship = str(payload.get("relationship_type") or "RELEVANT_TO").upper()
    target_type = str(payload.get("target_type") or "EVIDENCE_REQUIREMENT").upper()
    independence = str(payload.get("independence_status") or "NOT_ASSESSED").upper()
    if relationship not in RELATIONSHIP_TYPES:
        raise EvidenceValidationError("Unsupported evidence relationship type")
    if target_type not in TARGET_TYPES | {"EVIDENCE_REQUIREMENT", "CASE"}:
        raise EvidenceValidationError("Unsupported evidence relationship target type")
    if independence not in INDEPENDENCE_STATES:
        raise EvidenceValidationError("Unsupported independence assessment")
    version = payload.get("expected_evidence_version")
    if version is not None:
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise EvidenceValidationError("expected_evidence_version must be a positive integer")
    basis = str(payload.get("independence_basis") or "").strip()
    if independence != "NOT_ASSESSED" and len(basis) < 12:
        raise EvidenceValidationError("An independence assessment requires a documented basis")
    return {
        "canonical_evidence_id": _id(payload.get("canonical_evidence_id"), "canonical_evidence_id"),
        "expected_evidence_version": version,
        "relationship_type": relationship,
        "target_type": target_type,
        "target_id": _id(payload.get("target_id"), "target_id") if payload.get("target_id") else None,
        "independence_status": independence,
        "independence_basis": basis or None,
        "dependency_group": str(payload.get("dependency_group") or "").strip() or None,
        "relevance_rationale": _text(payload.get("relevance_rationale", "Linked to the investigation evidence requirement"), "relevance_rationale", 12, 2000),
    }


def normalize_preservation(payload: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {"action_type", "reason", "handling_instruction", "restricted_access_requirements", "transfer_from",
               "transfer_to", "transfer_occurred_at", "integrity_status", "integrity_hash", "idempotency_key"}
    extra = set(payload) - allowed
    if extra:
        raise EvidenceValidationError(f"Unsupported preservation fields: {sorted(extra)}")
    action = str(payload.get("action_type") or "").upper()
    if action not in PRESERVATION_ACTIONS:
        raise EvidenceValidationError("Unsupported preservation action type")
    transfer_at = payload.get("transfer_occurred_at")
    if action == "CUSTODY_TRANSFER":
        if not payload.get("transfer_from") or not payload.get("transfer_to") or not transfer_at:
            raise EvidenceValidationError("Custody transfer requires from/to parties and a timezone-aware transfer timestamp")
    integrity_status = str(payload.get("integrity_status") or "NOT_ASSESSED").upper()
    if integrity_status not in {"NOT_ASSESSED", "MATCHED", "MISMATCHED", "NOT_APPLICABLE", "UNCONFIRMED"}:
        raise EvidenceValidationError("Unsupported preservation integrity_status")
    integrity_hash = payload.get("integrity_hash")
    if integrity_hash is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", str(integrity_hash)):
        raise EvidenceValidationError("integrity_hash must be a SHA-256 hexadecimal digest")
    return {
        "action_type": action,
        "reason": _text(payload.get("reason"), "reason", 16, 4000),
        "handling_instruction": _text(payload.get("handling_instruction"), "handling_instruction", 12, 4000),
        "restricted_access_requirements": _string_list(payload.get("restricted_access_requirements", []), "restricted_access_requirements"),
        "transfer_from": str(payload.get("transfer_from") or "").strip() or None,
        "transfer_to": str(payload.get("transfer_to") or "").strip() or None,
        "transfer_occurred_at": _aware_datetime(transfer_at, "transfer_occurred_at") if transfer_at else None,
        "integrity_status": integrity_status,
        "integrity_hash": str(integrity_hash).lower() if integrity_hash else None,
        "idempotency_key": _id(payload.get("idempotency_key"), "idempotency_key"),
    }


def normalize_derived_artifact_request(payload: Mapping[str, Any]) -> dict[str, Any]:
    allowed = {
        "artifact_type", "title", "producer", "producer_version", "methodology_name", "methodology_version",
        "producer_assignment_id", "producer_membership_version", "methodology_source_workpaper_id",
        "methodology_source_workpaper_hash", "methodology_source_workplan_id",
        "methodology_source_workplan_version", "methodology_source_workplan_hash", "input_evidence_link_ids", "limitations", "access_policy",
        "rationale", "idempotency_key",
    }
    extra = set(payload) - allowed
    if extra:
        raise EvidenceValidationError(f"Unsupported derived artifact fields: {sorted(extra)}")
    inputs = _string_list(payload.get("input_evidence_link_ids"), "input_evidence_link_ids", minimum=1, maximum=100)
    policy = payload.get("access_policy") or {}
    if not isinstance(policy, Mapping) or set(policy) - {"classification", "audience", "restrictions"}:
        raise EvidenceValidationError("access_policy must contain only classification, audience and restrictions")
    classification = str(policy.get("classification") or "CONFIDENTIAL").upper()
    if classification not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
        raise EvidenceValidationError("Unsupported derived artifact classification")

    # Producer identity is resolved from the active case assignment and workspace
    # membership. Methodology is resolved only from one independently accepted IIS-06
    # workpaper that covers every selected evidence link and is bound to the current
    # approved workplan. The public request schema accepts only producer_assignment_id.
    producer_assignment_id = payload.get("producer_assignment_id")
    producer_membership_version = payload.get("producer_membership_version")
    methodology_source_workpaper_id = payload.get("methodology_source_workpaper_id")
    methodology_source_workpaper_hash = payload.get("methodology_source_workpaper_hash")
    methodology_source_workplan_id = payload.get("methodology_source_workplan_id")
    methodology_source_workplan_version = payload.get("methodology_source_workplan_version")
    methodology_source_workplan_hash = payload.get("methodology_source_workplan_hash")
    if producer_membership_version is not None:
        if isinstance(producer_membership_version, bool) or not isinstance(producer_membership_version, int) or producer_membership_version < 1:
            raise EvidenceValidationError("producer_membership_version must be a positive integer")
    if methodology_source_workplan_version is not None:
        if isinstance(methodology_source_workplan_version, bool) or not isinstance(methodology_source_workplan_version, int) or methodology_source_workplan_version < 1:
            raise EvidenceValidationError("methodology_source_workplan_version must be a positive integer")
    if methodology_source_workpaper_hash is not None:
        methodology_source_workpaper_hash = str(methodology_source_workpaper_hash).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", methodology_source_workpaper_hash):
            raise EvidenceValidationError("methodology_source_workpaper_hash must be a SHA-256 hex digest")
    if methodology_source_workplan_hash is not None:
        methodology_source_workplan_hash = str(methodology_source_workplan_hash).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", methodology_source_workplan_hash):
            raise EvidenceValidationError("methodology_source_workplan_hash must be a SHA-256 hex digest")
    provenance_values = (
        producer_assignment_id,
        producer_membership_version,
        methodology_source_workpaper_id,
        methodology_source_workpaper_hash,
        methodology_source_workplan_id,
        methodology_source_workplan_version,
        methodology_source_workplan_hash,
    )
    if any(value is not None for value in provenance_values) and not all(value is not None for value in provenance_values):
        raise EvidenceValidationError("Producer and methodology provenance must be complete or entirely absent")

    try:
        artifact_type = normalize_derived_artifact_type(payload.get("artifact_type"))
    except ValueError as exc:
        raise EvidenceValidationError(str(exc)) from exc

    return {
        "artifact_type": artifact_type,
        "title": _text(payload.get("title"), "title", 5, 240),
        "producer": _text(payload.get("producer"), "producer", 2, 200),
        "producer_version": _text(payload.get("producer_version"), "producer_version", 1, 96),
        "methodology_name": _text(payload.get("methodology_name"), "methodology_name", 2, 200),
        "methodology_version": _text(payload.get("methodology_version"), "methodology_version", 1, 96),
        "producer_assignment_id": _id(producer_assignment_id, "producer_assignment_id") if producer_assignment_id else None,
        "producer_membership_version": producer_membership_version,
        "methodology_source_workpaper_id": _id(methodology_source_workpaper_id, "methodology_source_workpaper_id") if methodology_source_workpaper_id else None,
        "methodology_source_workpaper_hash": methodology_source_workpaper_hash,
        "methodology_source_workplan_id": _id(methodology_source_workplan_id, "methodology_source_workplan_id") if methodology_source_workplan_id else None,
        "methodology_source_workplan_version": methodology_source_workplan_version,
        "methodology_source_workplan_hash": methodology_source_workplan_hash,
        "input_evidence_link_ids": inputs,
        "limitations": _string_list(payload.get("limitations", []), "limitations", maximum=100),
        "access_policy": {"classification": classification,
                          "audience": _string_list(policy.get("audience", []), "access_policy.audience"),
                          "restrictions": _string_list(policy.get("restrictions", []), "access_policy.restrictions")},
        "rationale": _text(payload.get("rationale"), "rationale", 16, 4000),
        "idempotency_key": _id(payload.get("idempotency_key"), "idempotency_key"),
    }



__all__ = [
    "EvidenceValidationError", "RELATIONSHIP_TYPES", "TARGET_TYPES", "REQUIREMENT_STATES",
    "INDEPENDENCE_STATES", "ACQUISITION_STATES", "PRESERVATION_ACTIONS", "PRESERVATION_STATES",
    "DERIVED_REQUEST_STATES", "normalize_evidence_requirement", "normalize_evidence_link",
    "normalize_preservation", "normalize_derived_artifact_request",
]
