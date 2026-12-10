from __future__ import annotations

from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.identifiers import ContractValidationError, validate_opaque_id
from app.services.investigation_center_v2.contracts.referral import json_safe
from app.services.investigation_center_v2.policies.scope_policy import normalize_scope


def normalize_scope_amendment(payload: Mapping[str, Any], *, case: Mapping[str, Any], mandate: Mapping[str, Any]) -> dict[str, Any]:
    extra = set(payload) - {"scope", "change_reason", "idempotency_key"}
    if extra:
        raise ContractValidationError(f"Unsupported scope amendment fields: {sorted(extra)}")
    scope = normalize_scope(payload.get("scope"), case=case)
    change_reason = str(payload.get("change_reason") or "").strip()
    if len(change_reason) < 16 or len(change_reason) > 5000:
        raise ContractValidationError("change_reason must contain between 16 and 5000 characters")
    permitted = set((mandate.get("mandate_payload_json") or {}).get("permitted_activities") or [])
    if not set(scope["permitted_activities"]).issubset(permitted):
        raise ContractValidationError("Amended scope exceeds the currently approved mandate activities")
    key = validate_opaque_id(payload.get("idempotency_key"), "idempotency_key")
    if len(key) < 8:
        raise ContractValidationError("idempotency_key must contain at least 8 characters")
    return {"scope": scope, "change_reason": change_reason, "idempotency_key": key, "request": json_safe({"scope": scope, "change_reason": change_reason})}
