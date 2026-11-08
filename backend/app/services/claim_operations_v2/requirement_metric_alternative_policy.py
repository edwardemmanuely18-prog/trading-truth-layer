from __future__ import annotations

"""Versioned requirement-to-metric policy overlay for every direct claim type.

This module wraps the existing metric catalog instead of replacing it. Empty
legacy ``source_metric_keys`` fields inherit only an exact, catalogued
claim-type/requirement pair; non-empty profile lists narrow, never widen, the
catalog. An explicit ``source_metric_alternatives_mode='DISABLED'`` opts out.
Unknown modes and uncatalogued cross-class substitutions fail closed.

Trust Intelligence is excluded from direct metric substitution because it must
synthesize governed lower-pillar claim outputs.
"""

from hashlib import sha256
import json
from typing import Any, Iterable, Mapping

from . import requirement_metric_alternative_catalog as _base

METRIC_ALTERNATIVE_CATALOG_VERSION = "TTL-REQUIREMENT-METRIC-ALTERNATIVES-CATALOG-V2"
DIRECT_CLAIM_TYPES = tuple(_base.DIRECT_CLAIM_TYPES)

_COMMON_ACCEPTANCE_CRITERIA = (
    "The exact claim-type/canonical-requirement pair exists in the versioned alternative catalog.",
    "A non-empty target-profile source_metric_keys list narrows the catalog; an empty legacy list inherits only the exact catalog pair.",
    "The source-native mapping is approved, versioned, fingerprinted and current.",
    "The exact Registry evidence ID, source-system ID, source-schema version and metric definition are retained.",
    "The source-reported value is disclosed and has the catalog-required quantity dimension.",
    "Claim scope and the entire required period are explicitly eligible and covered.",
    "Requirement-level freshness, source authority, reconciliation and independent-source controls remain satisfied when required.",
    "No unresolved metric conflict or target-requirement conflict exists.",
    "A separate supporting SOURCE_METRIC declaration does not authorize substitution for another required evidence class.",
)

_FINANCIAL_CASH_BALANCE_RULE: dict[str, Any] = {
    "rule_id": "FINANCIAL_CASH_BALANCE_SOURCE_METRIC_V2",
    "claim_type": "FINANCIAL",
    "target_requirement": "CASH_BALANCE",
    "permitted_metric_keys": ("cash_balance",),
    "semantic_relation": "SOURCE_REPORTED_CASH_BALANCE_POINT_MEASUREMENT",
    "required_quantity_dimensions": ("CURRENCY_AMOUNT", "CURRENCY", "MONEY"),
    "rationale": (
        "A source-reported cash-balance measurement may satisfy the exact CASH_BALANCE obligation only when "
        "the approved metric definition represents the relevant account/currency/period point measurement. "
        "It does not replace settlement confirmations, custody holdings, a full statement or a ledger; "
        "authority, reconciliation, freshness and temporal scope remain in force when required."
    ),
}


def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")


