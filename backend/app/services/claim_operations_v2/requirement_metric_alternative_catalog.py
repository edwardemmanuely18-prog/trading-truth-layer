from __future__ import annotations

"""Versioned, claim-specific policy catalog for source-metric alternatives.

A source metric is never an alternative merely because it is relevant to a
claim type. The pair (claim type, canonical target requirement) must exist in
this catalog, and the canonical metric key must be explicitly carried by the
active REQUIRED EvidenceRequirement. The lifecycle gate independently checks
this catalog rule and the materialized evidence contract.

Aggregate metrics are intentionally not mapped to unrelated raw-evidence
requirements. New pairs must be added here only after their measurement meaning
and acceptance criteria have been reviewed.
"""

from hashlib import sha256
import json
from typing import Any, Iterable

METRIC_ALTERNATIVE_CATALOG_VERSION = "TTL-REQUIREMENT-METRIC-ALTERNATIVES-CATALOG-V1"
DIRECT_CLAIM_TYPES = (
    "IDENTITY",
    "INFRASTRUCTURE",
    "FINANCIAL",
    "TRADING",
    "RISK",
    "GOVERNANCE",
    "DUE_DILIGENCE",
    "COMPLIANCE",
    "INTEGRITY",
    "REPUTATION",
    "TRANSPARENCY",
)

_COMMON_ACCEPTANCE_CRITERIA = (
    "Canonical metric key is permitted for this exact claim-type/requirement pair.",
    "The target REQUIRED EvidenceRequirement explicitly carries the permitted source_metric_keys value.",
    "The source-native mapping is approved, versioned, fingerprinted and current.",
    "The exact source evidence ID, source-system ID, source-schema version and metric definition are retained.",
    "The numeric/source-reported value is disclosed and has the catalog-required quantity dimension.",
    "Claim scope and the entire required period are explicitly eligible and covered.",
    "Any requirement-level freshness, source authority, reconciliation and independent-source controls remain satisfied.",
    "No unresolved metric conflict or target-requirement conflict exists.",
)

# Cross-class alternatives are intentionally narrow. The metric key is the
# canonical semantic name; providers may use other native names only if their
# server-approved source-native mapping resolves to this canonical key.
# Generic uptime_ratio is deliberately NOT mapped to CONNECTION/GATEWAY/SESSION
# or AUTHENTICATION because aggregate uptime does not establish those facts.
_CROSS_CLASS_RULES: dict[tuple[str, str], dict[str, Any]] = {
    ("INFRASTRUCTURE", "AUTHENTICATION"): {
        "rule_id": "INFRASTRUCTURE_AUTHENTICATION_SUCCESS_RATE_V1",
        "permitted_metric_keys": ("authentication_success_rate",),
        "semantic_relation": "AUTHENTICATION_OUTCOME_RATE_FOR_CLAIM_SCOPE",
        "required_quantity_dimensions": ("PERCENT", "RATIO", "PROPORTION"),
        "rationale": (
            "A governed authentication-success measure may satisfy the declared authentication measurement obligation, "
            "but not a requirement that expressly demands individual authentication event records. The claim profile's "
            "required-evidence definition and source mapping must make this alternative appropriate for its scope."
        ),
    },
    ("INFRASTRUCTURE", "CONNECTION"): {
        "rule_id": "INFRASTRUCTURE_CONNECTION_AVAILABILITY_RATIO_V1",
        "permitted_metric_keys": ("connection_availability_ratio",),
        "semantic_relation": "CONNECTION_AVAILABILITY_OVER_CLAIM_SCOPE",
        "required_quantity_dimensions": ("PERCENT", "RATIO", "PROPORTION"),
        "rationale": (
            "Only a canonical metric explicitly defined as availability of the relevant connection is eligible. "
            "A generic platform uptime ratio is not a connection-specific alternative."
        ),
    },
    ("INFRASTRUCTURE", "GATEWAY"): {
        "rule_id": "INFRASTRUCTURE_GATEWAY_AVAILABILITY_RATIO_V1",
        "permitted_metric_keys": ("gateway_availability_ratio",),
        "semantic_relation": "GATEWAY_AVAILABILITY_OVER_CLAIM_SCOPE",
        "required_quantity_dimensions": ("PERCENT", "RATIO", "PROPORTION"),
        "rationale": (
            "Only a canonical metric explicitly defined for the relevant gateway is eligible. "
            "A generic uptime or incident metric does not establish gateway-specific availability."
        ),
    },
    ("INFRASTRUCTURE", "SESSION"): {
        "rule_id": "INFRASTRUCTURE_SESSION_CONTINUITY_RATIO_V1",
        "permitted_metric_keys": ("session_continuity_ratio",),
        "semantic_relation": "SESSION_CONTINUITY_OVER_CLAIM_SCOPE",
        "required_quantity_dimensions": ("PERCENT", "RATIO", "PROPORTION"),
        "rationale": (
            "Only a canonical metric defined over the relevant session population and reporting period is eligible. "
            "Generic uptime does not establish that valid sessions occurred or persisted."
        ),
    },
    ("FINANCIAL", "BALANCE"): {
        "rule_id": "FINANCIAL_BALANCE_CASH_BALANCE_V1",
        "permitted_metric_keys": ("cash_balance",),
        "semantic_relation": "SOURCE_REPORTED_CASH_BALANCE_POINT_MEASUREMENT",
        "required_quantity_dimensions": ("CURRENCY_AMOUNT", "CURRENCY", "MONEY"),
        "rationale": (
            "A source-reported cash-balance measurement may substitute only where the claim's required balance proposition "
            "allows a point measurement. Authority, reconciliation, account/currency scope and reporting-period controls "
            "remain mandatory when declared by the target requirement. It does not stand in for an entire statement or ledger."
        ),
    },
}


