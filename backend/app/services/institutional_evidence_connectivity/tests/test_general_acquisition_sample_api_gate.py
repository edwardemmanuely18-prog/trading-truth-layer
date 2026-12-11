from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.routes.iec_general_acquisition import (
    GeneralSourceAcquisitionBody,
    _is_exact_local_sample_source,
    _is_local_test_http_source,
)
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GENERAL_SOURCE_ACQUISITION_BINDINGS,
    GENERAL_SOURCE_MAPPING_BINDINGS,
    general_source_acquisition_binding_for,
)


WAVE16_SOURCE = {
    "system_key": "ttl-iec-wave16-sample-risk-api",
    "expected_schema_version": "sample-risk-v1",
    "source_role": "RISK",
    "base_url": "http://127.0.0.1:8877",
    "auth_mode": "NONE",
    "credential_reference": None,
}


def _row(**overrides):
    values = dict(WAVE16_SOURCE)
    values.update(overrides)
    return SimpleNamespace(**values)


def test_local_sample_source_requires_exact_declared_identity_and_local_test_ui():
    row = _row()
    assert _is_exact_local_sample_source(
        row, source_environment="TEST", local_ui_request=True,
    )

    rejected = (
        (_row(system_key="arbitrary-source"), "TEST", True),
        (_row(expected_schema_version="sample-risk-v2"), "TEST", True),
        (_row(source_role="COMPLIANCE"), "TEST", True),
        (_row(base_url="http://127.0.0.1:8878"), "TEST", True),
        (row, "PRODUCTION", True),
        (row, "TEST", False),
    )
    for candidate, source_environment, local_ui_request in rejected:
        assert not _is_exact_local_sample_source(
            candidate,
            source_environment=source_environment,
            local_ui_request=local_ui_request,
        )


def test_generic_loopback_http_recognition_is_request_scoped_test_only_and_unauthenticated():
    candidate = _row(
        system_key="legacy-display-name-derived-key",
        expected_schema_version="mcc-trading-v1",
        source_role="TRADING",
        base_url="http://127.0.0.1:8878",
        discovered_capabilities_json={"system_id": "meridian-crown-trading-api"},
    )
    assert _is_local_test_http_source(
        candidate, source_environment="TEST", local_ui_request=True,
    )

    rejected = (
        (candidate, "PRODUCTION", True),
        (candidate, "TEST", False),
        (_row(base_url="https://api.example.test"), "TEST", True),
        (_row(base_url="http://api.example.test"), "TEST", True),
        (_row(auth_mode="BEARER_ENV_REF"), "TEST", True),
        (_row(credential_reference="ENV:TEST_TOKEN"), "TEST", True),
        (_row(base_url="http://[::1"), "TEST", True),
        (_row(
            system_key="meridian-crown-trading-api",
            expected_schema_version="mcc-trading-v1",
            source_role="TRADING",
            base_url="http://127.0.0.1:8878",
            discovered_capabilities_json={"system_id": "unrecognized-source-id"},
        ), "TEST", True),
    )
    for row, source_environment, local_ui_request in rejected:
        assert not _is_local_test_http_source(
            row,
            source_environment=source_environment,
            local_ui_request=local_ui_request,
        )


def test_wave16_risk_contract_resolves_only_through_explicit_local_test_gate():
    row = _row()
    binding = general_source_acquisition_binding_for(
        row,
        runtime_environment="development",
        source_environment="TEST",
        normalized_base_url=row.base_url,
        allow_local_fixture=True,
    )
    assert binding is not None
    assert binding.test_only is True
    assert binding.system_key == WAVE16_SOURCE["system_key"]
    assert binding.schema_version == WAVE16_SOURCE["expected_schema_version"]
    assert binding.source_role == WAVE16_SOURCE["source_role"]
    assert "NOT_PRODUCTION_APPROVAL" in binding.approval_reference

    denied_cases = (
        {
            "runtime_environment": "production",
            "source_environment": "TEST",
            "normalized_base_url": row.base_url,
            "allow_local_fixture": True,
        },
        {
            "runtime_environment": "development",
            "source_environment": "PRODUCTION",
            "normalized_base_url": row.base_url,
            "allow_local_fixture": True,
        },
        {
            "runtime_environment": "development",
            "source_environment": "TEST",
            "normalized_base_url": row.base_url,
            "allow_local_fixture": False,
        },
    )
    for kwargs in denied_cases:
        assert general_source_acquisition_binding_for(row, **kwargs) is None

    for candidate in (
        _row(system_key="arbitrary-source"),
        _row(expected_schema_version="sample-risk-v2"),
        _row(source_role="COMPLIANCE"),
        _row(base_url="http://127.0.0.1:8878"),
    ):
        assert general_source_acquisition_binding_for(
            candidate,
            runtime_environment="development",
            source_environment="TEST",
            normalized_base_url=candidate.base_url,
            allow_local_fixture=True,
        ) is None


def test_general_acquisition_source_contract_catalogs_remain_empty_by_default():
    assert GENERAL_SOURCE_ACQUISITION_BINDINGS == ()
    assert GENERAL_SOURCE_MAPPING_BINDINGS == ()


def test_client_cannot_select_mapping_scope_or_source_payload():
    body = GeneralSourceAcquisitionBody.model_validate(
        {"idempotency_key": "wave16-idempotency-1234"}
    )
    assert body.idempotency_key == "wave16-idempotency-1234"

    rejected_fields = (
        {"mapping_ids": ["production-map-1"]},
        {"requirements": [{"evidence_family": "RISK_POSITION"}]},
        {"scope": {"account_ids": ["account-1"]}},
        {"source_url": "http://127.0.0.1:8878"},
        {"source_payload": {"value": 1}},
    )
    for extra in rejected_fields:
        with pytest.raises(ValidationError):
            GeneralSourceAcquisitionBody.model_validate(
                {"idempotency_key": "wave16-idempotency-1234", **extra}
            )
