from __future__ import annotations

from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.findings import (
    FINDING_WORKFLOW_STATES,
    FindingContractError,
)
from app.services.investigation_center_v2.contracts.identifiers import (
    ContractValidationError,
    validate_opaque_id,
    validate_positive_integer,
)


class FindingLifecycleConflict(RuntimeError):
    """A finding or conclusion transition violates the governed lifecycle."""


# A challenge/return is represented by a recorded review decision plus a
# controlled return to DRAFT; it is not a substantive finding outcome.
_RECORD_TRANSITIONS: dict[str, frozenset[str]] = {
    "DRAFT": frozenset({"UNDER_REVIEW", "WITHDRAWN"}),
    "UNDER_REVIEW": frozenset({"DRAFT", "APPROVED", "WITHDRAWN"}),
    "APPROVED": frozenset({"SUPERSEDED", "WITHDRAWN"}),
    "SUPERSEDED": frozenset(),
    "WITHDRAWN": frozenset(),
}


def validate_record_transition(current: str, target: str) -> tuple[str, str]:
    """Validate a finding/conclusion workflow transition, not its outcome."""
    before = str(current or "").strip().upper()
    after = str(target or "").strip().upper()
    if before not in FINDING_WORKFLOW_STATES or after not in FINDING_WORKFLOW_STATES:
        raise FindingLifecycleConflict("Unsupported finding/conclusion workflow state")
    if before == after:
        raise FindingLifecycleConflict("Record is already in the requested workflow state")
    if after not in _RECORD_TRANSITIONS[before]:
        raise FindingLifecycleConflict(f"Invalid finding/conclusion workflow transition: {before} -> {after}")
    return before, after


def validate_finding_revision(previous: Mapping[str, Any], revised: Mapping[str, Any]) -> None:
    """Require a new version to preserve stable identity and link its predecessor."""
    _validate_revision(previous, revised, id_field="finding_id", version_field="finding_version")


def validate_conclusion_revision(previous: Mapping[str, Any], revised: Mapping[str, Any]) -> None:
    """Require a new conclusion version to preserve stable identity and link its predecessor."""
    _validate_revision(previous, revised, id_field="conclusion_id", version_field="conclusion_version")


def _validate_revision(
    previous: Mapping[str, Any],
    revised: Mapping[str, Any],
    *,
    id_field: str,
    version_field: str,
) -> None:
    if not isinstance(previous, Mapping) or not isinstance(revised, Mapping):
        raise FindingLifecycleConflict("Previous and revised records must be objects")
    try:
        previous_id = validate_opaque_id(previous.get(id_field), id_field)
        revised_id = validate_opaque_id(revised.get(id_field), id_field)
        previous_version = validate_positive_integer(previous.get(version_field), version_field)
        revised_version = validate_positive_integer(revised.get(version_field), version_field)
    except ContractValidationError as exc:
        raise FindingLifecycleConflict(str(exc)) from exc
    if previous_id != revised_id:
        raise FindingLifecycleConflict("A revision must preserve the stable finding/conclusion identity")
    if revised_version != previous_version + 1:
        raise FindingLifecycleConflict("A revision must increment the version by exactly one")
    if revised.get("supersedes_version") != previous_version:
        raise FindingLifecycleConflict("A revision must explicitly identify the immediately preceding version")
    if previous.get("investigation_id") != revised.get("investigation_id"):
        raise FindingLifecycleConflict("A revision cannot move a finding/conclusion to another investigation")


__all__ = [
    "FindingLifecycleConflict",
    "validate_conclusion_revision",
    "validate_finding_revision",
    "validate_record_transition",
]
