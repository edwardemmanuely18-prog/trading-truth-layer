from __future__ import annotations

from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.engine import URL

from app.api.routes.iec_general_acquisition import (
    GeneralSourceAcquisitionBody,
    validate_general_acquisition_activation,
)
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GENERAL_SOURCE_MAPPING_BINDINGS,
    approved_general_mapping_binding_for,
)
from app.services.institutional_evidence_connectivity.contracts.common import MetricPolicy, Pillar
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    ApprovedGeneralMappingBinding,
    GeneralAcquisitionPolicyError,
    source_profile_qualified_claim_mapping_registry,
)
from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import (
    DEFAULT_MAPPING_REGISTRY_VERSION,
    UCSRequirementMapping,
    UCSRequirementMappingRegistry,
)

EXPECTED_STAGING_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_STAGING_DATABASE = "neondb"


def _url(*, host="iec-production-db.example.invalid", database="ttl_production", driver="postgresql+psycopg"):
    return URL.create(drivername=driver, username="test-user", password="test-password", host=host, database=database)


def _env(**overrides):
    values = {
        "TTL_IEC_GENERAL_ACQUISITION_ENABLED": "true",
        "ENVIRONMENT": "staging",
        "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS": "300",
    }
    values.update(overrides)
    return values


def test_general_acquisition_is_disabled_by_default():
    try:
        validate_general_acquisition_activation(environ={}, database_url=_url())
    except HTTPException as exc:
        assert exc.status_code == 503
        assert exc.detail["code"] == "IEC_GENERAL_ACQUISITION_DISABLED"
    else:
        raise AssertionError("general acquisition must remain disabled unless explicitly configured")


def test_staging_activation_requires_explicit_flag_and_valid_postgres_configuration():
    assert validate_general_acquisition_activation(
        environ=_env(), database_url=_url(host=EXPECTED_STAGING_HOST, database=EXPECTED_STAGING_DATABASE)
    ) == ("staging", 300)

    try:
        validate_general_acquisition_activation(
            environ=_env(TTL_IEC_GENERAL_ACQUISITION_ENABLED="false"), database_url=_url()
        )
    except HTTPException as exc:
        assert exc.status_code == 503
    else:
        raise AssertionError("disabled general acquisition must reject activation")

    try:
        validate_general_acquisition_activation(
            environ=_env(), database_url=_url(driver="sqlite", host=None, database=":memory:")
        )
    except HTTPException as exc:
        assert exc.status_code == 503
    else:
        raise AssertionError("staging general acquisition must require PostgreSQL")


def test_production_activation_rejects_the_known_staging_database():
    try:
        validate_general_acquisition_activation(
            environ=_env(ENVIRONMENT="production"),
            database_url=_url(host=EXPECTED_STAGING_HOST, database=EXPECTED_STAGING_DATABASE),
        )
    except HTTPException as exc:
        assert exc.status_code == 503
        assert exc.detail["code"] == "IEC_GENERAL_ACQUISITION_DISABLED"
    else:
        raise AssertionError("production activation must not point at the known staging database")


def test_test_environment_requires_an_explicit_secondary_gate():
    try:
        validate_general_acquisition_activation(
            environ=_env(ENVIRONMENT="test"), database_url=URL.create("sqlite", database=":memory:")
        )
    except HTTPException as exc:
        assert exc.status_code == 503
    else:
        raise AssertionError("test environment must remain disabled without a second explicit gate")

    assert validate_general_acquisition_activation(
        environ=_env(ENVIRONMENT="test", TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV="true"),
        database_url=URL.create("sqlite", database=":memory:"),
    ) == ("test", 300)


