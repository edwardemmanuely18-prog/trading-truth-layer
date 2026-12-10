from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.source_metric_intelligence import (
    REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION,
    build_requirement_metric_alternatives,
    build_source_metric_inventory,
    source_metric_keys_for_claim,
)
from app.services.claim_operations_v2.requirement_metric_alternative_policy import (
    METRIC_ALTERNATIVE_CATALOG_VERSION,
    get_requirement_metric_alternative_rule,
)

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


def _inventory(
    claim_type: str,
    *,
    canonical_key: str | None = None,
    scope_eligible: bool | None = True,
    metric_claim_types=None,
    freshness="CURRENT",
    period_start="2026-10-01",
    period_end="2026-10-31",
    quantity_dimension="PERCENT",
):
    canonical_key = canonical_key or source_metric_keys_for_claim(claim_type)[0]
    descriptor = {
        "object_kind": "SOURCE_METRIC",
        "evidence_id": f"registry-{claim_type.lower()}-metric-01",
        # The institution's native name deliberately differs from the canonical metric key.
        "native_key": f"firm_specific_{canonical_key}_native_label",
        "canonical_metric_key": canonical_key,
        "source_system_id": f"provider-{claim_type.lower()}",
        "source_schema_version": "provider-schema-v3",
        "source_reported_value": 99.7,
        "source_reported_unit": "PERCENT",
        "quantity_dimension": quantity_dimension,
        "metric_definition_id": f"metric-definition:{canonical_key}:v1",
        "period_start": period_start,
        "period_end": period_end,
        "reported_at": "2026-10-31T10:00:00+03:00",
        "freshness_status": freshness,
        "mapping_status": "APPROVED",
        "mapping_version": "mapping-v3",
        "mapping_fingerprint": "sha256:approved-mapping-v3",
        "target_semantic_type": "SOURCE_METRIC",
        "claim_types": list(metric_claim_types if metric_claim_types is not None else (claim_type,)),
    }
    record = SimpleNamespace(
        evidence_id=descriptor["evidence_id"],
        eligible=False,
        matched_requirements=(),
        excluded_reasons=(),
        evidence_type="SOURCE_METRIC",
        metadata={
            "source_metric_scope_eligible": scope_eligible,
            "source_native_metric_descriptor": descriptor,
            "canonical_source_metric_key": canonical_key,
        },
    )
    eligibility = SimpleNamespace(records=(record,), metadata={"generated_at": "2026-10-31T10:05:00+03:00"})
    return build_source_metric_inventory(eligibility, claim_type=claim_type)


def _profile(claim_type: str, *, target="SOURCE_METRIC", keys=None, conditional=False, **overrides):
    if keys is None:
        keys = (source_metric_keys_for_claim(claim_type)[0],) if claim_type != "TRUST_INTELLIGENCE" else ()
    requirement_values = {
        "evidence_type": target,
        "level": "REQUIRED",
        "conditional_required": conditional,
        "source_metric_keys": keys,
        "freshness_required": False,
        "authority": "NOT_REQUIRED",
        "reconciliation_required": False,
        "min_independent_sources": 0,
    }
    requirement_values.update(overrides)
    return SimpleNamespace(claim_type=claim_type, requirements=(SimpleNamespace(**requirement_values),))


def _status(target="SOURCE_METRIC"):
    return {
        target: {
            "active_required": True,
            "required_missing": True,
            "availability_state": "NO_ELIGIBLE_EVIDENCE",
        }
    }


@pytest.mark.parametrize("claim_type", DIRECT_CLAIM_TYPES)
def test_requirement_alternative_producer_is_shared_across_all_direct_claim_types(claim_type: str) -> None:
    metric_key = source_metric_keys_for_claim(claim_type)[0]
    inventory = _inventory(claim_type, canonical_key=metric_key)
    output = build_requirement_metric_alternatives(
        claim_type=claim_type,
        requirement_profile=_profile(claim_type, target="SOURCE_METRIC", keys=(metric_key,)),
        requirement_status=_status("SOURCE_METRIC"),
        source_metric_inventory=inventory,
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )

    row = output["requirement_status"]["SOURCE_METRIC"]
    candidate = row["approved_alternative_evidence"][0]
    assert candidate["resolution_policy_version"] == REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION
    assert candidate["catalog_version"] == METRIC_ALTERNATIVE_CATALOG_VERSION
    assert candidate["catalog_rule_id"]
    assert candidate["catalog_rule_fingerprint"].startswith("sha256:")
    assert candidate["claim_type"] == claim_type
    assert candidate["target_requirement"] == "SOURCE_METRIC"
    assert candidate["source_metric_key"] == metric_key
    assert candidate["native_key"] != candidate["source_metric_key"]
    assert candidate["mapping_status"] == "APPROVED"
    assert candidate["mapping_current"] is True
    assert candidate["scope_eligible"] is True
    assert candidate["period_covered"] is True
    assert candidate["source_reported_value"] == pytest.approx(99.7)
    assert output["summary"]["candidate_count"] == 1


