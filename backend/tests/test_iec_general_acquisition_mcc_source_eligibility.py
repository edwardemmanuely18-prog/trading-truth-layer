from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import app.services.institutional_evidence_connectivity.general_acquisition_policy as policy
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    _local_lab_profile_for,
    general_source_acquisition_binding_for,
    is_exact_local_lab_source_connection,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GENERAL_ACQUISITION_PAGE = (
    PROJECT_ROOT
    / "frontend"
    / "src"
    / "app"
    / "workspace"
    / "[workspaceId]"
    / "institutional-evidence-connectivity"
    / "[profileId]"
    / "general-acquisitions"
    / "page.tsx"
)


def _mcc_source(**overrides):
    values = {
        # This was generated from the original display name and differs from
        # the remote API-declared system_id. The local connection key is stable.
        "system_key": "meridian-crown-trading-systems-api-synthetic",
        "expected_schema_version": "mcc-trading-v1",
        "source_role": "TRADING",
        "environment": "TEST",
        "base_url": "http://127.0.0.1:8878",
        "discovered_capabilities_json": {
            "system_id": "meridian-crown-trading-api",
            "schema_version": "mcc-trading-v1",
            "version": "1.1",
            "family_capabilities": [{
                "evidence_family": "TRADING_ACTIVITY",
                "record_types": ["TRADING_ACTIVITY"],
                "fields": ["account_id", "timestamp", "instrument_id"],
                "granularities": ["trade"],
                "source_metrics": [{"metric_key": "MCC_TRADING_EXECUTION_COSTS"}],
                "history": {},
                "record_requirements": [],
            }],
        },
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _selection():
    family = {
        "evidence_family": "TRADING_ACTIVITY",
        "record_types": ["TRADING_ACTIVITY"],
        "fields": ["account_id", "timestamp", "instrument_id"],
        "source_metrics": [{"metric_key": "MCC_TRADING_EXECUTION_COSTS"}],
    }
    return {
        "selected_family_capabilities": (family,),
        "selected_evidence_families": ("TRADING_ACTIVITY",),
        "record_types": ("TRADING_ACTIVITY",),
        "fields": ("account_id", "timestamp", "instrument_id"),
        "source_metric_keys": ("MCC_TRADING_EXECUTION_COSTS",),
        "capability_snapshot_sha256": "a" * 64,
    }


def test_mcc_test_source_uses_pinned_remote_identity_not_generated_local_key():
    source = _mcc_source()

    profile = _local_lab_profile_for(source)

    assert profile is not None
    assert profile.profile_name == "mcc-trading"
    assert profile.system_key == "meridian-crown-trading-api"
    assert is_exact_local_lab_source_connection(
        source,
        source_environment="TEST",
        local_ui_request=True,
    ) is True


def test_mcc_source_requires_exact_endpoint_schema_role_remote_identity_and_test_context():
    cases = (
        (_mcc_source(base_url="http://127.0.0.1:8877"), "TEST", True, False),
        (_mcc_source(expected_schema_version="mcc-trading-v2"), "TEST", True, False),
        (_mcc_source(source_role="RISK"), "TEST", True, False),
        (_mcc_source(discovered_capabilities_json={"system_id": "unknown-api"}), "TEST", True, False),
        (_mcc_source(), "PRODUCTION", True, True),
        (_mcc_source(), "TEST", False, True),
    )
    for source, environment, local_ui_request, profile_matches in cases:
        profile = _local_lab_profile_for(source)
        assert (profile is not None) is profile_matches
        assert is_exact_local_lab_source_connection(
            source,
            source_environment=environment,
            local_ui_request=local_ui_request,
        ) is False


def test_mcc_test_acquisition_binding_remains_test_only_and_source_native(monkeypatch):
    source = _mcc_source()
    monkeypatch.setattr(policy, "source_native_capability_selection", lambda _connection: _selection())

    binding = general_source_acquisition_binding_for(
        source,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8878",
        allow_local_fixture=True,
    )

    assert binding is not None
    assert binding.test_only is True
    assert binding.approval_status == "TEST_ONLY"
    assert binding.system_key == "meridian-crown-trading-systems-api-synthetic"
    assert binding.schema_version == "mcc-trading-v1"
    assert binding.source_role == "TRADING"
    assert binding.metadata["fixture_marker"] == "TTL_MATURE_FUND_REFERENCE_MCC_V1"
    assert binding.metadata["semantic_mapping_status"] == "UNMAPPED"


def test_mcc_test_acquisition_binding_fails_closed_without_local_test_approval(monkeypatch):
    source = _mcc_source()
    monkeypatch.setattr(policy, "source_native_capability_selection", lambda _connection: _selection())

    assert general_source_acquisition_binding_for(
        source,
        runtime_environment="production",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8878",
        allow_local_fixture=True,
    ) is None
    assert general_source_acquisition_binding_for(
        source,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8878",
        allow_local_fixture=False,
    ) is None


def test_general_acquisition_selector_only_exempts_exact_declared_mcc_test_profiles():
    source = GENERAL_ACQUISITION_PAGE.read_text(encoding="utf-8")
    assert "function isExplicitMatureFundTestSource(system: InstitutionalSystemConnection): boolean" in source
    assert 'baseUrl === "http://127.0.0.1:8878"' in source
    assert 'system.environment.trim().toUpperCase() === "TEST"' in source
    assert 'const remoteSystemId = typeof capabilities.system_id === "string"' in source
    assert "const approvedMatureFundTestSource = isExplicitMatureFundTestSource(system);" in source
    assert "approvedMatureFundTestSource ||" in source
    # Unknown synthetic/fixture connections remain hidden from the acquisition selector.
    assert '!key.includes("synthetic") && !key.includes("fixture")' in source