def test_general_acquisition_body_rejects_client_mapping_scope_and_source_fields():
    valid = {"idempotency_key": "ttl-iec-general-12345678"}
    body = GeneralSourceAcquisitionBody.model_validate(valid)
    assert body.idempotency_key == valid["idempotency_key"]
    for extra in (
        {"mapping_ids": ["production-map-1"]},
        {"requirements": [{"evidence_family": "RISK_POSITION"}]},
        {"scope": {"account_ids": ["account-1"]}},
        {"source_url": "https://source.example.invalid"},
        {"source_payload": {"metric": 123}},
    ):
        try:
            GeneralSourceAcquisitionBody.model_validate({**valid, **extra})
        except ValidationError:
            continue
        raise AssertionError(f"client-controlled acquisition field accepted: {next(iter(extra))}")


def test_general_mapping_registry_has_no_unreviewed_default_bindings():
    assert GENERAL_SOURCE_MAPPING_BINDINGS == ()
    assert approved_general_mapping_binding_for(SimpleNamespace(
        system_key="arbitrary-system",
        expected_schema_version="v1",
        source_role="RISK",
    )) is None


def test_general_acquisition_route_is_mounted_once_and_separate_from_staging_route():
    from app.api.routes.institutional_evidence_connectivity import router as parent_router

    expected = (
        "/workspaces/{workspace_id}/institutional-evidence-connectivity"
        "/profiles/{profile_id}/institutional-sources/{system_connection_id}/general-acquisitions"
    )
    matches = [
        route for route in parent_router.routes
        if getattr(route, "path", None) == expected
        and "POST" in (getattr(route, "methods", set()) or set())
    ]
    assert len(matches) == 1
    dependency_names = {
        getattr(getattr(dependency, "call", None), "__name__", "")
        for dependency in matches[0].dependant.dependencies
    }
    assert "require_route_policy_iec_general_acquisition" in dependency_names
    assert (
        "require_v2_capability_evidence_acquisition_manage_and_optional_entitlement_"
        "feature_evidence_acquisition_engine_iec" in dependency_names
    )
    assert "_require_workspace_operator" not in dependency_names
    assert "/general-acquisitions" in expected
    assert "/general-acquisitions" not in "/claims/{claim_id}/versions/{claim_version_number}/acquisitions"



def test_iec_runtime_settings_use_canonical_app_env_and_fail_closed_defaults():
    from app.core.config import Settings

    development = Settings(DATABASE_URL="sqlite:///:memory:", _env_file=None, APP_ENV="development")
    assert development.environment_name == "development"
    runtime = development.iec_runtime_environment()
    assert runtime["ENVIRONMENT"] == "development"
    assert runtime["TTL_IEC_GENERAL_ACQUISITION_ENABLED"] == "false"
    assert runtime["TTL_IEC_INSTITUTIONAL_API_ALLOW_HTTP"] == "false"

    compatibility_override = Settings(
        DATABASE_URL="sqlite:///:memory:", _env_file=None,
        APP_ENV="development", ENVIRONMENT="production",
    )
    assert compatibility_override.environment_name == "production"

    unknown = Settings(DATABASE_URL="sqlite:///:memory:", _env_file=None, APP_ENV="unexpected")
    assert unknown.environment_name == "production"


def test_local_http_transport_exception_requires_exact_synthetic_source_identity():
    from app.api.routes.iec_general_acquisition import _is_local_test_http_source

    connection = SimpleNamespace(
        workspace_id=1,
        institutional_profile_id="institution:synthetic-mcc",
        system_connection_id="iec-inst-api:synthetic-mcc-governance",
        system_key="meridian-crown-governance-api",
        expected_schema_version="mcc-governance-v1",
        source_role="CONTROL",
        base_url="http://127.0.0.1:8878",
        auth_mode="NONE",
        credential_reference=None,
        discovered_capabilities_json={"system_id": "meridian-crown-governance-api"},
    )
    assert _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    # MCC synthetic connections pin the server-approved fixture identity to the
    # API-declared system_id in the successfully discovered capability snapshot.
    # Older persisted registrations may have a display-name-derived local
    # system_key, so that field is deliberately not the authority for MCC identity.
    connection.system_key = "legacy-display-name-generated-key"
    assert _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    # A different API-declared system_id must not receive the synthetic exception.
    connection.discovered_capabilities_json = {
        "system_id": "customer-controlled-arbitrary-api",
    }
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    connection.discovered_capabilities_json = {
        "system_id": "meridian-crown-governance-api",
    }
    connection.expected_schema_version = "customer-controlled-schema-v1"
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    connection.expected_schema_version = "mcc-governance-v1"
    connection.source_role = "TRADING"
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    connection.source_role = "CONTROL"
    connection.base_url = "http://127.0.0.1:8879"
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    connection.base_url = "http://127.0.0.1:8878"
    connection.auth_mode = "BEARER_ENV_REF"
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    connection.auth_mode = "NONE"
    connection.credential_reference = "env://IEC_TEST_SECRET"
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=True,
    )

    connection.credential_reference = None
    assert not _is_local_test_http_source(
        connection, source_environment="PRODUCTION", local_ui_request=True,
    )
    assert not _is_local_test_http_source(
        connection, source_environment="TEST", local_ui_request=False,
    )


