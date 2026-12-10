from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import dialect as postgresql_dialect

from app.api.routes import trust_intelligence_v2 as ti_route
from app.api.routes.trust_intelligence_v2 import _build_institutional_profile_ti_response
from app.services.claim_operations_v2.claim_service import SQLAlchemyUCSApplicationPersistence


def _projection():
    return {
        "composite_snapshot_id": "ucs-v2:61:1:registry",
        "generated_at": "2026-11-20T05:31:42.659484+00:00",
        "projection_version": 13,
        "basis": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
        "methodology_version": "TI-ELITE-V2-STATE-1.0",
        "canonical_state": {
            "owner": "TRUST_INTELLIGENCE",
            "basis": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
            "state_id": "ti-state:canonical-61-1",
            "current_state": "LIMITED",
            "historical_state": "LIMITED",
            "confidence": "MODERATE",
            "readiness": {"state": "CONDITIONAL"},
            "stability": "STABLE",
            "trend": "STABLE",
            "coverage": {"current": 11, "required": 11, "current_ratio": 1.0},
            "limitations": ["IDENTITY: limited verification posture"],
            # Large source-owned fields must never be present in this profile read.
        },
        "pillar_summaries": [
            {
                "pillar": "IDENTITY",
                "claim_id": 50,
                "version_number": 1,
                "lifecycle": "LOCKED",
                "snapshot_id": "ucs-v2:50:1:registry",
                "pillar_posture": "LIMITED",
                "verification_state": "ESTABLISHMENT_READY",
                "verification_band": "LIMITED",
                "analytics_state": "AVAILABLE",
                "analytics_materialized": True,
                "analytical_summary": {
                    "observation_count": 11,
                    "computed_observation_count": 2,
                    "analytical_coverage_ratio": 2 / 11,
                },
                "limitations": ["Identity verification posture is limited."],
            },
            {
                "pillar": "FINANCIAL",
                "claim_id": 52,
                "version_number": 1,
                "lifecycle": "LOCKED",
                "snapshot_id": "ucs-v2:52:1:registry",
                "pillar_posture": "DEVELOPING",
                "verification_state": "ESTABLISHMENT_READY",
                "verification_band": "DEVELOPING",
                "analytics_state": "AVAILABLE",
                "analytics_materialized": True,
                "analytical_summary": {
                    "observation_count": 26,
                    "computed_observation_count": 7,
                    "analytical_coverage_ratio": 7 / 26,
                },
                "limitations": [],
            },
        ],
        "subdomains": {
            "cross-pillar-state": {"complete": True, "pillar_count": 11, "required_pillar_count": 11},
            "institutional-state": {"current_state": "LIMITED", "confidence": "MODERATE", "readiness": "CONDITIONAL"},
            "composition-drivers": {"state_summary": "LIMITED", "composition_mode": "STATE_ONLY_NO_NUMERIC_CONTRIBUTION", "methodology_version": "TI-ELITE-V2-STATE-1.0"},
            "coverage-confidence-readiness": {"coverage": {"current": 11, "required": 11, "current_ratio": 1.0}, "confidence": {"classification": "MODERATE"}, "readiness": {"state": "CONDITIONAL"}},
            "stability-trend": {"stability": "STABLE", "trend": "STABLE", "current_state": "LIMITED"},
            "material-change": {"material_event_count": 0, "analytical_change_count": 0},
            "revalidation": {"state": "NOT_ESTABLISHED", "status": "NOT_ESTABLISHED", "required": None, "open_request_count": 0},
            "decision-context": {"diligence_delta_status": "NO_CHANGE", "institutional_use": "INSTITUTIONAL_DILIGENCE_CONTEXT"},
        },
    }


def test_profile_projection_preserves_exact_identity_and_canonical_state_without_graphs():
    result = _build_institutional_profile_ti_response(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        projection=_projection(),
        advanced=True,
    )

    assert (result["workspace_id"], result["claim_id"], result["version_number"]) == (1, 61, 1)
    assert result["state"] == {
        "current": "LIMITED",
        "historical": "LIMITED",
        "confidence": "MODERATE",
        "readiness": "CONDITIONAL",
        "stability": "STABLE",
        "trend": "STABLE",
        "state_id": "ti-state:canonical-61-1",
    }
    assert "pillar_relationships" not in result
    assert "graphs" not in result
    assert "analytical_intelligence" not in result


def test_profile_projection_exposes_canonical_pillar_posture_and_counts_not_scores():
    result = _build_institutional_profile_ti_response(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        projection=_projection(),
        advanced=True,
    )

    identity = result["pillar_intelligence"]["IDENTITY"]
    financial = result["pillar_intelligence"]["FINANCIAL"]
    assert identity["state"]["current"] == "LIMITED"
    assert identity["analytics"]["observation_count"] == 11
    assert identity["analytics"]["computed_observation_count"] == 2
    assert financial["state"]["current"] == "DEVELOPING"
    assert financial["analytics"]["computed_observation_count"] == 7
    assert identity["analytics"]["signals"] == []
    assert "score" not in identity["analytics"]


def test_profile_projection_keeps_only_governed_subdomain_summaries_for_advanced_tier():
    result = _build_institutional_profile_ti_response(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        projection=_projection(),
        advanced=True,
    )

    assert result["subdomains"]["cross-pillar-state"]["pillar_count"] == 11
    assert result["subdomains"]["coverage-confidence-readiness"]["coverage"]["current_ratio"] == 1.0
    assert result["subdomains"]["decision-context"]["diligence_delta_status"] == "NO_CHANGE"
    assert result["subdomains"]["composition-drivers"]["composition_mode"] == "STATE_ONLY_NO_NUMERIC_CONTRIBUTION"


