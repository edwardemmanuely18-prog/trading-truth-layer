from __future__ import annotations

from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.identifiers import ContractValidationError, validate_opaque_id
from app.services.investigation_center_v2.contracts.referral import json_safe, canonical_json
from app.services.investigation_center_v2.domain.authority import JurisdictionDetermination
from app.services.investigation_center_v2.policies.authority_policy import normalize_mandate, normalize_jurisdiction_assessments
from app.services.investigation_center_v2.policies.scope_policy import normalize_scope


def normalize_authority_package(payload: Mapping[str, Any], case: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ContractValidationError("authority package must be an object")
    extra = set(payload) - {"mandate", "jurisdiction_assessments", "scope", "idempotency_key"}
    if extra:
        raise ContractValidationError(f"Unsupported authority package fields: {sorted(extra)}")
    mandate = normalize_mandate(payload.get("mandate"))
    jurisdictions = normalize_jurisdiction_assessments(payload.get("jurisdiction_assessments"))
    scope = normalize_scope(payload.get("scope"), case=case)
    scope_jurisdictions = set(scope["jurisdictions"])
    in_scope = {item["jurisdiction_code"] for item in jurisdictions if item["determination"] == JurisdictionDetermination.IN_SCOPE.value}
    if not in_scope:
        raise ContractValidationError("At least one jurisdiction must be explicitly determined IN_SCOPE")
    if not scope_jurisdictions.issubset(in_scope):
        missing = sorted(scope_jurisdictions - in_scope)
        raise ContractValidationError(f"Scope includes jurisdictions not determined IN_SCOPE: {missing}")
    if not set(scope["permitted_activities"]).issubset(set(mandate["permitted_activities"])):
        raise ContractValidationError("Scope permitted_activities exceed the authority mandate")
    key = validate_opaque_id(payload.get("idempotency_key"), "idempotency_key")
    if len(key) < 8:
        raise ContractValidationError("idempotency_key must contain at least 8 characters")
    return {
        "mandate": mandate,
        "jurisdiction_assessments": jurisdictions,
        "scope": scope,
        "idempotency_key": key,
        "canonical_payload": json_safe({"mandate": mandate, "jurisdiction_assessments": jurisdictions, "scope": scope}),
    }