def _fingerprint(payload: Mapping[str, Any]) -> str:
    stable = {key: value for key, value in payload.items() if key != "catalog_fingerprint"}
    encoded = json.dumps(stable, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return "sha256:" + sha256(encoded).hexdigest()


def _version_rule(raw: Mapping[str, Any]) -> dict[str, Any]:
    payload = dict(raw)
    payload["catalog_version"] = METRIC_ALTERNATIVE_CATALOG_VERSION
    payload["profile_opt_in_required"] = False
    payload["profile_permission_mode"] = "CATALOG_DEFAULTS_WITH_PROFILE_NARROWING"
    payload["acceptance_criteria"] = _COMMON_ACCEPTANCE_CRITERIA
    payload["catalog_fingerprint"] = _fingerprint(payload)
    return payload


def get_requirement_metric_alternative_rule(
    claim_type: Any,
    target_requirement: Any,
    *,
    claim_metric_keys: Iterable[str] = (),
) -> dict[str, Any] | None:
    """Return a versioned rule for an exact target, never from metric-name similarity."""
    claim = _token(claim_type)
    target = _token(target_requirement)
    if claim not in DIRECT_CLAIM_TYPES or not target:
        return None
    if claim == "FINANCIAL" and target == "CASH_BALANCE":
        payload = dict(_FINANCIAL_CASH_BALANCE_RULE)
        payload.update({
            "catalog_version": METRIC_ALTERNATIVE_CATALOG_VERSION,
            "profile_opt_in_required": False,
            "profile_permission_mode": "CATALOG_DEFAULTS_WITH_PROFILE_NARROWING",
            "acceptance_criteria": _COMMON_ACCEPTANCE_CRITERIA,
        })
        payload["catalog_fingerprint"] = _fingerprint(payload)
        return payload
    # BALANCE is a supporting/legacy semantic class in the current Financial
    # profile; do not let a cash-balance metric silently replace it.
    if claim == "FINANCIAL" and target == "BALANCE":
        return None
    raw = _base.get_requirement_metric_alternative_rule(
        claim, target, claim_metric_keys=claim_metric_keys,
    )
    if not isinstance(raw, Mapping):
        return None
    return _version_rule(raw)


def resolve_requirement_metric_keys(
    claim_type: Any,
    target_requirement: Any,
    requirements: Iterable[Any],
    *,
    claim_metric_keys: Iterable[str] = (),
) -> tuple[tuple[str, ...], dict[str, Any] | None, str]:
    """Resolve catalog defaults plus any narrower required-profile allow-lists.

    No authored claim hash is rewritten: the catalog policy is applied as a
    transient versioned overlay to legacy profiles. The legacy catalog route
    still intersects named keys with the catalog. A governed source-native target
    binding may authorize a provider-native key without global enumeration; mode
    DISABLED blocks all alternatives and STRICT_EXPLICIT narrows mapping-bound
    candidates through the explicit profile list.
    """
    rule = get_requirement_metric_alternative_rule(
        claim_type, target_requirement, claim_metric_keys=claim_metric_keys,
    )
    if not isinstance(rule, dict):
        return (), None, "NO_CATALOG_RULE"
    catalog_keys = {str(key).strip().lower() for key in rule.get("permitted_metric_keys", ()) if str(key).strip()}
    if not catalog_keys:
        return (), rule, "CATALOG_RULE_HAS_NO_KEYS"

    declarations = tuple(requirements or ())

    def value(item: Any, name: str, default: Any = None) -> Any:
        if isinstance(item, Mapping):
            return item.get(name, default)
        return getattr(item, name, default)

    disabled_modes = {"DISABLED", "DENY", "NONE", "NO_ALTERNATIVES", "METRIC_ALTERNATIVES_DISABLED"}
    inherited_modes = {"", "CATALOG_DEFAULTS", "INHERIT_CATALOG", "CATALOG_POLICY", "GOVERNED_MAPPING", "MAPPING_BOUND"}
    strict_modes = {"REQUIRE_EXPLICIT_ALLOWLIST", "STRICT_EXPLICIT"}
    explicit_sets: list[set[str]] = []
    saw_strict = False
    for declaration in declarations:
        mode = str(value(declaration, "source_metric_alternatives_mode", "") or "").strip().upper().replace("-", "_").replace(" ", "_")
        if mode in disabled_modes:
            return (), rule, "EXPLICITLY_DISABLED"
        if mode and mode not in inherited_modes | strict_modes:
            return (), rule, "UNRECOGNIZED_ALTERNATIVE_MODE"
        saw_strict = saw_strict or mode in strict_modes
        raw_keys = value(declaration, "source_metric_keys", ()) or ()
        if isinstance(raw_keys, str):
            raw_keys = (raw_keys,)
        keys = {str(key).strip().lower() for key in raw_keys if str(key).strip()}
        if keys:
            explicit_sets.append(keys)

    if saw_strict and not explicit_sets:
        return (), rule, "EXPLICIT_ALLOWLIST_REQUIRED_BUT_EMPTY"
    if explicit_sets:
        allowed = set.intersection(*explicit_sets) & catalog_keys
        return tuple(sorted(allowed)), rule, "EXPLICIT_ALLOWLIST_INTERSECTED_WITH_CATALOG"
    return tuple(sorted(catalog_keys)), rule, "VERSIONED_CATALOG_DEFAULT"


def catalog_rule_matches_candidate(
    *,
    rule: dict[str, Any] | None,
    candidate: dict[str, Any],
    claim_type: Any,
    target_requirement: Any,
    metric_key: str,
) -> tuple[bool, str]:
    """Revalidate candidate catalog identity and dimensions using the same rule version."""
    return _base.catalog_rule_matches_candidate(
        rule=rule,
        candidate=candidate,
        claim_type=claim_type,
        target_requirement=target_requirement,
        metric_key=metric_key,
    )


def iter_catalogued_target_requirement_rules() -> tuple[dict[str, Any], ...]:
    rules: list[dict[str, Any]] = []
    for raw in _base.iter_catalogued_target_requirement_rules():
        claim = raw.get("claim_type")
        target = raw.get("target_requirement")
        if claim == "FINANCIAL" and target == "BALANCE":
            continue
        rule = get_requirement_metric_alternative_rule(claim, target)
        if rule:
            rules.append(rule)
    financial_cash_balance = get_requirement_metric_alternative_rule("FINANCIAL", "CASH_BALANCE")
    if financial_cash_balance:
        rules.append(financial_cash_balance)
    return tuple(rules)


__all__ = [
    "METRIC_ALTERNATIVE_CATALOG_VERSION",
    "DIRECT_CLAIM_TYPES",
    "get_requirement_metric_alternative_rule",
    "resolve_requirement_metric_keys",
    "catalog_rule_matches_candidate",
    "iter_catalogued_target_requirement_rules",
]
