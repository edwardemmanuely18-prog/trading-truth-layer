from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.services.investigation_center_v2.contracts.identifiers import validate_opaque_id


_PRIMARY_SUBJECT_TYPES = frozenset({"INSTITUTION", "ACCOUNT", "CLAIM"})
_ALLOWED_SUBJECT_FIELDS = frozenset({"type", "id", "reported_label", "related_subject_ids"})
_ALLOWED_IEC_CONTEXT_FIELDS = frozenset({"institutional_profile_id", "parent_system_connection_ids"})
_MAX_PARENT_CONNECTIONS = 20
_MAX_RELATED_SUBJECTS = 50


class IntakeSubjectResolutionError(ValueError):
    """An intake subject or IEC source-context selection is not a safe reference."""


def normalize_intake_subject_reference(value: Any) -> tuple[dict[str, Any], str]:
    """Normalize one of IIS's three primary subjects as an unverified candidate.

    A caller-supplied ID is not proof that the record exists in its owning domain.
    The owner-backed resolver in canonical_subject_resolution.py must verify it
    before IIS stores the canonical id key or permits case acceptance.
    """
    if not isinstance(value, Mapping):
        raise IntakeSubjectResolutionError("subject_reference must be an object")
    extra = set(value.keys()) - _ALLOWED_SUBJECT_FIELDS
    if extra:
        raise IntakeSubjectResolutionError(
            "subject_reference contains unsupported fields: " + ", ".join(sorted(map(str, extra)))
        )

    subject_type = validate_opaque_id(value.get("type"), "subject_reference.type").upper()
    if subject_type not in _PRIMARY_SUBJECT_TYPES:
        raise IntakeSubjectResolutionError(
            "The primary subject type must be Institution, Account or Claim; Funds and Strategies are institution-related PTL subjects"
        )

    raw_id = value.get("id")
    reported_label = value.get("reported_label")
    label: str | None = None
    if reported_label is not None:
        if not isinstance(reported_label, str):
            raise IntakeSubjectResolutionError("subject_reference.reported_label must be a string")
        label = reported_label.strip()
        if len(label) > 512:
            raise IntakeSubjectResolutionError("subject_reference.reported_label may not exceed 512 characters")
        if not label:
            label = None

    candidate_id = None
    if raw_id is not None and str(raw_id).strip():
        candidate_id = validate_opaque_id(raw_id, "subject_reference.id")
        if not label:
            # A pending record must have a human-readable reported reference.
            label = candidate_id
    if not label:
        raise IntakeSubjectResolutionError(
            "A reported subject name is required until its owning TTL domain verifies the canonical identifier"
        )
    normalized = {"type": subject_type, "reported_label": label}
    if candidate_id:
        normalized["candidate_id"] = candidate_id

    raw_related_ids = value.get("related_subject_ids")
    if raw_related_ids is not None:
        if subject_type != "INSTITUTION":
            raise IntakeSubjectResolutionError(
                "Related PTL Funds and Strategies can only be attached to an Institution primary subject"
            )
        if not isinstance(raw_related_ids, list) or len(raw_related_ids) > _MAX_RELATED_SUBJECTS:
            raise IntakeSubjectResolutionError(
                f"related_subject_ids must be a list with at most {_MAX_RELATED_SUBJECTS} entries"
            )
        if raw_related_ids and not candidate_id:
            raise IntakeSubjectResolutionError(
                "An IEC institutional profile must be selected before related PTL Funds or Strategies can be verified"
            )
        related_ids = [
            validate_opaque_id(item, f"subject_reference.related_subject_ids[{index}]")
            for index, item in enumerate(raw_related_ids)
        ]
        if len(set(related_ids)) != len(related_ids):
            raise IntakeSubjectResolutionError("related_subject_ids must not contain duplicates")
        normalized["related_subject_ids"] = related_ids
    return normalized, "PENDING"


def normalize_iec_source_context_selection(value: Any) -> dict[str, Any]:
    """Accept only profile and registered parent connection identifiers from the UI."""
    if value is None or value == {}:
        return {}
    if not isinstance(value, Mapping):
        raise IntakeSubjectResolutionError("iec_source_context must be an object")
    extra = set(value.keys()) - _ALLOWED_IEC_CONTEXT_FIELDS
    if extra:
        raise IntakeSubjectResolutionError(
            "iec_source_context contains unsupported fields: " + ", ".join(sorted(map(str, extra)))
        )

    raw_profile_id = value.get("institutional_profile_id")
    raw_parent_ids = value.get("parent_system_connection_ids")
    if raw_parent_ids is None:
        raw_parent_ids = []
    if not isinstance(raw_parent_ids, list) or len(raw_parent_ids) > _MAX_PARENT_CONNECTIONS:
        raise IntakeSubjectResolutionError(
            f"parent_system_connection_ids must be a list with at most {_MAX_PARENT_CONNECTIONS} entries"
        )
    if not raw_parent_ids:
        if raw_profile_id not in (None, ""):
            raise IntakeSubjectResolutionError(
                "Select at least one registered parent API when an IEC profile is supplied"
            )
        return {}
    profile_id = validate_opaque_id(raw_profile_id, "iec_source_context.institutional_profile_id")
    parent_ids = [
        validate_opaque_id(item, f"iec_source_context.parent_system_connection_ids[{index}]")
        for index, item in enumerate(raw_parent_ids)
    ]
    if len(set(parent_ids)) != len(parent_ids):
        raise IntakeSubjectResolutionError("parent_system_connection_ids must not contain duplicates")
    return {
        "institutional_profile_id": profile_id,
        "parent_system_connection_ids": parent_ids,
    }


__all__ = [
    "IntakeSubjectResolutionError",
    "normalize_intake_subject_reference",
    "normalize_iec_source_context_selection",
]
