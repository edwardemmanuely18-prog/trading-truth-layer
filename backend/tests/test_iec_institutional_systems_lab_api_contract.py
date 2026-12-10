from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone

import pytest

from iec_institutional_systems_lab_api import (
    BASE_URL,
    FIXTURE_MARKER,
    EXPECTED_SUPPORT,
    LabRequestError,
    LabState,
    create_server,
)


def _request(profile, record_type, metric_key, state, *, cursor=None, request_id="lab-test-request-0001", idem="lab-test-idempotency-0001", fields=None):
    sample_record = state._make_record(profile, record_type, 0)
    if fields is None:
        fields = list(sample_record["fields"])
    return {
        "contract": "TTL_UNIVERSAL_EVIDENCE_CONTRACT",
        "contract_version": "UCS-V2-EVIDENCE-4",
        "request_id": request_id,
        "correlation_id": "lab-test-correlation-0001",
        "idempotency_key": idem,
        "purpose": "CLAIM_EVIDENCE_ACQUISITION",
        "workspace_ref": "test-workspace",
        "institutional_profile_ref": "test-profile",
        "claim_ref": "test-claim",
        "requirement_profile_ref": "test-requirement",
        "requirement_profile_version": "test-v1",
        "authorization_grant_ref": "test-grant",
        "route_ref": "test-route",
        "source_node_ref": "test-node",
        "psc_ref": "test-psc",
        "requirement": {
            "requirement_id": "test-req",
            "pillar_refs": [profile.claim_type or "RISK"],
            "claim_family": profile.claim_type or "PORTFOLIO_SOURCE",
            "evidence_family": next(iter(profile.family_groups)),
            "record_types": [record_type],
            "fields": fields,
            "source_metric_keys": [metric_key],
            "evidence_role": "SUPPORTING",
        },
        "scope": {
            "request": {"entity_ids": [state.entity_id], "account_ids": [state.account_id], "portfolio_ids": [state.portfolio_id], "vehicle_ids": [], "strategy_ids": [], "instrument_ids": [], "jurisdictions": [], "currencies": []},
            "requirement": {"entity_ids": [], "account_ids": [], "portfolio_ids": [], "vehicle_ids": [], "strategy_ids": [], "instrument_ids": [], "jurisdictions": [], "currencies": []},
        },
        "time_scope": {"start": "2026-01-01T00:00:00Z", "end": "2026-12-31T23:59:59Z", "as_of": "2026-10-17T00:00:00Z"},
        "allow_partial_results": True,
        "cursor": cursor,
    }


def _http_json(url: str, *, method="GET", payload=None, headers=None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=3.0) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


@pytest.fixture

def state():
    return LabState(run_id="contract-test-17b-001", now=datetime(2026, 10, 17, 12, 0, tzinfo=timezone.utc))


def test_lab_fixture_is_loopback_only_non_persistent_and_never_claims_mapping_approval(state):
    info = state.fixture_info()
    assert BASE_URL == "http://127.0.0.1:8877"
    assert info["fixture_marker"] == FIXTURE_MARKER
    assert info["network_scope"] == "LOOPBACK_ONLY"
    assert info["persistence"] == "NONE"
    assert info["mapping_status"] == "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE"
    assert info["source_metric_status"] == "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"
    assert len(info["systems"]) == 12
    for summary in info["systems"]:
        profile = next(item for item in state.profiles.values() if item.system_key == summary["system_key"])
        assert summary["evidence_families"] == list(profile.family_groups.keys())


def test_catalogue_matches_all_11_audited_claim_categories_and_excludes_trust_intelligence(state):
    for role, expected in EXPECTED_SUPPORT.items():
        profile = state.profiles[role]
        assert set(profile.record_types) == set(expected["records"])
        assert set(profile.metric_keys) == set(expected["metrics"])
        assert profile.claim_type == role
    assert "TRUST_INTELLIGENCE" not in state.profiles


def test_portfolio_is_a_source_class_not_a_canonical_claim_type_and_only_points_to_trading_risk(state):
    profile = state.profiles["PORTFOLIO_SOURCE"]
    assert profile.claim_type is None
    assert profile.source_role == "PORTFOLIO_SOURCE"
    assert set(profile.eligible_claim_types) == {"TRADING", "RISK"}
    assert "PORTFOLIO" not in EXPECTED_SUPPORT


def test_all_metrics_have_declared_raw_input_record_types(state):
    for profile in state.profiles.values():
        for metric_key, metric in profile.metrics.items():
            assert metric["input_record_type"] in profile.record_types, (profile.system_key, metric_key)


