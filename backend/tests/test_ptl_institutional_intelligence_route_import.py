from __future__ import annotations


def _dependency_names(dependant):
    names = set()
    for dependency in dependant.dependencies:
        call = dependency.call
        names.add(getattr(call, "__name__", getattr(call, "__qualname__", str(call))))
        names.update(_dependency_names(dependency))
    return names


def test_institutional_intelligence_router_registers_five_read_only_subject_routes():
    from fastapi.routing import APIRoute
    from app.api.routes.institutional_profile_intelligence_v2 import router

    routes = {
        route.path: route
        for route in router.routes
        if isinstance(route, APIRoute)
    }
    expected = {
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/evidence",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/investigations",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims/{claim_id}/versions/{version_number}/trust-intelligence-analytics",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims/{claim_id}/versions/{version_number}/events-timeline",
    }
    assert set(routes) == expected
    assert all(route.methods == {"GET"} for route in routes.values())

    evidence = routes[next(path for path in routes if path.endswith("/evidence"))]
    claims = routes[next(path for path in routes if path.endswith("/claims"))]
    investigations = routes[next(path for path in routes if path.endswith("/investigations"))]
    ti = routes[next(path for path in routes if path.endswith("/trust-intelligence-analytics"))]
    timeline = routes[next(path for path in routes if path.endswith("/events-timeline"))]

    evidence_deps = _dependency_names(evidence.dependant)
    claims_deps = _dependency_names(claims.dependant)
    investigation_deps = _dependency_names(investigations.dependant)
    ti_deps = _dependency_names(ti.dependant)
    timeline_deps = _dependency_names(timeline.dependant)

    assert "require_route_policy_ptl_subjects_read" in evidence_deps
    assert "require_v2_domain_evidence_registry_read_only" in evidence_deps
    assert "require_registry_core_access" in evidence_deps
    assert "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access" in claims_deps
    assert "require_route_policy_ptl_subjects_read" in investigation_deps
    assert any("investigation_read" in name and "feature_iis_access" in name for name in investigation_deps)

    for dependencies in (ti_deps, timeline_deps):
        assert "require_route_policy_ptl_subjects_read" in dependencies
        assert "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access" in dependencies
        assert "require_v2_optional_mapped_entitlement_feature_public_trust_page_fund_institution_strategy_profile_access" in dependencies
    assert "require_v2_intelligence_access" in ti_deps
    assert "require_v2_optional_mapped_entitlement_feature_trust_intelligence_core" in ti_deps

    import inspect
    from app.api.routes.institutional_profile_intelligence_v2 import (
        get_institutional_subject_investigations,
        get_institutional_subject_claim_version_ti,
        get_institutional_subject_claim_version_events,
    )
    assert "require_case_access(" in inspect.getsource(get_institutional_subject_investigations)
    assert "_load_exact_subject_claim_version(" in inspect.getsource(get_institutional_subject_claim_version_ti)
    assert "_load_exact_subject_claim_version(" in inspect.getsource(get_institutional_subject_claim_version_events)
    assert "list_claim_version_event_timeline(" in inspect.getsource(get_institutional_subject_claim_version_events)


