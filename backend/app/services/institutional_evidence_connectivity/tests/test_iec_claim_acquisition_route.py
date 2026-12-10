from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.engine import URL

from app.services.institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError, normalize_base_url,
)
from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import UCSRequirementMappingRegistry
from app.api.routes.iec_claim_acquisition import (
    ClaimScopedAcquisitionBody,
    _build_staging_deal_mapping_registry,
    _claim_identity_and_lifecycle,
    _scoped_idempotency_key,
    _stable_claim_correlation_id,
    _stable_claim_request_id,
    _stable_claim_route_plan,
    _stable_route_id,
    _validate_staging_fixture_connection_contract,
    validate_staging_activation,
)

EXPECTED_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"


def _activation_env(**overrides):
    values = {
        "TTL_IEC_CLAIM_ACQUISITION_ENABLED": "true",
        "ENVIRONMENT": "test",
        "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE": "true",
        "IEC_EXPECTED_STAGING_HOST": EXPECTED_HOST,
        "IEC_EXPECTED_STAGING_DATABASE": EXPECTED_DATABASE,
        "TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS": "300",
    }
    values.update(overrides)
    return values


def _staging_url(host=EXPECTED_HOST, database=EXPECTED_DATABASE, driver="postgresql+psycopg"):
    return URL.create(
        drivername=driver,
        username="not-printed-test-user",
        password="not-printed-test-password",
        host=host,
        database=database,
    )


def test_claim_acquisition_is_disabled_by_default():
    try:
        validate_staging_activation(environ={}, database_url=_staging_url())
    except HTTPException as exc:
        assert exc.status_code == 503
        assert exc.detail["code"] == "IEC_CLAIM_ACQUISITION_DISABLED"
    else:
        raise AssertionError("route activation must fail closed by default")


def test_activation_requires_exact_staging_database_identity_and_flags():
    assert validate_staging_activation(
        environ=_activation_env(),
        database_url=_staging_url(),
    ) == 300


def test_activation_denies_wrong_actual_database_host_or_name():
    for url in (
        _staging_url(host="wrong.example.com"),
        _staging_url(database="production"),
        _staging_url(driver="sqlite", host=None, database=":memory:"),
    ):
        try:
            validate_staging_activation(environ=_activation_env(), database_url=url)
        except HTTPException as exc:
            assert exc.status_code == 503
        else:
            raise AssertionError("non-approved database URL must remain disabled")


def test_activation_denies_missing_or_invalid_runtime_flags():
    invalid_envs = (
        _activation_env(TTL_IEC_CLAIM_ACQUISITION_ENABLED="false"),
        _activation_env(ENVIRONMENT="production"),
        _activation_env(TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE="false"),
        _activation_env(IEC_EXPECTED_STAGING_HOST="wrong.example.com"),
        _activation_env(IEC_EXPECTED_STAGING_DATABASE="production"),
        _activation_env(TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS="0"),
        _activation_env(TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS="3601"),
        _activation_env(TTL_IEC_CONNECTION_TEST_MAX_AGE_SECONDS="not-an-int"),
    )
    for env in invalid_envs:
        try:
            validate_staging_activation(environ=env, database_url=_staging_url())
        except HTTPException as exc:
            assert exc.status_code == 503
        else:
            raise AssertionError("invalid staging gate must remain disabled")


def test_request_body_rejects_client_supplied_scope_or_mapping():
    valid = {"idempotency_key": "ttl-iec-test-12345678"}
    body = ClaimScopedAcquisitionBody.model_validate(valid)
    assert body.idempotency_key == valid["idempotency_key"]

    for forbidden in (
        {"account_ids": ["account-1"]},
        {"scope": {"account_ids": ["account-1"]}},
        {"mapping_ids": ["staging-trading-deal-fixture-v1"]},
        {"source_url": "http://127.0.0.1:8877"},
        {"requirements": [{"evidence_type": "deal"}]},
    ):
        try:
            ClaimScopedAcquisitionBody.model_validate({**valid, **forbidden})
        except ValidationError:
            continue
        raise AssertionError(f"client-controlled field accepted: {next(iter(forbidden))}")


def test_production_mapping_registry_remains_empty_by_default():
    registry = UCSRequirementMappingRegistry()
    assert registry._mappings == {}
    assert registry._mappings_by_id == {}


