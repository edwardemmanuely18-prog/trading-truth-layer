from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.services.market_environment.api import dependencies as market_auth


def test_page_entitlement_catalogue_covers_twelve_market_environment_pages():
    assert set(market_auth.PAGE_ENTITLEMENTS) == {
        "overview",
        "sources",
        "connectors",
        "datasets",
        "series",
        "observation",
        "releases",
        "analytics",
        "dimension_states",
        "acquisition",
        "claim_context",
        "audit_events",
    }
    assert len(set(market_auth.PAGE_ENTITLEMENTS.values())) == 12


@pytest.mark.parametrize(
    ("subdomain", "expected_key"),
    [
        ("overview", "feature.market_environment.page.overview.access"),
        ("sources", "feature.market_environment.page.sources.access"),
        ("connectors", "feature.market_environment.page.connectors.access"),
        ("datasets", "feature.market_environment.page.datasets.access"),
        ("series", "feature.market_environment.page.series.access"),
        ("observation", "feature.market_environment.page.observation.access"),
        ("releases", "feature.market_environment.page.releases.access"),
        ("analytics", "feature.market_environment.page.analytics.access"),
        ("dimension_states", "feature.market_environment.page.dimension_states.access"),
        ("acquisition", "feature.market_environment.page.acquisition.access"),
        ("claim_context", "feature.market_environment.page.claim_context.access"),
        ("audit_events", "feature.market_environment.page.audit_events.access"),
    ],
)
def test_exact_matrix_page_key(subdomain, expected_key):
    assert market_auth.PAGE_ENTITLEMENTS[subdomain] == expected_key


def test_unknown_page_is_rejected_at_dependency_construction():
    with pytest.raises(ValueError, match="Unknown Market Environment page subdomain"):
        market_auth.require_market_environment_page_access("unknown")


def test_invalid_domain_level_is_rejected_at_dependency_construction():
    with pytest.raises(ValueError, match="minimum_level"):
        market_auth.require_market_environment_page_access(
            "overview", minimum_level="admin"
        )


def test_sample_read_only_never_reads_shared_live_datasets(monkeypatch):
    observed = []

    monkeypatch.setattr(
        market_auth,
        "_effective_access_mode",
        lambda db, workspace_id: "sample_read_only",
    )

    def fake_require_feature(db, *, workspace_id, entitlement_key, enforcement_class):
        observed.append((entitlement_key, enforcement_class))

    monkeypatch.setattr(market_auth, "_require_feature", fake_require_feature)

    with pytest.raises(HTTPException) as exc:
        market_auth._require_market_data(object(), workspace_id=17)

    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "market_environment_sample_catalog_unavailable"
    assert observed == [
        (market_auth.SAMPLE_DATA_ENTITLEMENT, "operation")
    ]


@pytest.mark.parametrize("mode", ["core", "advanced", "full"])
def test_live_modes_require_live_data_entitlement(monkeypatch, mode):
    observed = []

    monkeypatch.setattr(
        market_auth,
        "_effective_access_mode",
        lambda db, workspace_id: mode,
    )

    def fake_require_feature(db, *, workspace_id, entitlement_key, enforcement_class):
        observed.append((entitlement_key, enforcement_class))

    monkeypatch.setattr(market_auth, "_require_feature", fake_require_feature)

    market_auth._require_market_data(object(), workspace_id=17)

    assert observed == [(market_auth.LIVE_DATA_ENTITLEMENT, "operation")]


def test_advanced_mode_rejects_core_access(monkeypatch):
    monkeypatch.setattr(
        market_auth,
        "_effective_access_mode",
        lambda db, workspace_id: "core",
    )

    with pytest.raises(HTTPException) as exc:
        market_auth._require_advanced_mode(object(), workspace_id=17)

    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "market_environment_advanced_mode_required"


@pytest.mark.parametrize("mode", ["advanced", "full"])
def test_advanced_mode_accepts_advanced_and_full(monkeypatch, mode):
    monkeypatch.setattr(
        market_auth,
        "_effective_access_mode",
        lambda db, workspace_id: mode,
    )
    market_auth._require_advanced_mode(object(), workspace_id=17)


def test_effective_access_mode_rejects_malformed_projection(monkeypatch):
    monkeypatch.setattr(
        market_auth,
        "get_effective_entitlement_projection",
        lambda db, workspace_id: {
            "entitlements": {
                market_auth.ACCESS_MODE_ENTITLEMENT: {
                    "entitlement_type": "feature",
                    "value_type": "boolean",
                    "enforcement_class": "page_access",
                    "value": True,
                }
            }
        },
    )

    with pytest.raises(HTTPException) as exc:
        market_auth._effective_access_mode(object(), workspace_id=17)

    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "market_environment_access_mode_contract_mismatch"


