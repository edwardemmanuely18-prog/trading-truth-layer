from __future__ import annotations

import pytest

from institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError,
    validate_institutional_system_catalog_document,
)


def _catalog(systems=None):
    return {
        "contract": "TTL_INSTITUTIONAL_SOURCE_CATALOG",
        "version": "1.0",
        "fixture_marker": "TTL_MATURE_FUND_REFERENCE_MCC_V1",
        "systems": systems if systems is not None else [{
            "system_key": "meridian-crown-risk-api",
            "system_name": "Meridian Crown Risk API",
            "source_role": "RISK",
            "schema_version": "mcc-risk-v1",
            "capabilities_path": "/api/v1/systems/meridian-crown-risk-api/capabilities",
            "acquisition_path": "/api/v1/systems/meridian-crown-risk-api/acquisitions",
            "evidence_families": ["RISK_EXPOSURE", "RISK_LIMITS"],
            "institution_name": "Meridian Crown Capital Partners (Synthetic)",
        }],
    }


def test_catalog_validator_preserves_only_safe_child_registration_metadata():
    result = validate_institutional_system_catalog_document(_catalog())
    assert result["contract"] == "TTL_INSTITUTIONAL_SOURCE_CATALOG"
    assert result["fixture_marker"] == "TTL_MATURE_FUND_REFERENCE_MCC_V1"
    child = result["systems"][0]
    assert child["system_key"] == "meridian-crown-risk-api"
    assert child["source_role"] == "RISK"
    assert child["capabilities_path"] == "/api/v1/systems/meridian-crown-risk-api/capabilities"
    assert child["evidence_families"] == ["RISK_EXPOSURE", "RISK_LIMITS"]
    assert "acquisition_enabled" not in child


def test_catalog_validator_rejects_wrong_contract_and_version():
    bad_contract = _catalog()
    bad_contract["contract"] = "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B"
    with pytest.raises(InstitutionalApiContractError, match="TTL_INSTITUTIONAL_SOURCE_CATALOG"):
        validate_institutional_system_catalog_document(bad_contract)
    bad_version = _catalog()
    bad_version["version"] = "2.0"
    with pytest.raises(InstitutionalApiContractError, match="version must be 1.0"):
        validate_institutional_system_catalog_document(bad_version)


def test_catalog_validator_rejects_duplicate_keys_and_unknown_roles():
    catalog = _catalog()
    catalog["systems"].append(dict(catalog["systems"][0]))
    with pytest.raises(InstitutionalApiContractError, match="duplicate system_key"):
        validate_institutional_system_catalog_document(catalog)
    catalog = _catalog()
    catalog["systems"][0]["source_role"] = "TRUST_INTELLIGENCE"
    with pytest.raises(InstitutionalApiContractError, match="source_role is unsupported"):
        validate_institutional_system_catalog_document(catalog)


def test_catalog_validator_rejects_cross_origin_and_traversal_paths():
    for path in ("https://evil.example/caps", "//evil.example/caps", "/api/../caps"):
        catalog = _catalog()
        catalog["systems"][0]["capabilities_path"] = path
        with pytest.raises(InstitutionalApiContractError):
            validate_institutional_system_catalog_document(catalog)


def test_catalog_validator_rejects_bad_family_tokens_and_unbounded_catalog():
    catalog = _catalog()
    catalog["systems"][0]["evidence_families"] = ["*"]
    with pytest.raises(InstitutionalApiContractError, match="invalid token"):
        validate_institutional_system_catalog_document(catalog)
    catalog = _catalog()
    catalog["systems"] = [dict(catalog["systems"][0]) for _ in range(101)]
    # Duplicate-key validation is reached only after the outer bounded-size check.
    with pytest.raises(InstitutionalApiContractError, match="at most 100"):
        validate_institutional_system_catalog_document(catalog)


def test_catalog_filter_isolates_owned_children_before_role_validation():
    catalog = _catalog()
    unrelated_legacy_api = {
        "system_key": "ttl-iec-lab-reputation-api",
        "system_name": "Legacy lab reputation API",
        # Deliberately unsupported by the institution-owned registration enum.
        # An unrelated tenant must not poison discovery for the selected owner.
        "source_role": "INTEGRITY",
        "schema_version": "wave17b-v1",
        "capabilities_path": "/api/v1/systems/ttl-iec-lab-reputation-api/capabilities",
        "acquisition_path": "/api/v1/systems/ttl-iec-lab-reputation-api/acquisitions",
        "evidence_families": ["REPUTATION_CASE"],
    }
    catalog["systems"].append(unrelated_legacy_api)
    result = validate_institutional_system_catalog_document(
        catalog,
        expected_institution_name="Meridian Crown Capital Partners (Synthetic)",
        parent_identity_values=("meridian-crown-trading-api",),
    )
    assert [item["system_key"] for item in result["systems"]] == ["meridian-crown-risk-api"]
    assert all(item.get("institution_name") == "Meridian Crown Capital Partners (Synthetic)" for item in result["systems"])
