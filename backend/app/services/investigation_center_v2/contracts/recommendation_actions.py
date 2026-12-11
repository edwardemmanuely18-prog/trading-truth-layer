from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .identifiers import ContractValidationError, validate_opaque_id, validate_positive_integer


class ActionContractError(ValueError):
    """Invalid recommendation, management response or corrective-action contract."""


RECOMMENDATION_STATUSES = frozenset({"DRAFT", "SUBMITTED", "RESPONDED", "WITHDRAWN", "SUPERSEDED"})
MANAGEMENT_RESPONSE_DECISIONS = frozenset({"ACCEPT", "REJECT", "MODIFY", "DEFER", "REFER"})
ACTION_STATUSES = frozenset({
    "OUTSTANDING", "IN_PROGRESS", "OVERDUE", "COMPLETED", "REJECTED",
    "DISPUTED", "ESCALATED", "DEFERRED", "REFERRED", "CANCELLED",
})
ACTION_PRIORITIES = frozenset({"CRITICAL", "HIGH", "MEDIUM", "LOW"})
RESPONSIBLE_PARTY_TYPES = frozenset({"INTERNAL_USER", "EXTERNAL_PARTY", "ORGANIZATION", "FUNCTION"})
MILESTONE_STATUSES = frozenset({"NOT_STARTED", "IN_PROGRESS", "REPORTED_COMPLETE", "BLOCKED", "DEFERRED"})

_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_REC_FIELDS = frozenset({
    "recommendation_id", "recommendation_version", "supersedes_version", "investigation_id",
    "scope_version_id", "scope_version_number", "recommendation_type", "title", "rationale",
    "expected_outcome", "priority", "finding_reference", "workplan_reference", "objective_text",
    "action_plan", "idempotency_key",
})
_REFERENCE_FIELDS = frozenset({"finding_id", "finding_version"})
_WORKPLAN_FIELDS = frozenset({"workplan_id", "workplan_version"})
_PARTY_FIELDS = frozenset({"party_type", "party_id", "display_name"})
_PLAN_FIELDS = frozenset({
    "action_rationale", "required_outcome", "responsible_party", "owner_assignment_id", "due_at",
    "dependency_action_ids", "acceptance_criteria", "milestones",
})
_MILESTONE_FIELDS = frozenset({
    "milestone_code", "title", "description", "due_at", "acceptance_criteria", "dependencies",
})
_RESPONSE_FIELDS = frozenset({
    "decision", "response_rationale", "responding_party", "authorization_reference",
    "modified_action_plan", "deferred_until", "referred_to", "idempotency_key",
})
_STATUS_UPDATE_FIELDS = frozenset({
    "target_status", "progress_note", "completion_assertion", "milestone_updates", "idempotency_key",
})
_MILESTONE_UPDATE_FIELDS = frozenset({"milestone_code", "status", "progress_note"})


