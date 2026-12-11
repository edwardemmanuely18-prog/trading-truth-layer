from types import SimpleNamespace

import pytest

from app.api.routes.institutional_evidence_connectivity import (
    _is_exact_local_iec_lab_connection,
    _is_exact_local_iec_lab_payload,
    _is_local_iec_lab_ui_request,
)


class FakeRequest:
    def __init__(self, *, client_host="127.0.0.1", api_host="127.0.0.1", origin="http://localhost:3001"):
        self.client = SimpleNamespace(host=client_host)
        self.url = SimpleNamespace(hostname=api_host)
        self.headers = {"origin": origin}


def payload(**overrides):
    values = {
        "system_key": "ttl-iec-lab-portfolio-api",
        "system_name": "Synthetic Institutional Portfolio and Holdings API",
        "vendor_name": "TTL IEC Systems Lab",
        "source_role": "PORTFOLIO",
        "environment": "TEST",
        "base_url": "http://127.0.0.1:8877",
        "health_path": "/health",
        "capabilities_path": "/api/v1/systems/ttl-iec-lab-portfolio-api/capabilities",
        "acquisition_path": "/api/v1/systems/ttl-iec-lab-portfolio-api/acquisitions",
        "auth_mode": "NONE",
        "credential_reference": None,
        "expected_schema_version": "portfolio-source-v1",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def row(**overrides):
    return payload(**overrides)


def test_portfolio_catalog_payload_is_allowed_only_as_exact_test_fixture():
    assert _is_exact_local_iec_lab_payload(payload())
    assert _is_local_iec_lab_ui_request(FakeRequest())


@pytest.mark.parametrize("overrides", [
    {"system_key": "user-controlled-host"},
    {"expected_schema_version": "other-schema"},
    {"source_role": "RISK"},
    {"environment": "PRODUCTION"},
    {"base_url": "http://127.0.0.1:8888"},
    {"base_url": "https://example.com"},
    {"auth_mode": "BEARER_ENV_REF", "credential_reference": "env://SAMPLE_TOKEN"},
    {"health_path": "/admin"},
    {"capabilities_path": "http://127.0.0.1:8877/api/v1/systems/ttl-iec-lab-portfolio-api/capabilities"},
    {"acquisition_path": "/api/v1/systems/other/acquisitions"},
])
def test_payload_identity_scope_transport_or_path_mismatch_fails_closed(overrides):
    assert not _is_exact_local_iec_lab_payload(payload(**overrides))


@pytest.mark.parametrize("fake_request", [
    FakeRequest(client_host="203.0.113.10"),
    FakeRequest(api_host="api.example.com"),
    FakeRequest(origin="https://attacker.example"),
    FakeRequest(origin="http://localhost:3000"),
])
def test_non_loopback_or_unapproved_ui_request_is_rejected(fake_request):
    assert not _is_local_iec_lab_ui_request(fake_request)


def test_persisted_portfolio_connection_requires_exact_test_identity_and_local_ui():
    assert _is_exact_local_iec_lab_connection(row(), FakeRequest())
    assert not _is_exact_local_iec_lab_connection(row(environment="PRODUCTION"), FakeRequest())
    assert not _is_exact_local_iec_lab_connection(row(base_url="http://127.0.0.1:9999"), FakeRequest())
    assert not _is_exact_local_iec_lab_connection(row(expected_schema_version="wrong"), FakeRequest())
    assert not _is_exact_local_iec_lab_connection(row(), FakeRequest(origin="https://attacker.example"))


@pytest.mark.parametrize("system_key,schema,role", [
    ("ttl-iec-lab-identity-api", "identity-source-v1", "DILIGENCE"),
    ("ttl-iec-lab-infrastructure-api", "infrastructure-source-v1", "TECHNOLOGY"),
    ("ttl-iec-lab-financial-api", "financial-operations-v1", "FINANCIAL"),
    ("ttl-iec-lab-trading-api", "trading-operations-v1", "TRADING"),
    ("ttl-iec-wave16-sample-risk-api", "sample-risk-v1", "RISK"),
    ("ttl-iec-lab-governance-api", "governance-controls-v1", "CONTROL"),
    ("ttl-iec-lab-due-diligence-api", "due-diligence-v1", "DILIGENCE"),
    ("ttl-iec-lab-transparency-api", "transparency-disclosure-v1", "REPORTING"),
    ("ttl-iec-lab-integrity-api", "integrity-controls-v1", "CONTROL"),
    ("ttl-iec-lab-compliance-api", "compliance-operations-v1", "CONTROL"),
    ("ttl-iec-lab-reputation-api", "reputation-cases-v1", "REPORTING"),
    ("ttl-iec-lab-portfolio-api", "portfolio-source-v1", "PORTFOLIO"),
])
def test_each_fixture_contract_has_exact_identity_role_and_schema(system_key, schema, role):
    candidate = payload(
        system_key=system_key,
        expected_schema_version=schema,
        source_role=role,
        capabilities_path=f"/api/v1/systems/{system_key}/capabilities",
        acquisition_path=f"/api/v1/systems/{system_key}/acquisitions",
    )
    assert _is_exact_local_iec_lab_payload(candidate)
