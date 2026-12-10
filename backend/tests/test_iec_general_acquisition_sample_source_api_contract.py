from __future__ import annotations
from datetime import datetime, timezone

from iec_general_acquisition_sample_source_api import (
    ACQUISITION_PATH, BASE_URL, CAPABILITIES_PATH, FIXTURE_INFO_PATH, FIXTURE_MARKER,
    HEALTH_PATH, SCHEMA_VERSION, SYSTEM_KEY, SampleInstitutionalSourceState,
)


def test_sample_api_has_exact_loopback_only_test_identity_and_no_persistence():
    state = SampleInstitutionalSourceState(run_id="abc123456789", account_id="test-account", now=datetime.now(timezone.utc))
    info = state.fixture_info()
    assert BASE_URL == "http://127.0.0.1:8877"
    assert info["fixture_marker"] == FIXTURE_MARKER
    assert info["system_key"] == SYSTEM_KEY
    assert info["schema_version"] == SCHEMA_VERSION
    assert info["network_scope"] == "LOOPBACK_ONLY"
    assert info["persistence"] == "NONE"
    assert info["api_scope"] == "GENERAL_ACQUISITION_E2E_ONLY"
    assert HEALTH_PATH == "/health" and CAPABILITIES_PATH == "/.well-known/ttl-capabilities"
    assert FIXTURE_INFO_PATH == "/fixture-info" and ACQUISITION_PATH == "/api/v1/ttl/acquire"


def test_sample_api_declares_raw_risk_records_and_source_metric_separately():
    state = SampleInstitutionalSourceState(run_id="abc123456789", account_id="test-account", now=datetime.now(timezone.utc))
    caps = state.capabilities()
    assert caps["contract"] == "TTL_INSTITUTIONAL_SOURCE_API"
    assert caps["version"] == "1.1"
    assert caps["evidence_families"] == ["RISK_POSITION"]
    family, = caps["family_capabilities"]
    assert family["record_types"] == ["RISK_SNAPSHOT"]
    assert {"portfolio_id", "observed_at", "gross_exposure"}.issubset(set(family["fields"]))
    metric, = family["source_metrics"]
    assert metric["metric_key"] == "var_99_1d"
    assert metric["input_basis"] == "SOURCE_RECORDS"
    assert metric["unit"] == "USD"


def test_sample_api_two_pages_preserve_typed_metric_input_lineage():
    now = datetime.now(timezone.utc)
    state = SampleInstitutionalSourceState(run_id="abc123456789", account_id="test-account", now=now)
    request = {
        "request_id": "wave16-request-12345678",
        "scope": {"request": {"account_ids": ["test-account"]}},
        "requirement": {"record_types": ["RISK_SNAPSHOT"], "source_metric_keys": ["var_99_1d"]},
        "cursor": None,
    }
    first = state.acquisition_page(request, 1, "page1-idempotency")
    second_request = {**request, "cursor": state.second_page_cursor}
    second = state.acquisition_page(second_request, 2, "page2-idempotency")
    assert first["coverage"]["complete"] is False
    assert first["next_cursor"] == state.second_page_cursor
    assert second["coverage"]["complete"] is True and second["next_cursor"] is None
    for page in (first, second):
        record, = page["records"]
        metric, = page["source_metrics"]
        reference, = metric["source_input_refs"]
        assert record["record_type"] == "RISK_SNAPSHOT"
        assert metric["metric_key"] == "var_99_1d"
        assert reference["source_record_id"] == record["source_record_id"]
        assert reference["source_system_id"] == SYSTEM_KEY
        assert reference["schema_version"] == SCHEMA_VERSION
        assert metric["scope"] == record["scope"]
    assert len(state.requests) == 2
    assert state.page_idempotency_keys == ["page1-idempotency", "page2-idempotency"]


def test_ui_lab_account_binding_accepts_exactly_one_authorized_account_and_freezes_it():
    state = SampleInstitutionalSourceState(
        run_id="ui-lab-abcdef012345", account_id="", now=datetime.now(timezone.utc),
        bind_single_account_from_authorized_scope=True,
    )
    assert state.accept_account_scope(["authorized-account-01"]) is True
    assert state.account_id == "authorized-account-01"
    assert state.accept_account_scope(["authorized-account-01"]) is True
    assert state.accept_account_scope(["different-account-02"]) is False
    assert state.accept_account_scope(["authorized-account-01", "other-account"]) is False
    assert state.accept_account_scope([]) is False


def test_default_sample_api_scope_binding_remains_strict_and_unchanged():
    state = SampleInstitutionalSourceState(
        run_id="abc123456789", account_id="seeded-test-account", now=datetime.now(timezone.utc),
    )
    assert state.accept_account_scope(["seeded-test-account"]) is True
    assert state.accept_account_scope(["different-account"]) is False
    assert state.account_id == "seeded-test-account"
