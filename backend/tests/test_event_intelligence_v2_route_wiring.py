from types import SimpleNamespace

from app.api.routes.event_intelligence_v2 import (
    IdentityAdjudicationCreate,
    _authenticated_adjudicator_reference,
    router,
)


def test_event_intelligence_routes_are_workspace_scoped():
    paths = {route.path for route in router.routes}
    assert "/workspaces/{workspace_id}/event-intelligence/events" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/events/{event_id}" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/events/{event_id}/relationships" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/identity-adjudications" in paths
    assert all("{workspace_id}" in route.path for route in router.routes)


def test_mutation_routes_are_explicit_post_operations():
    writes = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in router.routes if "POST" in (route.methods or set())
    }
    assert any(path.endswith("/events") for path, _ in writes)
    assert any(path.endswith("/relationships") for path, _ in writes)
    assert any(path.endswith("/identity-adjudications") for path, _ in writes)



def test_identity_adjudication_register_has_workspace_scoped_read_route():
    paths = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in router.routes
    }
    assert (
        "/workspaces/{workspace_id}/event-intelligence/identity-adjudications",
        ("GET",),
    ) in paths


def test_adjudication_request_cannot_choose_authenticated_actor():
    assert "adjudicator_owner_domain" not in IdentityAdjudicationCreate.model_fields
    assert "adjudicator_object_type" not in IdentityAdjudicationCreate.model_fields
    assert "adjudicator_canonical_id" not in IdentityAdjudicationCreate.model_fields
    assert "decided_at" not in IdentityAdjudicationCreate.model_fields
    assert IdentityAdjudicationCreate.model_config.get("extra") == "forbid"


def test_final_adjudicator_reference_is_derived_from_authenticated_principal():
    access = SimpleNamespace(
        context=SimpleNamespace(
            principal=SimpleNamespace(
                kind=SimpleNamespace(value="internal_user"),
                principal_id="usr-verified-17",
            )
        )
    )
    assert _authenticated_adjudicator_reference(access) == {
        "adjudicator_owner_domain": "AUTHORIZATION_V2",
        "adjudicator_object_type": "INTERNAL_USER",
        "adjudicator_canonical_id": "usr-verified-17",
    }
