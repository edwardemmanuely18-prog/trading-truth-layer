from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.identifiers import ContractValidationError, validate_opaque_id
from app.services.investigation_center_v2.contracts.referral import json_safe, normalize_subject_reference

_JURISDICTION_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,31}$")


def _reject_extra(value: Mapping[str, Any], allowed: set[str], field_name: str) -> None:
    extras = set(value) - allowed
    if extras:
        raise ContractValidationError(f"Unsupported {field_name} fields: {sorted(extras)}")


def _text(value: Any, name: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ContractValidationError(f"{name} must be text")
    result = value.strip()
    if len(result) < minimum or len(result) > maximum:
        raise ContractValidationError(f"{name} must contain between {minimum} and {maximum} characters")
    return result


def _list(value: Any, name: str, *, minimum: int = 0, maximum: int = 100) -> list[str]:
    if not isinstance(value, list) or len(value) < minimum or len(value) > maximum:
        raise ContractValidationError(f"{name} must contain between {minimum} and {maximum} entries")
    result: list[str] = []
    for index, item in enumerate(value):
        normalized = _text(item, f"{name}[{index}]", 2, 2000)
        if normalized not in result:
            result.append(normalized)
    return result


def _aware_datetime(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ContractValidationError(f"{field} must be an ISO-8601 datetime string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractValidationError(f"{field} must be an ISO-8601 datetime string") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractValidationError(f"{field} must include a timezone offset")
    return parsed.isoformat()


def normalize_scope(value: Any, *, case: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractValidationError("scope must be an object")
    _reject_extra(value, {"objective", "questions", "included_subjects", "claim_reference", "jurisdictions", "time_window", "included_matter_types", "permitted_activities", "excluded_matters", "limitations", "basis"}, "scope")
    objective = _text(value.get("objective"), "scope.objective", 20, 4000)
    questions = _list(value.get("questions"), "scope.questions", minimum=1, maximum=50)
    if any(len(question) < 10 for question in questions):
        raise ContractValidationError("Each scope question must contain at least 10 characters")
    raw_subjects = value.get("included_subjects")
    if not isinstance(raw_subjects, list) or not 1 <= len(raw_subjects) <= 100:
        raise ContractValidationError("scope.included_subjects must contain between 1 and 100 subjects")
    subjects: list[dict[str, Any]] = []
    seen_subjects: set[tuple[str, str]] = set()
    for index, subject in enumerate(raw_subjects):
        normalized = normalize_subject_reference(subject, f"scope.included_subjects[{index}]")
        key = (normalized["type"], normalized["id"])
        if key in seen_subjects:
            raise ContractValidationError("scope.included_subjects contains a duplicate subject")
        seen_subjects.add(key)
        subjects.append(normalized)
    primary = normalize_subject_reference(case.get("subject_reference_json") or {}, "case.subject_reference")
    if (primary["type"], primary["id"]) not in seen_subjects:
        raise ContractValidationError("scope.included_subjects must include the case's primary subject")

    claim_reference = value.get("claim_reference")
    if case.get("claim_id") is None:
        if claim_reference is not None:
            raise ContractValidationError("claim_reference is not permitted for a non-claim-linked case")
        claim_ref = None
    else:
        expected = {
            "claim_id": int(case["claim_id"]),
            "version_number": int(case["version_number"]),
            "composite_snapshot_id": str(case["composite_snapshot_id"]),
        }
        if not isinstance(claim_reference, Mapping):
            raise ContractValidationError("claim_reference is required for a claim-linked case")
        supplied = {
            "claim_id": claim_reference.get("claim_id"),
            "version_number": claim_reference.get("version_number"),
            "composite_snapshot_id": claim_reference.get("composite_snapshot_id"),
        }
        try:
            supplied = {
                "claim_id": int(supplied["claim_id"]),
                "version_number": int(supplied["version_number"]),
                "composite_snapshot_id": validate_opaque_id(supplied["composite_snapshot_id"], "claim_reference.composite_snapshot_id"),
            }
        except (TypeError, ValueError, KeyError) as exc:
            raise ContractValidationError("claim_reference must contain exact claim_id, version_number and composite_snapshot_id") from exc
        if supplied != expected:
            raise ContractValidationError("claim_reference must exactly match the case's canonical UCS claim version and snapshot")
        claim_ref = expected

    jurisdictions_raw = value.get("jurisdictions")
    if not isinstance(jurisdictions_raw, list) or not 1 <= len(jurisdictions_raw) <= 50:
        raise ContractValidationError("scope.jurisdictions must contain between 1 and 50 codes")
    jurisdictions: list[str] = []
    for raw in jurisdictions_raw:
        code = validate_opaque_id(raw, "scope.jurisdictions[]").upper()
        if not _JURISDICTION_RE.fullmatch(code):
            raise ContractValidationError(f"Invalid jurisdiction code in scope: {code}")
        if code not in jurisdictions:
            jurisdictions.append(code)

    time_window = value.get("time_window")
    if not isinstance(time_window, Mapping):
        raise ContractValidationError("scope.time_window must be an object")
    _reject_extra(time_window, {"start_at", "end_at"}, "scope.time_window")
    start_at = _aware_datetime(time_window.get("start_at"), "scope.time_window.start_at")
    end_at = _aware_datetime(time_window.get("end_at"), "scope.time_window.end_at")
    if datetime.fromisoformat(end_at) <= datetime.fromisoformat(start_at):
        raise ContractValidationError("scope.time_window.end_at must be later than start_at")

    included_matter_types = _list(value.get("included_matter_types"), "scope.included_matter_types", minimum=1, maximum=100)
    permitted_activities = _list(value.get("permitted_activities"), "scope.permitted_activities", minimum=1, maximum=100)
    excluded_matters = _list(value.get("excluded_matters", []), "scope.excluded_matters", maximum=100)
    limitations = _list(value.get("limitations", []), "scope.limitations", maximum=100)
    basis = _text(value.get("basis"), "scope.basis", 12, 4000)

    return json_safe({
        "objective": objective,
        "questions": questions,
        "included_subjects": subjects,
        "claim_reference": claim_ref,
        "jurisdictions": jurisdictions,
        "time_window": {"start_at": start_at, "end_at": end_at},
        "included_matter_types": included_matter_types,
        "permitted_activities": permitted_activities,
        "excluded_matters": excluded_matters,
        "limitations": limitations,
        "basis": basis,
    })