def test_exact_claim_version_loader_checks_workspace_version_and_institutional_connection(monkeypatch):
    from types import SimpleNamespace
    from uuid import UUID

    import pytest
    from fastapi import HTTPException

    from app.api.routes import institutional_profile_intelligence_v2 as route
    from app.services.claim_operations_v2.models import ClaimType

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    profile = SimpleNamespace(institutional_profile_id="iec-profile-100")
    connection = SimpleNamespace(system_connection_id="iec-connection-1")
    boundary = SimpleNamespace(
        boundary_type="INSTITUTIONAL_SOURCE_CONNECTION",
        mode="INCLUDE",
        values=("iec-connection-1",),
    )
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            scope=SimpleNamespace(boundaries=(boundary,)),
            identity=SimpleNamespace(workspace_id=44, claim_id=701, version_number=3),
            claim_type=ClaimType.TRUST_INTELLIGENCE,
        )
    )
    calls = []

    monkeypatch.setattr(route, "_active_institution_subject", lambda *args, **kwargs: (object(), profile))
    monkeypatch.setattr(route, "_institution_topology", lambda *args, **kwargs: ([], [connection]))

    def load_claim_state(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(found=True, claim=claim)

    loaded = route._load_exact_subject_claim_version(
        db=object(),
        ucs=SimpleNamespace(load_claim_state=load_claim_state),
        workspace_id=44,
        subject_id=subject_id,
        claim_id=701,
        version_number=3,
    )
    assert loaded is claim
    assert calls == [{
        "workspace_id": 44,
        "claim_id": 701,
        "version_number": 3,
        "load_snapshot": False,
    }]

    other_claim = SimpleNamespace(
        specification=SimpleNamespace(
            scope=SimpleNamespace(boundaries=(
                SimpleNamespace(
                    boundary_type="INSTITUTIONAL_SOURCE_CONNECTION",
                    mode="INCLUDE",
                    values=("connection-from-another-institution",),
                ),
            )),
            identity=SimpleNamespace(workspace_id=44, claim_id=701, version_number=3),
        )
    )
    with pytest.raises(HTTPException) as exc:
        route._load_exact_subject_claim_version(
            db=object(),
            ucs=SimpleNamespace(load_claim_state=lambda **kwargs: SimpleNamespace(found=True, claim=other_claim)),
            workspace_id=44,
            subject_id=subject_id,
            claim_id=701,
            version_number=3,
        )
    assert exc.value.status_code == 404

    with pytest.raises(HTTPException) as exc:
        route._load_exact_subject_claim_version(
            db=object(),
            ucs=SimpleNamespace(load_claim_state=lambda **kwargs: SimpleNamespace(found=True, claim=claim)),
            workspace_id=45,
            subject_id=subject_id,
            claim_id=701,
            version_number=3,
        )
    assert exc.value.status_code == 404


def test_exact_claim_version_ti_route_reuses_canonical_bounded_projection(monkeypatch):
    from types import SimpleNamespace
    from uuid import UUID

    from app.api.routes import institutional_profile_intelligence_v2 as route
    from app.services.claim_operations_v2.models import ClaimType

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            claim_type=ClaimType.TRUST_INTELLIGENCE,
        )
    )
    access = SimpleNamespace(workspace_id=44)
    db = SimpleNamespace(info={"ttl_rls_context": {"user_id": "7", "workspace_id": "44"}})
    projection = object()
    calls = []
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: claim)
    monkeypatch.setattr(route, "_get_institutional_profile_ti_projection", lambda **kwargs: calls.append(kwargs) or projection)

    result = route.get_institutional_subject_claim_version_ti(
        workspace_id=44,
        subject_id=subject_id,
        claim_id=701,
        version_number=3,
        db=db,
        ucs=object(),
        access=access,
        _ptl_access=object(),
        _ptl_page_access=object(),
        _claims_access=object(),
        _ti_core_access=object(),
    )
    assert result is projection
    assert calls[0]["workspace_id"] == 44
    assert calls[0]["claim_id"] == 701
    assert calls[0]["version_number"] == 3
    assert calls[0]["access"] is access


def test_exact_claim_version_events_route_returns_bounded_temporal_trust_data(monkeypatch):
    from types import SimpleNamespace
    from uuid import UUID

    from app.api.routes import institutional_profile_intelligence_v2 as route

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    db = SimpleNamespace(info={"ttl_rls_context": {"user_id": "7", "workspace_id": "44"}})
    expected_events = ({"event_id": "tevt-1", "event_type": "TI_STATE_OBSERVED"},)
    calls = []

    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: object())

    class FakeTemporalTrustService:
        def __init__(self, session):
            assert session is db

        def list_claim_version_event_timeline(self, **kwargs):
            calls.append(kwargs)
            return expected_events

    monkeypatch.setattr(route, "TemporalTrustService", FakeTemporalTrustService)
    result = route.get_institutional_subject_claim_version_events(
        workspace_id=44,
        subject_id=subject_id,
        claim_id=701,
        version_number=3,
        limit=25,
        db=db,
        ucs=object(),
        _ptl_access=object(),
        _ptl_page_access=object(),
        _claims_access=object(),
    )
    assert result["events"] == list(expected_events)
    assert result["source"] == "TTL_TEMPORAL_CHANGE_EVENT_LEDGER"
    assert result["owner"] == "TEMPORAL_TRUST"
    assert result["historical_state_preserved"] is True
    assert calls == [{"workspace_id": 44, "claim_id": 701, "version_number": 3, "limit": 25}]


