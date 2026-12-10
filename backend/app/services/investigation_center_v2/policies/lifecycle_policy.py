from __future__ import annotations

from app.services.investigation_center_v2.domain.case import CaseLifecycle


class InvalidCaseTransition(RuntimeError):
    """The requested case transition is not available in the installed IIS gate."""


_TRANSITIONS: dict[str, frozenset[str]] = {
    "TRIAGE": frozenset({"AUTHORIZATION_PENDING", "CLOSED"}),
    "AUTHORIZATION_PENDING": frozenset({"AUTHORIZED", "TRIAGE", "CLOSED"}),
    "AUTHORIZED": frozenset({"PLANNING", "CLOSED"}),
    "PLANNING": frozenset({"ACTIVE_INVESTIGATION", "CLOSED"}),
    "ACTIVE_INVESTIGATION": frozenset({"ANALYSIS", "CLOSED"}),
    "ANALYSIS": frozenset({"ACTIVE_INVESTIGATION", "INDEPENDENT_REVIEW", "CLOSED"}),
    "INDEPENDENT_REVIEW": frozenset({"ANALYSIS", "REPORTING"}),
    "REPORTING": frozenset({"CLOSED", "RESOLVED", "REFERRED", "DEFERRED", "CANCELLED", "REOPENED"}),
    "CLOSED": frozenset({"REOPENED"}),
    "RESOLVED": frozenset({"REOPENED"}),
    "REFERRED": frozenset({"REOPENED"}),
    "DEFERRED": frozenset({"REOPENED"}),
    "CANCELLED": frozenset({"REOPENED"}),
    "REOPENED": frozenset({"AUTHORIZATION_PENDING", "PLANNING"}),
    # Historical vocabulary retained only for controlled compatibility.
    "OPEN": frozenset({"TRIAGE"}),
    "IN_REVIEW": frozenset(),
    "REMEDIATION": frozenset(),
}


def validate_transition(current: str, target: str) -> tuple[str, str]:
    before = str(current).upper().strip()
    after = str(target).upper().strip()
    allowed_values = {item.value for item in CaseLifecycle}
    if after not in allowed_values:
        raise InvalidCaseTransition(f"Unsupported IIS case lifecycle state: {after}")
    if after == before:
        raise InvalidCaseTransition("Case is already in the requested lifecycle state")
    if after not in _TRANSITIONS.get(before, frozenset()):
        raise InvalidCaseTransition(f"Invalid IIS case transition: {before} -> {after}")
    return before, after


def validate_iis01_transition(current: str, target: str) -> tuple[str, str]:
    """Keep the legacy generic status endpoint narrow until later IIS gates.

    IIS-01 only permits moving an old OPEN case into TRIAGE or returning a
    pending-authority case to TRIAGE. It cannot authorize, commence, review,
    report, close or reopen an investigation.
    """
    before, after = validate_transition(current, target)
    safe_transitions = {
        ("OPEN", "TRIAGE"),
        ("AUTHORIZATION_PENDING", "TRIAGE"),
    }
    if (before, after) not in safe_transitions:
        raise InvalidCaseTransition(
            "IIS-01 generic status updates cannot exercise authority, investigation, review, "
            "reporting, closure or reopening transitions; use the corresponding governed gate service"
        )
    return before, after
