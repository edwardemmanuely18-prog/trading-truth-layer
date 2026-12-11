from __future__ import annotations

from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.reporting import sha256_json


class ReportGenerationConflict(RuntimeError):
    """The requested generation conflicts with immutable report state."""


class ReportGenerationValidationError(ValueError):
    """The generation request is invalid or cannot be reproduced safely."""


def json_object(value: Any, field: str) -> dict[str, Any]:
    import json
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise ReportGenerationValidationError(f"Stored {field} is not valid JSON") from exc
    if not isinstance(value, Mapping):
        raise ReportGenerationValidationError(f"Stored {field} must be an object")
    return dict(value)


def source_reference_set(contract: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    refs = contract.get("source_references")
    if not isinstance(refs, list):
        raise ReportGenerationValidationError("Report contract source_references must be a list")
    result: dict[str, dict[str, Any]] = {}
    for ref in refs:
        if not isinstance(ref, Mapping):
            raise ReportGenerationValidationError("Report contract source reference must be an object")
        identity_fields = ("source_domain", "object_type", "canonical_id", "source_version")
        if any(not str(ref.get(k) or "").strip() for k in identity_fields):
            raise ReportGenerationValidationError("Report contract contains an incomplete source reference")
        identity = sha256_json({key: str(ref.get(key) or "") for key in identity_fields})
        if identity in result:
            raise ReportGenerationValidationError("Report contract contains duplicate canonical source identities")
        result[identity] = dict(ref)
    return result


def compare_document_sections(left: Mapping[str, Any] | None, right: Mapping[str, Any] | None) -> dict[str, Any]:
    from app.services.investigation_center_v2.contracts.reporting import sha256_json

    left_sections = (left or {}).get("sections", [])
    right_sections = (right or {}).get("sections", [])
    if not isinstance(left_sections, list) or not isinstance(right_sections, list):
        raise ReportGenerationValidationError("Stored report sections must be arrays")
    left_map = {str(item.get("section_id")): item for item in left_sections if isinstance(item, Mapping)}
    right_map = {str(item.get("section_id")): item for item in right_sections if isinstance(item, Mapping)}
    added = sorted(set(right_map) - set(left_map))
    removed = sorted(set(left_map) - set(right_map))
    changed = sorted(
        key for key in set(left_map) & set(right_map)
        if sha256_json(left_map[key]) != sha256_json(right_map[key])
    )
    return {
        "section_ids_added": added,
        "section_ids_removed": removed,
        "section_ids_changed": changed,
        "from_section_count": len(left_sections),
        "to_section_count": len(right_sections),
    }


__all__ = [
    "ReportGenerationConflict", "ReportGenerationValidationError", "json_object",
    "source_reference_set", "compare_document_sections",
]
