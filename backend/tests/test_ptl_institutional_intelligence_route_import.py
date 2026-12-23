from __future__ import annotations


def _dependency_names(dependant):
    names = set()
    for dependency in dependant.dependencies:
        call = dependency.call
        names.add(getattr(call, "__name__", getattr(call, "__qualname__", str(call))))
        names.update(_dependency_names(dependency))
    return names


def test_institutional_intelligence_router_registers_six_read_only_subject_routes():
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
        "/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims/{claim_id}/versions/{version_number}/market-environment-context",
    }
    assert set(routes) == expected
    assert all(route.methods == {"GET"} for route in routes.values())

    evidence = routes[next(path for path in routes if path.endswith("/evidence"))]
    claims = routes[next(path for path in routes if path.endswith("/claims"))]
    investigations = routes[next(path for path in routes if path.endswith("/investigations"))]
    ti = routes[next(path for path in routes if path.endswith("/trust-intelligence-analytics"))]
    timeline = routes[next(path for path in routes if path.endswith("/events-timeline"))]
    market_context = routes[next(path for path in routes if path.endswith("/market-environment-context"))]

    evidence_deps = _dependency_names(evidence.dependant)
    claims_deps = _dependency_names(claims.dependant)
    investigation_deps = _dependency_names(investigations.dependant)
    ti_deps = _dependency_names(ti.dependant)
    timeline_deps = _dependency_names(timeline.dependant)
    market_context_deps = _dependency_names(market_context.dependant)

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

    from app.api.routes.institutional_profile_intelligence_v2 import (
        get_institutional_subject_claim_version_market_context,
    )
    assert "require_route_policy_ptl_subjects_read" in market_context_deps
    assert "require_market_environment_claim_context_read_only" in market_context_deps
    assert "_load_exact_subject_claim_version(" in inspect.getsource(get_institutional_subject_claim_version_market_context)
    assert "MarketEnvironmentRepository(db).get_context(" in inspect.getsource(get_institutional_subject_claim_version_market_context)
    assert "materialize(" not in inspect.getsource(get_institutional_subject_claim_version_market_context)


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


def test_market_environment_route_reads_exact_claim_version_and_returns_bounded_allowlisted_projection(monkeypatch):
    from datetime import date, datetime, timezone
    from types import SimpleNamespace
    from uuid import UUID

    from app.api.routes import institutional_profile_intelligence_v2 as route

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    loader_calls = []
    repository_calls = []
    private_marker = "private-context-payload-must-not-leak"
    payload = {
        "claim": {
            "workspace_id": 44,
            "claim_id": 701,
            "version_number": 2,
            "claim_type": "IDENTITY",
            "claim_name": "Identity evidence",
        },
        "relevance": {
            "status": "RESOLVED",
            "relevance_methodology": "ME-RELEVANCE-2",
            "dimension_codes": ["MONETARY_POLICY"],
            "reasons": ["Claim period matches observation periods."],
            "limitations": [],
            "private_relevance_payload": private_marker,
        },
        "market_context": {
            "status": "RESOLVED",
            "dimensions": [{"code": "MONETARY_POLICY", "name": "Monetary Policy"}],
            "observations": [
                {
                    "observation_id": index,
                    "dimension_code": "MONETARY_POLICY",
                    "dimension_name": "Monetary Policy",
                    "series_code": "DFF",
                    "series_name": "Federal Funds Effective Rate",
                    "provider_code": "FRED",
                    "provider_name": "Federal Reserve Economic Data",
                    "producer_authority": "Federal Reserve Board",
                    "dataset_code": "FRED_MACRO_CORE",
                    "dataset_name": "FRED Macro Core",
                    "period": "2026-10-01",
                    "period_end": "2026-10-01",
                    "value": "3.75",
                    "unit": "Percent",
                    "vintage_date": "2026-10-15",
                    "released_at": None,
                    "release_published_at": "2026-10-15T12:00:00+00:00",
                    "temporal_availability_basis": "SOURCE_VINTAGE",
                    "evidence_timestamp_source": "LINKED_RELEASE",
                    "revision_number": 1,
                    "private_observation_payload": private_marker,
                }
                for index in range(10)
            ],
            "states": [
                {
                    "snapshot_id": "state-snapshot",
                    "scope_code": "INSTITUTION:iec-profile-100",
                    "dimension_code": "MONETARY_POLICY",
                    "dimension_name": "Monetary Policy",
                    "as_of_date": "2026-10-15",
                    "generated_at": "2026-10-15T12:00:00+00:00",
                    "state_label": "RESTRICTIVE",
                    "directional_state": "TIGHTENING",
                    "confidence_band": "HIGH",
                    "series_observed": 5,
                    "series_expected": 6,
                    "freshness_status": "CURRENT",
                    "coherence_status": "COHERENT",
                    "methodology_version": "ME-STATE-2",
                    "private_state_payload": private_marker,
                }
                for _ in range(13)
            ],
            "temporal_eligibility": {"eligible": "7", "unknown": 2, "future": 1},
            "scope_resolution": {
                "status": "RESOLVED_EXACT_SCOPE",
                "requested_scope_code": "INSTITUTION:iec-profile-100",
                "scope_type": "INSTITUTION",
                "matched_dimension_codes": ["MONETARY_POLICY"],
                "missing_dimension_codes": [],
                "matched_snapshot_id": "state-snapshot",
                "matched_snapshot_generated_at": "2026-10-15T12:00:00+00:00",
                "matched_snapshot_as_of_date": "2026-10-15",
                "global_fallback_used": False,
                "private_scope_payload": private_marker,
            },
            "limitations": ["Point-in-time observations are not causal attribution."],
            "private_market_context_payload": private_marker,
        },
        "private_top_level_payload": private_marker,
    }
    row = SimpleNamespace(
        id="market-context-snapshot-701-v2",
        snapshot_version=3,
        snapshot_hash="a" * 64,
        created_at=datetime(2026, 10, 15, tzinfo=timezone.utc),
        scope_period_start=date(2026, 10, 1),
        scope_period_end=date(2026, 10, 31),
        market_scope_code="INSTITUTION:iec-profile-100",
        context_status="RESOLVED",
        context_payload=payload,
    )

    ucs = object()
    database = object()
    monkeypatch.setattr(
        route,
        "_load_exact_subject_claim_version",
        lambda **kwargs: loader_calls.append(kwargs) or object(),
    )

    class FakeMarketEnvironmentRepository:
        def __init__(self, db):
            assert db is database

        def get_context(self, *, workspace_id, claim_id, version_number):
            repository_calls.append((workspace_id, claim_id, version_number))
            return row

    monkeypatch.setattr(route, "MarketEnvironmentRepository", FakeMarketEnvironmentRepository)
    result = route.get_institutional_subject_claim_version_market_context(
        workspace_id=44,
        subject_id=subject_id,
        claim_id=701,
        version_number=2,
        db=database,
        ucs=ucs,
        _ptl_access=object(),
        _ptl_page_access=object(),
        _claims_access=object(),
        _claim_operations_access=object(),
        _market_environment_access=object(),
    )

    assert loader_calls == [{
        "db": database,
        "ucs": ucs,
        "workspace_id": 44,
        "subject_id": subject_id,
        "claim_id": 701,
        "version_number": 2,
    }]
    assert repository_calls == [(44, 701, 2)]
    assert result["availability"] == "AVAILABLE"
    assert result["authority"] == "MARKET_ENVIRONMENT"
    assert result["read_mode"] == "EXACT_CLAIM_VERSION_SNAPSHOT_READ_ONLY"
    assert result["claim_id"] == 701
    assert result["version_number"] == 2
    assert result["snapshot"]["snapshot_id"] == "market-context-snapshot-701-v2"
    assert result["market_context"]["observation_sample_limit"] == 8
    assert len(result["market_context"]["observations"]) == 8
    assert result["market_context"]["observations_truncated"] is True
    assert result["market_context"]["state_sample_limit"] == 12
    assert len(result["market_context"]["states"]) == 12
    assert result["market_context"]["states_truncated"] is True
    assert result["market_context"]["temporal_eligibility"] == {"eligible": 7, "unknown": 2, "future": 1}
    assert result["market_context"]["scope_resolution"]["global_fallback_used"] is False
    assert "private_top_level_payload" not in result
    assert private_marker not in str(result)
    assert "context_payload" not in result