def test_trust_intelligence_cannot_substitute_direct_metrics_for_cross_pillar_claims() -> None:
    status = _status("SOURCE_METRIC")
    output = build_requirement_metric_alternatives(
        claim_type="TRUST_INTELLIGENCE",
        requirement_profile=_profile("TRUST_INTELLIGENCE"),
        requirement_status=status,
        source_metric_inventory=_inventory("IDENTITY"),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    assert output["requirement_status"]["SOURCE_METRIC"]["required_missing"] is True
    assert output["requirement_status"]["SOURCE_METRIC"].get("approved_alternative_evidence") is None
    assert output["summary"]["state"] == "DIRECT_METRIC_ALTERNATIVES_NOT_APPLICABLE"


def test_empty_legacy_profile_inherits_only_exact_catalogued_target_permissions() -> None:
    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile(
            "INFRASTRUCTURE", target="GATEWAY", keys=(),
        ),
        requirement_status=_status("GATEWAY"),
        source_metric_inventory=_inventory(
            "INFRASTRUCTURE", canonical_key="gateway_availability_ratio", quantity_dimension="RATIO",
        ),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    row = output["requirement_status"]["GATEWAY"]
    assert len(row["approved_alternative_evidence"]) == 1
    resolution = row["source_metric_alternative_resolution"]
    assert resolution["permission_source"] == "VERSIONED_CATALOG_DEFAULT"
    assert resolution["allowed_metric_keys"] == ["gateway_availability_ratio"]


def test_explicitly_disabled_alternative_policy_still_fails_closed() -> None:
    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile(
            "INFRASTRUCTURE", target="GATEWAY", keys=(), source_metric_alternatives_mode="DISABLED",
        ),
        requirement_status=_status("GATEWAY"),
        source_metric_inventory=_inventory(
            "INFRASTRUCTURE", canonical_key="gateway_availability_ratio", quantity_dimension="RATIO",
        ),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    row = output["requirement_status"]["GATEWAY"]
    assert row["approved_alternative_evidence"] == []
    assert row["source_metric_alternative_resolution"]["permission_source"] == "EXPLICITLY_DISABLED"
    assert any("EXPLICITLY_DISABLED" in item for item in row["source_metric_alternative_resolution"]["rejected_candidates"])


def test_wrong_claim_applicability_and_unconfirmed_scope_do_not_produce_candidates() -> None:
    identity_key = source_metric_keys_for_claim("IDENTITY")[0]
    wrong_claim = build_requirement_metric_alternatives(
        claim_type="IDENTITY",
        requirement_profile=_profile("IDENTITY", keys=(identity_key,)),
        requirement_status=_status("SOURCE_METRIC"),
        source_metric_inventory=_inventory("IDENTITY", canonical_key=identity_key, metric_claim_types=("FINANCIAL",)),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    assert wrong_claim["requirement_status"]["SOURCE_METRIC"]["approved_alternative_evidence"] == []

    unknown_scope = build_requirement_metric_alternatives(
        claim_type="IDENTITY",
        requirement_profile=_profile("IDENTITY", keys=(identity_key,)),
        requirement_status=_status("SOURCE_METRIC"),
        source_metric_inventory=_inventory("IDENTITY", canonical_key=identity_key, scope_eligible=None),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    assert unknown_scope["requirement_status"]["SOURCE_METRIC"]["approved_alternative_evidence"] == []


def test_period_mismatch_or_stale_metric_is_materialized_as_unusable_not_applied() -> None:
    metric_key = source_metric_keys_for_claim("RISK")[0]
    output = build_requirement_metric_alternatives(
        claim_type="RISK",
        requirement_profile=_profile("RISK", keys=(metric_key,)),
        requirement_status=_status("SOURCE_METRIC"),
        source_metric_inventory=_inventory(
            "RISK", canonical_key=metric_key, period_start="2026-10-15", period_end="2026-10-31", freshness="STALE"
        ),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    row = output["requirement_status"]["SOURCE_METRIC"]
    assert row["approved_alternative_evidence"] == []
    rejected = row["source_metric_alternative_resolution"]["rejected_candidates"]
    assert any("FRESHNESS_STALE" in item for item in rejected)
    assert any("SOURCE_PERIOD_START_AFTER_CLAIM_PERIOD_START" in item for item in rejected)


def test_missing_required_profile_row_gets_diagnostic_resolution_without_inventing_evidence() -> None:
    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile("INFRASTRUCTURE", keys=()),
        requirement_status={},
        source_metric_inventory={"items": []},
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
        missing_required=("SOURCE_METRIC",),
    )
    row = output["requirement_status"]["SOURCE_METRIC"]
    assert row["status_row_synthesized_for_diagnostics"] is True
    assert row["required_missing"] is True
    assert row["approved_alternative_evidence"] == []
    assert row["source_metric_alternative_resolution"]["policy_version"] == REQUIREMENT_METRIC_ALTERNATIVE_POLICY_VERSION
    assert row["source_metric_alternative_resolution"]["state"] == "CATALOG_OR_PROFILE_KEYS_HAVE_NO_QUALIFYING_MATCH"


def test_infrastructure_target_rules_do_not_allow_generic_uptime_for_other_requirements() -> None:
    rule = get_requirement_metric_alternative_rule(
        "INFRASTRUCTURE", "GATEWAY", claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE")
    )
    assert rule is not None
    assert rule["permitted_metric_keys"] == ("gateway_availability_ratio",)
    assert "uptime_ratio" not in rule["permitted_metric_keys"]

    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile("INFRASTRUCTURE", target="GATEWAY", keys=("uptime_ratio",)),
        requirement_status=_status("GATEWAY"),
        source_metric_inventory=_inventory("INFRASTRUCTURE", canonical_key="uptime_ratio"),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    row = output["requirement_status"]["GATEWAY"]
    assert row["approved_alternative_evidence"] == []
    assert any("PROFILE_METRIC_KEYS_NOT_APPROVED_BY_CATALOG" in item for item in row["source_metric_alternative_resolution"]["rejected_candidates"])


@pytest.mark.parametrize(
    ("target", "metric_key", "dimension"),
    [
        ("AUTHENTICATION", "authentication_success_rate", "PERCENT"),
        ("CONNECTION", "connection_availability_ratio", "RATIO"),
        ("GATEWAY", "gateway_availability_ratio", "PROPORTION"),
        ("SESSION", "session_continuity_ratio", "PERCENT"),
    ],
)
def test_infrastructure_catalog_allows_only_target_specific_metric_keys(target: str, metric_key: str, dimension: str) -> None:
    rule = get_requirement_metric_alternative_rule(
        "INFRASTRUCTURE", target, claim_metric_keys=source_metric_keys_for_claim("INFRASTRUCTURE")
    )
    assert rule is not None and metric_key in rule["permitted_metric_keys"]
    assert dimension in rule["required_quantity_dimensions"]
    assert "uptime_ratio" not in rule["permitted_metric_keys"]

    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile("INFRASTRUCTURE", target=target, keys=(metric_key,)),
        requirement_status=_status(target),
        source_metric_inventory=_inventory("INFRASTRUCTURE", canonical_key=metric_key, quantity_dimension=dimension),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    row = output["requirement_status"][target]
    assert len(row["approved_alternative_evidence"]) == 1
    candidate = row["approved_alternative_evidence"][0]
    assert candidate["catalog_target_requirement"] == target
    assert candidate["catalog_rule_id"] == rule["rule_id"]


def test_catalog_rejects_dimension_mismatch_for_target_specific_metric() -> None:
    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile("INFRASTRUCTURE", target="GATEWAY", keys=("gateway_availability_ratio",)),
        requirement_status=_status("GATEWAY"),
        source_metric_inventory=_inventory("INFRASTRUCTURE", canonical_key="gateway_availability_ratio", quantity_dimension="COUNT"),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    row = output["requirement_status"]["GATEWAY"]
    assert row["approved_alternative_evidence"] == []
    assert any("CATALOG_QUANTITY_DIMENSION_NOT_SATISFIED" in item for item in row["source_metric_alternative_resolution"]["rejected_candidates"])


def test_financial_cash_balance_alternative_is_exact_and_profile_scoped() -> None:
    rule = get_requirement_metric_alternative_rule(
        "FINANCIAL", "CASH_BALANCE", claim_metric_keys=source_metric_keys_for_claim("FINANCIAL")
    )
    assert rule is not None
    assert rule["permitted_metric_keys"] == ("cash_balance",)

    accepted = build_requirement_metric_alternatives(
        claim_type="FINANCIAL",
        requirement_profile=_profile("FINANCIAL", target="CASH_BALANCE", keys=("cash_balance",), quantity_dimension="CURRENCY_AMOUNT"),
        requirement_status=_status("CASH_BALANCE"),
        source_metric_inventory=_inventory("FINANCIAL", canonical_key="cash_balance", quantity_dimension="CURRENCY_AMOUNT"),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    assert len(accepted["requirement_status"]["CASH_BALANCE"]["approved_alternative_evidence"]) == 1

    rejected = build_requirement_metric_alternatives(
        claim_type="FINANCIAL",
        requirement_profile=_profile("FINANCIAL", target="CASH_BALANCE", keys=("nav",), quantity_dimension="CURRENCY_AMOUNT"),
        requirement_status=_status("CASH_BALANCE"),
        source_metric_inventory=_inventory("FINANCIAL", canonical_key="nav", quantity_dimension="CURRENCY_AMOUNT"),
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )
    assert rejected["requirement_status"]["CASH_BALANCE"]["approved_alternative_evidence"] == []


def test_unrelated_native_key_is_diagnosed_but_not_fuzzy_applied_to_required_target() -> None:
    inventory = _inventory("INFRASTRUCTURE", canonical_key="uptime_ratio")
    # Simulate the real inventory's explicit native-key fallback path. A relevant
    # source metric may be visible but is not an approved alias of the target key.
    inventory["items"][0]["canonical_metric_key_basis"] = "NATIVE_KEY_FALLBACK_REQUIRES_EXPLICIT_TARGET_ALLOWLIST"
    output = build_requirement_metric_alternatives(
        claim_type="INFRASTRUCTURE",
        requirement_profile=_profile("INFRASTRUCTURE", target="GATEWAY", keys=()),
        requirement_status=_status("GATEWAY"),
        source_metric_inventory=inventory,
        claim_scope=SimpleNamespace(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31)),
    )

    row = output["requirement_status"]["GATEWAY"]
    assert row["approved_alternative_evidence"] == []
    assert any(
        "uptime_ratio:NO_EXPLICIT_SERVER_CANONICAL_METRIC_MAPPING_FOR_TARGET:GATEWAY" in reason
        for reason in row["source_metric_alternative_resolution"]["rejected_candidates"]
    )


def test_provider_metadata_cannot_override_canonical_key_without_mapping_rule() -> None:
    descriptor = {
        "object_kind": "SOURCE_METRIC",
        "evidence_id": "registry-uptime-01",
        "native_key": "uptime_ratio",
        "source_system_id": "provider-infrastructure",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "provider-schema-v1",
        "source_environment": "TEST",
        "source_reported_value": 0.97,
        "source_reported_unit": "ratio",
        "quantity_dimension": "RATIO",
        "mapping_status": "APPROVED",
        "mapping_version": "generic-source-metric-mapping-v1",
        "mapping_fingerprint": "sha256:generic-mapping",
        "claim_types": ["INFRASTRUCTURE"],
        # Deliberately no server-resolved canonical_metric_key.
    }
    record = SimpleNamespace(
        evidence_id="registry-uptime-01",
        eligible=True,
        matched_requirements=("SOURCE_METRIC",),
        excluded_reasons=(),
        evidence_type="SOURCE_METRIC",
        metadata={
            "source_metric_scope_eligible": True,
            "source_native_metric_descriptor": descriptor,
            # This metadata claim must not promote generic uptime to gateway availability.
            "canonical_source_metric_key": "gateway_availability_ratio",
        },
    )
    inventory = build_source_metric_inventory(
        SimpleNamespace(records=(record,), metadata={"generated_at": "2026-10-31T10:05:00+03:00"}),
        claim_type="INFRASTRUCTURE",
    )

    item = inventory["items"][0]
    assert item["source_metric_key"] == "uptime_ratio"
    assert item["canonical_metric_key_basis"] == "NATIVE_KEY_FALLBACK_REQUIRES_EXPLICIT_TARGET_ALLOWLIST"