def test_single_staging_mapping_is_explicitly_synthetic_and_not_production():
    registry = _build_staging_deal_mapping_registry()
    assert registry.registry_version
    assert len(registry._mappings_by_id) == 1
    mapping = registry._mappings_by_id["staging-trading-deal-fixture-v1"]
    assert mapping.claim_type == "TRADING"
    assert mapping.record_types == ("DEAL",)
    assert str(getattr(mapping.semantic_evidence_type, "value", mapping.semantic_evidence_type)).strip().lower() == "execution"
    assert mapping.minimum_coverage_ratio == 1.0
    assert mapping.metadata["fixture_marker"] == "SYNTHETIC_FIXTURE_ONLY"
    assert mapping.metadata["not_for_production"] is True
    assert mapping.approval_reference == "SYNTHETIC_FIXTURE_ONLY_NOT_A_PRODUCTION_APPROVAL"


def test_fixture_url_normalization_requires_test_process_policy(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "true")
    monkeypatch.delenv("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", raising=False)

    # Both independent test-process gates are required.
    try:
        normalize_base_url("http://127.0.0.1:8877")
    except InstitutionalApiContractError:
        pass
    else:
        raise AssertionError("loopback fixture must reject a missing secondary test gate")

    monkeypatch.setenv("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "true")
    assert normalize_base_url("http://127.0.0.1:8877") == "http://127.0.0.1:8877"

    for url in (
        "http://127.0.0.1:8878",
        "http://localhost:8877",
        "http://192.168.1.10:8877",
    ):
        try:
            normalize_base_url(url)
        except InstitutionalApiContractError:
            continue
        raise AssertionError(f"non-exact loopback target accepted: {url}")


def test_claim_acquisition_route_is_mounted_once_and_requires_v2_authorization():
    from app.api.routes.institutional_evidence_connectivity import router as parent_router

    expected = (
        "/workspaces/{workspace_id}/institutional-evidence-connectivity"
        "/profiles/{profile_id}/institutional-sources/{system_connection_id}"
        "/claims/{claim_id}/versions/{claim_version_number}/acquisitions"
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
    assert "require_route_policy_iec_claim_acquisition" in dependency_names
    assert "require_v2_capability_evidence_acquisition_manage" in dependency_names
    assert "_require_workspace_operator" not in dependency_names


def test_idempotency_key_is_stable_but_bound_to_exact_claim_scope():
    args = dict(
        workspace_id=7, profile_id="profile-a", connection_id="connection-a",
        claim_id=12, claim_version_number=3, client_key="ttl-iec-test-12345678",
    )
    first = _scoped_idempotency_key(**args)
    assert first == _scoped_idempotency_key(**args)
    assert first.startswith("iec-claim-")
    assert len(first) == len("iec-claim-") + 64

    assert first != _scoped_idempotency_key(**{**args, "workspace_id": 8})
    assert first != _scoped_idempotency_key(**{**args, "connection_id": "connection-b"})
    assert first != _scoped_idempotency_key(**{**args, "claim_version_number": 4})

def test_scoped_idempotency_generates_stable_request_and_default_correlation_ids():
    first_key = "iec-claim-" + "a" * 64
    second_key = "iec-claim-" + "b" * 64

    assert _stable_claim_request_id(first_key) == _stable_claim_request_id(first_key)
    assert _stable_claim_correlation_id(first_key) == _stable_claim_correlation_id(first_key)
    assert _stable_claim_request_id(first_key) != _stable_claim_request_id(second_key)
    assert _stable_claim_correlation_id(first_key) != _stable_claim_correlation_id(second_key)
    assert _stable_claim_request_id(first_key).startswith("iec-request:")
    assert _stable_claim_correlation_id(first_key).startswith("iec-correlation:")


def test_route_id_is_stable_for_same_idempotency_key_and_route_binding():
    route = SimpleNamespace(
        requirement_id="trading-deal",
        source_node_id="node-1",
        psc_id="psc-1",
        connection_id="connection-1",
        adapter_ref="institutional-https-json-v1",
        dispatch_family=SimpleNamespace(value="INSTITUTIONAL_SOURCE_ADAPTER"),
    )
    key = "iec-claim-" + "a" * 64
    route_id = _stable_route_id(key, route)
    assert route_id == _stable_route_id(key, route)
    assert route_id.startswith("iec-route:")
    assert route_id != _stable_route_id("iec-claim-" + "b" * 64, route)
    other_source = SimpleNamespace(**{**vars(route), "source_node_id": "node-2"})
    assert route_id != _stable_route_id(key, other_source)


def test_route_plan_replaces_random_route_id_with_scoped_idempotent_id():
    from app.services.institutional_evidence_connectivity.contracts.common import AcquisitionDispatchFamily
    from app.services.institutional_evidence_connectivity.contracts.route import AcquisitionRoute
    from app.services.institutional_evidence_connectivity.services.route_planner import RoutePlan

    route = AcquisitionRoute(
        route_id="random-route-id-from-planner",
        workspace_id=7,
        institutional_profile_id="profile-a",
        request_id="iec-request:test-request",
        requirement_id="trading-deal",
        source_node_id="node-1",
        psc_id="psc-1",
        connection_id="connection-1",
        engine_name=None,
        adapter_ref="institutional-https-json-v1",
        authorization_grant_ref="grant-1",
        capability_ref="capability-1",
        capability_evidence_basis="DECLARED",
        selected_by_policy="DETERMINISTIC",
        selection_explanation=("exact fixture source",),
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )
    plan = RoutePlan(
        request_id="iec-request:test-request",
        routes=(route,),
        rejections=(),
        requirement_evaluations=(),
        unrouteable_requirement_ids=(),
    )
    key = "iec-claim-" + "a" * 64

    first = _stable_claim_route_plan(plan, key)
    second = _stable_claim_route_plan(plan, key)

    assert first.routes[0].route_id == second.routes[0].route_id
    assert first.routes[0].route_id == _stable_route_id(key, route)
    assert first.routes[0].route_id != "random-route-id-from-planner"
    assert first.request_id == plan.request_id
    assert plan.routes[0].route_id == "random-route-id-from-planner"  # original plan remains immutable

def _fixture_connection(**overrides):
    values = {
        "transport_type": "HTTPS_JSON_API",
        "auth_mode": "NONE",
        "credential_reference": None,
        "health_path": "/health",
        "capabilities_path": "/.well-known/ttl-capabilities",
        "acquisition_path": "/api/v1/ttl/acquire",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_staging_fixture_connection_requires_exact_noncredentialed_contract():
    _validate_staging_fixture_connection_contract(_fixture_connection())

    invalid_connections = (
        _fixture_connection(auth_mode="BEARER_ENV_REF", credential_reference="STAGING_FIXTURE_TOKEN"),
        _fixture_connection(credential_reference="TOKEN_REF"),
        _fixture_connection(acquisition_path="/admin"),
        _fixture_connection(health_path="/health/"),
        _fixture_connection(capabilities_path="/custom-capabilities"),
        _fixture_connection(transport_type="FTP"),
    )
    for connection in invalid_connections:
        try:
            _validate_staging_fixture_connection_contract(connection)
        except HTTPException as exc:
            assert exc.status_code == 403
            assert exc.detail["code"].startswith("IEC_FIXTURE_")
        else:
            raise AssertionError("unsafe fixture connection configuration was accepted")


def test_claim_lifecycle_check_invalidates_exact_cached_version_before_reload():
    events = []

    class Cache:
        def invalidate(self, *, workspace_id, claim_id, version_number=None):
            events.append(("invalidate", workspace_id, claim_id, version_number))

    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(workspace_id=7, claim_id=12, version_number=3)
        ),
        lifecycle=SimpleNamespace(lifecycle=SimpleNamespace(value="DRAFT")),
    )

    class ClaimService:
        claim_cache = Cache()

        def load_claim_state(self, **kwargs):
            events.append(("load", kwargs["workspace_id"], kwargs["claim_id"], kwargs["version_number"]))
            return SimpleNamespace(found=True, claim=claim)

    assert _claim_identity_and_lifecycle(
        ClaimService(), workspace_id=7, claim_id=12, version=3
    ) is claim
    assert events == [
        ("invalidate", 7, 12, 3),
        ("load", 7, 12, 3),
    ]


def test_claim_lifecycle_check_fails_closed_without_invalidation_port():
    class ClaimServiceWithoutInvalidation:
        def load_claim_state(self, **kwargs):
            raise AssertionError("must not trust a claim read before cache invalidation")

    try:
        _claim_identity_and_lifecycle(
            ClaimServiceWithoutInvalidation(), workspace_id=7, claim_id=12, version=3
        )
    except HTTPException as exc:
        assert exc.status_code == 503
        assert exc.detail["code"] == "UCS_FRESH_CLAIM_READ_UNAVAILABLE"
    else:
        raise AssertionError("claim freshness must fail closed without cache invalidation")

