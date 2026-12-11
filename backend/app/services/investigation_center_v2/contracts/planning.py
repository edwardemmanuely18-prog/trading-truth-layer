from __future__ import annotations
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from app.services.investigation_center_v2.contracts.derived_artifact_types import normalize_supported_artifact_types

class PlanningValidationError(ValueError): pass

HYPOTHESIS_STATES = frozenset({"PROPOSED", "UNDER_EXAMINATION", "SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTED", "INCONCLUSIVE", "NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE"})
HYPOTHESIS_TESTABILITY = frozenset({"TESTABLE", "PARTIALLY_TESTABLE", "NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE"})
PLAN_STATUSES = frozenset({"DRAFT", "SUBMITTED", "REVIEWED", "RETURNED", "APPROVED", "REJECTED", "SUPERSEDED"})

def _text(value: Any, field: str, minimum: int, maximum: int) -> str:
    result = str(value or "").strip()
    if not minimum <= len(result) <= maximum: raise PlanningValidationError(f"{field} must contain {minimum} to {maximum} characters")
    return result

def _string_list(value: Any, field: str, *, minimum: int = 0, maximum: int = 100) -> list[str]:
    if not isinstance(value, list) or len(value) < minimum or len(value) > maximum: raise PlanningValidationError(f"{field} must contain {minimum} to {maximum} entries")
    result = [str(v).strip() for v in value]
    if any(not v or len(v) > 2000 for v in result): raise PlanningValidationError(f"{field} entries must be non-empty strings up to 2000 characters")
    if len(result) != len(set(result)): raise PlanningValidationError(f"{field} cannot contain duplicates")
    return result

def normalize_question(payload: Mapping[str, Any]) -> dict[str, Any]:
    criteria = _string_list(payload.get("criteria", []), "criteria", maximum=100)
    assumptions = _string_list(payload.get("assumptions", []), "assumptions", maximum=100)
    exclusions = _string_list(payload.get("exclusions", []), "exclusions", maximum=100)
    return {"question_code": _text(payload.get("question_code"), "question_code", 2, 48).upper(),
            "question_text": _text(payload.get("question_text"), "question_text", 12, 4000),
            "objective": _text(payload.get("objective"), "objective", 8, 2000),
            "criteria": criteria, "assumptions": assumptions, "exclusions": exclusions}

def normalize_hypothesis(payload: Mapping[str, Any]) -> dict[str, Any]:
    assumptions = _string_list(payload.get("assumptions", []), "assumptions", maximum=100)
    testability = str(payload.get("testability") or "TESTABLE").upper()
    if testability not in HYPOTHESIS_TESTABILITY: raise PlanningValidationError("unsupported hypothesis testability")
    return {"hypothesis_code": _text(payload.get("hypothesis_code") or "HYP-001", "hypothesis_code", 2, 48).upper(),
            "question_id": _text(payload.get("question_id"), "question_id", 5, 256),
            "title": _text(payload.get("title"), "title", 5, 240),
            "hypothesis_text": _text(payload.get("hypothesis_text"), "hypothesis_text", 12, 4000),
            "alternative_explanation": _text(payload.get("alternative_explanation"), "alternative_explanation", 12, 4000),
            "assumptions": assumptions, "testability": testability, "state": "PROPOSED"}

def _aware_datetime(value: Any, field: str) -> str:
    if isinstance(value, datetime): parsed = value
    elif isinstance(value, str):
        try: parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc: raise PlanningValidationError(f"{field} must be ISO-8601") from exc
    else: raise PlanningValidationError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    if parsed.tzinfo is None or parsed.utcoffset() is None: raise PlanningValidationError(f"{field} must include an explicit timezone")
    return parsed.astimezone(timezone.utc).isoformat()

def _acyclic(items: Sequence[Mapping[str, Any]], code_key: str, label: str) -> None:
    codes = [str(v.get(code_key) or "").strip() for v in items]
    if any(not c for c in codes) or len(codes) != len(set(codes)): raise PlanningValidationError(f"{label} codes must be unique and non-empty")
    known, graph = set(codes), {}
    for item in items:
        code = str(item[code_key]); deps = item.get("dependencies", [])
        if not isinstance(deps, list) or len(deps) > 100: raise PlanningValidationError(f"{label} dependencies must be an array")
        deps = [str(d).strip() for d in deps]
        if code in deps or any(d not in known for d in deps) or len(deps) != len(set(deps)): raise PlanningValidationError(f"{label} dependencies must reference other items in the same plan")
        graph[code] = deps
    visiting, visited = set(), set()
    def visit(node: str) -> None:
        if node in visiting: raise PlanningValidationError(f"{label} dependency graph cannot contain cycles")
        if node in visited: return
        visiting.add(node)
        for dep in graph[node]: visit(dep)
        visiting.remove(node); visited.add(node)
    for code in codes: visit(code)