def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")


def _fingerprint(payload: dict[str, Any]) -> str:
    stable = {key: value for key, value in payload.items() if key != "catalog_fingerprint"}
    encoded = json.dumps(stable, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return "sha256:" + sha256(encoded).hexdigest()


def get_requirement_metric_alternative_rule(
    claim_type: Any,
    target_requirement: Any,
    *,
    claim_metric_keys: Iterable[str] = (),
) -> dict[str, Any] | None:
    """Return a versioned policy rule for an exact claim/requirement pair.

    SOURCE_METRIC is supported for metric-valued requirements themselves; its
    permitted keys come from the existing claim-specific metric applicability
    catalog. Cross-class substitutions are returned only for the exact pairs
    explicitly maintained in ``_CROSS_CLASS_RULES``. Trust Intelligence is
    excluded because it synthesizes governed lower-pillar results.
    """
    claim = _token(claim_type)
    target = _token(target_requirement)
    if claim not in DIRECT_CLAIM_TYPES or not target:
        return None

    if target == "SOURCE_METRIC":
        keys = tuple(sorted({str(key).strip().lower() for key in claim_metric_keys if str(key).strip()}))
        if not keys:
            return None
        payload: dict[str, Any] = {
            "catalog_version": METRIC_ALTERNATIVE_CATALOG_VERSION,
            "rule_id": f"{claim}_SOURCE_METRIC_REQUIREMENT_V1",
            "claim_type": claim,
            "target_requirement": target,
            "permitted_metric_keys": keys,
            "semantic_relation": "SAME_CANONICAL_SOURCE_METRIC_REQUIREMENT",
            "required_quantity_dimensions": (),
            "profile_opt_in_required": True,
            "rationale": "The profile requires a source-produced metric of this canonical key; native provider aliases must resolve through an approved current mapping.",
            "acceptance_criteria": _COMMON_ACCEPTANCE_CRITERIA,
        }
        payload["catalog_fingerprint"] = _fingerprint(payload)
        return payload

    raw = _CROSS_CLASS_RULES.get((claim, target))
    if raw is None:
        return None
    payload = {
        "catalog_version": METRIC_ALTERNATIVE_CATALOG_VERSION,
        "rule_id": raw["rule_id"],
        "claim_type": claim,
        "target_requirement": target,
        "permitted_metric_keys": tuple(raw["permitted_metric_keys"]),
        "semantic_relation": raw["semantic_relation"],
        "required_quantity_dimensions": tuple(raw["required_quantity_dimensions"]),
        "profile_opt_in_required": True,
        "rationale": raw["rationale"],
        "acceptance_criteria": _COMMON_ACCEPTANCE_CRITERIA,
    }
    payload["catalog_fingerprint"] = _fingerprint(payload)
    return payload




def iter_catalogued_target_requirement_rules() -> tuple[dict[str, Any], ...]:
    """Return the static cross-class rules to seed default requirement profiles."""
    return tuple(
        get_requirement_metric_alternative_rule(claim, target)  # type: ignore[arg-type]
        for claim, target in sorted(_CROSS_CLASS_RULES)
    )


def catalog_rule_matches_candidate(
    *,
    rule: dict[str, Any] | None,
    candidate: dict[str, Any],
    claim_type: Any,
    target_requirement: Any,
    metric_key: str,
) -> tuple[bool, str]:
    """Recheck the catalog identity and measurement criteria at the gate."""
    if not isinstance(rule, dict):
        return False, "no approved catalog rule exists for this claim type and target requirement"
    if rule.get("claim_type") != _token(claim_type) or rule.get("target_requirement") != _token(target_requirement):
        return False, "catalog rule does not match the exact claim type and target requirement"
    if metric_key.strip().lower() not in set(rule.get("permitted_metric_keys", ())):
        return False, "canonical metric key is not permitted by the requirement-alternative catalog"
    expected = {
        "catalog_version": rule.get("catalog_version"),
        "catalog_rule_id": rule.get("rule_id"),
        "catalog_rule_fingerprint": rule.get("catalog_fingerprint"),
        "catalog_target_requirement": rule.get("target_requirement"),
        "catalog_semantic_relation": rule.get("semantic_relation"),
    }
    for field, value in expected.items():
        if not value or candidate.get(field) != value:
            return False, f"catalog approval metadata is missing or stale: {field}"
    allowed_dimensions = set(rule.get("required_quantity_dimensions", ()))
    if allowed_dimensions:
        dimension = _token(candidate.get("quantity_dimension"))
        if dimension not in allowed_dimensions:
            return False, f"quantity dimension {dimension or 'NOT_SUPPLIED'} is not accepted by catalog rule {rule.get('rule_id')}"
    return True, "catalog rule, canonical key and quantity dimension match"


__all__ = [
    "METRIC_ALTERNATIVE_CATALOG_VERSION",
    "DIRECT_CLAIM_TYPES",
    "get_requirement_metric_alternative_rule",
    "iter_catalogued_target_requirement_rules",
    "catalog_rule_matches_candidate",
]