def test_transport_policy_diagnostic_does_not_log_url_credentials_or_path(caplog):
    from app.api.routes.iec_general_acquisition import _log_transport_policy_rejection
    import logging

    caplog.set_level(logging.WARNING, logger="app.api.routes.iec_general_acquisition")
    _log_transport_policy_rejection(
        ValueError("HTTP API transport is disabled for https://user:supersecret@api.example.test/private/path?token=do-not-log"),
        workspace_id=1,
        profile_id="institution:synthetic",
        connection_id="iec-inst-api:test",
        base_url="https://user:supersecret@api.example.test/private/path?token=do-not-log",
        runtime_environment="development",
    )
    output = "\n".join(record.getMessage() for record in caplog.records)
    assert "HTTP_TRANSPORT_DISABLED" in output
    assert "api.example.test" in output
    assert "supersecret" not in output
    assert "do-not-log" not in output
    assert "/private/path" not in output


def test_local_operator_request_requires_development_environment_and_loopback_peer():
    from starlette.requests import Request
    from app.api.routes.iec_general_acquisition import _is_local_loopback_operator_request

    def build_request(*, client_host="127.0.0.1", request_host="localhost"):
        return Request({
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [(b"host", request_host.encode("ascii"))],
            "client": (client_host, 54321),
            "server": ("127.0.0.1", 8001),
        })

    request = build_request()
    assert _is_local_loopback_operator_request(request, environ={"ENVIRONMENT": "development"})
    assert not _is_local_loopback_operator_request(request, environ={"ENVIRONMENT": "production"})
    assert not _is_local_loopback_operator_request(
        build_request(client_host="10.0.0.5"), environ={"ENVIRONMENT": "development"},
    )
    assert not _is_local_loopback_operator_request(
        build_request(request_host="api.example.com"), environ={"ENVIRONMENT": "development"},
    )


def _approved_identity_mapping():
    from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import (
        INSTITUTIONAL_SOURCE_ADAPTER,
    )

    return UCSRequirementMapping(
        mapping_id="identity-authentication-provider-v1",
        registry_version=DEFAULT_MAPPING_REGISTRY_VERSION,
        ucs_methodology_version="UCS-V2-IDENTITY-1",
        approval_status="APPROVED",
        approval_reference="ADR-IEC-IDENTITY-AUTH-001",
        claim_type="IDENTITY",
        semantic_evidence_type="authentication",
        requirement_level="REQUIRED",
        requirement_role="PRIMARY",
        source_engines=(),
        source_adapter_families=(INSTITUTIONAL_SOURCE_ADAPTER,),
        source_profile_id="evidence-profile-identity-v1",
        source_evidence_profile_version=3,
        source_schema_version="identity-v1",
        source_adapter_ref="institutional-https-json-v1",
        source_metric_keys=(),
        conditional_required=False,
        pillar_refs=(Pillar.IDENTITY,),
        claim_family="IDENTITY",
        evidence_family="IDENTITY_AUTHENTICATION",
        record_types=("AUTHENTICATION_SESSION",),
        required_fields=("session_id", "authenticated_at"),
        optional_fields=("authentication_method",),
        granularity="SESSION",
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
        accepted_source_metric_keys=(),
        metadata={
            "claim_family": "IDENTITY",
            "pillar_refs": ("IDENTITY",),
            "requirement_level": "REQUIRED",
            "requirement_role": "PRIMARY",
        },
    )