def test_profile_projection_obeys_core_tier_and_omits_advanced_subdomains():
    result = _build_institutional_profile_ti_response(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        projection=_projection(),
        advanced=False,
    )
    assert result["subdomains"] == {}
    assert result["pillar_intelligence"]["IDENTITY"]["state"]["current"] == "LIMITED"


def test_profile_projection_fails_closed_without_canonical_state_identity():
    projection = _projection()
    projection["canonical_state"].pop("state_id")
    with pytest.raises(HTTPException) as exc:
        _build_institutional_profile_ti_response(
            workspace_id=1,
            claim_id=61,
            version_number=1,
            projection=projection,
            advanced=True,
        )
    assert exc.value.status_code == 409


def test_database_profile_query_compiles_as_typed_bounded_jsonb_projection(monkeypatch):
    class QueryStub:
        def __init__(self, columns):
            self.statement = select(*columns)

        def select_from(self, source):
            self.statement = self.statement.select_from(source)
            return self

    class SessionStub:
        def query(self, *columns):
            return QueryStub(columns)

    persistence = object.__new__(SQLAlchemyUCSApplicationPersistence)
    persistence.db = SessionStub()
    captured = {}

    def capture_query(query_factory, *, label):
        query = query_factory()
        captured["label"] = label
        captured["sql"] = str(query.statement.compile(dialect=postgresql_dialect()))
        return None

    monkeypatch.setattr(persistence, "_query_first_with_retry", capture_query)

    result = persistence.get_trust_intelligence_profile_projection(
        workspace_id=1,
        claim_id=61,
        version_number=1,
    )

    assert result is None
    assert captured["label"] == "GET_TI_INSTITUTIONAL_PROFILE_PROJECTION"
    assert "AS MATERIALIZED" in captured["sql"]
    assert "jsonb_array_elements" in captured["sql"]
    assert "ti_profile_pillar_rows.value" in captured["sql"]
    assert "pillar_relationships" not in captured["sql"]
    assert "trust_stability_timeline" not in captured["sql"]


def test_profile_route_uses_exact_identity_and_returns_server_timing(monkeypatch):
    identity = SimpleNamespace(workspace_id=1, claim_id=61, version_number=1)
    claim = SimpleNamespace(specification=SimpleNamespace(identity=identity))
    calls = {}

    class FakeUcs:
        def load_claim_state(self, **kwargs):
            calls["identity"] = kwargs
            return SimpleNamespace(found=True, claim=claim)

        def load_materialized_trust_intelligence_profile(self, **kwargs):
            calls["projection"] = kwargs
            return _projection()

    monkeypatch.setattr(ti_route, "_has_advanced_ti_entitlement", lambda **kwargs: True)

    response = ti_route._get_institutional_profile_ti_projection(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        access=SimpleNamespace(workspace_id=1),
        db=object(),
        ucs=FakeUcs(),
    )

    payload = json.loads(response.body)
    assert calls["identity"]["workspace_id"] == 1
    assert calls["identity"]["claim_id"] == 61
    assert calls["identity"]["version_number"] == 1
    assert calls["identity"]["load_snapshot"] is False
    assert calls["projection"] == {"workspace_id": 1, "claim_id": 61, "version_number": 1}
    assert payload["claim_id"] == 61
    assert payload["version_number"] == 1
    assert payload["pillar_intelligence"]["IDENTITY"]["state"]["current"] == "LIMITED"
    assert "pillar_relationships" not in payload
    assert response.headers["x-ttl-ti-profile-projection"] == "BOUNDED_DATABASE_PROFILE_V1"
    assert "ti_projection;dur=" in response.headers["server-timing"]


def test_profile_route_rejects_workspace_scope_mismatch():
    with pytest.raises(HTTPException) as exc:
        ti_route._get_institutional_profile_ti_projection(
            workspace_id=1,
            claim_id=61,
            version_number=1,
            access=SimpleNamespace(workspace_id=2),
            db=object(),
            ucs=object(),
        )
    assert exc.value.status_code == 403


def test_non_profile_trust_intelligence_route_keeps_full_workspace_expansion(monkeypatch):
    calls = {}

    def resolver(**kwargs):
        calls.update(kwargs)
        return {"domain": "trust-intelligence", "workspace_claim_monitoring": {"total": 10}}

    monkeypatch.setattr(ti_route, "_resolve_domain", resolver)
    monkeypatch.setattr(ti_route, "_has_advanced_ti_entitlement", lambda **kwargs: True)

    result = ti_route.get_trust_intelligence_domain(
        workspace_id=1,
        claim_id=None,
        version_number=None,
        profile_projection=False,
        access=SimpleNamespace(workspace_id=1),
        commercial_access=None,
        db=object(),
        ucs=object(),
    )

    assert result["workspace_claim_monitoring"]["total"] == 10
    assert calls["include_workspace_claim_monitoring"] is True
    assert calls["include_workspace_temporal_monitoring"] is True


def test_profile_mode_requires_exact_claim_and_version():
    with pytest.raises(HTTPException) as exc:
        ti_route.get_trust_intelligence_domain(
            workspace_id=1,
            claim_id=None,
            version_number=None,
            profile_projection=True,
            access=SimpleNamespace(workspace_id=1),
            commercial_access=None,
            db=object(),
            ucs=object(),
        )
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "EXACT_CLAIM_VERSION_REQUIRED"
