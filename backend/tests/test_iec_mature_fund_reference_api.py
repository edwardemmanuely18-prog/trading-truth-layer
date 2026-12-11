"""Focused contract, scope, lineage and local-policy tests for the MCC reference API."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

import pytest

from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GENERAL_SOURCE_MAPPING_BINDINGS,
    general_source_acquisition_binding_for,
    is_exact_local_lab_source_connection,
)
from app.services.institutional_evidence_connectivity.integrations.institutional_api import (
    validate_capability_document,
)
from iec_mature_fund_reference_api import (
    DEFAULT_SCOPE_RUN_ID,
    FIXTURE_MARKER,
    INSTITUTION_NAME,
    PROFILE_IDENTITY,
    STRATEGIES,
    build_mature_fund_state,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_URL = "http://127.0.0.1:8878"


@pytest.fixture(scope="module")
def mature_state():
    return build_mature_fund_state(
        REPO_ROOT,
        run_id=DEFAULT_SCOPE_RUN_ID,
        now=datetime(2026, 10, 20, 13, 30, tzinfo=timezone.utc),
    )


def _connection_for(base, state, profile):
    cap = state.capabilities(profile)
    family_names = [item["evidence_family"] for item in cap["family_capabilities"]]
    record_types = sorted({value for family in cap["family_capabilities"] for value in family["record_types"]})
    fields = sorted({value for family in cap["family_capabilities"] for value in family["fields"]})
    metric_keys = sorted({metric["metric_key"] for family in cap["family_capabilities"] for metric in family["source_metrics"]})
    return {
        "system_connection_id": f"test-{profile.system_key}",
        "workspace_id": 1,
        "institutional_profile_id": "mcc-synthetic-test-profile",
        "source_node_id": f"node-{profile.system_key}",
        "psc_id": f"psc-{profile.system_key}",
        "system_key": profile.system_key,
        "expected_schema_version": profile.schema_version,
        "source_role": profile.source_role,
        "base_url": BASE_URL,
        "environment": "TEST",
        "state": "CAPABILITIES_DISCOVERED",
        "discovered_capabilities_json": cap,
        "declared_evidence_families_json": family_names,
        "declared_record_types_json": record_types,
        "declared_fields_json": fields,
        "declared_source_metric_keys_json": metric_keys,
    }


def _acquisition_request(base, state, profile, record_type, metric_key, *, strategy_id=None):
    request = base._required_request_example(state, profile, record_type, metric_key)
    schema = state.schema(profile)
    record_schema = next(item for item in schema["records"] if item["record_type"] == record_type)
    request["request_id"] = f"mcc-test-{profile.system_key}-{record_type.lower()}"
    request["idempotency_key"] = f"mcc-idem-{profile.system_key}-{record_type.lower()}"
    request["requirement"]["fields"] = list(record_schema["fields"].keys())
    request["scope"]["request"]["strategy_ids"] = [strategy_id] if strategy_id else []
    return request


def test_reference_catalog_has_mature_fund_four_strategies_and_all_eleven_claim_pillars(mature_state):
    base, state = mature_state
    info = state.fixture_info()
    assert info["institution_name"] == INSTITUTION_NAME
    assert FIXTURE_MARKER == "TTL_MATURE_FUND_REFERENCE_MCC_V1"
    assert info["fixture_marker"] == FIXTURE_MARKER
    assert info["mature_fund_system_count"] == 12
    assert info["baseline_system_count"] == 12
    assert len(info["systems"]) == 24
    assert len(info["strategies"]) == 4
    assert {item["strategy_id"] for item in info["strategies"]} == {item["strategy_id"] for item in STRATEGIES}
    assert len(info["canonical_claim_categories"]) == 11
    assert info["trust_intelligence"] == "DOWNSTREAM_ONLY_NOT_A_DIRECT_SOURCE_PROFILE"
    assert info["source_metric_status"] == "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"
    assert info["mapping_status"] == "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE"
    assert info["persistence"] == "NONE"
    assert info["network_scope"] == "LOOPBACK_ONLY"
    assert "ttl-iec-lab-trading-api" in {item["system_key"] for item in info["systems"]}
    assert "meridian-crown-trading-api" in {item["system_key"] for item in info["systems"]}


def test_all_new_capability_documents_pass_the_real_iec_v11_validator(mature_state):
    _base, state = mature_state
    new_profiles = [profile for profile in state.profiles.values() if profile.system_key.startswith("meridian-crown-")]
    assert len(new_profiles) == len(PROFILE_IDENTITY) == 12
    for profile in new_profiles:
        document = state.capabilities(profile)
        validated = validate_capability_document(
            document,
            expected_system_id=profile.system_key,
            expected_schema_version=profile.schema_version,
        )
        assert validated.version == "1.1"
        assert validated.family_capabilities
        assert document["source_environment"] == "TEST"
        assert validated.source_environment == "TEST"
        assert validated.to_dict()["source_environment"] == "TEST"
        for family in document["family_capabilities"]:
            declared_records = set(family["record_types"])
            declared_fields = set(family["fields"])
            assert all(set(requirement["required_fields"]).issubset(declared_fields) for requirement in family["record_requirements"])
            for metric in family["source_metrics"]:
                assert metric["input_record_type"] in declared_records
                assert metric["metric_key"] in profile.metrics


def test_mature_capabilities_publish_exact_scope_catalog_for_grant_form(mature_state):
    _base, state = mature_state
    profile = next(profile for profile in state.profiles.values() if profile.system_key == "meridian-crown-trading-api")
    document = state.capabilities(profile)
    catalog = document["scope_catalog"]
    assert catalog["account_ids"] == [state.account_id]
    assert catalog["entity_ids"] == [state.entity_id]
    assert catalog["portfolio_ids"] == [state.portfolio_id]
    assert catalog["fund_ids"] == [state.fund_id]
    assert catalog["vehicle_ids"] == [state.vehicle_id]
    assert set(catalog["strategy_ids"]) == {item["strategy_id"] for item in state.strategy_catalog}
    assert {"USD", "EUR", "GBP"}.issubset(set(catalog["currencies"]))
    validated = validate_capability_document(
        document, expected_system_id=profile.system_key, expected_schema_version=profile.schema_version
    )
    assert validated.to_dict()["scope_catalog"] == catalog


def test_mature_capability_provenance_uses_mcc_marker_and_preserves_wave_metadata(mature_state):
    base, state = mature_state
    mature_profiles = [
        profile for profile in state.profiles.values()
        if profile.system_key.startswith("meridian-crown-")
    ]
    assert len(mature_profiles) == 12

    for profile in mature_profiles:
        document = state.capabilities(profile)
        # Keep the v1.1 required contract and marker stable; environment is an optional declaration.
        validated = validate_capability_document(
            document,
            expected_system_id=profile.system_key,
            expected_schema_version=profile.schema_version,
        )
        assert validated.version == "1.1"
        assert document["source_environment"] == "TEST"
        assert document["family_capabilities"]
        for family in document["family_capabilities"]:
            assert family["history"]["notes"] == FIXTURE_MARKER
            assert "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B" not in family["history"]["notes"]

    # The original Wave 17B capability contract keeps its own source marker.
    legacy_profile = state.profile_by_key("ttl-iec-lab-trading-api")
    assert legacy_profile is not None
    legacy_document = state.capabilities(legacy_profile)
    assert "source_environment" not in legacy_document
    assert legacy_document["family_capabilities"]
    assert all(
        family.get("history", {}).get("notes") == base.FIXTURE_MARKER
        for family in legacy_document["family_capabilities"]
    )


def test_each_new_profile_is_exactly_test_only_and_unmapped(mature_state):
    _base, state = mature_state
    assert GENERAL_SOURCE_MAPPING_BINDINGS == ()
    for profile in state.profiles.values():
        if not profile.system_key.startswith("meridian-crown-"):
            continue
        connection = _connection_for(_base, state, profile)
        assert is_exact_local_lab_source_connection(
            connection,
            source_environment="TEST",
            local_ui_request=True,
        )
        binding = general_source_acquisition_binding_for(
            connection,
            runtime_environment="local",
            source_environment="TEST",
            normalized_base_url=BASE_URL,
            allow_local_fixture=True,
        )
        assert binding is not None
        assert binding.test_only is True
        assert binding.approval_status == "TEST_ONLY"
        assert binding.metadata["semantic_mapping_status"] == "UNMAPPED"
        assert binding.metadata["fixture_marker"] == FIXTURE_MARKER
        assert all(requirement.pillar_refs == () for requirement in binding.requirements)
        assert all(requirement.metadata["semantic_mapping_status"] == "UNMAPPED" for requirement in binding.requirements)



def test_fixture_profiles_are_locked_to_their_separate_loopback_ports(mature_state):
    base, state = mature_state
    mcc_profile = state.profile_by_key("meridian-crown-trading-api")
    assert mcc_profile is not None
    mcc_connection = _connection_for(base, state, mcc_profile)

    # MCC identities are permitted only at 8878 and stay TEST_ONLY/UNMAPPED.
    assert mcc_connection["base_url"] == "http://127.0.0.1:8878"
    assert is_exact_local_lab_source_connection(
        mcc_connection, source_environment="TEST", local_ui_request=True
    )
    mcc_binding = general_source_acquisition_binding_for(
        mcc_connection,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8878",
        allow_local_fixture=True,
    )
    assert mcc_binding is not None and mcc_binding.test_only

    mcc_at_legacy_port = dict(mcc_connection, base_url="http://127.0.0.1:8877")
    assert not is_exact_local_lab_source_connection(
        mcc_at_legacy_port, source_environment="TEST", local_ui_request=True
    )
    assert general_source_acquisition_binding_for(
        mcc_at_legacy_port,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8877",
        allow_local_fixture=True,
    ) is None

    # Existing Wave 17B trading identity remains on 8877 only, with the original
    # source profile's real capability document rather than an MCC capability copy.
    wave_profile = state.profile_by_key("ttl-iec-lab-trading-api")
    assert wave_profile is not None
    wave17b = _connection_for(base, state, wave_profile)
    wave17b["base_url"] = "http://127.0.0.1:8877"
    assert is_exact_local_lab_source_connection(
        wave17b, source_environment="TEST", local_ui_request=True
    )
    wave17b_binding = general_source_acquisition_binding_for(
        wave17b,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8877",
        allow_local_fixture=True,
    )
    assert wave17b_binding is not None and wave17b_binding.test_only
    assert wave17b_binding.metadata["fixture_marker"] == "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B"

    wave17b_at_mcc_port = dict(wave17b, base_url="http://127.0.0.1:8878")
    assert not is_exact_local_lab_source_connection(
        wave17b_at_mcc_port, source_environment="TEST", local_ui_request=True
    )
    assert general_source_acquisition_binding_for(
        wave17b_at_mcc_port,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url="http://127.0.0.1:8878",
        allow_local_fixture=True,
    ) is None

def test_new_source_identity_is_rejected_if_schema_or_role_does_not_match(mature_state):
    base, state = mature_state
    profile = state.profile_by_key("meridian-crown-trading-api")
    assert profile is not None
    connection = _connection_for(base, state, profile)
    connection["expected_schema_version"] = "mcc-trading-v0"
    assert not is_exact_local_lab_source_connection(connection, source_environment="TEST", local_ui_request=True)
    assert general_source_acquisition_binding_for(
        connection,
        runtime_environment="local",
        source_environment="TEST",
        normalized_base_url=BASE_URL,
        allow_local_fixture=True,
    ) is None
    connection["expected_schema_version"] = profile.schema_version
    connection["source_role"] = "REPORTING"
    assert not is_exact_local_lab_source_connection(connection, source_environment="TEST", local_ui_request=True)


def test_strategy_metric_acquisition_preserves_native_input_lineage(mature_state):
    base, state = mature_state
    profile = state.profile_by_key("meridian-crown-trading-api")
    assert profile is not None
    request = _acquisition_request(base, state, profile, "MCC_STRATEGY_RETURN_OBSERVATION", "strategy_net_return_ratio")
    status, result = state.acquire_page(profile, request, "mcc-test-strategy-metric")
    assert status == 200
    assert len(result["records"]) == 4
    assert len(result["source_metrics"]) == 4
    assert result["coverage"]["returned_record_count"] == 4
    assert result["coverage"]["pagination_complete"] is True
    assert result["next_cursor"] is None

    records = result["records"]
    metrics = result["source_metrics"]
    metrics_by_source_id = {metric["source_input_refs"][0]["source_record_id"]: metric for metric in metrics}
    for record in records:
        assert record["record_type"] == "MCC_STRATEGY_RETURN_OBSERVATION"
        assert record["fields"]["strategy_id"] == record["scope"]["strategy_id"]
        metric = metrics_by_source_id[record["source_record_id"]]
        assert metric["unit"] == "ratio"
        assert "currency" not in metric
        assert metric["scope"]["strategy_id"] == record["scope"]["strategy_id"]
        assert metric["source_input_refs"][0]["schema_version"] == profile.schema_version
        assert "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED" in metric["limitations"]
        assert FIXTURE_MARKER in metric["limitations"]
        assert "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B" not in metric["limitations"]

    strategy_ids = [record["scope"]["strategy_id"] for record in records]
    assert strategy_ids == [item["strategy_id"] for item in STRATEGIES]
    assert len({record["source_record_id"] for record in records}) == 4
    assert len({metric["source_metric_id"] for metric in metrics}) == 4
    assert [metrics_by_source_id[record["source_record_id"]]["value"] for record in records] == [item for item in profile.metrics["strategy_net_return_ratio"]["strategy_values"]]


def test_mature_source_returns_bounded_multi_record_pages_with_cursor_and_metric_lineage(mature_state):
    base, state = mature_state
    profile = state.profile_by_key("meridian-crown-infrastructure-api")
    assert profile is not None

    record_types = ["MCC_ACCESS_CONTROL_REVIEW", "MCC_PATCH_COMPLIANCE", "MCC_SECURITY_INCIDENT"]
    metric_keys = ["privileged_access_review_pct", "patch_compliance_pct", "security_incident_containment_minutes"]
    schema = state.schema(profile)
    required_fields_by_type = {
        item["record_type"]: item.get("required_fields", [])
        for item in schema.get("records", [])
        if item.get("record_type") in record_types
    }
    assert set(required_fields_by_type) == set(record_types)

    request = _acquisition_request(base, state, profile, record_types[0], metric_keys[0])
    request["requirement"]["record_types"] = record_types
    request["requirement"]["source_metric_keys"] = metric_keys
    request["requirement"]["fields"] = sorted({
        field for required_fields in required_fields_by_type.values() for field in required_fields
    })

    status, first = state.acquire_page(profile, request, "mcc-test-batched-page")
    assert status == 200
    assert len(first["records"]) == 10
    assert len(first["source_metrics"]) == 10
    assert first["coverage"]["expected_record_count"] == 12
    assert first["coverage"]["returned_record_count"] == 10
    assert first["coverage"]["pagination_complete"] is False
    assert first["next_cursor"]

    # Repeating the same cursor/idempotency pair returns the identical cached page.
    status, replay = state.acquire_page(profile, request, "mcc-test-batched-page")
    assert status == 200
    assert replay == first

    request["cursor"] = first["next_cursor"]
    status, second = state.acquire_page(profile, request, "mcc-test-batched-page")
    assert status == 200
    assert len(second["records"]) == 2
    assert len(second["source_metrics"]) == 2
    assert second["coverage"]["expected_record_count"] == 12
    assert second["coverage"]["returned_record_count"] == 2
    assert second["coverage"]["pagination_complete"] is True
    assert second["next_cursor"] is None

    all_records = first["records"] + second["records"]
    all_metrics = first["source_metrics"] + second["source_metrics"]
    assert len(all_records) == len({item["source_record_id"] for item in all_records}) == 12
    assert len(all_metrics) == len({item["source_metric_id"] for item in all_metrics}) == 12
    records_by_id = {record["source_record_id"]: record for record in all_records}
    for metric in all_metrics:
        source_ref = metric["source_input_refs"][0]
        record = records_by_id[source_ref["source_record_id"]]
        assert source_ref["record_type"] == record["record_type"]
        assert source_ref["schema_version"] == profile.schema_version
        assert source_ref["scope"]["strategy_id"] == record["scope"]["strategy_id"]
        assert metric["scope"]["strategy_id"] == record["scope"]["strategy_id"]


def test_requested_strategy_scope_returns_only_that_strategy(mature_state):
    base, state = mature_state
    profile = state.profile_by_key("meridian-crown-risk-api")
    assert profile is not None
    selected = STRATEGIES[1]["strategy_id"]
    request = _acquisition_request(base, state, profile, "MCC_LIQUIDITY_STRESS", "liquidity_stress_loss_usd", strategy_id=selected)
    status, result = state.acquire_page(profile, request, "mcc-test-selected-strategy")
    assert status == 200
    assert result["next_cursor"] is None
    assert len(result["records"]) == 1
    assert len(result["source_metrics"]) == 1
    assert result["records"][0]["scope"]["strategy_id"] == selected
    assert result["source_metrics"][0]["scope"]["strategy_id"] == selected
    assert result["source_metrics"][0]["value"] == profile.metrics["liquidity_stress_loss_usd"]["strategy_values"][1]


def test_strategy_scope_rejects_unknown_strategy_and_missing_native_required_field(mature_state):
    base, state = mature_state
    profile = state.profile_by_key("meridian-crown-trading-api")
    assert profile is not None
    bad_scope = _acquisition_request(base, state, profile, "MCC_STRATEGY_RETURN_OBSERVATION", "strategy_net_return_ratio", strategy_id="MCC-STRAT-NOT-A-REAL-STRATEGY")
    with pytest.raises(base.LabRequestError) as scope_error:
        state._acquisition_plan(profile, bad_scope)
    assert scope_error.value.status == 403

    missing_field = _acquisition_request(base, state, profile, "MCC_STRATEGY_RETURN_OBSERVATION", "strategy_net_return_ratio")
    missing_field["requirement"]["fields"] = [field for field in missing_field["requirement"]["fields"] if field != "strategy_id"]
    with pytest.raises(base.LabRequestError) as fields_error:
        state._acquisition_plan(profile, missing_field)
    assert fields_error.value.status == 422
    assert fields_error.value.code == "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE"


def test_live_http_catalog_keeps_baseline_and_exposes_mcc_schema(mature_state):
    base, state = mature_state
    server = base.create_server(state, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        with urlopen(f"http://{host}:{port}/health", timeout=3) as response:
            health = json.loads(response.read().decode("utf-8"))
        assert health["status"] == "ok"
        assert health["persistence"] == "NONE"
        assert health["fixture_marker"] == FIXTURE_MARKER
        with urlopen(f"http://{host}:{port}/fixture-info", timeout=3) as response:
            fixture_info = json.loads(response.read().decode("utf-8"))
        assert fixture_info["fixture_marker"] == FIXTURE_MARKER
        with urlopen(f"http://{host}:{port}/api/v1/systems", timeout=3) as response:
            catalog = json.loads(response.read().decode("utf-8"))
        assert catalog["fixture_marker"] == FIXTURE_MARKER
        systems = {item["system_key"] for item in catalog["systems"]}
        assert len(systems) == 24
        assert "ttl-iec-lab-trading-api" in systems
        assert "meridian-crown-trading-api" in systems
        with urlopen(f"http://{host}:{port}/api/v1/systems/meridian-crown-trading-api/schema", timeout=3) as response:
            schema = json.loads(response.read().decode("utf-8"))
        assert schema["institution_name"] == INSTITUTION_NAME
        assert schema["fixture_marker"] == FIXTURE_MARKER
        assert schema["fixture_profile"] == "MATURE_FUND_REFERENCE"
        assert schema["schema_version"] == "mcc-trading-v1"
        assert len(schema["strategies"]) == 4
        assert any(item["record_type"] == "MCC_STRATEGY_RETURN_OBSERVATION" for item in schema["records"])
        assert any(item["metric_key"] == "strategy_net_return_ratio" and item["quantity_kind"] == "RATIO" for item in schema["source_metrics"])
        with urlopen(f"http://{host}:{port}/api/v1/systems/meridian-crown-trading-api/capabilities", timeout=3) as response:
            capabilities = json.loads(response.read().decode("utf-8"))
        assert capabilities["system_id"] == "meridian-crown-trading-api"
        assert capabilities["schema_version"] == "mcc-trading-v1"
        assert capabilities["family_capabilities"]
        assert all(
            family.get("history", {}).get("notes") == FIXTURE_MARKER
            for family in capabilities["family_capabilities"]
        )
        assert "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B" not in json.dumps(capabilities)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