def test_effective_access_mode_rejects_unknown_value(monkeypatch):
    monkeypatch.setattr(
        market_auth,
        "get_effective_entitlement_projection",
        lambda db, workspace_id: {
            "entitlements": {
                market_auth.ACCESS_MODE_ENTITLEMENT: {
                    "entitlement_type": "configuration",
                    "value_type": "text",
                    "enforcement_class": "configuration",
                    "value": "unrestricted",
                }
            }
        },
    )

    with pytest.raises(HTTPException) as exc:
        market_auth._effective_access_mode(object(), workspace_id=17)

    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "market_environment_access_mode_invalid"


def test_sample_mode_does_not_fall_back_to_live_data_if_catalog_is_missing(monkeypatch):
    monkeypatch.setattr(
        market_auth,
        "_effective_access_mode",
        lambda db, workspace_id: "sample_read_only",
    )
    monkeypatch.setattr(
        market_auth,
        "_require_feature",
        lambda *args, **kwargs: None,
    )

    with pytest.raises(HTTPException) as exc:
        market_auth._require_market_data(object(), workspace_id=17)

    assert exc.value.detail["code"] == "market_environment_sample_catalog_unavailable"


def test_commercial_rollout_flag_is_separate_from_actor_authorization():
    dependency = market_auth.require_market_environment_page_access(
        "overview",
        operation_entitlements=(market_auth.ANALYTICS_CORE_ENTITLEMENT,),
        requires_market_data=True,
    )
    # The factory still builds a V2-domain dependency while the commercial
    # entitlement checks themselves are controlled inside the request closure.
    assert callable(dependency)


def test_unknown_operation_entitlement_is_rejected_at_dependency_construction():
    with pytest.raises(ValueError, match="Unknown Market Environment operation entitlement"):
        market_auth.require_market_environment_page_access(
            "overview",
            operation_entitlements=("feature.market_environment.unknown.execute",),
        )


def test_claim_context_operation_is_in_explicit_operation_allowlist():
    assert market_auth.CLAIM_CONTEXT_READ_ENTITLEMENT in market_auth.OPERATION_ENTITLEMENTS


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar(self):
        return self.value


class _MappingDB:
    def __init__(self, mapping_validated):
        self.mapping_validated = mapping_validated
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((str(statement), params))
        return _ScalarResult(self.mapping_validated)


def test_page_feature_requires_exact_validated_subdomain_mapping(monkeypatch):
    db = _MappingDB(True)
    observed = []

    monkeypatch.setattr(
        market_auth,
        "evaluate_feature_entitlement",
        lambda db_arg, *, workspace_id, entitlement_key: (
            observed.append((workspace_id, entitlement_key))
            or type("Decision", (), {"allowed": True})()
        ),
    )

    key = market_auth.PAGE_ENTITLEMENTS["overview"]
    market_auth._require_feature(
        db,
        workspace_id=41,
        entitlement_key=key,
        enforcement_class="page_access",
    )

    assert db.calls[0][1] == {
        "entitlement_key": key,
        "enforcement_class": "page_access",
        "resource_type": "subdomain",
        "resource_key": "market_environment:overview",
    }
    assert observed == [(41, key)]


def test_operation_feature_uses_exact_operation_resource_mapping(monkeypatch):
    db = _MappingDB(True)
    monkeypatch.setattr(
        market_auth,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: type("Decision", (), {"allowed": True})(),
    )

    key = market_auth.ANALYTICS_CORE_ENTITLEMENT
    market_auth._require_feature(
        db,
        workspace_id=42,
        entitlement_key=key,
        enforcement_class="operation",
    )

    assert db.calls[0][1] == {
        "entitlement_key": key,
        "enforcement_class": "operation",
        "resource_type": "operation",
        "resource_key": key,
    }


def test_unvalidated_mapping_fails_closed_before_entitlement_evaluation(monkeypatch):
    db = _MappingDB(False)
    called = []
    monkeypatch.setattr(
        market_auth,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: called.append(True),
    )

    with pytest.raises(HTTPException) as exc:
        market_auth._require_feature(
            db,
            workspace_id=43,
            entitlement_key=market_auth.ANALYTICS_CORE_ENTITLEMENT,
        )

    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "market_environment_entitlement_mapping_unvalidated"
    assert called == []


@pytest.mark.parametrize("mode", ["sample_read_only", "core", "advanced", "full"])
def test_effective_access_mode_accepts_only_four_catalogue_modes(monkeypatch, mode):
    monkeypatch.setattr(
        market_auth,
        "get_effective_entitlement_projection",
        lambda db, workspace_id: {
            "entitlements": {
                market_auth.ACCESS_MODE_ENTITLEMENT: {
                    "entitlement_type": "configuration",
                    "value_type": "text",
                    "enforcement_class": "configuration",
                    "value": mode,
                }
            }
        },
    )

    assert market_auth._effective_access_mode(object(), workspace_id=17) == mode


def test_domain_authorization_dependency_is_bound_independently_of_commercial_flag(monkeypatch):
    observed = []

    def fake_domain_guard(domain, level):
        observed.append((domain, level))
        return lambda: None

    monkeypatch.setattr(market_auth, "require_v2_domain_access", fake_domain_guard)
    dependency = market_auth.require_market_environment_page_access("overview")

    assert callable(dependency)
    assert observed == [("market_environment", "read_only")]
