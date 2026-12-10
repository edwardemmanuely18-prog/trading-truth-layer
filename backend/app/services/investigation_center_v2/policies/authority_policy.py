from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.identifiers import ContractValidationError, validate_opaque_id
from app.services.investigation_center_v2.contracts.referral import json_safe
from app.services.investigation_center_v2.domain.authority import JurisdictionDetermination

_AUTHORITY_TYPES = frozenset({
    "INTERNAL_GOVERNANCE", "BOARD_RESOLUTION", "DELEGATED_AUTHORITY",
    "CONTRACTUAL", "REGULATORY", "STATUTORY", "OTHER",
})
_DETERMINATIONS = {item.value for item in JurisdictionDetermination}
_JURISDICTION_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,31}$")


def _reject_extra(value: Mapping[str, Any], allowed: set[str], field_name: str) -> None:
    extras = set(value) - allowed
    if extras:
        raise ContractValidationError(f"Unsupported {field_name} fields: {sorted(extras)}")


def _text(value: Any, name: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ContractValidationError(f"{name} must be text")
    value = value.strip()
    if len(value) < minimum or len(value) > maximum:
        raise ContractValidationError(f"{name} must contain between {minimum} and {maximum} characters")
    return value


def _string_list(value: Any, name: str, *, minimum_items: int = 0, maximum_items: int = 100) -> list[str]:
    if not isinstance(value, list) or len(value) < minimum_items or len(value) > maximum_items:
        raise ContractValidationError(f"{name} must contain between {minimum_items} and {maximum_items} entries")
    result: list[str] = []
    for index, raw in enumerate(value):
        item = _text(raw, f"{name}[{index}]", 2, 2000)
        if item not in result:
            result.append(item)
    return result


def _aware_datetime(value: Any, name: str) -> str:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ContractValidationError(f"{name} must be an ISO-8601 datetime") from exc
    else:
        raise ContractValidationError(f"{name} must be an ISO-8601 datetime")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractValidationError(f"{name} must include a timezone offset")
    return parsed.isoformat()


def normalize_authority_basis(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractValidationError("authority_basis must be an object")
    _reject_extra(value, {"type", "reference_id", "issuer", "issued_at", "effective_from", "effective_to", "description"}, "authority_basis")
    basis_type = validate_opaque_id(value.get("type"), "authority_basis.type").upper()
    if basis_type not in _AUTHORITY_TYPES:
        raise ContractValidationError(f"Unsupported authority_basis.type: {basis_type}")
    reference_id = validate_opaque_id(value.get("reference_id"), "authority_basis.reference_id")
    issuer = _text(value.get("issuer"), "authority_basis.issuer", 2, 300)
    issued_at = _aware_datetime(value.get("issued_at"), "authority_basis.issued_at")
    effective_from = _aware_datetime(value.get("effective_from"), "authority_basis.effective_from")
    effective_to = value.get("effective_to")
    effective_to_value = _aware_datetime(effective_to, "authority_basis.effective_to") if effective_to else None
    if effective_to_value and datetime.fromisoformat(effective_to_value) <= datetime.fromisoformat(effective_from):
        raise ContractValidationError("authority_basis.effective_to must be later than effective_from")
    description = str(value.get("description") or "").strip()
    if len(description) > 2000:
        raise ContractValidationError("authority_basis.description may not exceed 2000 characters")
    return {
        "type": basis_type,
        "reference_id": reference_id,
        "issuer": issuer,
        "issued_at": issued_at,
        "effective_from": effective_from,
        "effective_to": effective_to_value,
        "description": description or None,
    }


def normalize_mandate(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractValidationError("mandate must be an object")
    _reject_extra(value, {"title", "authority_type", "authority_basis", "purpose", "permitted_activities", "limitations", "objectives"}, "mandate")
    title = _text(value.get("title"), "mandate.title", 5, 300)
    authority_type = validate_opaque_id(value.get("authority_type"), "mandate.authority_type").upper()
    if authority_type not in _AUTHORITY_TYPES:
        raise ContractValidationError(f"Unsupported mandate.authority_type: {authority_type}")
    basis = normalize_authority_basis(value.get("authority_basis"))
    if basis["type"] != authority_type:
        raise ContractValidationError("mandate.authority_type must match authority_basis.type")
    purpose = _text(value.get("purpose"), "mandate.purpose", 12, 4000)
    permitted = _string_list(value.get("permitted_activities"), "mandate.permitted_activities", minimum_items=1, maximum_items=100)
    limitations = _string_list(value.get("limitations", []), "mandate.limitations", maximum_items=100)
    objectives = _string_list(value.get("objectives", []), "mandate.objectives", maximum_items=50)
    return json_safe({
        "title": title,
        "authority_type": authority_type,
        "authority_basis": basis,
        "purpose": purpose,
        "permitted_activities": permitted,
        "limitations": limitations,
        "objectives": objectives,
    })


def normalize_jurisdiction_assessments(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= 50:
        raise ContractValidationError("jurisdiction_assessments must contain between 1 and 50 entries")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, Mapping):
            raise ContractValidationError(f"jurisdiction_assessments[{index}] must be an object")
        _reject_extra(item, {"jurisdiction_code", "jurisdiction_name", "determination", "rationale", "basis_reference"}, f"jurisdiction_assessments[{index}]")
        try:
            code = validate_opaque_id(item.get("jurisdiction_code"), f"jurisdiction_assessments[{index}].jurisdiction_code").upper()
        except ContractValidationError as exc:
            raise ContractValidationError(f"Invalid jurisdiction code at assessment {index}") from exc
        if not _JURISDICTION_RE.fullmatch(code):
            raise ContractValidationError(f"Invalid jurisdiction code: {code}")
        if code in seen:
            raise ContractValidationError(f"Duplicate jurisdiction assessment: {code}")
        seen.add(code)
        name = _text(item.get("jurisdiction_name"), f"jurisdiction_assessments[{index}].jurisdiction_name", 2, 200)
        determination = validate_opaque_id(item.get("determination"), f"jurisdiction_assessments[{index}].determination").upper()
        if determination not in _DETERMINATIONS:
            raise ContractValidationError(f"Unsupported jurisdiction determination: {determination}")
        rationale = _text(item.get("rationale"), f"jurisdiction_assessments[{index}].rationale", 12, 5000)
        reference = item.get("basis_reference")
        if not isinstance(reference, Mapping):
            raise ContractValidationError(f"jurisdiction_assessments[{index}].basis_reference must be an object")
        _reject_extra(reference, {"type", "reference_id", "issuer"}, f"jurisdiction_assessments[{index}].basis_reference")
        basis_reference = {
            "type": validate_opaque_id(reference.get("type"), "basis_reference.type").upper(),
            "reference_id": validate_opaque_id(reference.get("reference_id"), "basis_reference.reference_id"),
            "issuer": _text(reference.get("issuer"), "basis_reference.issuer", 2, 300),
        }
        result.append({
            "jurisdiction_code": code,
            "jurisdiction_name": name,
            "determination": determination,
            "rationale": rationale,
            "basis_reference": json_safe(basis_reference),
        })
    return result


def validate_jurisdiction_approval(assessments: list[Mapping[str, Any]], scope: Mapping[str, Any]) -> None:
    unresolved = [str(item.get("jurisdiction_code")) for item in assessments if item.get("determination") == "UNDETERMINED"]
    if unresolved:
        raise ContractValidationError(f"Jurisdiction assessment remains UNDETERMINED: {sorted(unresolved)}")
    in_scope = {str(item.get("jurisdiction_code")) for item in assessments if item.get("determination") == "IN_SCOPE"}
    if not in_scope:
        raise ContractValidationError("No jurisdiction has been determined IN_SCOPE")
    if not set(scope.get("jurisdictions") or []).issubset(in_scope):
        raise ContractValidationError("Approved investigation scope includes a jurisdiction not determined IN_SCOPE")


def validate_mandate_effective(mandate_payload: Mapping[str, Any], *, now: datetime | None = None) -> None:
    """Require the authority basis to have been issued and be effective now."""
    now = now or datetime.now(timezone.utc)
    basis = mandate_payload.get("authority_basis") if isinstance(mandate_payload, Mapping) else None
    if not isinstance(basis, Mapping):
        raise ContractValidationError("Mandate authority_basis is unavailable")
    issued_at = datetime.fromisoformat(str(basis["issued_at"]))
    effective_from = datetime.fromisoformat(str(basis["effective_from"]))
    effective_to_raw = basis.get("effective_to")
    effective_to = datetime.fromisoformat(str(effective_to_raw)) if effective_to_raw else None
    if issued_at > now:
        raise ContractValidationError("Authority basis has not yet been issued")
    if effective_from > now:
        raise ContractValidationError("Authority basis is not yet effective")
    if effective_to is not None and effective_to <= now:
        raise ContractValidationError("Authority basis has expired")