def test_all_profiles_expose_versioned_health_capability_and_schema_contracts(state):
    for profile in state.profiles.values():
        caps = state.capabilities(profile)
        schema = state.schema(profile)
        assert caps["contract"] == "TTL_INSTITUTIONAL_SOURCE_API"
        assert caps["version"] == "1.1"
        assert caps["system_id"] == profile.system_key
        assert caps["schema_version"] == profile.schema_version
        assert caps["family_capabilities"]
        assert schema["contract"] == "TTL_INSTITUTIONAL_SOURCE_SCHEMA"
        assert schema["schema_version"] == profile.schema_version
        assert schema["persistence"] == "NONE"
        assert schema["pagination"]["page_size"] == 1


def test_risk_profile_retains_wave16_identity_family_and_metric_names(state):
    profile = state.profiles["RISK"]
    assert profile.system_key == "ttl-iec-wave16-sample-risk-api"
    assert profile.schema_version == "sample-risk-v1"
    caps = state.capabilities(profile)
    families = {item["evidence_family"]: item for item in caps["family_capabilities"]}
    assert "RISK_POSITION" in families
    assert set(families["RISK_POSITION"]["record_types"]) == {"RISK_POSITION", "RISK_SNAPSHOT"}
    assert {"var_99_1d", "source_var", "gross_exposure", "net_exposure"}.issubset(
        {item["metric_key"] for item in families["RISK_POSITION"]["source_metrics"]}
    )


def test_two_page_raw_and_metric_response_has_typed_lineage_and_stable_cursor(state):
    profile = state.profiles["RISK"]
    req = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    fingerprint, records, _internals = state._acquisition_plan(profile, req)
    status1, first = state.acquire_page(profile, req, req["idempotency_key"] + "-page1")
    assert status1 == 200
    assert first["coverage"]["complete"] is False
    assert first["next_cursor"]
    raw1, = first["records"]
    metric1, = first["source_metrics"]
    ref1, = metric1["source_input_refs"]
    assert raw1["record_type"] == "RISK_SNAPSHOT"
    assert metric1["metric_key"] == "var_99_1d"
    assert ref1["source_record_id"] == raw1["source_record_id"]
    assert ref1["source_system_id"] == profile.system_key
    assert ref1["schema_version"] == profile.schema_version
    assert ref1["scope"] == raw1["scope"] == metric1["scope"]
    req2 = {**req, "cursor": first["next_cursor"]}
    status2, second = state.acquire_page(profile, req2, req["idempotency_key"] + "-page2")
    assert status2 == 200
    assert second["coverage"]["complete"] is True
    assert second["next_cursor"] is None
    assert second["records"][0]["source_record_id"] != raw1["source_record_id"]
    assert len(state.requests) == 2