def test_approved_claim_mapping_is_bound_to_exact_active_source_evidence_profile(monkeypatch):
    import app.services.institutional_evidence_connectivity.general_acquisition_policy as policy

    mapping = _approved_identity_mapping()
    registry = UCSRequirementMappingRegistry(mappings=(mapping,))
    binding = ApprovedGeneralMappingBinding(
        system_key="institution-identity-api",
        schema_version="identity-v1",
        source_role="IDENTITY",
        mapping_registry=registry,
        selected_mapping_ids=(mapping.mapping_id,),
        approval_reference="ADR-IEC-IDENTITY-MAPPING-BINDING-001",
    )
    monkeypatch.setattr(policy, "GENERAL_SOURCE_MAPPING_BINDINGS", (binding,))
    connection = SimpleNamespace(
        workspace_id=12,
        psc_id="psc-identity-12",
        system_key="institution-identity-api",
        expected_schema_version="identity-v1",
        source_role="IDENTITY",
    )
    source_profile = SimpleNamespace(
        profile_id="evidence-profile-identity-v1",
        workspace_id=12,
        psc_id="psc-identity-12",
        version=3,
        schema_identity="identity-v1",
        active=True,
    )

    qualified, selected = source_profile_qualified_claim_mapping_registry(
        connection, source_profile,
    )
    entry = qualified._mappings_by_id[mapping.mapping_id]

    assert selected == (mapping.mapping_id,)
    assert entry.source_profile_id == source_profile.profile_id
    assert entry.source_evidence_profile_version == 3
    assert entry.source_schema_version == "identity-v1"
    assert entry.source_adapter_ref == "institutional-https-json-v1"


def test_claim_mapping_binding_fails_closed_for_mismatched_or_inactive_source_profile(monkeypatch):
    import app.services.institutional_evidence_connectivity.general_acquisition_policy as policy

    mapping = _approved_identity_mapping()
    registry = UCSRequirementMappingRegistry(mappings=(mapping,))
    binding = ApprovedGeneralMappingBinding(
        system_key="institution-identity-api",
        schema_version="identity-v1",
        source_role="IDENTITY",
        mapping_registry=registry,
        selected_mapping_ids=(mapping.mapping_id,),
        approval_reference="ADR-IEC-IDENTITY-MAPPING-BINDING-002",
    )
    monkeypatch.setattr(policy, "GENERAL_SOURCE_MAPPING_BINDINGS", (binding,))
    connection = SimpleNamespace(
        workspace_id=12,
        psc_id="psc-identity-12",
        system_key="institution-identity-api",
        expected_schema_version="identity-v1",
        source_role="IDENTITY",
    )
    invalid_profiles = (
        SimpleNamespace(
            profile_id="evidence-profile-identity-v1",
            workspace_id=13,
            psc_id="psc-identity-12",
            version=3,
            schema_identity="identity-v1",
            active=True,
        ),
        SimpleNamespace(
            profile_id="evidence-profile-identity-v1",
            workspace_id=12,
            psc_id="psc-identity-12",
            version=3,
            schema_identity="identity-v2",
            active=True,
        ),
        SimpleNamespace(
            profile_id="evidence-profile-identity-v1",
            workspace_id=12,
            psc_id="psc-identity-12",
            version=3,
            schema_identity="identity-v1",
            active=False,
        ),
    )
    for source_profile in invalid_profiles:
        try:
            source_profile_qualified_claim_mapping_registry(connection, source_profile)
        except GeneralAcquisitionPolicyError:
            continue
        raise AssertionError("mismatched or inactive source profile was accepted")


