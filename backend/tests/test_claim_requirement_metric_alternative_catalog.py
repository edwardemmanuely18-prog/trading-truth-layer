from __future__ import annotations

import pytest

from app.services.claim_operations_v2.requirement_metric_alternative_policy import (
    DIRECT_CLAIM_TYPES,
    METRIC_ALTERNATIVE_CATALOG_VERSION,
    get_requirement_metric_alternative_rule,
    resolve_requirement_metric_keys,
)
from app.services.claim_operations_v2.source_metric_intelligence import source_metric_keys_for_claim


def test_catalog_exposes_claim_scoped_source_metric_rules_for_all_direct_claim_types():
    for claim_type in DIRECT_CLAIM_TYPES:
        rule = get_requirement_metric_alternative_rule(
            claim_type,
            "SOURCE_METRIC",
            claim_metric_keys=source_metric_keys_for_claim(claim_type),
        )
        assert rule is not None
        assert rule["catalog_version"] == METRIC_ALTERNATIVE_CATALOG_VERSION
        assert rule["claim_type"] == claim_type
        assert rule["target_requirement"] == "SOURCE_METRIC"
        assert rule["permitted_metric_keys"]
        assert rule["catalog_fingerprint"].startswith("sha256:")
        assert rule["profile_opt_in_required"] is False
        assert rule["profile_permission_mode"] == "CATALOG_DEFAULTS_WITH_PROFILE_NARROWING"


def test_infrastructure_raw_requirements_have_exact_metric_alternatives_not_generic_uptime():
    expected = {
        "AUTHENTICATION": "authentication_success_rate",
        "CONNECTION": "connection_availability_ratio",
        "GATEWAY": "gateway_availability_ratio",
        "SESSION": "session_continuity_ratio",
    }
    for target, metric_key in expected.items():
        rule = get_requirement_metric_alternative_rule(
            "INFRASTRUCTURE",
            target,
            claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE"),
        )
        assert rule is not None
        assert rule["permitted_metric_keys"] == (metric_key,)
        assert target == rule["target_requirement"]
        assert "uptime_ratio" not in rule["permitted_metric_keys"]
        assert rule["required_quantity_dimensions"]
        assert len(rule["acceptance_criteria"]) >= 5


def test_financial_cash_balance_catalog_targets_the_actual_required_obligation():
    rule = get_requirement_metric_alternative_rule(
        "FINANCIAL", "CASH_BALANCE", claim_metric_keys=source_metric_keys_for_claim("FINANCIAL")
    )
    assert rule is not None
    assert rule["permitted_metric_keys"] == ("cash_balance",)
    assert "currency" in rule["rationale"].lower() or "balance" in rule["rationale"].lower()
    assert "CURRENCY_AMOUNT" in rule["required_quantity_dimensions"]


def test_catalog_does_not_create_cross_claim_or_unspecified_target_substitutions():
    assert get_requirement_metric_alternative_rule(
        "TRUST_INTELLIGENCE", "SOURCE_METRIC", claim_metric_keys=("nav",)
    ) is None
    assert get_requirement_metric_alternative_rule(
        "IDENTITY", "ACCOUNT", claim_metric_keys=source_metric_keys_for_claim("IDENTITY")
    ) is None
    assert get_requirement_metric_alternative_rule(
        "INFRASTRUCTURE", "GATEWAY", claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE")
    )["permitted_metric_keys"] != ("uptime_ratio",)


def test_catalog_metric_key_set_is_derived_from_governed_claim_applicability():
    financial_keys = set(source_metric_keys_for_claim("FINANCIAL"))
    rule = get_requirement_metric_alternative_rule(
        "FINANCIAL", "SOURCE_METRIC", claim_metric_keys=financial_keys
    )
    assert rule is not None
    assert set(rule["permitted_metric_keys"]) == financial_keys
    assert "source_reported_return" not in financial_keys


def test_empty_legacy_profile_inherits_only_catalogued_metrics_and_explicit_keys_narrow() -> None:
    empty_requirement = {"evidence_type": "GATEWAY", "source_metric_keys": ()}
    inherited, rule, source = resolve_requirement_metric_keys(
        "INFRASTRUCTURE", "GATEWAY", (empty_requirement,),
        claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE"),
    )
    assert rule is not None
    assert inherited == ("gateway_availability_ratio",)
    assert source == "VERSIONED_CATALOG_DEFAULT"

    narrower, _, source = resolve_requirement_metric_keys(
        "INFRASTRUCTURE", "GATEWAY", ({"evidence_type": "GATEWAY", "source_metric_keys": ("uptime_ratio", "gateway_availability_ratio")},),
        claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE"),
    )
    assert narrower == ("gateway_availability_ratio",)
    assert source == "EXPLICIT_ALLOWLIST_INTERSECTED_WITH_CATALOG"

    denied, _, source = resolve_requirement_metric_keys(
        "INFRASTRUCTURE", "GATEWAY", ({"evidence_type": "GATEWAY", "source_metric_keys": (), "source_metric_alternatives_mode": "DISABLED"},),
        claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE"),
    )
    assert denied == ()
    assert source == "EXPLICITLY_DISABLED"


def test_financial_legacy_balance_class_is_not_mapped_to_cash_balance_metric():
    assert get_requirement_metric_alternative_rule(
        "FINANCIAL", "BALANCE", claim_metric_keys=source_metric_keys_for_claim("FINANCIAL")
    ) is None