def test_metric_only_without_authorized_raw_input_fails_closed(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    doc["requirement"]["record_types"] = []
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "RAW_RECORD_TYPES_REQUIRED_FOR_SAMPLE_METRICS"


def test_unrequested_raw_type_and_unrequested_metric_are_rejected(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    doc["requirement"]["record_types"] = ["BOARD_RECORD"]
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "SOURCE_RECORD_TYPE_NOT_DECLARED"
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    doc["requirement"]["source_metric_keys"] = ["nav"]
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "SOURCE_METRIC_KEY_NOT_DECLARED"


def test_metric_without_its_typed_input_record_is_rejected(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    doc["requirement"]["source_metric_keys"] = ["stress_loss"]
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "SOURCE_METRIC_INPUT_RECORD_NOT_REQUESTED"


def test_unauthorized_scope_is_rejected(state):
    profile = state.profiles["IDENTITY"]
    doc = _request(profile, "ACCOUNT_IDENTITY", "account_count", state)
    doc["scope"]["request"]["account_ids"] = ["REAL_ACCOUNT_SHOULD_NEVER_PASS"]
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "SAMPLE_SCOPE_REJECTED"


def test_unauthorized_field_projection_is_rejected(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    doc["requirement"]["fields"].append("administrator_token")
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "SOURCE_FIELD_NOT_DECLARED"


def test_missing_required_field_projection_is_rejected(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state, fields=["portfolio_id", "observed_at"])
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, doc)
    assert exc.value.code == "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE"


def test_unknown_claim_type_does_not_appear_as_direct_lab_source(state):
    assert "TRUST_INTELLIGENCE" not in state.profiles
    assert all(p.claim_type != "TRUST_INTELLIGENCE" for p in state.profiles.values())


def test_same_idempotency_key_replays_same_page_without_new_source_request(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    status1, first = state.acquire_page(profile, doc, "same-idempotency-key-page1")
    status2, replay = state.acquire_page(profile, doc, "same-idempotency-key-page1")
    assert status1 == status2 == 200
    assert first == replay
    assert len(state.requests) == 1


def test_same_acquisition_idempotency_key_is_safe_across_distinct_pages_and_replays(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state, idem="lab-stable-acquisition-idem")
    status1, page1 = state.acquire_page(profile, doc, "lab-stable-acquisition-idem")
    status2, page2 = state.acquire_page(profile, {**doc, "cursor": page1["next_cursor"]}, "lab-stable-acquisition-idem")
    status2_replay, page2_replay = state.acquire_page(profile, {**doc, "cursor": page1["next_cursor"]}, "lab-stable-acquisition-idem")
    assert status1 == status2 == status2_replay == 200
    assert page1["coverage"]["complete"] is False
    assert page2["coverage"]["complete"] is True
    assert page2_replay == page2
    assert len(state.requests) == 2


def test_idempotency_key_reuse_for_different_payload_is_rejected(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    state.acquire_page(profile, doc, "same-page-key")
    different = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state, request_id="iec-lab-other-request-01")
    status, body = state.acquire_page(profile, different, "same-page-key")
    assert status == 409
    assert body["code"] == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"


def test_cursor_cannot_be_replayed_against_another_profile_or_scope(state):
    profile = state.profiles["RISK"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    _, first = state.acquire_page(profile, doc, "cursor-test-page1")
    other = state.profiles["FINANCIAL"]
    other_doc = _request(other, "FINANCIAL_STATEMENT", "nav", state, cursor=first["next_cursor"])
    with pytest.raises(LabRequestError):
        state._acquisition_plan(other, other_doc)


def test_record_raw_payload_is_restricted_to_requested_field_projection(state):
    profile = state.profiles["RISK"]
    requested_fields = ["portfolio_id", "observed_at", "gross_exposure"]
    doc = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state, fields=requested_fields)
    _, response = state.acquire_page(profile, doc, "field-projection-page1")
    record, = response["records"]
    assert set(record["fields"]) == set(requested_fields)
    assert set(record["raw_payload"]) == set(requested_fields)


def test_read_only_server_routes_and_live_endpoints(state):
    server = create_server(state, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, health = _http_json(base + "/health")
        assert status == 200 and health["status"] == "ok"
        status, info = _http_json(base + "/fixture-info")
        assert status == 200 and info["persistence"] == "NONE"
        status, catalog = _http_json(base + "/api/v1/systems")
        assert status == 200 and len(catalog["systems"]) == 12
        risk = state.profiles["RISK"]
        status, capabilities = _http_json(base + f"/api/v1/systems/{risk.system_key}/capabilities")
        assert status == 200 and capabilities["system_id"] == risk.system_key
        status, schema = _http_json(base + f"/api/v1/systems/{risk.system_key}/schema")
        assert status == 200 and schema["schema_version"] == risk.schema_version
        # Every audited source class has a live versioned contract endpoint.
        # This proves simulator contract availability only, not IEC mapping approval.
        for profile in state.profiles.values():
            status, capability_doc = _http_json(base + f"/api/v1/systems/{profile.system_key}/capabilities")
            assert status == 200 and capability_doc["system_id"] == profile.system_key
            status, schema_doc = _http_json(base + f"/api/v1/systems/{profile.system_key}/schema")
            assert status == 200 and schema_doc["schema_version"] == profile.schema_version
            status, well_known = _http_json(base + f"/systems/{profile.system_key}/.well-known/ttl-capabilities")
            assert status == 200 and well_known["system_id"] == profile.system_key
            status, source_health = _http_json(base + f"/health?system_key={profile.system_key}")
            assert status == 200 and source_health["system_id"] == profile.system_key
            metric_key, metric_definition = next(iter(profile.metrics.items()))
            record_type = metric_definition["input_record_type"]
            live_body = _request(
                profile,
                record_type,
                metric_key,
                state,
                request_id=f"live-{profile.source_role.lower()}-req-001",
                idem=f"live-{profile.source_role.lower()}-idem-001",
            )
            status, live_result = _http_json(
                base + f"/api/v1/systems/{profile.system_key}/acquisitions",
                method="POST",
                payload=live_body,
                headers={"Content-Type": "application/json", "Idempotency-Key": f"live-{profile.source_role.lower()}-idem-001"},
            )
            assert status == 200 and live_result["contract"] == "TTL_INSTITUTIONAL_ACQUISITION_RESULT"
            assert live_result["records"][0]["record_type"] == record_type
            assert live_result["source_metrics"][0]["metric_key"] == metric_key
        status, well_known_risk = _http_json(base + "/.well-known/ttl-capabilities")
        assert status == 200 and well_known_risk["system_id"] == "ttl-iec-wave16-sample-risk-api"
        request_body = _request(risk, "RISK_SNAPSHOT", "var_99_1d", state)
        status, result = _http_json(
            base + f"/api/v1/systems/{risk.system_key}/acquisitions",
            method="POST",
            payload=request_body,
            headers={"Content-Type": "application/json", "Idempotency-Key": "live-contract-page1"},
        )
        assert status == 200
        assert result["contract"] == "TTL_INSTITUTIONAL_ACQUISITION_RESULT"
        assert result["records"][0]["record_type"] == "RISK_SNAPSHOT"
        # Mutating methods carry a body in this test intentionally. The
        # HTTP/1.1 server must consume that bounded body before sending 405,
        # otherwise Windows can abort the connection while the client reads
        # the response instead of returning a deterministic method error.
        for method in ("PUT", "PATCH", "DELETE"):
            with pytest.raises(urllib.error.HTTPError) as exc:
                req = urllib.request.Request(
                    base + "/api/v1/systems/" + risk.system_key + "/acquisitions",
                    data=b"{}",
                    method=method,
                    headers={"Content-Type": "application/json"},
                )
                urllib.request.urlopen(req, timeout=3.0)
            assert exc.value.code == 405
            error_body = json.loads(exc.value.read().decode("utf-8"))
            assert error_body["code"] == "METHOD_NOT_ALLOWED"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def test_each_source_profile_can_return_one_raw_record_and_its_declared_metric(state):
    # Exercise the sample source acquisition contract across all source roles,
    # without asserting that any production UCS mapping exists.
    for role, profile in state.profiles.items():
        metric_key, definition = next(iter(profile.metrics.items()))
        record_type = definition["input_record_type"]
        request_id = f"lab-multi-role-{role.lower()}-0001"
        idem = f"lab-multi-role-{role.lower()}-idem-0001"
        document = _request(profile, record_type, metric_key, state, request_id=request_id, idem=idem)
        status, page = state.acquire_page(profile, document, idem)
        assert status == 200, role
        assert page["records"][0]["record_type"] == record_type
        assert len(page["source_metrics"]) == 1
        metric = page["source_metrics"][0]
        assert metric["metric_key"] == metric_key
        assert metric["limitations"][-1] == "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"
        ref, = metric["source_input_refs"]
        assert ref["source_record_id"] == page["records"][0]["source_record_id"]
        assert ref["scope"] == page["records"][0]["scope"]


def test_time_scope_is_applied_and_empty_window_returns_complete_empty_page(state):
    profile = state.profiles["RISK"]
    document = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    document["time_scope"] = {
        "start": "2026-10-17T11:30:00Z",
        "end": "2026-10-17T11:40:00Z",
        "as_of": "2026-10-17T11:40:00Z",
    }
    status, response = state.acquire_page(profile, document, "empty-time-window-page")
    assert status == 200
    assert response["records"] == []
    assert response["source_metrics"] == []
    assert response["coverage"]["complete"] is True
    assert response["coverage"]["expected_record_count"] == 0
    assert response["coverage"]["reason_codes"] == ["NO_RECORDS_IN_TIME_WINDOW"]


def test_as_of_caps_synthetic_records_when_end_is_later(state):
    profile = state.profiles["RISK"]
    document = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    document["time_scope"] = {
        "start": "2026-10-17T00:00:00Z",
        "end": "2026-10-17T23:59:59Z",
        "as_of": "2026-10-17T10:30:00Z",
    }
    status, response = state.acquire_page(profile, document, "as-of-cap-page")
    assert status == 200
    assert response["records"]
    as_of = datetime.fromisoformat("2026-10-17T10:30:00+00:00")
    for record in response["records"]:
        observed_at = datetime.fromisoformat(record["observed_at"].replace("Z", "+00:00"))
        assert observed_at <= as_of


def test_request_contract_version_and_purpose_fail_closed(state):
    profile = state.profiles["RISK"]
    document = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    document["contract_version"] = "UNREVIEWED-VERSION"
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, document)
    assert exc.value.code == "REQUEST_CONTRACT_VERSION_UNSUPPORTED"
    document = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    document["purpose"] = "WRITE_BACK_TO_SOURCE"
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, document)
    assert exc.value.code == "REQUEST_PURPOSE_UNSUPPORTED"


def test_malformed_scope_and_time_scope_fail_with_contract_errors(state):
    profile = state.profiles["RISK"]
    document = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    document["scope"] = ["not-an-object"]
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, document)
    assert exc.value.code == "SCOPE_OBJECT_REQUIRED"
    document = _request(profile, "RISK_SNAPSHOT", "var_99_1d", state)
    document["time_scope"]["as_of"] = "2027-01-01T00:00:00Z"
    with pytest.raises(LabRequestError) as exc:
        state._acquisition_plan(profile, document)
    assert exc.value.code == "TIME_SCOPE_INVALID"


def test_fixture_info_cors_is_limited_to_local_frontend_and_metadata_path(state):
    server = create_server(state, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        allowed = urllib.request.Request(base + "/fixture-info", headers={"Origin": "http://localhost:3001"})
        with urllib.request.urlopen(allowed, timeout=3.0) as response:
            assert response.status == 200
            assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:3001"
            assert "fixture_marker" in json.loads(response.read().decode("utf-8"))

        denied = urllib.request.Request(base + "/fixture-info", headers={"Origin": "https://evil.example"})
        with urllib.request.urlopen(denied, timeout=3.0) as response:
            assert response.status == 200
            assert response.headers.get("Access-Control-Allow-Origin") is None

        capability = urllib.request.Request(
            base + f"/api/v1/systems/{state.profiles['RISK'].system_key}/capabilities",
            headers={"Origin": "http://localhost:3001"},
        )
        with urllib.request.urlopen(capability, timeout=3.0) as response:
            assert response.status == 200
            assert response.headers.get("Access-Control-Allow-Origin") is None

        preflight = urllib.request.Request(
            base + "/fixture-info",
            method="OPTIONS",
            headers={"Origin": "http://localhost:3001", "Access-Control-Request-Method": "GET"},
        )
        with urllib.request.urlopen(preflight, timeout=3.0) as response:
            assert response.status == 204
            assert response.headers.get("Access-Control-Allow-Origin") == "http://localhost:3001"
            assert response.headers.get("Access-Control-Allow-Methods") == "GET, OPTIONS"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)


def test_fixture_info_cors_rejects_unapproved_origin_preflight(state):
    server = create_server(state, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        request = urllib.request.Request(
            base + "/fixture-info",
            method="OPTIONS",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(request, timeout=3.0)
        assert exc.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)


def test_server_only_binds_exact_loopback_host():
    state = LabState()
    with pytest.raises(ValueError):
        create_server(state, host="0.0.0.0", port=0)


def test_startup_confirmation_is_explicit_and_not_part_of_api_data(monkeypatch):
    from iec_institutional_systems_lab_api import REQUIRED_CONFIRMATION, REQUIRED_CONFIRMATION_ENV
    assert REQUIRED_CONFIRMATION == "RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API"
    assert REQUIRED_CONFIRMATION_ENV == "TTL_IEC_LAB_LOCAL_CONFIRMATION"


def test_local_launcher_has_explicit_confirmation_and_exact_loopback_binding():
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[1]
    launcher = backend_root / "scripts" / "run_iec_institutional_systems_lab_api.ps1"
    assert launcher.is_file()
    text = launcher.read_text(encoding="utf-8")
    assert '$HostAddress = "127.0.0.1"' in text
    assert '$Port = 8877' in text
    assert 'RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API' in text
    assert 'TTL_IEC_LAB_LOCAL_CONFIRMATION' in text
    assert 'TcpListener' in text
    assert 'Production mapping bindings: unchanged' in text


def test_source_metric_metadata_never_claims_independent_verification(state):
    for profile in state.profiles.values():
        for key, metric in profile.metrics.items():
            schema_metric = next(x for x in state.schema(profile)["source_metrics"] if x["metric_key"] == key)
            assert schema_metric["producer_status"] == "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"


def test_source_error_messages_are_machine_code_bearing_and_fixture_marked(state):
    payload = state._error("SAMPLE_SCOPE_REJECTED", "Synthetic scope rejected.", "safe-request-id")
    assert payload["code"] == "SAMPLE_SCOPE_REJECTED"
    assert payload["fixture_marker"] == FIXTURE_MARKER
    assert payload["request_id"] == "safe-request-id"