def _obj(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ActionContractError(f"{field} must be an object")
    return value


def _reject_extra(value: Mapping[str, Any], allowed: frozenset[str], field: str) -> None:
    extra = set(value) - allowed
    if extra:
        raise ActionContractError(f"Unsupported {field} fields: {sorted(str(x) for x in extra)}")


def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ActionContractError(f"{field} must be text")
    result = value.strip()
    if not minimum <= len(result) <= maximum:
        raise ActionContractError(f"{field} must contain {minimum} to {maximum} characters")
    return result


def _id(value: Any, field: str) -> str:
    try:
        return validate_opaque_id(value, field)
    except ContractValidationError as exc:
        raise ActionContractError(str(exc)) from exc


def _positive(value: Any, field: str) -> int:
    try:
        return int(validate_positive_integer(value, field))
    except ContractValidationError as exc:
        raise ActionContractError(str(exc)) from exc


def _code(value: Any, field: str) -> str:
    result = _text(value, field, 2, 64).upper()
    if not _CODE_RE.fullmatch(result):
        raise ActionContractError(f"{field} must be an uppercase code")
    return result


def _timestamp(value: Any, field: str) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ActionContractError(f"{field} must be ISO-8601 with a timezone") from exc
    else:
        raise ActionContractError(f"{field} must be ISO-8601 with a timezone")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ActionContractError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _list_text(value: Any, field: str, *, minimum: int = 0, maximum: int = 100,
               item_min: int = 1, item_max: int = 2000) -> list[str]:
    if value is None:
        value = []
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ActionContractError(f"{field} must contain {minimum} to {maximum} entries")
    result = [_text(item, f"{field} entry", item_min, item_max) for item in value]
    if len({item.casefold() for item in result}) != len(result):
        raise ActionContractError(f"{field} cannot contain duplicates")
    return result


def _idempotency(value: Any) -> str:
    result = _id(value, "idempotency_key")
    if len(result) < 8:
        raise ActionContractError("idempotency_key must contain at least 8 characters")
    return result


def normalize_party(value: Any, field: str = "responsible_party") -> dict[str, str]:
    item = _obj(value, field)
    _reject_extra(item, _PARTY_FIELDS, field)
    party_type = _text(item.get("party_type"), f"{field}.party_type", 4, 32).upper()
    if party_type not in RESPONSIBLE_PARTY_TYPES:
        raise ActionContractError(f"Unsupported {field}.party_type")
    return {
        "party_type": party_type,
        "party_id": _id(item.get("party_id"), f"{field}.party_id"),
        "display_name": _text(item.get("display_name"), f"{field}.display_name", 2, 200),
    }


def _acyclic(items: Sequence[Mapping[str, Any]], code_key: str, label: str) -> None:
    keys = [str(item.get(code_key) or "") for item in items]
    if len(keys) != len(set(keys)):
        raise ActionContractError(f"{label} codes must be unique")
    known = set(keys)
    graph: dict[str, list[str]] = {}
    for item in items:
        key = str(item[code_key])
        dependencies = item.get("dependencies", [])
        if not isinstance(dependencies, list):
            raise ActionContractError(f"{label} dependencies must be a list")
        deps = [str(value) for value in dependencies]
        if len(deps) != len(set(deps)) or key in deps or any(dep not in known for dep in deps):
            raise ActionContractError(f"{label} dependencies must identify other items in the same plan")
        graph[key] = deps
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise ActionContractError(f"{label} dependency graph cannot contain cycles")
        if node in visited:
            return
        visiting.add(node)
        for dependency in graph[node]:
            visit(dependency)
        visiting.remove(node)
        visited.add(node)

    for key in keys:
        visit(key)


def normalize_action_plan(payload: Any) -> dict[str, Any]:
    item = _obj(payload, "action_plan")
    _reject_extra(item, _PLAN_FIELDS, "action_plan")
    party = normalize_party(item.get("responsible_party"))
    assignment_id = item.get("owner_assignment_id")
    if party["party_type"] == "INTERNAL_USER" and assignment_id is None:
        raise ActionContractError("Internal responsible parties require owner_assignment_id")
    if assignment_id is not None:
        assignment_id = _id(assignment_id, "owner_assignment_id")
    dependencies = [_id(value, "dependency_action_ids entry") for value in _list_text(
        item.get("dependency_action_ids", []), "dependency_action_ids", maximum=50, item_max=256
    )]
    milestones_raw = item.get("milestones")
    if not isinstance(milestones_raw, list) or not 1 <= len(milestones_raw) <= 100:
        raise ActionContractError("milestones must contain 1 to 100 entries")
    milestones: list[dict[str, Any]] = []
    for index, raw in enumerate(milestones_raw, 1):
        milestone = _obj(raw, f"milestones[{index}]")
        _reject_extra(milestone, _MILESTONE_FIELDS, f"milestones[{index}]")
        milestones.append({
            "milestone_code": _code(milestone.get("milestone_code"), "milestone_code"),
            "title": _text(milestone.get("title"), "milestone.title", 5, 240),
            "description": _text(milestone.get("description"), "milestone.description", 8, 2000),
            "due_at": _timestamp(milestone.get("due_at"), "milestone.due_at"),
            "acceptance_criteria": _list_text(milestone.get("acceptance_criteria"), "milestone.acceptance_criteria", minimum=1, maximum=30),
            "dependencies": [_code(v, "milestone dependency") for v in _list_text(milestone.get("dependencies", []), "milestone.dependencies", maximum=100, item_max=64)],
            "status": "NOT_STARTED",
        })
    _acyclic(milestones, "milestone_code", "milestone")
    return {
        "action_rationale": _text(item.get("action_rationale"), "action_rationale", 12, 4000),
        "required_outcome": _text(item.get("required_outcome"), "required_outcome", 8, 2000),
        "responsible_party": party,
        "owner_assignment_id": assignment_id,
        "due_at": _timestamp(item.get("due_at"), "due_at"),
        "dependency_action_ids": dependencies,
        "acceptance_criteria": _list_text(item.get("acceptance_criteria"), "acceptance_criteria", minimum=1, maximum=50),
        "milestones": milestones,
    }


def normalize_recommendation(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ActionContractError("recommendation payload must be an object")
    _reject_extra(payload, _REC_FIELDS, "recommendation")
    finding = payload.get("finding_reference")
    if finding is not None:
        finding = _obj(finding, "finding_reference")
        _reject_extra(finding, _REFERENCE_FIELDS, "finding_reference")
        finding = {
            "finding_id": _id(finding.get("finding_id"), "finding_reference.finding_id"),
            "finding_version": _positive(finding.get("finding_version"), "finding_reference.finding_version"),
        }
    workplan = payload.get("workplan_reference")
    if workplan is not None:
        workplan = _obj(workplan, "workplan_reference")
        _reject_extra(workplan, _WORKPLAN_FIELDS, "workplan_reference")
        workplan = {
            "workplan_id": _id(workplan.get("workplan_id"), "workplan_reference.workplan_id"),
            "workplan_version": _positive(workplan.get("workplan_version"), "workplan_reference.workplan_version"),
        }
    objective = payload.get("objective_text")
    if objective is not None:
        objective = _text(objective, "objective_text", 8, 2000)
    if finding is None and (workplan is None or objective is None):
        raise ActionContractError("A recommendation must link to an exact finding version or an exact approved workplan objective")
    if (workplan is None) != (objective is None):
        raise ActionContractError("workplan_reference and objective_text must be supplied together")
    scope_id = _id(payload.get("scope_version_id"), "scope_version_id")
    scope_number = _positive(payload.get("scope_version_number"), "scope_version_number")
    version = _positive(payload.get("recommendation_version"), "recommendation_version")
    supersedes = payload.get("supersedes_version")
    if supersedes is not None:
        supersedes = _positive(supersedes, "supersedes_version")
    if version == 1 and supersedes is not None:
        raise ActionContractError("Recommendation version 1 cannot supersede another version")
    if version > 1 and supersedes != version - 1:
        raise ActionContractError("Recommendation revisions must supersede the immediately preceding version")
    priority = _text(payload.get("priority"), "priority", 3, 16).upper()
    if priority not in ACTION_PRIORITIES:
        raise ActionContractError("Unsupported recommendation priority")
    return {
        "recommendation_id": _id(payload.get("recommendation_id"), "recommendation_id"),
        "recommendation_version": version,
        "supersedes_version": supersedes,
        "investigation_id": _id(payload.get("investigation_id"), "investigation_id"),
        "scope_version_id": scope_id,
        "scope_version_number": scope_number,
        "recommendation_type": _code(payload.get("recommendation_type"), "recommendation_type"),
        "title": _text(payload.get("title"), "title", 5, 240),
        "rationale": _text(payload.get("rationale"), "rationale", 16, 5000),
        "expected_outcome": _text(payload.get("expected_outcome"), "expected_outcome", 8, 2000),
        "priority": priority,
        "finding_reference": finding,
        "workplan_reference": workplan,
        "objective_text": objective,
        "action_plan": normalize_action_plan(payload.get("action_plan")),
        "idempotency_key": _idempotency(payload.get("idempotency_key")),
    }


def normalize_management_response(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ActionContractError("management response must be an object")
    _reject_extra(payload, _RESPONSE_FIELDS, "management response")
    decision = _text(payload.get("decision"), "decision", 3, 16).upper()
    if decision not in MANAGEMENT_RESPONSE_DECISIONS:
        raise ActionContractError("Unsupported management response decision")
    modified = payload.get("modified_action_plan")
    if decision == "MODIFY":
        modified = normalize_action_plan(modified)
    elif modified is not None:
        raise ActionContractError("modified_action_plan is only permitted for MODIFY responses")
    deferred = payload.get("deferred_until")
    referred_to = payload.get("referred_to")
    if decision == "DEFER":
        deferred = _timestamp(deferred, "deferred_until")
    elif deferred is not None:
        raise ActionContractError("deferred_until is only permitted for DEFER responses")
    if decision == "REFER":
        referred_to = _text(referred_to, "referred_to", 2, 200)
    elif referred_to is not None:
        raise ActionContractError("referred_to is only permitted for REFER responses")
    return {
        "decision": decision,
        "response_rationale": _text(payload.get("response_rationale"), "response_rationale", 16, 5000),
        "responding_party": normalize_party(payload.get("responding_party"), "responding_party"),
        "authorization_reference": _text(payload.get("authorization_reference"), "authorization_reference", 8, 256),
        "modified_action_plan": modified,
        "deferred_until": deferred,
        "referred_to": referred_to,
        "idempotency_key": _idempotency(payload.get("idempotency_key")),
    }


def normalize_action_status_update(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ActionContractError("action status update must be an object")
    _reject_extra(payload, _STATUS_UPDATE_FIELDS, "action status update")
    target = _text(payload.get("target_status"), "target_status", 3, 32).upper()
    if target not in ACTION_STATUSES:
        raise ActionContractError("Unsupported action status")
    assertion = payload.get("completion_assertion")
    if target == "COMPLETED":
        assertion = _text(assertion, "completion_assertion", 20, 4000)
    elif assertion is not None:
        raise ActionContractError("completion_assertion is only permitted when reporting COMPLETED")
    updates_raw = payload.get("milestone_updates", [])
    if not isinstance(updates_raw, list) or len(updates_raw) > 100:
        raise ActionContractError("milestone_updates must be a list with at most 100 entries")
    updates: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in updates_raw:
        item = _obj(raw, "milestone_update")
        _reject_extra(item, _MILESTONE_UPDATE_FIELDS, "milestone_update")
        code = _code(item.get("milestone_code"), "milestone_code")
        status = _text(item.get("status"), "milestone status", 3, 24).upper()
        if status not in MILESTONE_STATUSES:
            raise ActionContractError("Unsupported milestone status")
        if code in seen:
            raise ActionContractError("A milestone may appear only once per update")
        seen.add(code)
        updates.append({
            "milestone_code": code,
            "status": status,
            "progress_note": _text(item.get("progress_note"), "milestone progress_note", 8, 2000),
        })
    return {
        "target_status": target,
        "progress_note": _text(payload.get("progress_note"), "progress_note", 8, 3000),
        "completion_assertion": assertion,
        "milestone_updates": updates,
        "idempotency_key": _idempotency(payload.get("idempotency_key")),
    }


def normalize_action_plan_revision(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or set(payload) - {"revision_rationale", "action_plan", "idempotency_key"}:
        raise ActionContractError("action plan revision contains unsupported fields")
    return {
        "revision_rationale": _text(payload.get("revision_rationale"), "revision_rationale", 16, 5000),
        "action_plan": normalize_action_plan(payload.get("action_plan")),
        "idempotency_key": _idempotency(payload.get("idempotency_key")),
    }


__all__ = [
    "ActionContractError", "RECOMMENDATION_STATUSES", "MANAGEMENT_RESPONSE_DECISIONS",
    "ACTION_STATUSES", "ACTION_PRIORITIES", "RESPONSIBLE_PARTY_TYPES", "MILESTONE_STATUSES",
    "normalize_party", "normalize_action_plan", "normalize_recommendation",
    "normalize_management_response", "normalize_action_status_update", "normalize_action_plan_revision",
]
