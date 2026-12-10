from __future__ import annotations

from typing import Any, Mapping


class EvidencePolicyConflict(ValueError):
    pass


def require_authorized_case(case: Mapping[str, Any]) -> None:
    if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
        raise EvidencePolicyConflict("Evidence coordination requires an approved IIS-02 authority decision")
    if case.get("current_scope_version") is None or case.get("current_mandate_version") is None:
        raise EvidencePolicyConflict("Evidence coordination requires a current approved mandate and scope")
    if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "REOPENING_PENDING"}:
        raise EvidencePolicyConflict("Closed or reopening-pending cases cannot receive new evidence coordination records")


def require_scope_bound_requirement(requirement: Mapping[str, Any], case: Mapping[str, Any]) -> None:
    if int(requirement.get("scope_version_number") or 0) != int(case.get("current_scope_version") or 0):
        raise EvidencePolicyConflict("Evidence requirement is bound to a superseded investigation scope version")
    if int(requirement.get("mandate_version") or 0) != int(case.get("current_mandate_version") or 0):
        raise EvidencePolicyConflict("Evidence requirement is bound to a superseded authority mandate")


def require_registry_lifecycle_linkable(lifecycle: str) -> None:
    state = str(lifecycle or "UNKNOWN").upper()
    if state in {"DELETED", "PURGED", "QUARANTINED", "REJECTED", "UNAVAILABLE"}:
        raise EvidencePolicyConflict(f"Registry lifecycle {state} cannot be linked as available evidence")


def require_preservation_verifier(*, created_by: str, verified_by: str) -> None:
    if str(created_by) == str(verified_by):
        raise EvidencePolicyConflict("Preservation verification must be performed by a different principal")


__all__ = ["EvidencePolicyConflict", "require_authorized_case", "require_scope_bound_requirement", "require_registry_lifecycle_linkable", "require_preservation_verifier"]