def normalize_workplan(payload: Mapping[str, Any]) -> dict[str, Any]:
    objectives = _string_list(payload.get("objectives"), "objectives", minimum=1, maximum=50)
    assumptions = _string_list(payload.get("assumptions", []), "assumptions")
    exclusions = _string_list(payload.get("exclusions", []), "exclusions")
    qids = _string_list(payload.get("question_ids"), "question_ids", minimum=1, maximum=100)
    hids = _string_list(payload.get("hypothesis_ids", []), "hypothesis_ids", minimum=0, maximum=100)
    hypothesis_mode = str(payload.get("hypothesis_mode") or ("REQUIRED" if hids else "")).upper().strip()
    hypothesis_rationale = str(payload.get("hypothesis_rationale") or "").strip()
    if hids and hypothesis_mode != "REQUIRED": raise PlanningValidationError("Select REQUIRED when hypotheses are included")
    if not hids and (hypothesis_mode != "NOT_REQUIRED" or len(hypothesis_rationale) < 16): raise PlanningValidationError("When no hypotheses are used, select NOT_REQUIRED and provide a rationale of at least 16 characters")
    procedures, milestones = payload.get("procedures"), payload.get("milestones")
    if not isinstance(procedures, list) or not 1 <= len(procedures) <= 200: raise PlanningValidationError("procedures must contain 1 to 200 entries")
    if not isinstance(milestones, list) or not 1 <= len(milestones) <= 200: raise PlanningValidationError("milestones must contain 1 to 200 entries")
    procs = []
    for i, raw in enumerate(procedures, 1):
        if not isinstance(raw, Mapping): raise PlanningValidationError("each procedure must be an object")
        p_q = _string_list(raw.get("question_ids"), "procedure question_ids", minimum=1, maximum=100)
        p_h = _string_list(raw.get("hypothesis_ids", []), "procedure hypothesis_ids", minimum=0, maximum=100)
        needs = _string_list(raw.get("evidence_needs", []), "evidence_needs", maximum=100)
        try: seq = int(raw.get("sequence", i))
        except (TypeError, ValueError) as exc: raise PlanningValidationError("procedure sequence must be an integer") from exc
        if not 1 <= seq <= 100000: raise PlanningValidationError("procedure sequence must be between 1 and 100000")
        try:
            supported_artifact_types = normalize_supported_artifact_types(
                raw.get("supported_artifact_types", []), field=f"procedure {i} supported_artifact_types",
            )
        except ValueError as exc:
            raise PlanningValidationError(str(exc)) from exc
        procs.append({"procedure_code": f"PRO-{i:03d}",
            "title": _text(raw.get("title"), "procedure title", 5, 240),
            "method": _text(raw.get("method"), "procedure method", 12, 4000),
            "permitted_activity": _text(raw.get("permitted_activity"), "procedure permitted_activity", 8, 2000),
            "question_ids": p_q, "hypothesis_ids": p_h, "evidence_needs": needs,
            "supported_artifact_types": supported_artifact_types,
            "expected_output": _text(raw.get("expected_output"), "expected_output", 8, 2000),
            "owner_assignment_id": _text(raw.get("owner_assignment_id"), "owner_assignment_id", 5, 256),
            "due_at": _aware_datetime(raw.get("due_at"), "procedure due_at"),
            "dependencies": _string_list(raw.get("dependencies", []), "procedure dependencies"), "sequence": seq})
    miles = []
    for i, raw in enumerate(milestones, 1):
        if not isinstance(raw, Mapping): raise PlanningValidationError("each milestone must be an object")
        try: seq = int(raw.get("sequence", i))
        except (TypeError, ValueError) as exc: raise PlanningValidationError("milestone sequence must be an integer") from exc
        if not 1 <= seq <= 100000: raise PlanningValidationError("milestone sequence must be between 1 and 100000")
        miles.append({"milestone_code": f"MS-{i:03d}",
            "title": _text(raw.get("title"), "milestone title", 5, 240),
            "description": _text(raw.get("description"), "milestone description", 8, 2000),
            "owner_assignment_id": _text(raw.get("owner_assignment_id"), "owner_assignment_id", 5, 256),
            "due_at": _aware_datetime(raw.get("due_at"), "milestone due_at"),
            "acceptance_criteria": _string_list(raw.get("acceptance_criteria"), "acceptance_criteria", minimum=1, maximum=50),
            "dependencies": _string_list(raw.get("dependencies", []), "milestone dependencies"), "sequence": seq})
    _acyclic(procs, "procedure_code", "procedure"); _acyclic(miles, "milestone_code", "milestone")
    for p in procs:
        if not set(p["question_ids"]).issubset(qids): raise PlanningValidationError("procedure question IDs must belong to the workplan")
        if not set(p["hypothesis_ids"]).issubset(hids): raise PlanningValidationError("procedure hypothesis IDs must belong to the workplan")
    return {"title": _text(payload.get("title"), "title", 5, 240),
        "rationale": _text(payload.get("rationale"), "rationale", 16, 5000),
        "objectives": objectives, "assumptions": assumptions, "exclusions": exclusions,
        "question_ids": qids, "hypothesis_ids": hids, "hypothesis_mode": hypothesis_mode,
        "hypothesis_rationale": hypothesis_rationale, "procedures": procs, "milestones": miles}

__all__ = ["PlanningValidationError", "HYPOTHESIS_STATES", "HYPOTHESIS_TESTABILITY", "PLAN_STATUSES", "normalize_question", "normalize_hypothesis", "normalize_workplan"]