def test_market_environment_route_returns_not_materialized_without_triggering_materialization(monkeypatch):
    from uuid import UUID

    from app.api.routes import institutional_profile_intelligence_v2 as route

    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    loader_calls = []
    repository_calls = []
    ucs = object()
    database = object()

    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: loader_calls.append(kwargs))

    class FakeMarketEnvironmentRepository:
        def __init__(self, db):
            assert db is database

        def get_context(self, *, workspace_id, claim_id, version_number):
            repository_calls.append((workspace_id, claim_id, version_number))
            return None

    monkeypatch.setattr(route, "MarketEnvironmentRepository", FakeMarketEnvironmentRepository)
    result = route.get_institutional_subject_claim_version_market_context(
        workspace_id=44,
        subject_id=subject_id,
        claim_id=701,
        version_number=2,
        db=database,
        ucs=ucs,
        _ptl_access=object(),
        _ptl_page_access=object(),
        _claims_access=object(),
        _claim_operations_access=object(),
        _market_environment_access=object(),
    )

    assert loader_calls[0]["workspace_id"] == 44
    assert loader_calls[0]["claim_id"] == 701
    assert loader_calls[0]["version_number"] == 2
    assert repository_calls == [(44, 701, 2)]
    assert result["availability"] == "NOT_MATERIALIZED"
    assert result["market_context"] is None
    assert "does not trigger collection or materialization" in result["notice"].lower()


def test_market_environment_projection_fails_closed_on_missing_or_mismatched_payload_identity():
    from types import SimpleNamespace
    from uuid import UUID

    from app.api.routes.institutional_profile_intelligence_v2 import (
        _safe_market_environment_claim_context_projection,
    )

    for identity in (
        None,
        {"workspace_id": 45, "claim_id": 701, "version_number": 2},
        {"workspace_id": 44, "claim_id": 702, "version_number": 2},
        {"workspace_id": 44, "claim_id": 701, "version_number": 3},
    ):
        row = SimpleNamespace(context_payload={"claim": identity, "market_context": {"status": "RESOLVED"}})
        result = _safe_market_environment_claim_context_projection(
            row=row,
            workspace_id=44,
            subject_id=UUID("00000000-0000-0000-0000-000000000123"),
            claim_id=701,
            version_number=2,
        )
        assert result["availability"] == "SNAPSHOT_SCHEMA_UNAVAILABLE"
        assert result["market_context"] is None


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