def test_claim_route_projects_exactly_mapped_claims_into_the_canonical_pillar_catalogue(monkeypatch):
    from uuid import UUID
    from types import SimpleNamespace

    from app.api.routes import institutional_profile_intelligence_v2 as route
    from app.services.claim_operations_v2.models import ClaimType

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    profile = SimpleNamespace(institutional_profile_id="iec-profile-100")
    subject = SimpleNamespace(subject_id=subject_id)
    connection = SimpleNamespace(system_connection_id="iec-connection-1")

    boundary = SimpleNamespace(
        boundary_type="INSTITUTIONAL_SOURCE_CONNECTION",
        mode="INCLUDE",
        values=("iec-connection-1",),
    )
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            scope=SimpleNamespace(boundaries=(boundary,)),
            identity=SimpleNamespace(claim_id=701, claim_number=1, version_number=2),
            name="Institution source identity",
            claim_type=ClaimType.IDENTITY,
            pillar_number=1,
        ),
        lifecycle=SimpleNamespace(lifecycle="VERIFIED", visibility="PRIVATE"),
        lineage=SimpleNamespace(claim_hash="a" * 64),
        verified_at=None,
        published_at=None,
    )

    monkeypatch.setattr(route, "_active_institution_subject", lambda *args, **kwargs: (subject, profile))
    monkeypatch.setattr(route, "_institution_topology", lambda *args, **kwargs: ([], [connection]))
    cei_summary = {
        "availability": "CURRENT_HASH_MATCH",
        "authority": "CLAIM_OPERATIONS_CEI",
        "workspace_id": 44,
        "claim_id": 701,
        "version_number": 2,
        "schema_version": "1.8.0",
        "decision_state": "REVIEW_REQUIRED",
        "decision_title": "Institutional source claim requires review",
        "decision_summary": "The current CEI snapshot identifies two evidence gaps.",
        "question_alignment_state": "ALIGNED",
        "effective_question_state": "CURRENT",
        "applicable_requirement_count": 5,
        "evaluated_applicable_requirement_count": 5,
        "requirements_with_evidence_gaps": 2,
        "profile_requirement_count": 5,
        "evaluated_requirement_count": 5,
        "observed_registry_object_count": 3,
        "revalidation_temporal_state": "CURRENT",
        "revalidation_required": False,
        "sections": {"key_findings": {"state": "AVAILABLE", "item_count": 2}},
        "snapshot": {
            "snapshot_revision_id": "revision-701-v2",
            "composite_snapshot_id": "ucs-v2r:701:2:revision",
            "generated_at": "2026-12-23T08:00:00+00:00",
            "provenance_status": "CURRENT_HASH_MATCH",
        },
        "materialized_at": "2026-12-23T08:00:00+00:00",
        "notice": "Exact-version CEI summary.",
    }
    tvs_summary = {
        "availability": "CANONICAL_VERIFICATION_AVAILABLE",
        "authority": "TVS",
        "workspace_id": 44,
        "claim_id": 701,
        "version_number": 2,
        "verification_path": "/verify/claim/cert-701",
        "snapshot": {
            "snapshot_revision_id": "revision-701-v2",
            "composite_snapshot_id": "ucs-v2r:701:2:revision",
            "generated_at": "2026-12-23T08:00:00+00:00",
            "provenance_status": "CURRENT_HASH_MATCH",
        },
        "notice": "Exact-version canonical TVS locator.",
    }
    monkeypatch.setattr(
        route,
        "load_claim_cei_summaries",
        lambda db, **kwargs: {(701, 2): cei_summary} if kwargs["workspace_id"] == 44 and kwargs["claim_versions"] == ((701, 2),) else {},
    )
    monkeypatch.setattr(
        route,
        "load_institutional_claim_tvs_availability_summaries",
        lambda db, **kwargs: {(701, 2): tvs_summary} if kwargs["workspace_id"] == 44 and len(kwargs["claims"]) == 1 else {},
    )

    result = route.get_institutional_subject_claims(
        workspace_id=44,
        subject_id=subject_id,
        db=SimpleNamespace(info={"ttl_rls_context": {"user_id": "7", "workspace_id": "44"}}),
        ucs=SimpleNamespace(list_claims_for_institutional_source_connections=lambda **kwargs: ([claim], False)),
        _ptl_access=object(),
        _ptl_page_access=object(),
        _claims_access=object(),
    )

    assert result["pillar_count"] == 12
    assert result["total_mapped_claim_versions"] == 1
    assert result["pillars"][0]["mapped_claim_count"] == 1
    assert result["pillars"][0]["claims"][0]["claim_id"] == 701
    projected_claim = result["pillars"][0]["claims"][0]
    assert projected_claim["version_number"] == 2
    assert projected_claim["claim_evidence_intelligence"] == cei_summary
    assert projected_claim["tvs_verification"] == tvs_summary
    assert result["pillars"][11]["role"] == "CROSS_PILLAR_SYNTHESIS"
    assert result["pillars"][11]["synthesis_of_pillars"] == list(range(1, 12))
