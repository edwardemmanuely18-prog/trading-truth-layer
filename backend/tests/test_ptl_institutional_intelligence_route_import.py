from __future__ import annotations


def _dependency_names(dependant):
    names = set()
    for dependency in dependant.dependencies:
        call = dependency.call
        names.add(getattr(call, "__name__", getattr(call, "__qualname__", str(call))))
        names.update(_dependency_names(dependency))
    return names


def test_institutional_intelligence_router_registers_three_read_only_subject_routes():
    from fastapi.routing import APIRoute
    from app.api.routes.institutional_profile_intelligence_v2 import router

    routes = {
        route.path: route
        for route in router.routes
        if isinstance(route, APIRoute)
    }
    assert set(routes) == {
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/evidence",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims",
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/investigations",
    }
    assert all(route.methods == {"GET"} for route in routes.values())

    evidence = routes[next(path for path in routes if path.endswith("/evidence"))]
    claims = routes[next(path for path in routes if path.endswith("/claims"))]
    investigations = routes[next(path for path in routes if path.endswith("/investigations"))]

    evidence_deps = _dependency_names(evidence.dependant)
    claims_deps = _dependency_names(claims.dependant)
    investigation_deps = _dependency_names(investigations.dependant)

    assert "require_route_policy_ptl_subjects_read" in evidence_deps
    assert "require_v2_domain_evidence_registry_read_only" in evidence_deps
    assert "require_registry_core_access" in evidence_deps
    assert "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access" in claims_deps
    assert "require_route_policy_ptl_subjects_read" in investigation_deps
    assert any("investigation_read" in name and "feature_iis_access" in name for name in investigation_deps)
    import inspect
    from app.api.routes.institutional_profile_intelligence_v2 import get_institutional_subject_investigations
    assert "require_case_access(" in inspect.getsource(get_institutional_subject_investigations)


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
    assert result["pillars"][11]["role"] == "CROSS_PILLAR_SYNTHESIS"
    assert result["pillars"][11]["synthesis_of_pillars"] == list(range(1, 12))
