from app.services.investigation_center_v2.domain.planning import PlanningConflict

def require_status(actual: str, expected: str, operation: str) -> None:
    if str(actual).upper() != str(expected).upper():
        raise PlanningConflict(f"{operation} requires workplan status {expected}; current status is {actual}")

def next_status(current: str, operation: str) -> str:
    transitions = {("DRAFT", "SUBMIT"): "SUBMITTED", ("SUBMITTED", "RECOMMEND"): "REVIEWED",
        ("SUBMITTED", "RETURN"): "RETURNED", ("REVIEWED", "APPROVE"): "APPROVED", ("REVIEWED", "REJECT"): "REJECTED"}
    target = transitions.get((str(current).upper(), str(operation).upper()))
    if target is None: raise PlanningConflict(f"Workplan transition {current} -> {operation} is not permitted")
    return target
__all__ = ["require_status", "next_status"]
